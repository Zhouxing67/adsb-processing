"""Observation projection and matched path post-processing utilities."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import hypot
from typing import Protocol

from airport_surface import AirportGraph
from flight import Flight

from ..path import DirectedEdge, EdgeId, parse_runway_refs

__all__ = [
    "PointLike",
    "ProjectedPoint",
    "parse_runway_refs",
    "project_observations",
    "trim_runway_edges",
]


class PointLike(Protocol):
    """Minimal 2D metric point protocol satisfied by ``ProjectedPoint`` and Shapely ``Point``."""

    @property
    def x(self) -> float: ...

    @property
    def y(self) -> float: ...


@dataclass(frozen=True, slots=True)
class ProjectedPoint:
    """Lightweight pure-Python 2D metric point avoiding per-observation GEOS allocations."""

    x: float
    y: float

    def distance(self, other: PointLike) -> float:
        return hypot(self.x - other.x, self.y - other.y)


def project_observations(airport_graph: AirportGraph, flight: Flight) -> list[ProjectedPoint]:
    """Project WGS84 flight observations into the airport graph's metric plane."""
    coordinates = [(point.longitude, point.latitude) for point in flight.observations]
    longitude, latitude = zip(*coordinates)
    x, y = airport_graph.project.transform(longitude, latitude)
    return [ProjectedPoint(float(px), float(py)) for px, py in zip(x, y)]


def trim_runway_edges(
    edges: Sequence[DirectedEdge],
    runway_edges: frozenset[EdgeId],
    *,
    is_departure: bool,
) -> list[DirectedEdge]:
    """Trim runway-roll edges on the runway side so the path ends at the interface taxiway."""
    if is_departure:
        end = len(edges)
        while end > 0 and edges[end - 1].id in runway_edges:
            end -= 1
        return list(edges[:end])
    start = 0
    while start < len(edges) and edges[start].id in runway_edges:
        start += 1
    return list(edges[start:])
