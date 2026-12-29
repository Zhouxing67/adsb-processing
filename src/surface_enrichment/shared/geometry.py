"""Assemble flight timing runway points from airport_surface directed axes."""

from __future__ import annotations

from airport_surface.geometry import XY
from airport_surface.runway.direction import DirectedAxis
from flight.models import TimedFix
from flight.timing.models import RunwayTimePoint


def runway_time_point(axis: DirectedAxis, fix: TimedFix, xy: XY) -> RunwayTimePoint:
    """Project one timed fix onto an oriented runway axis with validation."""
    along_m, lateral_m = axis.offsets(xy)
    return RunwayTimePoint(fix.timestamp, along_m, lateral_m, fix.altitude_m, fix.speed_kt)
