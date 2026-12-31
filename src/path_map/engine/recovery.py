"""Observation projection and metric point contracts."""

from __future__ import annotations

from airport_surface import PointLike, ProjectedPoint
from flight import MatchInput, MatchTrack
from utils.projection import MetricProjection, XYArrays

__all__ = [
    "PointLike",
    "ProjectedPoint",
    "observation_xy",
    "project_observations",
]


def observation_xy(metric: MetricProjection, flight: MatchInput) -> XYArrays:
    """Keep every observation in input order, including repeated positions."""
    points = flight.points if isinstance(flight, MatchTrack) else flight.observations
    return metric.project_point_arrays(points)


def project_observations(metric: MetricProjection, flight: MatchInput) -> list[ProjectedPoint]:
    xs, ys = observation_xy(metric, flight)
    return [ProjectedPoint(float(x), float(y)) for x, y in zip(xs, ys, strict=True)]
