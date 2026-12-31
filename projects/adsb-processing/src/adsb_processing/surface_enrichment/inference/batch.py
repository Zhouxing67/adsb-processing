"""Offline inference. Only derived inference rows are ever replaced."""

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import asdict
from typing import Any

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.airport_surface.runway.direction import RunwayAxis, build_runway_axes
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.inference_store import Evidence, Target, replace_results, targets
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.observations import time_tracks
from adsb_processing.path_map.inference.geometry import XY, RouteInferenceResult
from adsb_processing.path_map.quality.window import Window, assess_endpoints
from adsb_processing.route_library.inference import Library, load_candidates
from adsb_processing.surface_enrichment.shared.geometry import timed_points
from adsb_processing.surface_enrichment.shared.performance import StageTimer
from adsb_processing.utils.projection import MetricProjection

from . import pek
from .adapter import prepare
from .decision import decide
from .fallback import Fallback

VERSION = "route-3a2"


def evaluate(
    target: Target,
    fixes: list[TimedFix],
    metric: MetricProjection,
    anchors: dict[str, XY],
    axes: dict[str, RunwayAxis],
    library: Library,
    metrics: dict[str, Any],
    fallback: Fallback | None = None,
) -> RouteInferenceResult:
    m = target.match
    if not m.fresh:
        return RouteInferenceResult("stale_evidence")
    if m.track_role != "single":
        return RouteInferenceResult("shared_track")
    if not m.stand_ref or not m.runway_ref:
        return RouteInferenceResult("missing_od")
    if m.conflict or target.direction_conflict or "runway_direction_conflict" in target.reasons:
        return RouteInferenceResult("od_conflict")
    if m.status == "failed":
        if target.failure not in ("no_candidates", "no_legal_path", "no_movement"):
            return RouteInferenceResult("ineligible_failure")
    elif (
        not m.same_path
        or m.route_status not in ("candidate", "verified")
        or (
            m.anomaly_status != "passed"
            or set(target.reasons)
            & {
                "closed_loop",
                "label_mismatch",
                "length_duration",
                "stand_distance",
                "runway_distance",
            }
        )
    ):
        return RouteInferenceResult("unsafe_match")
    if not m.boundary or not m.block_time or not m.wheel:
        return RouteInferenceResult("missing_time")
    arrival = m.movement == "arrival"
    start, end = (m.boundary, m.block_time) if arrival else (m.block_time, m.boundary)
    seconds = (end - start).total_seconds()
    if seconds <= 0 or (m.wheel > m.boundary if arrival else m.wheel < m.boundary):
        return RouteInferenceResult("invalid_order")
    if target.timing_conflict:
        return RouteInferenceResult("runway_conflict")
    if m.sample_tier not in ("estimated", "priority"):
        return RouteInferenceResult("timing_review")
    if target.timing_mismatch:
        return RouteInferenceResult("timing_od_mismatch")
    window = Window(
        arrival, m.boundary, m.block_time, anchors.get(m.stand_ref), axes.get(m.runway_ref), 0
    )
    local = [p for p in fixes if not p.deleted and start <= p.timestamp <= end]
    points = timed_points(local, metric)
    track = prepare(points, arrival)
    metrics.update(
        seconds=seconds,
        raw=len(local),
        slim=len(track.points),
        dropped=track.dropped,
        radius=track.radius,
        tow=m.tow_status,
        block_source=m.block_source_tier,
        edge_source=m.edge_source,
    )
    if track.dropped > max(2, 0.15 * len(track.connected)):
        return RouteInferenceResult("excessive_jumps")
    if fixes and not local:
        return RouteInferenceResult("no_window_points")
    flags, distances = assess_endpoints(window, track.connected)
    metrics.update(distances)
    if flags:
        return RouteInferenceResult(flags[0])
    ds = metrics.get("stand_m", float("inf"))
    gap = metrics.get("runway_m", float("inf"))
    if m.tow_status == "suspected_tow" and (
        len(track.points) < 5 or track.radius < 400 or gap > 220 or ds > 100
    ):
        return RouteInferenceResult("tow_endpoints")
    if m.tow_status == "mismatch_unconfirmed" and (gap > 350 or ds > 180):
        return RouteInferenceResult("tow_endpoints")
    peak = max(((p.speed_kt or 0) * 1.852 for p in local), default=0)
    if local and (
        (gap > 210 and (track.radius < 250 or peak <= 12)) or (track.radius < 150 and peak <= 20)
    ):
        return RouteInferenceResult("local_activity")
    risk = (
        m.tow_status in ("suspected_tow", "mismatch_unconfirmed")
        or track.dropped > 0
        or target.timing_risk
        or m.block_source_tier == "model_estimated"
        or m.edge_source == "model_estimated"
    )
    metrics["risk"] = risk
    candidates = library.get((m.movement, m.stand_ref, m.runway_ref), [])
    if not candidates and fallback is not None:
        return fallback.predict((m.movement, m.stand_ref, m.runway_ref), track, risk, metrics)
    return decide(
        track,
        candidates,
        same_stand=m.tow_status == "same_stand",
        risk=risk,
        seconds=seconds,
        metrics=metrics,
    )


def build_inferences(
    db: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    *,
    write: bool = False,
    stand_aprons: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    timer = StageTimer("inference")
    identity = graph_id(graph)
    totals: Counter[str] = Counter()
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    by_match: dict[str, Counter[str]] = defaultdict(Counter)
    with db.session(write=write) as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": not write,
            }
        )
        is_pek = airport == "北京首都"
        pending: dict[int, Target | Evidence] = {}
        version = pek.VERSION if is_pek else VERSION
        extra = {}
        if is_pek:
            bank, all_rows, extra = pek.prepare_bank(
                session, graph, identity, airport, stand_aprons
            )
            pending.update({pk: r for pk, r in all_rows.items() if not r.admitted})
            summary = {"stand_aprons": len(bank.aprons)}
        else:
            anchors = stand_anchors(graph)
            axes = {
                ref: a for a in build_runway_axes(graph).values() for ref in (a.forward, a.reverse)
            }
            library = load_candidates(session, graph, identity, airport)
            aprons = graph.stand_apron_map() if stand_aprons is None else stand_aprons
            fallback = Fallback(library, aprons)
            summary = fallback.summary
            pending.update({t.match.flight_pk: t for t in targets(session, identity, airport)})
        timer.mark("inputs_and_donors")
        expected = len(pending)

        def row(t: Target | Evidence, fixes: list[TimedFix]) -> dict[str, Any]:
            m = t.match
            metrics = dict[str, Any](
                version=version,
                quality=t.reasons,
                failure=t.failure,
                match_status=m.status,
                stand=m.stand_ref,
                runway=m.runway_ref,
            )
            if isinstance(t, Evidence):
                result = bank.predict(
                    t, fixes, metrics, peer=all_rows.get(t.peer) if t.peer else None
                )
            else:
                result = evaluate(t, fixes, graph.metric, anchors, axes, library, metrics, fallback)
            for counts in (totals, groups[f"{m.source_month}/{m.movement}"], by_match[m.status]):
                counts["targets"] += 1
                counts[result.reason] += 1
                if result.method:
                    counts[result.method] += 1
                    counts[str(result.grade)] += 1
                    counts["inferred"] += 1
                else:
                    counts["abstained"] += 1
            return dict(
                graph=identity,
                movement=m.movement,
                flight_id=m.flight_id,
                metrics=metrics,
                **asdict(result),
            )

        def rows() -> Iterator[dict[str, Any]]:
            # Keep skipped cases in pending: predict still emits their evidence and reason.
            track_keys = {
                pk
                for pk, target in pending.items()
                if not isinstance(target, Evidence) or bank.needs_track(target)
            }
            for pk, fixes in time_tracks(session, airport, track_keys, active_only=not is_pek):
                yield row(pending.pop(pk), fixes)
            for t in pending.values():
                yield row(t, [])

        if write:
            replace_results(session, identity, rows())
        else:
            for _ in rows():
                pass
        timer.mark("targets_and_persistence")
        if totals["targets"] != expected or totals["inferred"] + totals["abstained"] != expected:
            raise RuntimeError("inconsistent inference counts")
    return dict(
        graph=identity,
        airport=airport,
        algorithm=version,
        **extra,
        apron_mapping=summary,
        totals=totals,
        groups=groups,
        by_match=by_match,
    )
