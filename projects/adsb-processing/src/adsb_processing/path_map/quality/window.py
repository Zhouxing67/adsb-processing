"""PEK aug_dec/core.getset window rules with local geometry and motion summaries."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import dist, isfinite

from adsb_processing.airport_surface.runway.direction import RunwayAxis

from .kinematic import KinematicConfig, TimedPoint, summarize_motion
from .recovery import RecoveryConfig

type XY = tuple[float, float]
type Metrics = dict[str, float | int | None]


@dataclass(frozen=True, slots=True)
class WindowConfig:
    motion: RecoveryConfig = RecoveryConfig()
    stand_margin_m: float = 80
    stand_speed_mps: float = 10
    runway_margin_m: float = 150
    runway_speed_mps: float = 20
    bounded_stand_m: float = 55
    bounded_runway_m: float = 150
    bounded_gap_s: float = 30

    def __post_init__(self) -> None:
        for value in (
            self.stand_margin_m,
            self.stand_speed_mps,
            self.runway_margin_m,
            self.runway_speed_mps,
            self.bounded_stand_m,
            self.bounded_runway_m,
            self.bounded_gap_s,
        ):
            if not isfinite(value) or value < 0:
                raise ValueError("invalid window threshold")


@dataclass(frozen=True, slots=True)
class Window:
    arrival: bool
    boundary: datetime
    block: datetime
    stand: XY | None
    runway: RunwayAxis | None
    length_m: float
    bounded: bool = False


def assess_window(
    w: Window, points: Sequence[TimedPoint], cfg: WindowConfig = WindowConfig()
) -> tuple[list[str], Metrics]:
    start, end = (w.boundary, w.block) if w.arrival else (w.block, w.boundary)
    duration = (end - start).total_seconds()
    metrics: Metrics = {"seconds": duration, "length_m": w.length_m}
    if duration <= 0:
        return ["invalid_window"], metrics
    local = [p for p in points if start <= p.timestamp <= end]
    c = cfg.motion
    motion = KinematicConfig(c.speed_limit_mps)
    raw = summarize_motion(points, motion)
    summary = summarize_motion(local, motion)
    metrics.update(
        raw_count=raw.observation_count,
        raw_unique=raw.unique_positions,
        raw_move_m=raw.max_move_m,
        raw_jump_m=raw.max_jump_excess_m,
        points=summary.observation_count,
        positions=summary.unique_positions,
        move_m=summary.max_move_m,
        jump_m=summary.max_jump_excess_m,
    )
    reasons = list(raw.reason_codes)
    if raw.max_jump_excess_m is not None and raw.max_jump_excess_m > c.max_jump_excess_m:
        reasons.append("kinematic_jump")
    if summary.max_jump_excess_m is not None and summary.max_jump_excess_m > c.max_jump_excess_m:
        reasons.append("window_jump")
    if len(local) < c.min_observations:
        reasons.append("few_points")
    if summary.unique_positions < c.min_unique_positions:
        reasons.append("few_positions")
    if (summary.max_move_m or 0) < c.min_move_m:
        reasons.append("little_movement")
    if (
        not isfinite(w.length_m)
        or not 0 < w.length_m <= c.speed_limit_mps * duration + c.max_jump_excess_m
    ):
        reasons.append("length_duration")
    endpoint_flags, distances = assess_endpoints(w, local, cfg)
    metrics.update(distances)
    return reasons + endpoint_flags, metrics


def assess_endpoints(
    w: Window, local: Sequence[TimedPoint], cfg: WindowConfig = WindowConfig()
) -> tuple[list[str], Metrics]:
    """Check observed ends only, including sparse tracks used for inference."""
    reasons: list[str] = []
    metrics: Metrics = {}
    if w.stand is None or w.runway is None:
        reasons.append("missing_geometry")
    elif local:
        # PEK orients both movements from runway to stand. Keep motion chronological.
        a, b = (local[0], local[-1]) if w.arrival else (local[-1], local[0])
        ds = dist((b.x_m, b.y_m), w.stand)
        pos = (a.x_m, a.y_m)
        axis = w.runway
        frac = max(0.0, min(1.0, axis.position(pos)))
        gap = dist(
            pos, (axis.start[0] + frac * axis.vector[0], axis.start[1] + frac * axis.vector[1])
        )
        dt_runway = abs((a.timestamp - w.boundary).total_seconds())
        dt_stand = abs((b.timestamp - w.block).total_seconds())
        metrics.update(stand_m=ds, runway_m=gap, stand_gap_s=dt_stand, runway_gap_s=dt_runway)
        if ds > cfg.stand_margin_m + cfg.stand_speed_mps * dt_stand:
            reasons.append("stand_distance")
        if gap > cfg.runway_margin_m + cfg.runway_speed_mps * dt_runway:
            reasons.append("runway_distance")
        if w.bounded and (
            ds > cfg.bounded_stand_m
            or gap > cfg.bounded_runway_m
            or max(dt_stand, dt_runway) > cfg.bounded_gap_s
        ):
            reasons.append("bounded_endpoint_support")
    return reasons, metrics
