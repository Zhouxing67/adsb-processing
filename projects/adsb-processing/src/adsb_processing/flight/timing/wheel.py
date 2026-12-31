"""Estimate touchdown and liftoff on a projected runway axis."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from ._runway import _missing, _normalize_points, _OrientedPoint
from .common import (
    KMH_TO_MPS,
    KNOT_TO_MPS,
    _dedupe_reasons,
    _is_finite_number,
    _require_non_negative_finite,
    _require_positive_finite,
    _require_utc,
    _trim,
)
from .models import EventEstimate, Movement, RunwayTimePoint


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
        and config.connect_min_rate_mps <= (p.along - x) / (p.tm - t) <= config.connect_max_rate_mps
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
                p.altitude
                - field_elevation_m
                + config.glide_slope * p.along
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
            field_elevation_m is None or abs(p.altitude - field_elevation_m) < config.flat_alt_tol_m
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
