"""Pure in-memory extraction of near-stand stop clusters from metric trajectories."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import hypot, isfinite
from statistics import median
from typing import Literal


def _is_finite_number(value: float) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


@dataclass(frozen=True, slots=True)
class StopPoint:
    """Single time-ordered metric trajectory fix with optional groundspeed in knots."""

    timestamp: datetime
    x_m: float
    y_m: float
    speed_kt: float | None

    def __post_init__(self) -> None:
        if not isinstance(self.timestamp, datetime) or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        if not _is_finite_number(self.x_m) or not _is_finite_number(self.y_m):
            raise ValueError("coordinates must be finite")
        if self.speed_kt is not None and (
            not _is_finite_number(self.speed_kt) or self.speed_kt < 0.0
        ):
            raise ValueError("speed_kt must be non-negative and finite when provided")


@dataclass(frozen=True, slots=True)
class StopConfig:
    """Configurable thresholds for stop-cluster grouping and motion transitions."""

    max_speed_kt: float = 2.0
    zero_speed_kt: float = 0.0
    max_gap_s: float = 75.0
    max_radius_m: float = 20.0
    min_distinct_timestamps: int = 2
    jump_speed_limit_mps: float = 40.0
    jump_margin_m: float = 45.0
    transition_max_gap_s: float | None = None

    def __post_init__(self) -> None:
        if not _is_finite_number(self.max_speed_kt) or self.max_speed_kt < 0.0:
            raise ValueError("max_speed_kt must be non-negative and finite")
        if (
            not _is_finite_number(self.zero_speed_kt)
            or self.zero_speed_kt < 0.0
            or self.zero_speed_kt > self.max_speed_kt
        ):
            raise ValueError("zero_speed_kt must be finite and within [0, max_speed_kt]")
        if not _is_finite_number(self.max_gap_s) or self.max_gap_s <= 0.0:
            raise ValueError("max_gap_s must be positive and finite")
        if not _is_finite_number(self.max_radius_m) or self.max_radius_m < 0.0:
            raise ValueError("max_radius_m must be non-negative and finite")
        if (
            isinstance(self.min_distinct_timestamps, bool)
            or not isinstance(self.min_distinct_timestamps, int)
            or self.min_distinct_timestamps < 1
        ):
            raise ValueError("min_distinct_timestamps must be a positive integer")
        if not _is_finite_number(self.jump_speed_limit_mps) or self.jump_speed_limit_mps <= 0.0:
            raise ValueError("jump_speed_limit_mps must be positive and finite")
        if not _is_finite_number(self.jump_margin_m) or self.jump_margin_m < 0.0:
            raise ValueError("jump_margin_m must be non-negative and finite")
        if self.transition_max_gap_s is not None and (
            not _is_finite_number(self.transition_max_gap_s) or self.transition_max_gap_s <= 0.0
        ):
            raise ValueError("transition_max_gap_s must be positive and finite when provided")

    @property
    def effective_transition_max_gap_s(self) -> float:
        return (
            self.transition_max_gap_s if self.transition_max_gap_s is not None else self.max_gap_s
        )


@dataclass(frozen=True, slots=True)
class StopCluster:
    """Detected stationary cluster with robust median center and optional transition time."""

    start: datetime
    end: datetime
    x_m: float
    y_m: float
    point_count: int
    zero_count: int
    transition: datetime | None


def _is_valid_forward_step(
    prev: StopPoint,
    prev_time: datetime,
    curr: StopPoint,
    curr_time: datetime,
    *,
    max_gap_s: float,
    jump_speed_limit_mps: float,
    jump_margin_m: float,
) -> bool:
    dt = (curr_time - prev_time).total_seconds()
    if dt <= 0.0 or dt > max_gap_s:
        return False
    distance = hypot(curr.x_m - prev.x_m, curr.y_m - prev.y_m)
    return distance <= jump_speed_limit_mps * dt + jump_margin_m


def _median_center(points: Sequence[StopPoint]) -> tuple[float, float]:
    return (
        float(median(p.x_m for p in points)),
        float(median(p.y_m for p in points)),
    )


def _within_radius_of_median(points: Sequence[StopPoint], max_radius_m: float) -> bool:
    cx, cy = _median_center(points)
    return all(hypot(p.x_m - cx, p.y_m - cy) <= max_radius_m for p in points)


def _resolve_transition(
    points: Sequence[StopPoint],
    utc_times: Sequence[datetime],
    start_idx: int,
    end_idx: int,
    movement: Literal["arrival", "departure"],
    config: StopConfig,
) -> datetime | None:
    max_gap_s = config.effective_transition_max_gap_s
    if movement == "arrival":
        if start_idx == 0:
            return None
        prev_idx = start_idx - 1
        prev = points[prev_idx]
        if prev.speed_kt is None or prev.speed_kt <= config.max_speed_kt:
            return None
        if not _is_valid_forward_step(
            prev,
            utc_times[prev_idx],
            points[start_idx],
            utc_times[start_idx],
            max_gap_s=max_gap_s,
            jump_speed_limit_mps=config.jump_speed_limit_mps,
            jump_margin_m=config.jump_margin_m,
        ):
            return None
        return utc_times[start_idx]

    if end_idx + 1 >= len(points):
        return None
    next_idx = end_idx + 1
    nxt = points[next_idx]
    if nxt.speed_kt is None or nxt.speed_kt <= config.max_speed_kt:
        return None
    if not _is_valid_forward_step(
        points[end_idx],
        utc_times[end_idx],
        nxt,
        utc_times[next_idx],
        max_gap_s=max_gap_s,
        jump_speed_limit_mps=config.jump_speed_limit_mps,
        jump_margin_m=config.jump_margin_m,
    ):
        return None
    return utc_times[next_idx]


def _build_cluster(
    points: Sequence[StopPoint],
    utc_times: Sequence[datetime],
    start_idx: int,
    end_idx: int,
    movement: Literal["arrival", "departure"],
    config: StopConfig,
) -> StopCluster | None:
    # Every retained step has a strictly positive dt, including across UTC offsets.
    if end_idx - start_idx + 1 < config.min_distinct_timestamps:
        return None

    cluster_slice = points[start_idx : end_idx + 1]
    cx, cy = _median_center(cluster_slice)
    zero_count = sum(
        1 for p in cluster_slice if p.speed_kt is not None and p.speed_kt <= config.zero_speed_kt
    )
    transition = _resolve_transition(points, utc_times, start_idx, end_idx, movement, config)
    return StopCluster(
        start=utc_times[start_idx],
        end=utc_times[end_idx],
        x_m=cx,
        y_m=cy,
        point_count=len(cluster_slice),
        zero_count=zero_count,
        transition=transition,
    )


def find_stop_clusters(
    points: Sequence[StopPoint],
    movement: Literal["arrival", "departure"],
    config: StopConfig = StopConfig(),
) -> tuple[StopCluster, ...]:
    """Extract all stationary clusters from a chronologically ordered metric trajectory."""
    if movement not in ("arrival", "departure"):
        raise ValueError(f"Unsupported movement: {movement!r}")
    if not isinstance(config, StopConfig):
        raise ValueError("config must be a StopConfig instance")
    if not points:
        return ()

    utc_times = [point.timestamp.astimezone(UTC) for point in points]
    clusters: list[StopCluster] = []

    start_idx: int | None = None
    min_x = 0.0
    max_x = 0.0
    min_y = 0.0
    max_y = 0.0

    def _flush(end_idx: int) -> None:
        nonlocal start_idx
        if start_idx is None:
            return
        cluster = _build_cluster(points, utc_times, start_idx, end_idx, movement, config)
        if cluster is not None:
            clusters.append(cluster)
        start_idx = None

    for idx, point in enumerate(points):
        is_low_speed = point.speed_kt is not None and point.speed_kt <= config.max_speed_kt
        if not is_low_speed:
            if start_idx is not None:
                _flush(idx - 1)
            continue

        if start_idx is None:
            start_idx = idx
            min_x = max_x = point.x_m
            min_y = max_y = point.y_m
            continue

        prev_idx = idx - 1
        step_ok = _is_valid_forward_step(
            points[prev_idx],
            utc_times[prev_idx],
            point,
            utc_times[idx],
            max_gap_s=config.max_gap_s,
            jump_speed_limit_mps=config.jump_speed_limit_mps,
            jump_margin_m=config.jump_margin_m,
        )
        if not step_ok:
            _flush(prev_idx)
            start_idx = idx
            min_x = max_x = point.x_m
            min_y = max_y = point.y_m
            continue

        cand_min_x = min(min_x, point.x_m)
        cand_max_x = max(max_x, point.x_m)
        cand_min_y = min(min_y, point.y_m)
        cand_max_y = max(max_y, point.y_m)

        # Fast O(1) acceptance: if the bounding box diagonal is within max_radius_m,
        # every point is guaranteed to lie within max_radius_m of the coordinate median.
        if hypot(cand_max_x - cand_min_x, cand_max_y - cand_min_y) <= config.max_radius_m:
            min_x, max_x, min_y, max_y = cand_min_x, cand_max_x, cand_min_y, cand_max_y
            continue

        if _within_radius_of_median(points[start_idx : idx + 1], config.max_radius_m):
            min_x, max_x, min_y, max_y = cand_min_x, cand_max_x, cand_min_y, cand_max_y
            continue

        _flush(prev_idx)
        start_idx = idx
        min_x = max_x = point.x_m
        min_y = max_y = point.y_m

    if start_idx is not None:
        _flush(len(points) - 1)

    return tuple(clusters)
