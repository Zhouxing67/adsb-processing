"""Project runway fixes and identify unique stand anchors."""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot, isfinite

from airport_surface import AirportGraph
from airport_surface.runway.direction import RunwayAxis
from flight.models import TimedFix
from flight.timing.models import RunwayTimePoint
from flight.turnaround import XY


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

    def point(self, fix: TimedFix, xy: XY) -> RunwayTimePoint:
        x, y = xy[0] - self.start[0], xy[1] - self.start[1]
        u, v = self.unit
        return RunwayTimePoint(
            fix.timestamp, x * u + y * v, y * u - x * v, fix.altitude_m, fix.speed_kt
        )


def stand_anchors(graph: AirportGraph, *, geographic: bool = False) -> dict[str, XY]:
    """Use only stands with a single unambiguous dead end in the graph."""
    anchors: dict[str, XY] = {}
    for ref, edges in graph.stand_to_edges.items():
        ends = {n for edge in edges for n in edge[:2] if graph.graph.degree(n) == 1}
        if len(ends) != 1:
            continue
        pos = graph.graph.nodes[ends.pop()].get("pos")
        if pos is not None:
            xy = (pos[0], pos[1]) if geographic else graph.project.transform(*pos[:2])
            if all(map(isfinite, xy)):
                anchors[ref] = xy
    return anchors
