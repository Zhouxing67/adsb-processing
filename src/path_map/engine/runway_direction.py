"""Infer single-direction runway designator from trajectory motion on the runway."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence

from airport_surface import AirportGraph, NodeId
from flight import Flight

from .recovery import ProjectedPoint, project_observations

_RUNWAY_NUMBER_RE = re.compile(r"^(\d{1,2})")
_MIN_DISPLACEMENT_M = 15.0
_TARGET_SAMPLE_DISTANCE_M = 200.0
_MAX_BEARING_DIFF_DEG = 60.0


def _runway_nominal_heading_deg(ref: str) -> float | None:
    match = _RUNWAY_NUMBER_RE.match(ref.strip().upper())
    if match is None:
        return None
    number = int(match.group(1))
    if not 1 <= number <= 36:
        return None
    return float((number % 36) * 10)


def _angular_diff_deg(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _bearing_deg(dx: float, dy: float) -> float | None:
    if math.hypot(dx, dy) < _MIN_DISPLACEMENT_M:
        return None
    return math.degrees(math.atan2(dx, dy)) % 360.0


def _bearing_from_interface(
    observations: Sequence[ProjectedPoint],
    ix: float,
    iy: float,
    *,
    is_departure: bool,
) -> float | None:
    if len(observations) < 2:
        return None
    anchor_idx = min(
        range(len(observations)),
        key=lambda idx: math.hypot(observations[idx].x - ix, observations[idx].y - iy),
    )
    anchor = observations[anchor_idx]
    best_dx = 0.0
    best_dy = 0.0
    best_dist = 0.0

    if is_departure:
        for idx in range(anchor_idx + 1, len(observations)):
            dx = observations[idx].x - anchor.x
            dy = observations[idx].y - anchor.y
            dist = math.hypot(dx, dy)
            if dist > best_dist:
                best_dx, best_dy, best_dist = dx, dy, dist
            if dist >= _TARGET_SAMPLE_DISTANCE_M:
                break
    else:
        for idx in range(anchor_idx - 1, -1, -1):
            dx = anchor.x - observations[idx].x
            dy = anchor.y - observations[idx].y
            dist = math.hypot(dx, dy)
            if dist > best_dist:
                best_dx, best_dy, best_dist = dx, dy, dist
            if dist >= _TARGET_SAMPLE_DISTANCE_M:
                break

    return _bearing_deg(best_dx, best_dy)


def _bearing_from_runway_end(
    observations: Sequence[ProjectedPoint],
    *,
    is_departure: bool,
) -> float | None:
    if len(observations) < 2:
        return None
    best_dx = 0.0
    best_dy = 0.0
    best_dist = 0.0

    if is_departure:
        end = observations[-1]
        for idx in range(len(observations) - 2, -1, -1):
            dx = end.x - observations[idx].x
            dy = end.y - observations[idx].y
            dist = math.hypot(dx, dy)
            if dist > best_dist:
                best_dx, best_dy, best_dist = dx, dy, dist
            if dist >= _TARGET_SAMPLE_DISTANCE_M:
                break
    else:
        start = observations[0]
        for idx in range(1, len(observations)):
            dx = observations[idx].x - start.x
            dy = observations[idx].y - start.y
            dist = math.hypot(dx, dy)
            if dist > best_dist:
                best_dx, best_dy, best_dist = dx, dy, dist
            if dist >= _TARGET_SAMPLE_DISTANCE_M:
                break

    return _bearing_deg(best_dx, best_dy)


def runway_track_sample(flight: Flight, *, is_departure: bool) -> tuple[int, float] | None:
    """Only the first valid track at the runway end can affect direction inference."""
    indices = range(len(flight.observations))
    for index in reversed(indices) if is_departure else indices:
        raw = flight.observations[index].metadata.get("track")
        if raw is None:
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return index, value % 360.0
    return None


def infer_single_runway_ref(
    airport_graph: AirportGraph,
    flight: Flight,
    runway_refs: Iterable[str],
    *,
    is_departure: bool,
    interface_node: NodeId | None = None,
) -> str | None:
    """Resolve a single runway designator (e.g. ``'36R'`` from ``{'18L', '36R'}``) by heading.

    Falls back to ``"/".join(sorted(refs))`` when the trajectory has no clear
    runway-aligned motion (e.g. degenerate or stationary tracks).
    """
    refs = sorted({ref.strip().upper() for ref in runway_refs if ref and ref.strip()})
    if not refs:
        return None
    if len(refs) == 1:
        return refs[0]

    fallback = "/".join(refs)
    headings: list[tuple[str, float]] = []
    for ref in refs:
        heading = _runway_nominal_heading_deg(ref)
        if heading is None:
            return fallback
        headings.append((ref, heading))

    observations = project_observations(airport_graph, flight)
    bearing: float | None = None
    if interface_node is not None and interface_node in airport_graph.graph.nodes:
        node_pos = airport_graph.graph.nodes[interface_node].get("pos")
        if node_pos is not None:
            ix, iy = airport_graph.project.transform(float(node_pos[0]), float(node_pos[1]))
            bearing = _bearing_from_interface(
                observations, float(ix), float(iy), is_departure=is_departure
            )

    if bearing is None:
        bearing = _bearing_from_runway_end(observations, is_departure=is_departure)
    if bearing is None:
        sample = runway_track_sample(flight, is_departure=is_departure)
        bearing = sample[1] if sample else None
    if bearing is None:
        return fallback

    best_ref, best_diff = min(
        ((ref, _angular_diff_deg(bearing, heading)) for ref, heading in headings),
        key=lambda item: item[1],
    )
    if best_diff <= _MAX_BEARING_DIFF_DEG:
        return best_ref
    return fallback
