"""Pure Phase 2B runway event estimation (ALDT, ATOT, runway_exit, runway_entry).

This module implements graph-independent, stateless estimators over pre-projected
time-ordered runway-axis observations. Speeds are converted to m/s before comparing
thresholds derived from historical km/h rules.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import copysign, hypot, isfinite, sqrt
from statistics import median
from typing import Literal

type Movement = Literal["arrival", "departure"]
type Confidence = Literal["high", "medium", "low"]

KNOT_TO_MPS = 1852.0 / 3600.0
KMH_TO_MPS = 1.0 / 3.6


def _is_finite_number(value: float) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


def _require_utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


def _require_positive_finite(name: str, value: float) -> None:
    if not _is_finite_number(value) or value <= 0.0:
        raise ValueError(f"{name} must be positive and finite")


def _require_non_negative_finite(name: str, value: float) -> None:
    if not _is_finite_number(value) or value < 0.0:
        raise ValueError(f"{name} must be non-negative and finite")


def _require_positive_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _dedupe_reasons(items: Sequence[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in items:
        seen[item] = None
    return tuple(seen)


def _trim(value: float, low: float, high: float) -> float:
    return max(low, min(value, high))


@dataclass(frozen=True, slots=True)
class RunwayTimePoint:
    """Single runway-axis fix directed along actual aircraft travel from the threshold.

    ``along_m`` starts at 0 at the operation threshold (negative on final approach,
    greater than ``runway_length_m`` on departure climb). ``lateral_m`` is signed
    cross-track distance in meters; ``altitude_m`` and ``speed_kt`` are optional.
    """

    timestamp: datetime
    along_m: float
    lateral_m: float
    altitude_m: float | None = None
    speed_kt: float | None = None

    def __post_init__(self) -> None:
        utc_ts = _require_utc(self.timestamp, "timestamp")
        object.__setattr__(self, "timestamp", utc_ts)
        if not _is_finite_number(self.along_m) or not _is_finite_number(self.lateral_m):
            raise ValueError("along_m and lateral_m must be finite")
        if self.altitude_m is not None and not _is_finite_number(self.altitude_m):
            raise ValueError("altitude_m must be finite when provided")
        if self.speed_kt is not None and (
            not _is_finite_number(self.speed_kt) or self.speed_kt < 0.0
        ):
            raise ValueError("speed_kt must be non-negative and finite when provided")


@dataclass(frozen=True, slots=True)
class EventEstimate:
    """Estimated surface event time with explicit interval semantics and reasons."""

    time: datetime | None
    method: str
    source: str
    confidence: Confidence | None
    lower: datetime | None
    upper: datetime | None
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        norm_time = _require_utc(self.time, "time") if self.time is not None else None
        norm_lower = _require_utc(self.lower, "lower") if self.lower is not None else None
        norm_upper = _require_utc(self.upper, "upper") if self.upper is not None else None
        if norm_lower is not None and norm_upper is not None and norm_lower > norm_upper:
            raise ValueError("lower must be <= upper")
        object.__setattr__(self, "time", norm_time)
        object.__setattr__(self, "lower", norm_lower)
        object.__setattr__(self, "upper", norm_upper)
        object.__setattr__(self, "reasons", _dedupe_reasons(self.reasons))


@dataclass(frozen=True, slots=True)
class WheelConfig:
    """Calibratable SI thresholds (meters, seconds, m/s) for ALDT and ATOT estimation."""

    # Pre-filtering window and geometry
    search_window_s: float = 420.0
    max_lateral_m: float = 105.0
    min_speed_mps: float = 85.0 * KMH_TO_MPS
    max_speed_mps: float = 420.0 * KMH_TO_MPS
    min_altitude_m: float = -330.0
    max_altitude_m: float = 1150.0
    arrival_min_along_m: float = -4600.0
    arrival_max_along_m: float = 2400.0
    departure_min_along_m: float = 150.0
    departure_max_past_end_m: float = 3900.0

    # Segmentation
    segment_max_gap_s: float = 110.0
    segment_max_backtrack_m: float = 300.0

    # Arrival touchdown (ALDT)
    high_primary_min_along_m: float = -4500.0
    high_primary_max_along_m: float = 625.0
    high_primary_min_speed_mps: float = 167.0 * KMH_TO_MPS
    high_primary_max_speed_mps: float = 370.0 * KMH_TO_MPS
    high_fallback_max_along_m: float = 865.0
    high_fallback_min_speed_mps: float = 200.0 * KMH_TO_MPS
    high_fallback_max_speed_mps: float = 340.0 * KMH_TO_MPS
    connect_min_dt_s: float = 2.0
    connect_max_dt_s: float = 75.0
    connect_min_rate_mps: float = 38.0
    connect_max_rate_mps: float = 112.0
    recent_window_s: float = 37.0
    rate_min_dt_s: float = 7.0
    rate_speed_tol_mps: float = 8.0
    threshold_recent_window_s: float = 17.0
    max_threshold_offset_s: float = 65.0
    touchdown_prior_m: float = 450.0
    glide_slope: float = 0.052
    descent_bias_m: float = 18.0
    descent_tol_m: float = 25.0
    flare_allowance_m: float = 115.0
    descent_min_land_m: float = 190.0
    descent_max_land_m: float = 770.0
    descent_weight: float = 0.45
    brake_min_along_m: float = 825.0
    brake_max_along_m: float = 2200.0
    brake_min_dt_s: float = 9.0
    brake_max_dt_s: float = 50.0
    brake_min_loss_mps: float = 13.0
    brake_min_duration_s: float = 3.0
    brake_max_duration_s: float = 36.0
    brake_min_decel_mps2: float = 0.8
    brake_max_decel_mps2: float = 4.5
    brake_min_onset_m: float = 130.0
    brake_max_onset_m: float = 1250.0
    brake_onset_shift_m: float = 110.0
    brake_min_land_m: float = 180.0
    brake_max_land_m: float = 840.0
    brake_weight: float = 0.35
    near_roll_min_along_m: float = 150.0
    near_roll_max_along_m: float = 1300.0
    near_roll_min_speed_mps: float = 160.0 * KMH_TO_MPS
    near_roll_max_speed_mps: float = 345.0 * KMH_TO_MPS
    near_roll_alt_tol_m: float = 18.0
    near_roll_dt_s: float = 15.0
    roll_min_along_m: float = 770.0
    roll_max_along_m: float = 2200.0
    roll_min_speed_loss_mps: float = 10.0
    roll_min_dt_s: float = 2.0
    roll_max_dt_s: float = 55.0
    arrival_good_anchor_abs_m: float = 1200.0

    # Departure liftoff (ATOT)
    flat_min_along_m: float = 350.0
    flat_max_along_m: float = 1750.0
    flat_min_speed_mps: float = 110.0 * KMH_TO_MPS
    flat_max_speed_mps: float = 269.0 * KMH_TO_MPS
    flat_alt_tol_m: float = 30.0
    ground_alt_bias_m: float = 8.0
    airborne_min_along_m: float = 950.0
    airborne_min_agl_m: float = 23.0
    airborne_min_speed_mps: float = 190.0 * KMH_TO_MPS
    airborne_zero_alt_min_along_m: float = 2000.0
    airborne_zero_alt_min_speed_mps: float = 265.0 * KMH_TO_MPS
    airborne_max_past_end_m: float = 2350.0
    airborne_max_agl_m: float = 430.0
    single_climb_max_agl_m: float = 200.0
    single_climb_min_speed_mps: float = 230.0 * KMH_TO_MPS
    single_climb_prior_mps: float = 13.0
    climb_rotation_allowance_s: float = 1.5
    climb_max_back_s: float = 38.0
    dep_roll_min_along_m: float = 580.0
    dep_roll_max_dt_s: float = 50.0
    dep_roll_alt_tol_m: float = 13.0
    dep_roll_zero_alt_max_speed_mps: float = 180.0 * KMH_TO_MPS
    dep_roll_min_rate_mps: float = 28.0
    dep_roll_max_rate_mps: float = 110.0
    single_climb_max_roll_gap_s: float = 38.0
    liftoff_min_before_roll_s: float = 7.0
    liftoff_clamp_before_roll_s: float = 1.0
    liftoff_interp_max_gap_s: float = 20.0
    liftoff_min_along_m: float = 710.0
    liftoff_end_margin_m: float = 30.0
    liftoff_close_roll_gap_s: float = 24.0
    liftoff_close_max_back_s: float = 16.0

    def __post_init__(self) -> None:
        positive_fields = (
            "search_window_s",
            "max_lateral_m",
            "max_speed_mps",
            "segment_max_gap_s",
            "connect_max_dt_s",
            "connect_max_rate_mps",
            "recent_window_s",
            "rate_speed_tol_mps",
            "threshold_recent_window_s",
            "max_threshold_offset_s",
            "glide_slope",
            "descent_tol_m",
            "brake_max_dt_s",
            "brake_max_duration_s",
            "brake_max_decel_mps2",
            "near_roll_alt_tol_m",
            "near_roll_dt_s",
            "roll_max_dt_s",
            "arrival_good_anchor_abs_m",
            "flat_alt_tol_m",
            "airborne_min_agl_m",
            "airborne_max_agl_m",
            "single_climb_max_agl_m",
            "single_climb_prior_mps",
            "climb_max_back_s",
            "dep_roll_max_dt_s",
            "dep_roll_alt_tol_m",
            "dep_roll_max_rate_mps",
            "single_climb_max_roll_gap_s",
            "liftoff_interp_max_gap_s",
            "liftoff_close_roll_gap_s",
            "liftoff_close_max_back_s",
        )
        for name in positive_fields:
            _require_positive_finite(name, getattr(self, name))
        non_negative_fields = (
            "min_speed_mps",
            "segment_max_backtrack_m",
            "connect_min_dt_s",
            "connect_min_rate_mps",
            "rate_min_dt_s",
            "touchdown_prior_m",
            "brake_min_dt_s",
            "brake_min_loss_mps",
            "brake_min_duration_s",
            "brake_min_decel_mps2",
            "roll_min_speed_loss_mps",
            "roll_min_dt_s",
            "departure_max_past_end_m",
            "airborne_max_past_end_m",
            "climb_rotation_allowance_s",
            "dep_roll_min_rate_mps",
            "liftoff_min_before_roll_s",
            "liftoff_clamp_before_roll_s",
            "liftoff_end_margin_m",
        )
        for name in non_negative_fields:
            _require_non_negative_finite(name, getattr(self, name))
        if not _is_finite_number(self.min_altitude_m) or not _is_finite_number(self.max_altitude_m):
            raise ValueError("altitude bounds must be finite")
        if self.min_altitude_m >= self.max_altitude_m:
            raise ValueError("min_altitude_m must be < max_altitude_m")
        if self.min_speed_mps >= self.max_speed_mps:
            raise ValueError("min_speed_mps must be < max_speed_mps")
        if self.connect_min_dt_s > self.connect_max_dt_s:
            raise ValueError("connect_min_dt_s must be <= connect_max_dt_s")
        if self.connect_min_rate_mps >= self.connect_max_rate_mps:
            raise ValueError("connect_min_rate_mps must be < connect_max_rate_mps")
        for wname in ("descent_weight", "brake_weight"):
            wval = getattr(self, wname)
            if not _is_finite_number(wval) or not 0.0 <= wval <= 1.0:
                raise ValueError(f"{wname} must be finite and in [0, 1]")


@dataclass(frozen=True, slots=True)
class EdgeConfig:
    """Calibratable SI thresholds (meters, seconds, m/s) for runway_exit / runway_entry."""

    window_before_s: float = 160.0
    window_after_s: float = 520.0
    candidate_min_tm_s: float = -90.0
    candidate_max_tm_s: float = 420.0
    min_altitude_m: float = -250.0
    max_altitude_m: float = 350.0
    max_speed_mps: float = 500.0 * KMH_TO_MPS

    fast_min_along_m: float = -5000.0
    fast_max_lateral_m: float = 65.0
    fast_min_speed_mps: float = 84.0 * KMH_TO_MPS
    fast_max_altitude_m: float = 290.0

    arrival_candidate_min_frac: float = 0.22
    departure_candidate_min_frac: float = 0.30
    candidate_max_past_end_m: float = 220.0
    inside_ground_alt_abs_m: float = 60.0
    inside_high_speed_mps: float = 120.0 * KMH_TO_MPS
    inside_max_speed_mps: float = 310.0 * KMH_TO_MPS
    outside_max_lateral_m: float = 360.0
    outside_ground_alt_abs_m: float = 60.0
    outside_max_speed_mps: float = 98.0 * KMH_TO_MPS

    max_bracket_s: float = 120.0
    crossing_max_bracket_s: float = 30.0
    max_backtrack_m: float = 50.0
    max_step_along_m: float = 1450.0
    crossing_max_step_along_m: float = 950.0
    arrival_max_in_speed_mps: float = 210.0 * KMH_TO_MPS
    departure_max_in_speed_mps: float = 215.0 * KMH_TO_MPS
    arrival_crossing_max_in_speed_mps: float = 155.0 * KMH_TO_MPS
    departure_crossing_max_in_speed_mps: float = 110.0 * KMH_TO_MPS
    in_high_alt_abs_m: float = 80.0
    opposite_side_in_lateral_m: float = 12.0

    support_lookback_points: int = 12
    support_prev_max_dt_s: float = 130.0
    support_fast_max_dt_s: float = 230.0
    support_fast_min_progress_m: float = 75.0
    support_short_axis_min_points: int = 2
    support_short_axis_min_progress_m: float = 65.0
    support_short_axis_max_lateral_m: float = 15.0

    confirm_lookahead_points: int = 11
    confirm_max_dt_s: float = 90.0
    confirm_max_altitude_m: float = 80.0
    confirm_side_margin_m: float = 15.0
    confirm_end_margin_m: float = 12.0
    return_check_window_s: float = 35.0
    return_side_margin_m: float = 8.0
    return_end_margin_m: float = 8.0

    min_interp_rate_mps: float = 0.25
    max_interp_rate_mps: float = 65.0
    accel_min_speed_sum_mps: float = 5.0 * KMH_TO_MPS
    accel_min_speed_diff_mps: float = 1.0 * KMH_TO_MPS
    accel_min_rate_ratio: float = 0.45
    accel_max_rate_ratio: float = 1.85

    arrival_min_along_m: float = 660.0
    departure_min_oriented_frac: float = 0.36
    multiple_crossing_tol_s: float = 15.0

    def __post_init__(self) -> None:
        positive_fields = (
            "window_before_s",
            "window_after_s",
            "max_speed_mps",
            "fast_max_lateral_m",
            "outside_max_lateral_m",
            "max_bracket_s",
            "crossing_max_bracket_s",
            "max_step_along_m",
            "crossing_max_step_along_m",
            "support_prev_max_dt_s",
            "support_fast_max_dt_s",
            "confirm_max_dt_s",
            "return_check_window_s",
            "max_interp_rate_mps",
            "accel_max_rate_ratio",
        )
        for name in positive_fields:
            _require_positive_finite(name, getattr(self, name))
        non_negative_fields = (
            "candidate_max_past_end_m",
            "inside_ground_alt_abs_m",
            "outside_ground_alt_abs_m",
            "max_backtrack_m",
            "support_fast_min_progress_m",
            "support_short_axis_min_progress_m",
            "support_short_axis_max_lateral_m",
            "confirm_side_margin_m",
            "confirm_end_margin_m",
            "return_side_margin_m",
            "return_end_margin_m",
            "min_interp_rate_mps",
            "accel_min_speed_sum_mps",
            "accel_min_speed_diff_mps",
            "accel_min_rate_ratio",
            "arrival_min_along_m",
            "multiple_crossing_tol_s",
        )
        for name in non_negative_fields:
            _require_non_negative_finite(name, getattr(self, name))
        _require_positive_int("support_lookback_points", self.support_lookback_points)
        _require_positive_int("support_short_axis_min_points", self.support_short_axis_min_points)
        _require_positive_int("confirm_lookahead_points", self.confirm_lookahead_points)
        if self.crossing_max_bracket_s > self.max_bracket_s:
            raise ValueError("crossing_max_bracket_s must be <= max_bracket_s")
        if self.min_interp_rate_mps >= self.max_interp_rate_mps:
            raise ValueError("min_interp_rate_mps must be < max_interp_rate_mps")
        if self.accel_min_rate_ratio >= self.accel_max_rate_ratio:
            raise ValueError("accel_min_rate_ratio must be < accel_max_rate_ratio")
        if self.min_altitude_m >= self.max_altitude_m:
            raise ValueError("min_altitude_m must be < max_altitude_m")
        for fname in (
            "arrival_candidate_min_frac",
            "departure_candidate_min_frac",
            "departure_min_oriented_frac",
        ):
            val = getattr(self, fname)
            if not _is_finite_number(val) or not 0.0 <= val <= 1.0:
                raise ValueError(f"{fname} must be finite and in [0, 1]")


@dataclass(frozen=True, slots=True)
class _OrientedPoint:
    tm: float
    along: float
    lateral: float
    altitude: float | None
    speed_mps: float | None


type _EdgeCandidate = tuple[_OrientedPoint, _OrientedPoint, tuple[float, float, float, str], bool]


def _normalize_points(
    points: Sequence[RunwayTimePoint],
) -> tuple[list[list[RunwayTimePoint]], tuple[str, ...]]:
    """Stably sort by UTC, dedupe exact duplicates, and split at conflicting timestamps."""
    reasons: list[str] = []
    if not points:
        return [], ()

    ordered = sorted(points, key=lambda p: p.timestamp)
    segments: list[list[RunwayTimePoint]] = []
    current: list[RunwayTimePoint] = []
    saw_duplicate = False
    saw_conflict = False

    idx = 0
    total = len(ordered)
    while idx < total:
        ts = ordered[idx].timestamp
        end = idx + 1
        while end < total and ordered[end].timestamp == ts:
            end += 1
        if end - idx == 1:
            current.append(ordered[idx])
        else:
            distinct = list(dict.fromkeys(ordered[idx:end]))
            if len(distinct) == 1:
                saw_duplicate = True
                current.append(distinct[0])
            else:
                saw_conflict = True
                if current:
                    segments.append(current)
                    current = []
        idx = end

    if current:
        segments.append(current)
    if saw_duplicate:
        reasons.append("duplicate_point")
    if saw_conflict:
        reasons.append("timestamp_conflict")
    return segments, tuple(reasons)


def _split_wheel_segments(
    points: Sequence[_OrientedPoint],
    config: WheelConfig,
) -> list[list[_OrientedPoint]]:
    if not points:
        return []
    pieces: list[list[_OrientedPoint]] = [[points[0]]]
    for pt in points[1:]:
        prev = pieces[-1][-1]
        if (
            pt.tm - prev.tm >= config.segment_max_gap_s
            or pt.along - prev.along < -config.segment_max_backtrack_m
        ):
            pieces.append([pt])
        else:
            pieces[-1].append(pt)
    return pieces


def _missing(method_reason: str, extra_reasons: Sequence[str] = ()) -> EventEstimate:
    return EventEstimate(
        time=None,
        method="missing",
        source="missing",
        confidence=None,
        lower=None,
        upper=None,
        reasons=_dedupe_reasons((*extra_reasons, method_reason)),
    )


def _estimate_touchdown_segment(
    seg: Sequence[_OrientedPoint],
    field_elevation_m: float | None,
    t_ref: datetime,
    config: WheelConfig,
) -> tuple[EventEstimate | None, str]:
    high = [
        p
        for p in seg
        if p.speed_mps is not None
        and config.high_primary_min_along_m <= p.along <= config.high_primary_max_along_m
        and config.high_primary_min_speed_mps <= p.speed_mps <= config.high_primary_max_speed_mps
    ]
    if not high:
        high = [
            p
            for p in seg
            if p.speed_mps is not None
            and config.high_primary_max_along_m < p.along <= config.high_fallback_max_along_m
            and config.high_fallback_min_speed_mps
            <= p.speed_mps
            <= config.high_fallback_max_speed_mps
        ]
    if not high:
        return None, "no_approach_points"

    anchor = high[-1]
    assert anchor.speed_mps is not None
    t, x, w = anchor.tm, anchor.along, anchor.speed_mps
    connected = [
        p
        for p in seg
        if config.connect_min_dt_s <= abs(p.tm - t) <= config.connect_max_dt_s
        and config.connect_min_rate_mps
        <= (p.along - x) / (p.tm - t)
        <= config.connect_max_rate_mps
    ]
    if not connected:
        return None, "unconnected_approach"

    recent = [p for p in high if 0.0 <= t - p.tm <= config.recent_window_s]
    speeds = [p.speed_mps for p in recent if p.speed_mps is not None]
    rates = [
        (x - p.along) / (t - p.tm)
        for p in recent
        if t - p.tm >= config.rate_min_dt_s
        and abs((x - p.along) / (t - p.tm) - w) < config.rate_speed_tol_mps
    ]
    speed = float(median([*speeds, w, *rates]))
    if speed <= 0.0:
        return None, "invalid_approach_speed"

    t0 = float(
        median(
            [p.tm - p.along / speed for p in recent if t - p.tm <= config.threshold_recent_window_s]
            + [t - x / speed]
        )
    )
    if abs(t0 - t) > config.max_threshold_offset_s:
        return None, "threshold_time_out_of_range"

    reasons: list[str] = ["fit_uncertainty"]
    land = config.touchdown_prior_m
    if field_elevation_m is None:
        reasons.append("missing_field_elevation")
    else:
        descent = [
            p
            for p in recent
            if -2300.0 < p.along < 100.0
            and p.altitude is not None
            and p.altitude != 0.0
            and abs(
                p.altitude - field_elevation_m + config.glide_slope * p.along
                - config.descent_bias_m
            )
            < config.descent_tol_m
        ]
        if descent:
            tangent = float(
                median(
                    p.along + (p.altitude - field_elevation_m) / config.glide_slope
                    for p in descent
                    if p.altitude is not None
                )
            )
            land = (1.0 - config.descent_weight) * config.touchdown_prior_m + (
                config.descent_weight
                * _trim(
                    tangent + config.flare_allowance_m,
                    config.descent_min_land_m,
                    config.descent_max_land_m,
                )
            )

    candidates: list[float] = []
    for p in seg:
        if p.speed_mps is None:
            continue
        dt = p.tm - t0
        loss = speed - p.speed_mps
        if not (
            config.brake_min_along_m < p.along < config.brake_max_along_m
            and config.brake_min_dt_s < dt <= config.brake_max_dt_s
            and loss > config.brake_min_loss_mps
        ):
            continue
        brake = 2.0 * (speed * dt - p.along) / loss
        if (
            config.brake_min_duration_s < brake < config.brake_max_duration_s
            and config.brake_min_decel_mps2 <= loss / brake <= config.brake_max_decel_mps2
        ):
            onset = (dt - brake) * speed
            if config.brake_min_onset_m <= onset <= config.brake_max_onset_m:
                candidates.append(onset)
    if candidates:
        land = (1.0 - config.brake_weight) * land + config.brake_weight * _trim(
            float(median(candidates)) - config.brake_onset_shift_m,
            config.brake_min_land_m,
            config.brake_max_land_m,
        )

    result_s = t0 + land / speed
    near = False
    if field_elevation_m is not None:
        near = any(
            config.near_roll_min_along_m < p.along < config.near_roll_max_along_m
            and p.speed_mps is not None
            and config.near_roll_min_speed_mps < p.speed_mps < config.near_roll_max_speed_mps
            and p.altitude is not None
            and p.altitude != 0.0
            and abs(p.altitude - field_elevation_m) <= config.near_roll_alt_tol_m
            and abs(p.tm - result_s) < config.near_roll_dt_s
            for p in seg
        )
    roll = any(
        config.roll_min_along_m < p.along < config.roll_max_along_m
        and p.speed_mps is not None
        and p.speed_mps < speed - config.roll_min_speed_loss_mps
        and config.roll_min_dt_s < p.tm - result_s < config.roll_max_dt_s
        for p in seg
    )
    if not (near or roll or len(high) >= 2):
        return None, "insufficient_touchdown_support"

    if candidates:
        method = "arrival_braking_fit"
    elif near:
        method = "arrival_level_roll"
    else:
        method = "arrival_approach"

    good = (
        abs(x) < config.arrival_good_anchor_abs_m
        and (near or (roll and bool(candidates)))
        and len(recent) >= 2
    )
    width = (6 if good else 9) + int(max(0.0, -x - 1000.0) / 500.0)
    event_time = t_ref + timedelta(seconds=result_s)
    return (
        EventEstimate(
            time=event_time,
            method=method,
            source="track_fit",
            confidence="medium" if good else "low",
            lower=event_time - timedelta(seconds=width),
            upper=event_time + timedelta(seconds=width),
            reasons=tuple(reasons),
        ),
        "",
    )


def _estimate_liftoff_segment(
    seg: Sequence[_OrientedPoint],
    field_elevation_m: float | None,
    runway_length_m: float,
    t_ref: datetime,
    config: WheelConfig,
) -> tuple[EventEstimate | None, str]:
    alt_points = [p for p in seg if p.altitude is not None]
    if not alt_points:
        return None, "missing_altitude"

    flats = [
        p
        for p in alt_points
        if p.speed_mps is not None
        and p.altitude is not None
        and config.flat_min_along_m < p.along < config.flat_max_along_m
        and config.flat_min_speed_mps <= p.speed_mps <= config.flat_max_speed_mps
        and p.altitude != 0.0
        and (
            field_elevation_m is None
            or abs(p.altitude - field_elevation_m) < config.flat_alt_tol_m
        )
    ]
    reasons: list[str] = ["fit_uncertainty"]
    if field_elevation_m is None:
        reasons.append("missing_field_elevation")
        if not flats:
            return None, "missing_ground_elevation"
        ground = float(median(p.altitude for p in flats if p.altitude is not None))
    else:
        ground = field_elevation_m + config.ground_alt_bias_m
        if flats:
            ground = float(median([p.altitude for p in flats if p.altitude is not None] + [ground]))

    airborne = [
        p
        for p in alt_points
        if p.altitude is not None
        and p.speed_mps is not None
        and p.along >= config.airborne_min_along_m
        and p.altitude - ground >= config.airborne_min_agl_m
        and p.speed_mps >= config.airborne_min_speed_mps
        and (
            p.altitude != 0.0
            or (
                p.along > config.airborne_zero_alt_min_along_m
                and p.speed_mps > config.airborne_zero_alt_min_speed_mps
            )
        )
    ]
    if not airborne:
        return None, "no_climb_points"

    for mode in (0, 1, 2):
        for a in airborne:
            assert a.altitude is not None and a.speed_mps is not None
            agl = a.altitude - ground
            if a.along > runway_length_m + config.airborne_max_past_end_m:
                continue
            if agl > config.airborne_max_agl_m:
                continue
            if mode == 0:
                slopes = [
                    (p.altitude - a.altitude) / (p.tm - a.tm)
                    for p in airborne
                    if p.altitude is not None
                    and 4.0 <= p.tm - a.tm <= 24.0
                    and 49.0 < (p.along - a.along) / (p.tm - a.tm) < 125.0
                    and 4.0 <= (p.altitude - a.altitude) / (p.tm - a.tm) <= 26.0
                ]
            elif mode == 1:
                slopes = [
                    (p.altitude - a.altitude) / (p.tm - a.tm)
                    for p in airborne
                    if p.altitude is not None
                    and 3.0 <= p.tm - a.tm <= 38.0
                    and 45.0 < (p.along - a.along) / (p.tm - a.tm) < 125.0
                    and 5.0 <= (p.altitude - a.altitude) / (p.tm - a.tm) <= 24.0
                ]
            else:
                if agl > config.single_climb_max_agl_m:
                    continue
                if a.speed_mps < config.single_climb_min_speed_mps:
                    continue
                slopes = [config.single_climb_prior_mps]
            if not slopes:
                continue

            slope = float(median(slopes))
            back = agl / slope + config.climb_rotation_allowance_s
            if back > config.climb_max_back_s:
                continue
            result_s = a.tm - back

            roll = [
                p
                for p in alt_points
                if p.altitude is not None
                and p.speed_mps is not None
                and config.dep_roll_min_along_m < p.along < a.along
                and 0.0 < a.tm - p.tm < config.dep_roll_max_dt_s
                and (
                    (abs(p.altitude - ground) < config.dep_roll_alt_tol_m and p.altitude != 0.0)
                    or (p.altitude == 0.0 and p.speed_mps <= config.dep_roll_zero_alt_max_speed_mps)
                )
                and config.dep_roll_min_rate_mps
                < (a.along - p.along) / (a.tm - p.tm)
                < config.dep_roll_max_rate_mps
            ]
            if mode == 2 and (not roll or a.tm - roll[-1].tm > config.single_climb_max_roll_gap_s):
                continue

            prior: _OrientedPoint | None = roll[-1] if roll else None
            if prior is not None:
                if result_s < prior.tm - config.liftoff_min_before_roll_s:
                    continue
                result_s = max(result_s, prior.tm - config.liftoff_clamp_before_roll_s)

            pos = a.along - a.speed_mps * (a.tm - result_s)
            if (
                prior is not None
                and prior.tm <= result_s
                and (a.tm - prior.tm) < config.liftoff_interp_max_gap_s
            ):
                pos = prior.along + (a.along - prior.along) * (result_s - prior.tm) / (
                    a.tm - prior.tm
                )
            if not (
                config.liftoff_min_along_m <= pos <= runway_length_m - config.liftoff_end_margin_m
            ):
                continue

            close = bool(
                mode == 0
                and prior is not None
                and a.tm - prior.tm <= config.liftoff_close_roll_gap_s
                and back <= config.liftoff_close_max_back_s
            )
            if mode == 2:
                method = "departure_single_climb"
                reasons.append("single_climb_prior")
            elif close:
                method = "departure_roll_climb"
            else:
                method = "departure_climb"

            width = (6 if close else 9 + mode * 2) + int(max(0.0, back - 10.0) / 3.0)
            event_time = t_ref + timedelta(seconds=result_s)
            return (
                EventEstimate(
                    time=event_time,
                    method=method,
                    source="track_fit",
                    confidence="medium" if close else "low",
                    lower=event_time - timedelta(seconds=width),
                    upper=event_time + timedelta(seconds=width),
                    reasons=tuple(reasons),
                ),
                "",
            )

    return None, "no_valid_liftoff_solution"


def estimate_wheel(
    points: Sequence[RunwayTimePoint],
    *,
    movement: Movement,
    event_hint: datetime | None,
    runway_length_m: float,
    field_elevation_m: float | None,
    config: WheelConfig = WheelConfig(),
) -> EventEstimate:
    """Estimate touchdown (ALDT) or liftoff (ATOT) from directed runway-axis fixes."""
    if movement not in ("arrival", "departure"):
        raise ValueError("movement must be 'arrival' or 'departure'")
    _require_positive_finite("runway_length_m", runway_length_m)
    if field_elevation_m is not None and not _is_finite_number(field_elevation_m):
        raise ValueError("field_elevation_m must be finite when provided")
    if not isinstance(config, WheelConfig):
        raise ValueError("config must be a WheelConfig instance")

    hint_utc = _require_utc(event_hint, "event_hint") if event_hint is not None else None
    raw_segments, norm_reasons = _normalize_points(points)
    if not raw_segments:
        return _missing("insufficient_points", norm_reasons)

    t_ref = hint_utc if hint_utc is not None else raw_segments[0][0].timestamp
    is_arrival = movement == "arrival"
    min_along = config.arrival_min_along_m if is_arrival else config.departure_min_along_m
    max_along = (
        config.arrival_max_along_m
        if is_arrival
        else runway_length_m + config.departure_max_past_end_m
    )

    pieces: list[list[_OrientedPoint]] = []
    for raw_seg in raw_segments:
        filtered: list[_OrientedPoint] = []
        for p in raw_seg:
            tm = (p.timestamp - t_ref).total_seconds()
            if hint_utc is not None and abs(tm) > config.search_window_s:
                continue
            if abs(p.lateral_m) > config.max_lateral_m:
                continue
            if not min_along < p.along_m < max_along:
                continue
            if p.speed_kt is None:
                continue
            speed_mps = p.speed_kt * KNOT_TO_MPS
            if not config.min_speed_mps <= speed_mps <= config.max_speed_mps:
                continue
            if p.altitude_m is not None and not (
                config.min_altitude_m <= p.altitude_m < config.max_altitude_m
            ):
                continue
            filtered.append(
                _OrientedPoint(
                    tm=tm,
                    along=p.along_m,
                    lateral=p.lateral_m,
                    altitude=p.altitude_m,
                    speed_mps=speed_mps,
                )
            )
        pieces.extend(_split_wheel_segments(filtered, config))

    if not pieces:
        return _missing("no_points_in_window", norm_reasons)

    valid: list[tuple[list[_OrientedPoint], EventEstimate]] = []
    last_reason = "no_valid_solution"
    for piece in pieces:
        if len(piece) < 2:
            last_reason = "insufficient_points"
            continue
        if is_arrival:
            est, reason = _estimate_touchdown_segment(piece, field_elevation_m, t_ref, config)
        else:
            est, reason = _estimate_liftoff_segment(
                piece, field_elevation_m, runway_length_m, t_ref, config
            )
        if est is not None:
            valid.append((piece, est))
        elif reason:
            last_reason = reason

    if not valid:
        return _missing(last_reason, norm_reasons)

    extra_reasons = list(norm_reasons)
    if len(valid) > 1:
        if hint_utc is None:
            return _missing("ambiguous_segments", norm_reasons)
        extra_reasons.append("multiple_segments")
        chosen_est = max(
            valid,
            key=lambda item: (
                len(item[0]),
                (
                    -abs((item[1].time - hint_utc).total_seconds())
                    if item[1].time is not None
                    else 0.0
                ),
            ),
        )[1]
    else:
        chosen_est = valid[0][1]

    if not extra_reasons:
        return chosen_est
    return EventEstimate(
        time=chosen_est.time,
        method=chosen_est.method,
        source=chosen_est.source,
        confidence=chosen_est.confidence,
        lower=chosen_est.lower,
        upper=chosen_est.upper,
        reasons=_dedupe_reasons((*extra_reasons, *chosen_est.reasons)),
    )


def _interpolate_boundary(
    a: _OrientedPoint,
    b: _OrientedPoint,
    half_width_m: float,
    runway_length_m: float,
    config: EdgeConfig,
) -> tuple[float, float, float, str] | None:
    dt = b.tm - a.tm
    if dt <= 0.0:
        return None
    frac = 1.0
    side = "side"
    if abs(b.lateral) > half_width_m:
        denom = b.lateral - a.lateral
        if denom == 0.0:
            return None
        frac = (copysign(half_width_m, b.lateral) - a.lateral) / denom
    if b.along > runway_length_m and b.along > a.along:
        end_frac = (runway_length_m - a.along) / (b.along - a.along)
        if end_frac < frac:
            frac = end_frac
            side = "end"
    if not 0.0 <= frac <= 1.0:
        return None

    rate = hypot(a.along - b.along, a.lateral - b.lateral) / dt
    if rate > config.max_interp_rate_mps or rate < config.min_interp_rate_mps:
        return None

    dur = frac
    if a.speed_mps is not None and b.speed_mps is not None:
        va, vb = a.speed_mps, b.speed_mps
        mean_speed = 0.5 * (va + vb)
        if (
            va + vb > config.accel_min_speed_sum_mps
            and abs(va - vb) > config.accel_min_speed_diff_mps
            and mean_speed > 0.0
            and config.accel_min_rate_ratio < rate / mean_speed < config.accel_max_rate_ratio
        ):
            accel_dur = (sqrt(max(0.0, va * va + frac * (vb * vb - va * va))) - va) / (vb - va)
            dur = 0.5 * frac + 0.5 * accel_dur

    return a.tm + dur * dt, a.along + frac * (b.along - a.along), a.lateral + frac * (
        b.lateral - a.lateral
    ), side


def _scan_edge_segment(
    seg: Sequence[_OrientedPoint],
    *,
    is_arrival: bool,
    has_hint: bool,
    runway_length_m: float,
    half_width_m: float,
    config: EdgeConfig,
) -> list[_EdgeCandidate]:
    fast_indices = [
        i
        for i, p in enumerate(seg)
        if p.speed_mps is not None
        and p.altitude is not None
        and config.fast_min_along_m < p.along <= runway_length_m
        and abs(p.lateral) < config.fast_max_lateral_m
        and p.speed_mps >= config.fast_min_speed_mps
        and p.altitude < config.fast_max_altitude_m
    ]

    min_frac = (
        config.arrival_candidate_min_frac if is_arrival else config.departure_candidate_min_frac
    )
    max_in_speed = (
        config.arrival_max_in_speed_mps if is_arrival else config.departure_max_in_speed_mps
    )

    inside_set: set[int] = set()
    outside_set: set[int] = set()
    for i, p in enumerate(seg):
        if p.speed_mps is None:
            continue
        if not (
            runway_length_m * min_frac
            <= p.along
            <= runway_length_m + config.candidate_max_past_end_m
        ):
            continue
        if has_hint and not config.candidate_min_tm_s <= p.tm <= config.candidate_max_tm_s:
            continue
        in_alt_ok = p.altitude is not None and abs(p.altitude) <= config.inside_ground_alt_abs_m
        if (
            0.0 <= p.along <= runway_length_m
            and abs(p.lateral) <= half_width_m
            and (in_alt_ok or p.speed_mps >= config.inside_high_speed_mps)
            and p.speed_mps <= config.inside_max_speed_mps
        ):
            inside_set.add(i)
        elif (
            abs(p.lateral) <= config.outside_max_lateral_m
            and p.altitude is not None
            and abs(p.altitude) <= config.outside_ground_alt_abs_m
            and p.speed_mps <= config.outside_max_speed_mps
        ):
            outside_set.add(i)

    candidates: list[_EdgeCandidate] = []
    for i in sorted(inside_set):
        if i + 1 not in outside_set:
            continue
        a, b = seg[i], seg[i + 1]
        assert a.speed_mps is not None and b.speed_mps is not None
        dt = b.tm - a.tm
        if dt <= 0.0 or dt > config.max_bracket_s:
            continue
        if (
            b.along < a.along - config.max_backtrack_m
            or b.along - a.along > config.max_step_along_m
        ):
            continue
        if a.speed_mps > max_in_speed:
            continue
        if (
            (a.altitude is None or abs(a.altitude) > config.in_high_alt_abs_m)
            and a.speed_mps < config.inside_high_speed_mps
        ):
            continue
        if (
            abs(b.lateral) > half_width_m
            and abs(a.lateral) > config.opposite_side_in_lateral_m
            and a.lateral * b.lateral < 0.0
        ):
            continue

        prev_start = max(0, i + 1 - config.support_lookback_points)
        prev = [
            c
            for c in seg[prev_start : i + 1]
            if 0.0 <= a.tm - c.tm <= config.support_prev_max_dt_s
            and 0.0 <= c.along <= runway_length_m
            and abs(c.lateral) <= half_width_m
        ]
        linked = any(
            0.0 <= a.tm - seg[li].tm <= config.support_fast_max_dt_s
            and a.along - seg[li].along >= config.support_fast_min_progress_m
            for li in fast_indices
            if li <= i
        )
        forward = (
            len(prev) >= config.support_short_axis_min_points
            and a.along - min(p.along for p in prev) > config.support_short_axis_min_progress_m
            and min(abs(p.lateral) for p in prev) < config.support_short_axis_max_lateral_m
        )
        if not linked and not forward:
            continue

        post = [
            p
            for p in seg[i + 1 : i + 1 + config.confirm_lookahead_points]
            if 0.0 <= p.tm - b.tm <= config.confirm_max_dt_s
            and p.altitude is not None
            and p.altitude <= config.confirm_max_altitude_m
        ]
        confirm = any(
            abs(p.lateral) >= half_width_m + config.confirm_side_margin_m
            or p.along > runway_length_m + config.confirm_end_margin_m
            for p in post
        )
        returned = any(
            abs(p.lateral) < half_width_m - config.return_side_margin_m
            and p.along < runway_length_m - config.return_end_margin_m
            for p in post[1:]
            if p.tm - b.tm < config.return_check_window_s
        )
        if not confirm or returned:
            continue

        val = _interpolate_boundary(a, b, half_width_m, runway_length_m, config)
        if val is None:
            continue
        if is_arrival and val[1] < config.arrival_min_along_m:
            continue
        if not is_arrival and val[1] < runway_length_m * config.departure_min_oriented_frac:
            continue
        candidates.append((a, b, val, linked))

    return candidates


def estimate_edge(
    points: Sequence[RunwayTimePoint],
    *,
    movement: Movement,
    event_hint: datetime | None,
    runway_length_m: float,
    half_width_m: float,
    config: EdgeConfig = EdgeConfig(),
) -> EventEstimate:
    """Estimate runway_exit (arrival) or runway_entry (departure) bracket and crossing."""
    if movement not in ("arrival", "departure"):
        raise ValueError("movement must be 'arrival' or 'departure'")
    _require_positive_finite("runway_length_m", runway_length_m)
    _require_positive_finite("half_width_m", half_width_m)
    if not isinstance(config, EdgeConfig):
        raise ValueError("config must be an EdgeConfig instance")

    hint_utc = _require_utc(event_hint, "event_hint") if event_hint is not None else None
    raw_segments, norm_reasons = _normalize_points(points)
    if not raw_segments:
        return _missing("insufficient_points", norm_reasons)

    is_arrival = movement == "arrival"
    sign = 1.0 if is_arrival else -1.0
    t_ref = hint_utc if hint_utc is not None else raw_segments[0][0].timestamp

    saw_missing_speed = False
    saw_missing_alt = False
    oriented_segments: list[list[_OrientedPoint]] = []
    for raw_seg in raw_segments:
        seg: list[_OrientedPoint] = []
        for p in raw_seg:
            dt_signed = sign * (p.timestamp - t_ref).total_seconds()
            if hint_utc is not None and not (
                -config.window_before_s < dt_signed < config.window_after_s
            ):
                continue
            if p.altitude_m is None:
                saw_missing_alt = True
            elif not config.min_altitude_m <= p.altitude_m <= config.max_altitude_m:
                continue
            if p.speed_kt is None:
                saw_missing_speed = True
                continue
            speed_mps = p.speed_kt * KNOT_TO_MPS
            if not 0.0 <= speed_mps <= config.max_speed_mps:
                continue
            oriented_along = p.along_m if is_arrival else runway_length_m - p.along_m
            seg.append(
                _OrientedPoint(
                    tm=dt_signed,
                    along=oriented_along,
                    lateral=p.lateral_m,
                    altitude=p.altitude_m,
                    speed_mps=speed_mps,
                )
            )
        if not is_arrival:
            seg.reverse()
        if len(seg) >= 2:
            oriented_segments.append(seg)

    extra_reasons = list(norm_reasons)
    if saw_missing_alt:
        extra_reasons.append("missing_altitude")
    if saw_missing_speed:
        extra_reasons.append("missing_speed")

    if not oriented_segments:
        return _missing("too_few_points", extra_reasons)

    all_candidates: list[_EdgeCandidate] = []
    for seg in oriented_segments:
        all_candidates.extend(
            _scan_edge_segment(
                seg,
                is_arrival=is_arrival,
                has_hint=hint_utc is not None,
                runway_length_m=runway_length_m,
                half_width_m=half_width_m,
                config=config,
            )
        )

    if not all_candidates:
        return _missing("no_connected_crossing", extra_reasons)

    all_candidates.sort(key=lambda item: item[2][0])
    if (
        len(all_candidates) > 1
        and all_candidates[-1][2][0] - all_candidates[0][2][0] > config.multiple_crossing_tol_s
    ):
        return _missing("multiple_crossings", extra_reasons)

    a, b, (tm, _u, _q, side), linked = all_candidates[-1]
    assert a.speed_mps is not None
    dt = b.tm - a.tm
    crossing_speed_limit = (
        config.arrival_crossing_max_in_speed_mps
        if is_arrival
        else config.departure_crossing_max_in_speed_mps
    )
    is_crossing = (
        dt <= config.crossing_max_bracket_s
        and a.speed_mps <= crossing_speed_limit
        and (b.along - a.along) <= config.crossing_max_step_along_m
    )
    t_a = t_ref + timedelta(seconds=sign * a.tm)
    t_b = t_ref + timedelta(seconds=sign * b.tm)
    event_time = t_ref + timedelta(seconds=sign * tm)
    lower = min(t_a, t_b)
    upper = max(t_a, t_b)
    reasons = (
        *extra_reasons,
        "observation_bracket",
        f"boundary_{side}",
        "support_roll" if linked else "support_short_axis",
    )
    return EventEstimate(
        time=event_time,
        method="crossing" if is_crossing else "wide_bracket",
        source="track_observed",
        confidence="medium" if is_crossing else "low",
        lower=lower,
        upper=upper,
        reasons=_dedupe_reasons(reasons),
    )
