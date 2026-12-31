"""PEK retrospective timing batch. Scope writes only, keep the reference pool stable."""

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import replace

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.airport_surface.runway.direction import DirectedAxis, build_runway_axes
from adsb_processing.db import ConnectionProvider
from adsb_processing.db.connection import TransactionConnection
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.observations import time_tracks
from adsb_processing.flight.timing.models import TimeFlight, TimingRow, missing
from adsb_processing.flight.timing.pipeline import (
    Context,
    Observations,
    Phase,
    RuleTrace,
    trace_turnaround,
)
from adsb_processing.flight.timing.reader import time_flights
from adsb_processing.flight.timing.resolution import (
    Estimates,
    Priors,
    edge_limits,
    reconcile_turnaround,
)
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.flight.timing.store import previous_peers, save_times
from adsb_processing.flight.turnaround import XY, TurnaroundConfig, screen_turnarounds
from adsb_processing.flight.turnaround.reader import shared_tracks
from adsb_processing.flight.turnaround.stops import StopConfig
from adsb_processing.surface_enrichment.shared.elevation import HeightBaseline, height_sample
from adsb_processing.surface_enrichment.shared.geometry import runway_time_point
from adsb_processing.surface_enrichment.shared.ground import ground_points
from adsb_processing.surface_enrichment.shared.performance import StageTimer
from adsb_processing.surface_enrichment.turnaround.adapter import StandChanges
from adsb_processing.surface_enrichment.turnaround.batch import save_screening
from adsb_processing.surface_enrichment.turnaround.screening import screen_snapshot
from adsb_processing.utils.projection import MetricProjection

from .prediction import (
    ProjectedAnchors,
    ShortTimes,
    Training,
    classify,
    overlapping_blocks,
    roll_evidence,
    terminal_observation,
    validate_times,
)

PEK_WIDTHS = {"01": 30, "19": 30, "18L": 30, "36R": 30, "18R": 25, "36L": 25}


def _roll_axes(axes: Mapping[str, DirectedAxis]) -> dict[str, tuple[XY, XY, float]]:
    return {ref: (a.start, a.unit, a.length) for ref, a in axes.items()}


def extract(
    f: TimeFlight,
    fixes: list[TimedFix],
    metric: MetricProjection,
    anchors: Mapping[str, XY],
    axes: Mapping[str, DirectedAxis],
    widths: Mapping[str, float],
    baseline: HeightBaseline,
    short: ShortTimes,
    include_fast: bool,
    training: Training | None = None,
    trace: list[RuleTrace] | None = None,
    roll_axes: Mapping[str, tuple[XY, XY, float]] | None = None,
) -> Estimates:
    axis = axes.get(f.runway or "") if not f.runway_conflict else None
    all_xy = metric.project_points(fixes)
    ground = ground_points(fixes, all_xy)
    track = []
    deleted = False
    projected = []
    e = f.event
    for p, xy in zip(fixes, all_xy):
        if p.deleted and not (include_fast and p.speed_kt is not None and p.speed_kt > 30):
            continue
        if axis:
            track.append(runway_time_point(axis, p, xy))
            deleted |= p.deleted
        if e.time and p.altitude_m is not None:
            projected.append(((p.timestamp - e.time).total_seconds(), *xy, p.altitude_m))
    method, offset = roll_evidence(
        roll_axes if roll_axes is not None else _roll_axes(axes),
        projected,
        e.movement == "arrival",
    )
    block, proxy, endpoint = terminal_observation(e, ground, anchors, short)
    if offset is not None and block.time and e.time:
        delta = (block.time - e.time).total_seconds()
        sign = 1 if e.movement == "arrival" else -1
        if (delta - offset) * sign <= 0:
            block = missing("runway_time_conflict")
    obs = Observations(
        track,
        axis.length if axis else None,
        widths[f.runway or ""] if axis else None,
        baseline.at(e.time) if axis else None,
        block,
    )
    blank = missing("unresolved")
    result = Estimates(
        blank, blank, blank, proxy, deleted, geo_method=method, runway_offset_s=offset
    )
    if endpoint:
        result.nearest_stand_m = endpoint.nearest
        result.assigned_stand_m = endpoint.assigned
    resolve_phase(Phase.OBSERVE, Context(f, result, observations=obs), trace)
    if training:
        training.collect(
            f,
            result,
            ground,
            track,
            obs.elevation,
            runway_length=obs.length,
            half_width=obs.half_width,
        )
    if axis and not result.edge.time:
        result.limits = edge_limits(
            track, e.time, e.movement == "arrival", axis.length, widths[f.runway or ""]
        )
    return result


def surface_batch(
    database: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    *,
    half_widths: Mapping[str, float],
    keys: set[int] | None = None,
    write: bool = False,
    provider: bool = True,
    include_fast: bool = False,
    models: bool = False,
    screen_first: bool = False,
    traces: dict[int, list[RuleTrace]] | None = None,
) -> dict[str, int]:
    """Append optional rule decisions only to the explicitly supplied flight_pk buckets."""
    if not airport.strip() or keys == set():
        raise ValueError("empty selection")
    timer = StageTimer("timing")
    identity = graph_id(graph)
    axes = {
        ref: DirectedAxis.orient(a, ref)
        for a in build_runway_axes(graph).values()
        for ref in (a.forward, a.reverse)
    }
    roll_axes = _roll_axes(axes)
    anchors = ProjectedAnchors(stand_anchors(graph))
    counts: Counter[str] = Counter()
    with database.session(write=write) as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": not write,
            }
        )
        if screen_first:
            if keys is not None or not write:
                raise ValueError("joint screening requires a full write")
            preview = screen_snapshot(
                session, graph, airport, TurnaroundConfig(), stop_config=StopConfig()
            )
            save_screening(TransactionConnection(session), graph, preview)
            # classify_tracks includes every vertex, even unresolved shared groups.
            # Timing still computes its own pairs from TimeFlight events.
            shared = set(preview.shared)
            del preview
            timer.mark("screening_total")
        else:
            shared = {
                k for a, b, _ in shared_tracks(session, airport, TurnaroundConfig()) for k in (a, b)
            }
        previous = previous_peers(session, airport) if write and keys is not None else {}
        flights = time_flights(session, airport)
        if not flights or (keys and not keys.issubset(flights)):
            raise ValueError("unknown airport or flight_pk")
        if traces and not traces.keys() <= flights.keys():
            raise ValueError("unknown trace flight_pk")
        selected = set(keys if keys is not None else flights)
        trace_by_pk = traces if traces is not None else {}
        eligible = flights.keys() - shared
        pairs = screen_turnarounds(
            (f.event for f in flights.values()), anchors, shared=dict.fromkeys(shared)
        ).pairs
        changes = StandChanges(graph, flights, pairs, shared) if airport == "北京首都" else None
        timer.mark("inputs_and_pairs")
        samples = []
        calibration_keys = {
            pk
            for pk, f in flights.items()
            if pk in eligible
            and not f.runway_conflict
            and f.runway
            and f.runway in axes
            and f.event.time
        }
        for pk, fixes in time_tracks(
            session, airport, calibration_keys, active_only=False, min_speed_kt=60
        ):
            f = flights[pk]
            if not f.runway or f.runway not in axes or not f.event.time:
                continue
            if not include_fast:
                fixes = [p for p in fixes if not p.deleted]
            if not fixes:
                continue
            sample = height_sample(graph.metric, axes[f.runway], f, fixes)
            if sample is not None:
                samples.append((f.event.time, sample))
        baseline = HeightBaseline(samples)
        timer.mark("elevation")
        short = ShortTimes()
        priors = Priors()
        training = Training(anchors) if models else None
        results: dict[int, Estimates] = {}
        for pk, fixes in time_tracks(session, airport, eligible, active_only=False):
            f = flights[pk]
            if changes:
                changes.observe(f, fixes)
            r = extract(
                f,
                fixes,
                graph.metric,
                anchors,
                axes,
                half_widths,
                baseline,
                short,
                include_fast,
                training,
                trace_by_pk.get(pk),
                roll_axes,
            )
            results[pk] = r
        # Include no-track flights in clock calibration and PEK model fallbacks.
        for pk in sorted(eligible - results.keys()):
            f = flights[pk]
            results[pk] = extract(
                f,
                [],
                graph.metric,
                anchors,
                axes,
                half_widths,
                baseline,
                short,
                include_fast,
                training,
                trace_by_pk.get(pk),
                roll_axes,
            )
        timer.mark("tracks_and_features")
        short.fit()
        counts["enabled_bins"] = len(short.enabled)
        for pk, r in results.items():
            if r.proxy is not None or pk in trace_by_pk:
                resolve_phase(
                    Phase.EXTRAPOLATE, Context(flights[pk], r, short=short), trace_by_pk.get(pk)
                )
        peers: dict[int, int] = {}
        for pair in pairs:
            peers[pair.arrival_pk] = pair.departure_pk
            peers[pair.departure_pk] = pair.arrival_pk
            a, b = pair.arrival_pk, pair.departure_pk
            conflicts = overlapping_blocks(
                results[a].block.time,
                results[b].block.time,
                flights[a].event.time,
                flights[b].event.time,
            )
            for pk, conflict in zip((a, b), conflicts, strict=True):
                if conflict:
                    before = results[pk].block.time
                    results[pk].block = missing("turnaround_time_conflict")
                    if pk in trace_by_pk:
                        trace_by_pk[pk].append(
                            RuleTrace(
                                pk,
                                Phase.EXTRAPOLATE,
                                "block",
                                "overlapping_blocks",
                                "withdraw",
                                "turnaround_time_conflict",
                                before,
                                None,
                                "missing",
                            )
                        )
        for pk, r in results.items():
            priors.learn(flights[pk], r)
        timer.mark("extrapolation")
        if training:
            offsets = training.calibrate_edges()
            for pk, r in results.items():
                if pk in offsets or pk in trace_by_pk:
                    ctx = Context(flights[pk], r, offset=offsets.get(pk))
                    resolve_phase(Phase.CALIBRATE, ctx, trace_by_pk.get(pk))
            timer.mark("calibration")
            predictions = training.predict_batch(results, peers=peers)
            timer.mark("model_prediction")
            for pk, r in results.items():
                if pk in predictions or pk in trace_by_pk:
                    ctx = Context(flights[pk], r, provider, prediction=predictions.get(pk))
                    if ctx.prediction:
                        r.block_prior = ctx.prediction.block_prior
                    resolve_phase(Phase.MODEL, ctx, trace_by_pk.get(pk))
            del predictions, offsets
            for pk, recovered in training.review_blocks(results, peers).items():
                results[pk].block = recovered
                if pk in trace_by_pk:
                    trace_by_pk[pk].append(
                        RuleTrace(
                            pk,
                            Phase.MODEL,
                            "block",
                            "review_blocks",
                            "accept",
                            "time_inconsistent",
                            None,
                            recovered.time,
                            recovered.method,
                        )
                    )
        for pk, f in flights.items():
            if pk not in results:
                blank = missing("shared_track" if pk in shared else "no_track")
                results[pk] = Estimates(blank, blank, blank, shared=pk in shared)
                if pk in trace_by_pk:
                    for event in ("wheel", "edge", "block"):
                        trace_by_pk[pk].append(
                            RuleTrace(
                                pk,
                                Phase.OBSERVE,
                                event,
                                "track_selection",
                                "skip",
                                blank.reasons[0],
                                None,
                                None,
                                blank.method,
                            )
                        )
            resolve_phase(
                Phase.PRIOR, Context(f, results[pk], provider, priors=priors), trace_by_pk.get(pk)
            )
        issues: dict[int, str] = {}
        for pair in pairs:
            a, b = pair.arrival_pk, pair.departure_pk
            left, right = results[a].block, results[b].block
            issue = reconcile_turnaround(results[a], results[b], pair.event_gap_min)
            if trace_by_pk:
                for pk, old in ((a, left), (b, right)):
                    if pk in trace_by_pk:
                        trace_turnaround(trace_by_pk[pk], pk, old, results[pk].block, issue)
            if issue:
                issues[a] = issues[b] = issue

        if keys is not None:
            pending = list(selected)
            while pending:
                pk = pending.pop()
                for peer in (previous.get(pk), peers.get(pk)):
                    if peer is not None and peer in flights and peer not in selected:
                        selected.add(peer)
                        pending.append(peer)

        # C4: fully quarantined tracks have no event series to check (resolve.py:154).
        isolated = {
            pk
            for pk in selected & shared
            if results[pk].shared
            and all(
                ev.time is None for ev in (results[pk].wheel, results[pk].edge, results[pk].block)
            )
        }
        if isolated:
            counts["isolated_shared"] = len(isolated)
        validate_times(selected - isolated, flights, results, peers)

        timer.mark("resolution_and_validation")

        def rows() -> Iterator[TimingRow]:
            for pk in sorted(selected):
                r = results[pk]
                row = classify(flights[pk], r, peers.get(pk), issues.get(pk))
                if changes and row.peer is not None and row.flight.event.movement == "arrival":
                    change = changes.evaluate(
                        row.flight.event,
                        flights[row.peer].event,
                        r.block.time,
                        results[row.peer].block.time,
                    )
                    if change:
                        row = replace(row, stand_change=change)
                        counts["stand_change/" + (change["confidence"] or change["reason"])] += 1
                        if change.get("alternate_stop"):
                            counts["stand_change/alternate_stop"] += 1
                counts["total"] += 1
                counts["tier/" + row.tier] += 1
                for name, ev in (("wheel", r.wheel), ("edge", r.edge), ("block", r.block)):
                    counts[name + "/" + ev.method] += 1
                yield row

        if write:
            save_times(session, airport, identity, selected, rows())
        else:
            for _ in rows():
                pass
    timer.mark("classification_and_persistence")
    return dict(counts)
