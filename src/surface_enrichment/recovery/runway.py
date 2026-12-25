"""Read-only runway diagnostics. Deleted points never enter the matcher or OD updates."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import replace
from itertools import groupby
from random import Random

from airport_surface import AirportGraph, graph_id
from airport_surface.runway.direction import RunwayAxis, build_runway_axes
from airport_surface.runway.evidence import RunwayEvidenceConfig, RunwayFix, assess_runways
from airport_surface.runway.segments import RunwaySegment, runway_segments
from db import ConnectionProvider
from db.connection import TransactionConnection
from flight.observations import FlightObservationRepository
from flight.recovery.runway_reader import (
    RunwayRow,
    deleted_runway_rows,
    failed_runway_targets,
    shared_events,
)
from flight.turnaround import TurnaroundConfig
from flight.turnaround.reader import shared_tracks
from flight.turnaround.shared import classify_tracks, overlap_groups
from path_map import Matcher, match_batch
from path_map.quality.recovery import assess_recovery

from .assessment import record_quality


def project_fix(graph: AirportGraph, row: RunwayRow) -> RunwayFix:
    """Assume true track clockwise from north. Convert to the local grid bearing."""
    if row.timestamp is None or row.lon is None or row.lat is None:
        raise ValueError("missing observation")
    x, y = graph.project.transform(row.lon, row.lat)
    track = row.track
    if track is not None:
        track -= graph.projection.get_factors(row.lon, row.lat).meridian_convergence
    return RunwayFix(row.timestamp, x, y, row.speed, track)


def audit_direction(
    axes: Sequence[RunwayAxis], points: Sequence[RunwayFix], flight: RunwayRow
) -> tuple[str | None, str]:
    """Compare a geometric hit with an intentionally strict time and speed check."""
    config = RunwayEvidenceConfig()
    hits = [e for e in assess_runways(axes, points, config) if e.lateral_err_m is not None]
    if not hits:
        return None, "insufficient"
    if len(hits) > 1:
        return None, "ambiguous"
    hit = hits[0]
    ref = hit.runway_ref
    fast = sorted(
        {p for p in points if p.speed_kt is not None and p.speed_kt >= config.min_speed_kt},
        key=lambda p: p.timestamp,
    )
    if hit.forward_count != len(fast):
        return ref, "mixed"
    axis = next(a for a in axes if ref in (a.forward, a.reverse))
    sign = 1 if ref == axis.forward else -1
    stations = [sign * axis.position((p.x_m, p.y_m)) for p in fast]
    if any(b <= a for a, b in zip(stations, stations[1:])):
        return ref, "backtrack"
    first, last = fast[0], fast[-1]
    if (last.timestamp - first.timestamp).total_seconds() > 75:
        return ref, "long_span"
    if (
        flight.event is None
        or max(abs((p.timestamp - flight.event).total_seconds()) for p in (first, last)) > 600
    ):
        return ref, "off_time"
    assert first.speed_kt is not None and last.speed_kt is not None
    change = (last.speed_kt - first.speed_kt) * (1 if flight.movement == "departure" else -1)
    return ref, "consistent" if change >= 10 else "opposite" if change <= -10 else "flat"


def segment_candidate(runs: Sequence[RunwaySegment], flight: RunwayRow) -> tuple[str | None, str]:
    if not runs:
        return None, "none"
    if len(runs) != 1:
        return None, "multiple"
    run = runs[0]
    if (
        flight.event is None
        or max(abs((ts - flight.event).total_seconds()) for ts in (run.start, run.end)) > 600
    ):
        return None, "off_time"
    if (run.end - run.start).total_seconds() > 75:
        return None, "long"
    delta = run.speed_change_kt * (1 if flight.movement == "departure" else -1)
    if delta < 10:
        return None, "opposite" if delta <= -10 else "flat"
    return run.runway_ref, "supported"


def replay_runways(
    repo: FlightObservationRepository,
    matcher: Matcher,
    movement: str,
    candidates: dict[str, str],
    *,
    diagnostics: Counter[str] | None = None,
) -> Counter[str]:
    counts: Counter[str] = Counter()
    flights = repo.flights_batch(movement, list(candidates))
    if movement not in ("arrival", "departure"):
        raise ValueError("invalid movement")
    timed = repo.chronological_flights_batch(movement, list(candidates))
    for key, ref in candidates.items():
        item = flights.get(key)
        if not item or item.runway or item.od_error or not item.stand:
            counts["unavailable"] += 1
            continue
        before, after = match_batch(matcher, [(key, item), (key, replace(item, runway=ref))])
        if before.failure_type != "missing_od":
            counts["baseline_" + (before.failure_type or "success")] += 1
        elif after.failure_type:
            counts["failed_" + after.failure_type] += 1
        else:
            quality = assess_recovery(
                after,
                timed.get(key),
                movement=movement,
                expected_stand=item.stand,
                expected_runway=ref,
            )
            if quality.direction == "unknown" or {"stand_mismatch", "runway_mismatch"}.intersection(
                quality.blockers
            ):
                counts["od_mismatch"] += 1
            elif quality.direction == "conflict":
                counts["direction_conflict"] += 1
            else:
                counts["exact_direction" if quality.direction == "aligned" else "axis_only"] += 1
            if diagnostics is not None:
                record_quality(diagnostics, quality)
    return counts


def audit_runways(
    database: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    *,
    matcher: Matcher | None = None,
    sample_size: int = 100,
) -> dict[str, Counter[str]]:
    if matcher is not None and (matcher.airport_graph is not graph or sample_size < 1):
        raise ValueError("same graph and positive sample size required")
    proposals: dict[str, dict[str, str]] = defaultdict(dict)
    axes = tuple(build_runway_axes(graph).values())
    if not axes or not airport.strip():
        raise ValueError("airport and runway axes required")
    result: dict[str, Counter[str]] = defaultdict(Counter)
    config = TurnaroundConfig()
    with database.session() as session:
        session.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        links = list(shared_tracks(session, airport, config))
        keys = {k for a, b, _ in links for k in (a, b)}
        events = shared_events(session, keys)
        roles = classify_tracks(events, links, config)
        shared_refs: dict[int, str | None] = {}
        supported: set[int] = set()
        for pk, group in groupby(deleted_runway_rows(session, airport), key=lambda r: r.pk):
            rows = list(group)
            flight = rows[0]
            points: list[RunwayFix] = []
            runs: list[RunwaySegment] = []
            for _, block in groupby(rows, key=lambda r: r.block):
                fixes = [project_fix(graph, r) for r in block if r.timestamp is not None]
                points.extend(fixes)
                runs.extend(runway_segments(axes, fixes))
            candidate, reason = segment_candidate(runs, flight)
            ref, state = audit_direction(axes, points, flight)
            if candidate and candidate != ref:
                candidate, reason = None, "competing_direction"
            label = (
                "missing" if not flight.runway else "agree" if ref == flight.runway else "disagree"
            )
            if pk in roles:
                result["segments_" + roles[pk].role][reason] += 1
                if candidate:
                    supported.add(pk)
                shared_refs[pk] = ref
                result["shared_" + roles[pk].role][state] += 1
                continue
            counts = result[flight.movement]
            segments = result["segments_" + flight.movement]
            segments[reason] += 1
            if candidate:
                segments[label] += 1
                if state == "consistent":
                    segments["strict_" + label] += 1
                if runs[0].count >= 3:
                    segments["three_" + label] += 1
                if not flight.runway and not flight.protected:
                    proposals[flight.movement][flight.identifier] = candidate
                    segments["unprotected_missing"] += 1
            counts["total"] += 1
            counts[state] += 1
            if ref:
                counts["unique_" + label] += 1
                if state == "consistent":
                    counts["strict_" + label] += 1
        for a, b, _ in links:
            result["supported_per_link"][str(int(a in supported) + int(b in supported))] += 1
            x, y = shared_refs[a], shared_refs[b]
            result["links"][
                "incomplete" if not x or not y else "same" if x == y else "different"
            ] += 1
        for group in overlap_groups(links):
            supported_members = group.keys() & supported
            groups = result["shared_groups"]
            if not supported_members:
                groups["none"] += 1
            elif len(supported_members) > 1:
                groups["multiple"] += 1
            else:
                owner = next(iter(supported_members))
                if len(group[owner]) != len(group) - 1:
                    groups["indirect"] += 1
                elif any(events[k].protected for k in group):
                    groups["protected"] += 1
                elif (
                    len({events[k].registration.strip().upper() for k in group}) != 1
                    or not events[owner].registration.strip()
                ):
                    groups["registration"] += 1
                else:
                    groups["unique_" + roles[owner].role] += 1
        if matcher is not None:
            repo = FlightObservationRepository(TransactionConnection(session))
            targets = failed_runway_targets(session, graph_id(graph))
            for movement, pool in proposals.items():
                keys = Random(2407).sample(sorted(pool), min(len(pool), sample_size))
                result["replay_" + movement] = replay_runways(
                    repo, matcher, movement, {k: pool[k] for k in keys}
                )
                selected = sorted(k for k in pool if (movement, k) in targets)
                counts = result["failed_replay_" + movement]
                for i in range(0, len(selected), 250):
                    counts.update(
                        replay_runways(
                            repo,
                            matcher,
                            movement,
                            {k: pool[k] for k in selected[i : i + 250]},
                            diagnostics=result["recovered_" + movement],
                        )
                    )
    return dict(result)
