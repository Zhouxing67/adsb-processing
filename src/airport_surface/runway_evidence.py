"""Pure runway-axis alignment and direction evidence from projected trajectory fixes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import atan2, degrees, hypot, isfinite
from statistics import median

from .runway_direction import RunwayAxis


def _is_finite_number(value: float) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


@dataclass(frozen=True, slots=True)
class RunwayFix:
    """Single projected observation for runway alignment evaluation.

    Coordinate assumptions:
    - ``x_m`` and ``y_m`` are projected East/North metres in the same CRS as the
      provided ``RunwayAxis`` instances.
    - ``track_deg`` is the clockwise angle in degrees from projected North
      (``0`` = ``+Y``, ``90`` = ``+X``, ``180`` = ``-Y``, ``270`` = ``-X``).
      Callers supplying true or magnetic bearings must apply grid-convergence or
      magnetic-variation corrections beforehand.
    - Callers must explicitly decide whether soft-deleted fixes are eligible; this
      module never promotes or filters soft-deleted flags implicitly.
    """

    timestamp: datetime
    x_m: float
    y_m: float
    speed_kt: float | None
    track_deg: float | None

    def __post_init__(self) -> None:
        if not isinstance(self.timestamp, datetime) or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        if not _is_finite_number(self.x_m) or not _is_finite_number(self.y_m):
            raise ValueError("coordinates must be finite")
        if self.speed_kt is not None and (
            not _is_finite_number(self.speed_kt) or self.speed_kt < 0.0
        ):
            raise ValueError("speed_kt must be non-negative and finite when provided")
        if self.track_deg is not None and not _is_finite_number(self.track_deg):
            raise ValueError("track_deg must be finite when provided")


@dataclass(frozen=True, slots=True)
class RunwayEvidenceConfig:
    """Thresholds governing eligible fixes and axis/direction alignment."""

    min_speed_kt: float = 30.0
    max_lateral_err_m: float = 60.0
    max_heading_diff_deg: float = 20.0
    max_longitudinal_extension_m: float = 300.0
    min_support_points: int = 2

    def __post_init__(self) -> None:
        if not _is_finite_number(self.min_speed_kt) or self.min_speed_kt < 0.0:
            raise ValueError("min_speed_kt must be non-negative and finite")
        if not _is_finite_number(self.max_lateral_err_m) or self.max_lateral_err_m < 0.0:
            raise ValueError("max_lateral_err_m must be non-negative and finite")
        if (
            not _is_finite_number(self.max_heading_diff_deg)
            or self.max_heading_diff_deg < 0.0
            or self.max_heading_diff_deg >= 90.0
        ):
            raise ValueError("max_heading_diff_deg must be finite and in [0, 90)")
        if (
            not _is_finite_number(self.max_longitudinal_extension_m)
            or self.max_longitudinal_extension_m < 0.0
        ):
            raise ValueError("max_longitudinal_extension_m must be non-negative and finite")
        if (
            isinstance(self.min_support_points, bool)
            or not isinstance(self.min_support_points, int)
            or self.min_support_points < 1
        ):
            raise ValueError("min_support_points must be a positive integer")


@dataclass(frozen=True, slots=True)
class RunwayEvidence:
    """Per-direction alignment summary for one runway end.

    ``lateral_err_m`` and ``heading_diff_deg`` are medians over the
    ``forward_count`` supporting fixes when ``forward_count >= min_support_points``,
    and ``None`` otherwise (never fabricated as zero). ``eligible_count`` is the
    common denominator of valid, non-conflicting high-speed fixes with track angles.
    """

    runway_ref: str
    lateral_err_m: float | None
    heading_diff_deg: float | None
    forward_count: int
    reverse_count: int
    eligible_count: int


def _validate_axis(axis: RunwayAxis) -> tuple[float, float]:
    if not isinstance(axis, RunwayAxis):
        raise ValueError("axes must contain RunwayAxis instances")
    if not isinstance(axis.forward, str) or not axis.forward.strip():
        raise ValueError("axis.forward must be a non-empty string")
    if not isinstance(axis.reverse, str) or not axis.reverse.strip():
        raise ValueError("axis.reverse must be a non-empty string")
    if axis.forward == axis.reverse:
        raise ValueError(f"axis forward and reverse must differ: {axis.forward!r}")
    x0, y0 = axis.start
    dx, dy = axis.vector
    if not all(_is_finite_number(v) for v in (x0, y0, dx, dy)):
        raise ValueError(f"axis geometry must be finite for {axis.forward}/{axis.reverse}")
    length_m = hypot(dx, dy)
    if length_m <= 0.0:
        raise ValueError(f"axis vector must be non-zero for {axis.forward}/{axis.reverse}")
    forward_heading_deg = degrees(atan2(dx, dy)) % 360.0
    return length_m, forward_heading_deg


def _heading_diff_deg(track_deg: float, axis_heading_deg: float) -> float:
    return abs((track_deg - axis_heading_deg + 180.0) % 360.0 - 180.0)


def _eligible_fixes(
    points: Sequence[RunwayFix],
    min_speed_kt: float,
) -> list[tuple[float, float, float]]:
    """Resolve same-timestamp duplicates/conflicts and filter to eligible fixes.

    - Exact duplicates at the same UTC timestamp collapse to one observation.
    - Conflicting observations at the same UTC timestamp are all excluded.
    - Only fixes with finite speed >= ``min_speed_kt`` and non-None ``track_deg``
      are retained.
    """
    by_time: dict[datetime, tuple[float, float, float | None, float | None] | None] = {}
    for fix in points:
        ts = fix.timestamp.astimezone(UTC)
        normalized_track = fix.track_deg % 360.0 if fix.track_deg is not None else None
        payload = (fix.x_m, fix.y_m, fix.speed_kt, normalized_track)
        if ts not in by_time:
            by_time[ts] = payload
        elif by_time[ts] != payload:
            by_time[ts] = None

    eligible: list[tuple[float, float, float]] = []
    for payload in by_time.values():
        if payload is None:
            continue
        x_m, y_m, speed_kt, track_deg = payload
        if speed_kt is None or track_deg is None or speed_kt < min_speed_kt:
            continue
        eligible.append((x_m, y_m, track_deg))
    return eligible


def _summarize_direction(
    runway_ref: str,
    lateral_errors: Sequence[float],
    heading_diffs: Sequence[float],
    reverse_count: int,
    eligible_count: int,
    min_support_points: int,
) -> RunwayEvidence:
    forward_count = len(lateral_errors)
    if forward_count < min_support_points:
        return RunwayEvidence(
            runway_ref=runway_ref,
            lateral_err_m=None,
            heading_diff_deg=None,
            forward_count=forward_count,
            reverse_count=reverse_count,
            eligible_count=eligible_count,
        )
    return RunwayEvidence(
        runway_ref=runway_ref,
        lateral_err_m=float(median(lateral_errors)),
        heading_diff_deg=float(median(heading_diffs)),
        forward_count=forward_count,
        reverse_count=reverse_count,
        eligible_count=eligible_count,
    )


def assess_runways(
    axes: Sequence[RunwayAxis],
    points: Sequence[RunwayFix],
    config: RunwayEvidenceConfig = RunwayEvidenceConfig(),
) -> tuple[RunwayEvidence, ...]:
    """Evaluate projected trajectory fixes against every runway direction."""
    if not isinstance(config, RunwayEvidenceConfig):
        raise ValueError("config must be a RunwayEvidenceConfig instance")

    validated_axes: list[tuple[RunwayAxis, float, float]] = []
    seen_refs: set[str] = set()
    for axis in axes:
        length_m, forward_heading_deg = _validate_axis(axis)
        for ref in (axis.forward, axis.reverse):
            if ref in seen_refs:
                raise ValueError(f"Duplicate runway_ref in axes: {ref!r}")
            seen_refs.add(ref)
        validated_axes.append((axis, length_m, forward_heading_deg))

    if not validated_axes:
        return ()

    eligible = _eligible_fixes(points, config.min_speed_kt)
    eligible_count = len(eligible)
    results: list[RunwayEvidence] = []

    for axis, length_m, forward_heading_deg in validated_axes:
        reverse_heading_deg = (forward_heading_deg + 180.0) % 360.0
        x0, y0 = axis.start
        dx, dy = axis.vector
        min_pos = -config.max_longitudinal_extension_m / length_m
        max_pos = (length_m + config.max_longitudinal_extension_m) / length_m
        pos_eps = 1e-12

        fwd_lat: list[float] = []
        fwd_hdg: list[float] = []
        rev_lat: list[float] = []
        rev_hdg: list[float] = []

        for x_m, y_m, track_deg in eligible:
            pos = axis.position((x_m, y_m))
            if pos < min_pos - pos_eps or pos > max_pos + pos_eps:
                continue
            lateral_err_m = abs((x_m - x0) * dy - (y_m - y0) * dx) / length_m
            if lateral_err_m > config.max_lateral_err_m:
                continue

            fwd_diff = _heading_diff_deg(track_deg, forward_heading_deg)
            if fwd_diff <= config.max_heading_diff_deg:
                fwd_lat.append(lateral_err_m)
                fwd_hdg.append(fwd_diff)
                continue

            rev_diff = _heading_diff_deg(track_deg, reverse_heading_deg)
            if rev_diff <= config.max_heading_diff_deg:
                rev_lat.append(lateral_err_m)
                rev_hdg.append(rev_diff)

        results.append(
            _summarize_direction(
                axis.forward,
                fwd_lat,
                fwd_hdg,
                len(rev_lat),
                eligible_count,
                config.min_support_points,
            )
        )
        results.append(
            _summarize_direction(
                axis.reverse,
                rev_lat,
                rev_hdg,
                len(fwd_lat),
                eligible_count,
                config.min_support_points,
            )
        )

    results.sort(key=lambda item: item.runway_ref)
    return tuple(results)
