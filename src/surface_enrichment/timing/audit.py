"""Phase 2B diagnostic extraction. Never publish estimates from unverified deleted fixes."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby, pairwise
from math import hypot
from statistics import median

from airport_surface import AirportGraph
from airport_surface.runway.direction import RunwayAxis, build_runway_axes
from db import ConnectionProvider
from flight.timing.reader import RawFix, TimeFlight, time_flights, time_tracks
from flight.timing.runway import EventEstimate, RunwayTimePoint, estimate_edge, estimate_wheel
from flight.timing.surface import assemble_times, estimate_block
from flight.turnaround import XY, TurnaroundConfig, screen_turnarounds
from flight.turnaround.reader import shared_tracks
from flight.turnaround.stops import StopPoint, find_stop_clusters
from surface_enrichment.turnaround.evidence import cluster_support
from surface_enrichment.turnaround.preview import stand_anchors


@dataclass(frozen=True, slots=True)
class DirectedAxis:
    start: XY
    unit: XY
    length: float

    @classmethod
    def orient(cls, axis: RunwayAxis, ref: str) -> DirectedAxis:
        x, y = axis.start
        dx, dy = axis.vector
        length = hypot(dx, dy)
        if ref not in (axis.forward, axis.reverse) or length <= 0:
            raise ValueError("invalid runway direction or length")
        if ref == axis.reverse:
            x, y = x + dx, y + dy
            dx, dy = -dx, -dy
        return cls((x, y), (dx / length, dy / length), length)

    def point(self, fix: RawFix, xy: XY) -> RunwayTimePoint:
        x, y = xy[0] - self.start[0], xy[1] - self.start[1]
        u, v = self.unit
        return RunwayTimePoint(fix.timestamp, x * u + y * v, y * u - x * v, fix.altitude, fix.speed)


class HeightBaseline:
    """One vote per flight. Centred windows are only suitable for retrospective analysis."""

    def __init__(self, samples: Iterable[tuple[datetime, float]]) -> None:
        ordered = sorted((t.timestamp(), h) for t, h in samples)
        self.seconds = [t for t, _ in ordered]
        self.heights = [h for _, h in ordered]

    def at(self, hint: datetime | None) -> float | None:
        if hint is None:
            return None
        t = hint.timestamp()
        for radius in (3600, 7200):
            lo, hi = bisect_left(self.seconds, t - radius), bisect_right(self.seconds, t + radius)
            if hi - lo >= 5:
                return median(self.heights[lo:hi])
        return None


def height_sample(
    graph: AirportGraph, axis: DirectedAxis, flight: TimeFlight, fixes: Sequence[RawFix]
) -> float | None:
    hint = flight.event.time
    if hint is None:
        return None
    arrival = flight.event.movement == "arrival"
    values = []
    for ts, group in groupby(fixes, key=lambda p: p.timestamp):
        unique = set(group)
        if len(unique) != 1 or abs((ts - hint).total_seconds()) > 420:
            continue
        p = unique.pop()
        if not p.altitude or not -330 <= p.altitude < 1150 or p.speed is None:
            continue
        speed = p.speed * 1.852
        if not (160 < speed < 290 if arrival else 120 < speed < 220):
            continue
        point = axis.point(p, graph.project.transform(p.longitude, p.latitude))
        if abs(point.lateral_m) <= 105 and (
            550 < point.along_m < 1200 if arrival else 520 < point.along_m < 1320
        ):
            values.append(p.altitude)
    return median(values) if values else None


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


def departure_source(fixes: Sequence[RawFix]) -> str:
    """Classify the first available evidence, without inferring deletion provenance."""
    first = next((p for p in fixes if not p.deleted), None)
    if first is None:
        kept = [p for p in fixes if p.speed is None or p.speed <= 30]
        if not kept:
            return "all_above_30"
        if len({(p.longitude, p.latitude) for p in kept}) >= 6:
            return "other_deletion"
        return (
            "sparse_with_stop"
            if any(p.speed is not None and p.speed <= 2 for p in kept)
            else "sparse_without_stop"
        )
    if first.speed is None:
        return "unknown_start"
    if first.speed <= 2:
        return "slow_start"
    if any(p.timestamp < first.timestamp and p.speed is not None and p.speed <= 2 for p in fixes):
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
        for pk, fixes in time_tracks(session, airport, eligible, calibration=True):
            f = flights[pk]
            if f.runway_conflict or not f.runway or f.runway not in axes or not f.event.time:
                continue
            sample = height_sample(graph, axes[f.runway], f, fixes)
            if sample is not None:
                samples.append((f.event.time, sample))
        totals["height_votes"] = len(samples)
        baseline = HeightBaseline(samples)
        blocks: dict[int, datetime] = {}
        complete: set[int] = set()
        seen: set[int] = set()
        for pk, fixes in time_tracks(session, airport, selected):
            seen.add(pk)
            f = flights[pk]
            movement = f.event.movement
            stats = report[movement]
            month = report[f"{f.month}/{movement}"]
            stats["tracks"] += 1
            axis = axes.get(f.runway or "") if not f.runway_conflict else None
            active = []
            track = []
            for raw in fixes:
                xy = graph.project.transform(raw.longitude, raw.latitude)
                if not raw.deleted:
                    active.append(StopPoint(raw.timestamp, *xy, raw.speed))
                if axis:
                    track.append(axis.point(raw, xy))
            block = block_event(f, active, anchors)
            if movement == "departure":
                source = departure_source(fixes)
                for key in ("departure_source", f"{f.month}/departure_source"):
                    report[key][source] += 1
                if not block.time and any(
                    p.deleted and p.speed is not None and p.speed <= 2 for p in fixes
                ):
                    replay = [
                        StopPoint(
                            p.timestamp, *graph.project.transform(p.longitude, p.latitude), p.speed
                        )
                        for p in fixes
                        if p.speed is None or p.speed <= 30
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
