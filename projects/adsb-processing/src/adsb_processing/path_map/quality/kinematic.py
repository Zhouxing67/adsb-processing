"""Motion diagnostics for time-ordered observations, independent of route admission."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import hypot, isfinite

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import Flight
from adsb_processing.path_map.engine.recovery import observation_xy
from adsb_processing.utils.projection import XYArrays


@dataclass(frozen=True, slots=True)
class TimedPoint:
    timestamp: datetime
    x_m: float
    y_m: float

    def __post_init__(self) -> None:
        if self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        if not isfinite(self.x_m) or not isfinite(self.y_m):
            raise ValueError("coordinates must be finite")


@dataclass(frozen=True, slots=True)
class KinematicConfig:
    speed_limit_mps: float = 40.0

    def __post_init__(self) -> None:
        if not isfinite(self.speed_limit_mps) or self.speed_limit_mps <= 0:
            raise ValueError("speed_limit_mps must be positive and finite")


@dataclass(frozen=True, slots=True)
class KinematicSummary:
    observation_count: int
    unique_positions: int
    start_time: datetime | None
    end_time: datetime | None
    max_move_m: float | None
    max_jump_excess_m: float | None
    reason_codes: tuple[str, ...]

# 分析轨迹的运动学性质
def summarize_motion(
    points: Sequence[TimedPoint],
    config: KinematicConfig = KinematicConfig(),
) -> KinematicSummary:
    """Measure displacement from the first fix and signed excess on adjacent steps."""
    if not points:
        return KinematicSummary(0, 0, None, None, None, None, ())

    first = previous = points[0]
    start = end = previous_time = first.timestamp.astimezone(UTC)
    positions = {(first.x_m, first.y_m)}
    reasons: dict[str, None] = {}
    max_move = 0.0
    max_excess = None
    for point in points[1:]:
        time = point.timestamp.astimezone(UTC)
        start = min(start, time)
        end = max(end, time)
        positions.add((point.x_m, point.y_m))
        max_move = max(max_move, hypot(point.x_m - first.x_m, point.y_m - first.y_m))
        seconds = (time - previous_time).total_seconds()
        if seconds <= 0:
            reasons["duplicate_timestamp" if seconds == 0 else "time_reversal"] = None
        else:
            distance = hypot(point.x_m - previous.x_m, point.y_m - previous.y_m)
            excess = distance - config.speed_limit_mps * seconds
            if max_excess is None or excess > max_excess:
                max_excess = excess
        # Never bridge across an invalid step.
        previous, previous_time = point, time

    return KinematicSummary(
        len(points), len(positions), start, end, max_move, max_excess, tuple(reasons)
    )


def summarize_flight_motion(
    airport_graph: AirportGraph,
    flight: Flight,
    config: KinematicConfig = KinematicConfig(),
) -> KinematicSummary:
    """Project a chronological flight with real timestamps into the graph's metric CRS."""
    return summarize_projected_motion(flight, observation_xy(airport_graph.metric, flight), config)


def summarize_projected_motion(
    flight: Flight, xy: XYArrays, config: KinematicConfig = KinematicConfig()
) -> KinematicSummary:
    """Pair coordinates with the timestamps of the same chronological flight."""
    points = [
        TimedPoint(obs.timestamp, float(x), float(y))
        for obs, x, y in zip(flight.observations, *xy, strict=True)
    ]
    return summarize_motion(points, config)
