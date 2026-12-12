"""Observation projection and metric point contracts."""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from typing import Protocol

from airport_surface import AirportGraph
from flight import Flight

__all__ = [
    "PointLike",
    "ProjectedPoint",
    "project_observations",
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
