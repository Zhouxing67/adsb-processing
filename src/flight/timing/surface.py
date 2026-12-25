"""Pure Phase 2B block-time estimation (AIBT/AOBT) and six-timestamp assembly."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from flight.turnaround.stops import StopCluster

from .runway import (
    EventEstimate,
    Movement,
    _dedupe_reasons,
    _require_non_negative_finite,
    _require_positive_finite,
    _require_positive_int,
    _require_utc,
)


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


@dataclass(frozen=True, slots=True)
class SurfaceTimes:
    """Direction-specific surface event estimates and derived taxi/occupancy durations."""

    movement: Movement
    aldt: EventEstimate | None
    runway_exit: EventEstimate | None
    aibt: EventEstimate | None
    aobt: EventEstimate | None
    runway_entry: EventEstimate | None
    atot: EventEstimate | None
    runway_occupancy_s: float | None
    taxi_in_s: float | None
    taxi_out_s: float | None
    surface_taxi_s: float | None
    reasons: tuple[str, ...] = ()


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


def _pair_seconds(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start).total_seconds()


def assemble_times(
    *,
    movement: Movement,
    wheel: EventEstimate | None,
    edge: EventEstimate | None,
    block: EventEstimate | None,
) -> SurfaceTimes:
    """Assemble direction-specific surface events and validate full pairwise ordering.

    Compares every known pair including across a missing middle event. Equal timestamps
    are retained and flagged. Any inversion preserves the original estimates unchanged and
    clears all duration fields to ``None`` without clipping, sorting, or taking abs().
    """
    if movement not in ("arrival", "departure"):
        raise ValueError("movement must be 'arrival' or 'departure'")

    reasons: list[str] = []
    if wheel is None or wheel.time is None:
        reasons.append("missing_wheel")
    if edge is None or edge.time is None:
        reasons.append("missing_edge")
    if block is None or block.time is None:
        reasons.append("missing_block")

    if movement == "arrival":
        aldt, runway_exit, aibt = wheel, edge, block
        aobt = runway_entry = atot = None
        ordered_events: tuple[tuple[str, datetime | None], ...] = (
            ("aldt", aldt.time if aldt is not None else None),
            ("exit", runway_exit.time if runway_exit is not None else None),
            ("aibt", aibt.time if aibt is not None else None),
        )
    else:
        aldt = runway_exit = aibt = None
        aobt, runway_entry, atot = block, edge, wheel
        ordered_events = (
            ("aobt", aobt.time if aobt is not None else None),
            ("entry", runway_entry.time if runway_entry is not None else None),
            ("atot", atot.time if atot is not None else None),
        )

    inverted = False
    equal_found = False
    for idx in range(len(ordered_events)):
        name_a, time_a = ordered_events[idx]
        if time_a is None:
            continue
        for jdx in range(idx + 1, len(ordered_events)):
            name_b, time_b = ordered_events[jdx]
            if time_b is None:
                continue
            if time_b < time_a:
                inverted = True
                reasons.append(f"{name_a}_after_{name_b}")
            elif time_b == time_a:
                equal_found = True
                reasons.append(f"{name_a}_equals_{name_b}")

    if inverted:
        reasons.append("time_inversion")
    if equal_found:
        reasons.append("equal_event_times")

    if inverted:
        return SurfaceTimes(
            movement=movement,
            aldt=aldt,
            runway_exit=runway_exit,
            aibt=aibt,
            aobt=aobt,
            runway_entry=runway_entry,
            atot=atot,
            runway_occupancy_s=None,
            taxi_in_s=None,
            taxi_out_s=None,
            surface_taxi_s=None,
            reasons=_dedupe_reasons(reasons),
        )

    if movement == "arrival":
        t_aldt = aldt.time if aldt is not None else None
        t_exit = runway_exit.time if runway_exit is not None else None
        t_aibt = aibt.time if aibt is not None else None
        runway_occupancy_s = _pair_seconds(t_aldt, t_exit)
        taxi_in_s = _pair_seconds(t_aldt, t_aibt)
        taxi_out_s = None
        surface_taxi_s = _pair_seconds(t_exit, t_aibt)
    else:
        t_aobt = aobt.time if aobt is not None else None
        t_entry = runway_entry.time if runway_entry is not None else None
        t_atot = atot.time if atot is not None else None
        runway_occupancy_s = _pair_seconds(t_entry, t_atot)
        taxi_in_s = None
        taxi_out_s = _pair_seconds(t_aobt, t_atot)
        surface_taxi_s = _pair_seconds(t_aobt, t_entry)

    return SurfaceTimes(
        movement=movement,
        aldt=aldt,
        runway_exit=runway_exit,
        aibt=aibt,
        aobt=aobt,
        runway_entry=runway_entry,
        atot=atot,
        runway_occupancy_s=runway_occupancy_s,
        taxi_in_s=taxi_in_s,
        taxi_out_s=taxi_out_s,
        surface_taxi_s=surface_taxi_s,
        reasons=_dedupe_reasons(reasons),
    )
