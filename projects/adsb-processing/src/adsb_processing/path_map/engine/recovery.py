"""Observation projection and metric point contracts."""

from __future__ import annotations

from adsb_processing.airport_surface import PointLike, ProjectedPoint
from adsb_processing.flight import MatchInput, MatchTrack
from adsb_processing.utils.projection import MetricProjection, XYArrays

__all__ = [
    "as_projected_points",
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
    return as_projected_points(observation_xy(metric, flight))


def as_projected_points(xy: XYArrays) -> list[ProjectedPoint]:
    xs, ys = xy
    return [ProjectedPoint(float(x), float(y)) for x, y in zip(xs, ys, strict=True)]
