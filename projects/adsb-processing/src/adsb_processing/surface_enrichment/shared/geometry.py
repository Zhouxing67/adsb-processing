"""Assemble timed metric observations and runway-relative points."""

from __future__ import annotations

from collections.abc import Sequence

from adsb_processing.airport_surface.geometry import XY
from adsb_processing.airport_surface.runway.direction import DirectedAxis
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import RunwayTimePoint
from adsb_processing.path_map.quality.kinematic import TimedPoint
from adsb_processing.utils.projection import MetricProjection


def timed_points(fixes: Sequence[TimedFix], metric: MetricProjection) -> list[TimedPoint]:
    coords = metric.project_points(fixes)
    return [TimedPoint(p.timestamp, *xy) for p, xy in zip(fixes, coords, strict=True)]


def runway_time_point(axis: DirectedAxis, fix: TimedFix, xy: XY) -> RunwayTimePoint:
    """Project one timed fix onto an oriented runway axis with validation."""
    along_m, lateral_m = axis.offsets(xy)
    return RunwayTimePoint(fix.timestamp, along_m, lateral_m, fix.altitude_m, fix.speed_kt)
