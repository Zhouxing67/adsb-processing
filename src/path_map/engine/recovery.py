"""Observation projection and metric point contracts."""

from __future__ import annotations

from airport_surface import AirportGraph, PointLike, ProjectedPoint
from flight import MatchInput, MatchTrack

__all__ = [
    "PointLike",
    "ProjectedPoint",
    "project_observations",
]


def project_observations(airport_graph: AirportGraph, flight: MatchInput) -> list[ProjectedPoint]:
    """Project WGS84 flight observations into the airport graph's metric plane."""
    points = flight.points if isinstance(flight, MatchTrack) else flight.observations
    coordinates = [(point.longitude, point.latitude) for point in points]
    longitude, latitude = zip(*coordinates)
    x, y = airport_graph.project.transform(longitude, latitude)
    return [ProjectedPoint(float(px), float(py)) for px, py in zip(x, y)]
