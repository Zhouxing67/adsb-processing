"""Observation projection and metric point contracts."""

from __future__ import annotations

from airport_surface import AirportGraph, PointLike, ProjectedPoint
from flight import Flight

__all__ = [
    "PointLike",
    "ProjectedPoint",
    "project_observations",
]


def project_observations(airport_graph: AirportGraph, flight: Flight) -> list[ProjectedPoint]:
    """Project WGS84 flight observations into the airport graph's metric plane."""
    coordinates = [(point.longitude, point.latitude) for point in flight.observations]
    longitude, latitude = zip(*coordinates)
    x, y = airport_graph.project.transform(longitude, latitude)
    return [ProjectedPoint(float(px), float(py)) for px, py in zip(x, y)]
