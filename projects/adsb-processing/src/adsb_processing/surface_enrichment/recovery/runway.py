"""Read-only runway diagnostics. Deleted points never enter the matcher or OD updates."""

from collections import Counter, defaultdict
from dataclasses import replace
from itertools import groupby
from random import Random

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.runway.direction import build_runway_axes
from adsb_processing.airport_surface.runway.evidence import RunwayFix
from adsb_processing.airport_surface.runway.segments import RunwaySegment, runway_segments
from adsb_processing.db import ConnectionProvider
from adsb_processing.db.connection import TransactionConnection
from adsb_processing.flight.observations import FlightObservationRepository
from adsb_processing.flight.recovery.runway_reader import (
    deleted_runway_rows,
    failed_runway_targets,
    shared_events,
)
from adsb_processing.flight.turnaround import TurnaroundConfig
from adsb_processing.flight.turnaround.reader import shared_tracks
from adsb_processing.flight.turnaround.shared import classify_tracks, overlap_groups
from adsb_processing.path_map import Matcher, match_batch
from adsb_processing.path_map.quality.recovery import assess_recovery

from .assessment import record_quality
from .evidence import audit_direction, project_fix, segment_candidate


def replay_runways(
    repo: FlightObservationRepository,
    matcher: Matcher,
    movement: str,
    candidates: dict[str, str],
    *,
    diagnostics: Counter[str] | None = None,
) -> Counter[str]:
    counts: Counter[str] = Counter()
    flights = repo.match_tracks_batch(movement, list(candidates))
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
                fixes = [project_fix(graph.metric, r) for r in block if r.timestamp is not None]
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
