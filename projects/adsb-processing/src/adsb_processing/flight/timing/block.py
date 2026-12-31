"""Independent stop-cluster block estimates for diagnostic comparisons."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from adsb_processing.flight.turnaround.stops import StopCluster

from .common import (
    _dedupe_reasons,
    _require_non_negative_finite,
    _require_positive_finite,
    _require_positive_int,
    _require_utc,
)
from .models import EventEstimate, Movement


@dataclass(frozen=True, slots=True)
class BlockConfig:
    """Calibratable thresholds for terminal stop-cluster block-time acceptance."""

    min_point_count: int = 2
    min_cluster_span_s: float = 5.0
    min_transition_gap_s: float = 1.0
    max_transition_gap_s: float = 90.0

    def __post_init__(self) -> None:
        _require_positive_int("min_point_count", self.min_point_count)
        _require_non_negative_finite("min_cluster_span_s", self.min_cluster_span_s)
        _require_positive_finite("min_transition_gap_s", self.min_transition_gap_s)
        _require_positive_finite("max_transition_gap_s", self.max_transition_gap_s)
        if self.min_transition_gap_s > self.max_transition_gap_s:
            raise ValueError("min_transition_gap_s must be <= max_transition_gap_s")


def _missing_block(reasons: list[str]) -> EventEstimate:
    return EventEstimate(
        time=None,
        method="missing",
        source="missing",
        confidence=None,
        lower=None,
        upper=None,
        reasons=_dedupe_reasons(reasons),
    )


def estimate_block(
    cluster: StopCluster | None,
    *,
    movement: Movement,
    adjacent_move_time: datetime | None,
    near_stand: bool,
    zero_time: datetime | None = None,
    config: BlockConfig = BlockConfig(),
) -> EventEstimate:
    """Estimate AIBT (arrival) or AOBT (departure) from a terminal ``StopCluster``.

    Never fabricates ``zero_time`` from ``cluster.zero_count``. For arrivals without an
    explicit ``zero_time``, falls back to ``cluster.start`` explicitly marked as a
    ``low_speed_proxy``. Returns exact adjacent-observation brackets in UTC.
    """
    if movement not in ("arrival", "departure"):
        raise ValueError("movement must be 'arrival' or 'departure'")
    if not isinstance(near_stand, bool):
        raise ValueError("near_stand must be a bool")
    if not isinstance(config, BlockConfig):
        raise ValueError("config must be a BlockConfig instance")
    if cluster is not None and not isinstance(cluster, StopCluster):
        raise ValueError("cluster must be a StopCluster or None")

    move_utc = (
        _require_utc(adjacent_move_time, "adjacent_move_time")
        if adjacent_move_time is not None
        else None
    )
    zero_utc = _require_utc(zero_time, "zero_time") if zero_time is not None else None

    if cluster is None:
        return _missing_block(["missing_stop_cluster"])

    start_utc = _require_utc(cluster.start, "cluster.start")
    end_utc = _require_utc(cluster.end, "cluster.end")
    transition_utc = (
        _require_utc(cluster.transition, "cluster.transition")
        if cluster.transition is not None
        else None
    )

    rejections: list[str] = []
    if not near_stand:
        rejections.append("not_near_stand")
    if cluster.point_count < config.min_point_count:
        rejections.append("insufficient_cluster_points")
    span_s = (end_utc - start_utc).total_seconds()
    if span_s < 0.0:
        rejections.append("invalid_cluster_order")
    elif span_s < config.min_cluster_span_s:
        rejections.append("cluster_span_too_short")
    if move_utc is None:
        rejections.append("missing_adjacent_move_time")
    if transition_utc is None:
        rejections.append("missing_cluster_transition")

    extra_reasons: list[str] = ["observation_bracket"]
    selected_time: datetime | None = None
    lower: datetime | None = None
    upper: datetime | None = None
    method = "missing"
    confidence: str | None = None

    if movement == "arrival":
        if transition_utc is not None and transition_utc != start_utc:
            rejections.append("transition_mismatch")

        if zero_utc is not None:
            if zero_utc < start_utc or zero_utc > end_utc:
                rejections.append("zero_time_outside_cluster")
            if cluster.zero_count <= 0:
                rejections.append("zero_time_without_zero_count")
            selected_time = zero_utc
            method = "zero_speed_transition"
            confidence = "medium"
        else:
            selected_time = start_utc
            method = "low_speed_proxy"
            confidence = "low"
            extra_reasons.append("low_speed_proxy")
            if cluster.zero_count > 0:
                extra_reasons.append("zero_time_unavailable")

        if move_utc is not None and selected_time is not None:
            gap_s = (selected_time - move_utc).total_seconds()
            if not config.min_transition_gap_s <= gap_s <= config.max_transition_gap_s:
                rejections.append("transition_gap_out_of_range")
            lower = move_utc
            upper = selected_time
    else:
        if transition_utc is not None and move_utc is not None and transition_utc != move_utc:
            rejections.append("transition_mismatch")
        selected_time = move_utc
        method = "stop_departure_transition"
        confidence = "medium"
        if move_utc is not None:
            gap_s = (move_utc - end_utc).total_seconds()
            if not config.min_transition_gap_s <= gap_s <= config.max_transition_gap_s:
                rejections.append("transition_gap_out_of_range")
            lower = end_utc
            upper = move_utc

    if rejections:
        return _missing_block(rejections)

    assert selected_time is not None and lower is not None and upper is not None
    return EventEstimate(
        time=selected_time,
        method=method,
        source="track_observed",
        confidence="medium" if confidence == "medium" else "low",
        lower=lower,
        upper=upper,
        reasons=_dedupe_reasons(extra_reasons),
    )
