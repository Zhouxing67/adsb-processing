"""Phase 2B diagnostic extraction. Never publish estimates from unverified deleted fixes."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from itertools import pairwise

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.airport_surface.runway.direction import DirectedAxis, build_runway_axes
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.observations import time_tracks
from adsb_processing.flight.timing.assembly import assemble_times
from adsb_processing.flight.timing.block import estimate_block
from adsb_processing.flight.timing.models import EventEstimate, TimeFlight
from adsb_processing.flight.timing.reader import time_flights
from adsb_processing.flight.timing.runway_edge import estimate_edge
from adsb_processing.flight.timing.wheel import estimate_wheel
from adsb_processing.flight.turnaround import XY, TurnaroundConfig, screen_turnarounds
from adsb_processing.flight.turnaround.reader import shared_tracks
from adsb_processing.flight.turnaround.stops import StopPoint, find_stop_clusters
from adsb_processing.surface_enrichment.shared.elevation import HeightBaseline, height_sample
from adsb_processing.surface_enrichment.shared.geometry import runway_time_point
from adsb_processing.surface_enrichment.turnaround.evidence import cluster_support


def block_event(
    flight: TimeFlight, points: list[StopPoint], anchors: Mapping[str, XY]
) -> EventEstimate:
    event = flight.event
    arrival = event.movement == "arrival"
    cluster = None
    move = zero = None
    if event.stand and points and all(a.timestamp < b.timestamp for a, b in pairwise(points)):
        clusters = find_stop_clusters(points, event.movement)
        if clusters:
            c = clusters[-1] if arrival else clusters[0]
            terminal = c.end == points[-1].timestamp if arrival else c.start == points[0].timestamp
            if terminal:
                cluster = c
                if arrival:
                    move = next(
                        (p.timestamp for p in reversed(points) if p.timestamp < c.start), None
                    )
                    zero = next(
                        (p.timestamp for p in points if p.timestamp >= c.start and p.speed_kt == 0),
                        None,
                    )
                else:
                    move = next((p.timestamp for p in points if p.timestamp > c.end), None)
    support = cluster_support(cluster, event.stand or "", anchors, near_m=20, margin_m=10)
    return estimate_block(
        cluster,
        movement=event.movement,
        adjacent_move_time=move,
        near_stand=support == "near_transition",
        zero_time=zero,
    )


def departure_source(fixes: Sequence[TimedFix]) -> str:
    """Classify the first available evidence, without inferring deletion provenance."""
    first = next((p for p in fixes if not p.deleted), None)
    if first is None:
        kept = [p for p in fixes if p.speed_kt is None or p.speed_kt <= 30]
        if not kept:
            return "all_above_30"
        if len({(p.longitude, p.latitude) for p in kept}) >= 6:
            return "other_deletion"
        return (
            "sparse_with_stop"
            if any(p.speed_kt is not None and p.speed_kt <= 2 for p in kept)
            else "sparse_without_stop"
        )
    if first.speed_kt is None:
        return "unknown_start"
    if first.speed_kt <= 2:
        return "slow_start"
    if any(
        p.timestamp < first.timestamp and p.speed_kt is not None and p.speed_kt <= 2
        for p in fixes
    ):
        return "earlier_slow_deleted"
    return "moving_no_earlier_slow"


def audit_times(
    database: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    *,
    half_widths: Mapping[str, float],
    stride: int = 1,
) -> dict[str, Counter[str]]:
    if stride < 1 or not airport.strip():
        raise ValueError("positive stride and airport required")
    axes = {
        ref: DirectedAxis.orient(a, ref)
        for a in build_runway_axes(graph).values()
        for ref in (a.forward, a.reverse)
    }
    anchors = stand_anchors(graph)
    report: dict[str, Counter[str]] = defaultdict(Counter)
    totals = report["population"]
    with database.session() as session:
        session.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        flights = time_flights(session, airport)
        if not flights:
            raise ValueError("no flights for airport")
        shared = {
            k for a, b, _ in shared_tracks(session, airport, TurnaroundConfig()) for k in (a, b)
        }
        pairs = screen_turnarounds(
            (f.event for f in flights.values()), anchors, shared=dict.fromkeys(shared)
        ).pairs
        eligible = flights.keys() - shared
        selected = {pk for pk in eligible if pk % stride == 0}
        for pair in pairs:
            if pair.arrival_pk in selected or pair.departure_pk in selected:
                selected.update((pair.arrival_pk, pair.departure_pk))
        totals.update(flights=len(flights), shared=len(shared), selected=len(selected))
        samples = []
        for pk, fixes in time_tracks(
            session, airport, eligible, active_only=False, min_speed_kt=60
        ):
            f = flights[pk]
            if f.runway_conflict or not f.runway or f.runway not in axes or not f.event.time:
                continue
            sample = height_sample(graph.metric, axes[f.runway], f, fixes)
            if sample is not None:
                samples.append((f.event.time, sample))
        totals["height_votes"] = len(samples)
        baseline = HeightBaseline(samples)
        blocks: dict[int, datetime] = {}
        complete: set[int] = set()
        seen: set[int] = set()
        for pk, fixes in time_tracks(session, airport, selected, active_only=False):
            seen.add(pk)
            f = flights[pk]
            movement = f.event.movement
            stats = report[movement]
            month = report[f"{f.month}/{movement}"]
            stats["tracks"] += 1
            axis = axes.get(f.runway or "") if not f.runway_conflict else None
            active = []
            track = []
            coords = graph.metric.project_points(fixes)
            for raw, xy in zip(fixes, coords, strict=True):
                if not raw.deleted:
                    active.append(StopPoint(raw.timestamp, *xy, raw.speed_kt))
                if axis:
                    track.append(runway_time_point(axis, raw, xy))
            block = block_event(f, active, anchors)
            if movement == "departure":
                source = departure_source(fixes)
                for key in ("departure_source", f"{f.month}/departure_source"):
                    report[key][source] += 1
                if not block.time and any(
                    p.deleted and p.speed_kt is not None and p.speed_kt <= 2 for p in fixes
                ):
                    replay = [
                        StopPoint(p.timestamp, *xy, p.speed_kt)
                        for p, xy in zip(fixes, coords, strict=True)
                        if p.speed_kt is None or p.speed_kt <= 30
                    ]
                    if block_event(f, replay, anchors).time:
                        report["departure_replay"]["additional_blocks"] += 1
            if not block.time:
                failure = report["block_missing/" + movement]
                if not f.event.stand:
                    failure["stand_unavailable"] += 1
                elif not active:
                    failure["no_active_fixes"] += 1
                elif any(a.timestamp >= b.timestamp for a, b in pairwise(active)):
                    failure["timestamp_conflict"] += 1
                elif (active[-1] if movement == "arrival" else active[0]).speed_kt is None:
                    failure["missing_endpoint_speed"] += 1
                elif (active[-1 if movement == "arrival" else 0].speed_kt or 0) > 2:
                    failure["moving_endpoint"] += 1
                else:
                    failure[block.reasons[0] if block.reasons else "other"] += 1
            if block.time:
                blocks[pk] = block.time
                stats["block"] += 1
                stats[block.method] += 1
                month["block"] += 1
            if not axis:
                stats["no_axis"] += 1
                report["edge/" + movement]["no_axis"] += 1
                continue
            hint = f.event.time
            height = baseline.at(hint)
            stats["height_available"] += int(height is not None)
            wheel = estimate_wheel(
                track,
                movement=movement,
                event_hint=hint,
                runway_length_m=axis.length,
                field_elevation_m=height,
            )
            edge = estimate_edge(
                track,
                movement=movement,
                event_hint=hint,
                runway_length_m=axis.length,
                half_width_m=half_widths[f.runway or ""],
            )
            reason = edge.method if edge.time else edge.reasons[-1]
            report["edge/" + movement][reason] += 1
            if movement == "departure":
                report["entry/" + source][reason] += 1
            result = assemble_times(movement=movement, wheel=wheel, edge=edge, block=block)
            for name, estimate in (("wheel", wheel), ("edge", edge)):
                if estimate.time:
                    stats[name] += 1
                    stats[estimate.method] += 1
                    month[name] += 1
            if "time_inversion" in result.reasons:
                stats["inverted"] += 1
            elif "equal_event_times" in result.reasons:
                stats["equal"] += 1
            elif wheel.time and edge.time and block.time:
                complete.add(pk)
        for pair in pairs:
            a, d = pair.arrival_pk, pair.departure_pk
            if a in selected and d in selected:
                totals["selected_pairs"] += 1
            if a in blocks and d in blocks:
                totals["paired_blocks"] += 1
                if blocks[a] > blocks[d]:
                    totals["inverted_pairs"] += 1
                    complete.difference_update((a, d))
                elif a in complete and d in complete:
                    totals["six_events"] += 1
        for pk in selected:
            f = flights[pk]
            for key in (f.event.movement, f"{f.month}/{f.event.movement}"):
                report[key]["total"] += 1
                report[key]["no_track"] += int(pk not in seen)
                report[key]["ordered_triple"] += int(pk in complete)
    return dict(report)
