"""Static runway direction evidence for each incident taxiway, in projected metres."""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import cos, hypot, isfinite, radians, sin
from typing import TYPE_CHECKING

from shapely.geometry import LineString

from adsb_processing.airport_surface.geometry import (
    XY,
    Tangent,
    edge_end_tangents,
    turn_angle_between_tangents,
)
from adsb_processing.airport_surface.identifiers import EdgeId, NodeId

if TYPE_CHECKING:
    from adsb_processing.airport_surface.models import AirportGraph

_DESIGNATOR = re.compile(r"(0?[1-9]|[12]\d|3[0-6])([LRC]?)")
_OPPOSITE_SIDE = str.maketrans("LR", "RL")
_SAMPLE_M = 30.0
_ACUTE_DEG = 55.0
_PERPENDICULAR_TOLERANCE_DEG = 15.0

type Directions = tuple[str | None, str | None]


@dataclass(frozen=True, slots=True)
class RunwayAxis:
    """The vector from start to end points towards the forward designator."""

    forward: str
    reverse: str
    start: Tangent
    vector: Tangent

    def position(self, point: Tangent) -> float:
        x, y = point
        dx, dy = self.vector
        return ((x - self.start[0]) * dx + (y - self.start[1]) * dy) / (dx * dx + dy * dy)


@dataclass(frozen=True, slots=True)
class DirectedAxis:
    """Oriented runway axis in projected meters with signed along/lateral offsets."""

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

    def offsets(self, xy: XY) -> tuple[float, float]:
        dx, dy = xy[0] - self.start[0], xy[1] - self.start[1]
        u, v = self.unit
        return dx * u + dy * v, dy * u - dx * v


def _axis(graph: AirportGraph, refs: frozenset[str], nodes: set[NodeId]) -> RunwayAxis | None:
    forward, reverse = sorted(refs)
    a, b = _DESIGNATOR.fullmatch(forward), _DESIGNATOR.fullmatch(reverse)
    if not a or not b or abs(int(a[1]) - int(b[1])) != 18:
        return None
    if a[2].translate(_OPPOSITE_SIDE) != b[2]:
        return None
    heading = radians(int(a[1]) * 10)
    nominal = sin(heading), cos(heading)
    points: list[Tangent] = []
    for node in sorted(nodes):
        pos = graph.graph.nodes[node].get("pos")
        if pos is None:
            return None
        point = graph.metric.project(*pos[:2])
        if not all(map(isfinite, point)):
            return None
        points.append(point)

    def station(p: Tangent) -> float:
        return p[0] * nominal[0] + p[1] * nominal[1]

    start, end = min(points, key=station), max(points, key=station)
    vector = end[0] - start[0], end[1] - start[1]
    # A transverse or degenerate axis cannot reliably identify the two ends.
    if not hypot(*vector) or turn_angle_between_tangents(vector, nominal) >= 45:
        return None
    return RunwayAxis(forward, reverse, start, vector)


def build_runway_axes(graph: AirportGraph) -> dict[frozenset[str], RunwayAxis]:
    groups: dict[frozenset[str], set[NodeId]] = {}
    for edge in graph.runway_edges():
        refs = frozenset(graph.runway_edge_refs(edge))
        if len(refs) == 2:
            groups.setdefault(refs, set()).update(edge[:2])
    return {refs: axis for refs, nodes in groups.items() if (axis := _axis(graph, refs, nodes))}


def interface_directions(
    graph: AirportGraph, node: NodeId, edge: EdgeId, axis: RunwayAxis
) -> Directions:
    """Return (arrival, departure) for this taxiway. Never use aircraft observations."""
    u, v, key = edge
    other = v if u == node else u
    geometry = graph.graph.edges[edge].get("geometry")
    if not isinstance(geometry, LineString) or geometry.is_empty or other == node:
        return None, None
    line = graph.project_shape(graph.oriented_edge_geometry(node, other, key))
    outward, _ = edge_end_tangents(line, sample_m=_SAMPLE_M)
    if not all(map(isfinite, outward)) or not hypot(*outward):
        return None, None
    angle = turn_angle_between_tangents(axis.vector, outward)
    position = axis.position(graph.metric.project(*graph.graph.nodes[node]["pos"][:2]))
    long_end = axis.forward if position < 0.5 else axis.reverse
    short_end = axis.reverse if position < 0.5 else axis.forward
    near_end = min(position, 1 - position)
    arrival = departure = None
    if angle <= _ACUTE_DEG:
        arrival, departure = axis.forward, axis.reverse
    elif angle >= 180 - _ACUTE_DEG:
        arrival, departure = axis.reverse, axis.forward
    elif abs(angle - 90) <= _PERPENDICULAR_TOLERANCE_DEG:
        if near_end <= 0.20:
            arrival = short_end
        if near_end <= 0.25:
            departure = long_end
    # Near a threshold the entry curve can point towards the short end (ZBAA E2/Q8).
    if near_end <= 0.10:
        departure = long_end
    return arrival, departure
