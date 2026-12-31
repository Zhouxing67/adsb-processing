"""Estimate runway entry and exit from directed track crossings."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import copysign, hypot, sqrt

from ._runway import _missing, _normalize_points, _OrientedPoint
from .common import (
    KMH_TO_MPS,
    KNOT_TO_MPS,
    _dedupe_reasons,
    _is_finite_number,
    _require_non_negative_finite,
    _require_positive_finite,
    _require_positive_int,
    _require_utc,
)
from .models import EventEstimate, Movement, RunwayTimePoint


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


type _EdgeCandidate = tuple[_OrientedPoint, _OrientedPoint, tuple[float, float, float, str], bool]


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

    return (
        a.tm + dur * dt,
        a.along + frac * (b.along - a.along),
        a.lateral + frac * (b.lateral - a.lateral),
        side,
    )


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
            a.altitude is None or abs(a.altitude) > config.in_high_alt_abs_m
        ) and a.speed_mps < config.inside_high_speed_mps:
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
