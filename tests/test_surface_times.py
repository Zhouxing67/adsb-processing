"""Synthetic unit tests for Phase 2B block-time estimation and event assembly."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast

import pytest

from adsb_processing.flight.timing.runway import EventEstimate
from adsb_processing.flight.timing.surface import BlockConfig, assemble_times, estimate_block
from adsb_processing.flight.turnaround.stops import StopCluster

BASE_UTC = datetime(2024, 7, 1, 23, 55, 0, tzinfo=UTC)  # Crosses midnight
CST = timezone(timedelta(hours=8))


def _ts(seconds: float, *, tz: timezone = UTC) -> datetime:
    return (BASE_UTC + timedelta(seconds=seconds)).astimezone(tz)


def _est(
    seconds: float | None,
    *,
    method: str = "test",
    source: str = "track_observed",
) -> EventEstimate:
    if seconds is None:
        return EventEstimate(None, "missing", "missing", None, None, None, ("missing_test",))
    t = _ts(seconds)
    return EventEstimate(t, method, source, "medium", t, t)


def _arrival_cluster(
    start_s: float = 100.0,
    end_s: float = 120.0,
    *,
    point_count: int = 3,
    zero_count: int = 2,
    transition_s: float | None = 100.0,
    tz: timezone = UTC,
) -> StopCluster:
    return StopCluster(
        start=_ts(start_s, tz=tz),
        end=_ts(end_s, tz=tz),
        x_m=10.0,
        y_m=20.0,
        point_count=point_count,
        zero_count=zero_count,
        transition=_ts(transition_s, tz=tz) if transition_s is not None else None,
    )


def _departure_cluster(
    start_s: float = 100.0,
    end_s: float = 120.0,
    *,
    point_count: int = 3,
    zero_count: int = 2,
    transition_s: float | None = 130.0,
    tz: timezone = UTC,
) -> StopCluster:
    return StopCluster(
        start=_ts(start_s, tz=tz),
        end=_ts(end_s, tz=tz),
        x_m=10.0,
        y_m=20.0,
        point_count=point_count,
        zero_count=zero_count,
        transition=_ts(transition_s, tz=tz) if transition_s is not None else None,
    )


def test_arrival_zero_speed_vs_low_speed_proxy_and_bracket_asymmetry() -> None:
    # Arrival with explicit zero_time (slow first at t=100, zero speed at t=108).
    arr_cluster = _arrival_cluster(100.0, 120.0, zero_count=2, transition_s=100.0, tz=CST)
    arr_zero = estimate_block(
        arr_cluster,
        movement="arrival",
        adjacent_move_time=_ts(90.0, tz=UTC),
        near_stand=True,
        zero_time=_ts(108.0, tz=CST),
    )
    assert arr_zero.method == "zero_speed_transition"
    assert arr_zero.source == "track_observed"
    assert arr_zero.confidence == "medium"
    assert arr_zero.time is not None
    assert arr_zero.time == _ts(108.0) and arr_zero.time.tzinfo == UTC
    assert arr_zero.lower == _ts(90.0)
    assert arr_zero.upper == _ts(108.0)
    assert arr_zero.reasons == ("observation_bracket",)

    # Arrival WITHOUT zero_time even though zero_count > 0: MUST NOT fabricate zero_time.
    arr_proxy = estimate_block(
        arr_cluster,
        movement="arrival",
        adjacent_move_time=_ts(90.0),
        near_stand=True,
        zero_time=None,
    )
    assert arr_proxy.method == "low_speed_proxy"
    assert arr_proxy.confidence == "low"
    assert arr_proxy.time == _ts(100.0)
    assert arr_proxy.lower == _ts(90.0)
    assert arr_proxy.upper == _ts(100.0)
    assert "low_speed_proxy" in arr_proxy.reasons
    assert "zero_time_unavailable" in arr_proxy.reasons

    # Departure uses first moving point after cluster.end; bracket is [cluster.end, move_time].
    dep_cluster = _departure_cluster(100.0, 120.0, transition_s=135.0, tz=CST)
    dep = estimate_block(
        dep_cluster,
        movement="departure",
        adjacent_move_time=_ts(135.0, tz=UTC),
        near_stand=True,
    )
    assert dep.method == "stop_departure_transition"
    assert dep.source == "track_observed"
    assert dep.confidence == "medium"
    assert dep.time is not None
    assert dep.time == _ts(135.0) and dep.time.tzinfo == UTC
    assert dep.lower == _ts(120.0)
    assert dep.upper == _ts(135.0)
    assert dep.reasons == ("observation_bracket",)


def test_block_threshold_boundaries_and_rejections() -> None:
    # Exact cluster span 5 s and transition gap 1 s / 90 s accepted.
    assert (
        estimate_block(
            _arrival_cluster(100.0, 105.0, transition_s=100.0),
            movement="arrival",
            adjacent_move_time=_ts(99.0),
            near_stand=True,
            zero_time=_ts(100.0),
        ).time
        == _ts(100.0)
    )
    assert (
        estimate_block(
            _arrival_cluster(100.0, 105.0, transition_s=100.0),
            movement="arrival",
            adjacent_move_time=_ts(10.0),
            near_stand=True,
            zero_time=_ts(100.0),
        ).time
        == _ts(100.0)
    )

    # Gap 0.9 s and 90.1 s rejected.
    too_close = estimate_block(
        _arrival_cluster(100.0, 105.0, transition_s=100.0),
        movement="arrival",
        adjacent_move_time=_ts(99.1),
        near_stand=True,
        zero_time=_ts(100.0),
    )
    assert too_close.time is None
    assert "transition_gap_out_of_range" in too_close.reasons

    too_far = estimate_block(
        _departure_cluster(100.0, 105.0, transition_s=195.1),
        movement="departure",
        adjacent_move_time=_ts(195.1),
        near_stand=True,
    )
    assert too_far.time is None
    assert "transition_gap_out_of_range" in too_far.reasons

    # None cluster, not near stand, < 2 points, span < 5 s, transition mismatch, bad zero_time.
    assert estimate_block(
        None, movement="arrival", adjacent_move_time=_ts(90.0), near_stand=True
    ).reasons == ("missing_stop_cluster",)

    not_near = estimate_block(
        _arrival_cluster(100.0, 110.0, point_count=1, zero_count=0, transition_s=100.0),
        movement="arrival",
        adjacent_move_time=_ts(95.0),
        near_stand=False,
        zero_time=_ts(120.0),  # outside cluster AND zero_count == 0
    )
    assert not_near.time is None
    assert set(not_near.reasons) >= {
        "not_near_stand",
        "insufficient_cluster_points",
        "zero_time_outside_cluster",
        "zero_time_without_zero_count",
    }

    short_span = estimate_block(
        _arrival_cluster(100.0, 104.9, transition_s=100.0),
        movement="arrival",
        adjacent_move_time=_ts(95.0),
        near_stand=True,
    )
    assert short_span.time is None
    assert "cluster_span_too_short" in short_span.reasons

    mismatch = estimate_block(
        _departure_cluster(100.0, 110.0, transition_s=120.0),
        movement="departure",
        adjacent_move_time=_ts(125.0),
        near_stand=True,
    )
    assert mismatch.time is None
    assert "transition_mismatch" in mismatch.reasons


def test_assemble_times_arrival_and_departure_cross_midnight() -> None:
    # Arrival crosses midnight: BASE_UTC = 23:55:00
    # ALDT = +120s (23:57:00), exit = +180s (23:58:00), AIBT = +600s (00:05:00 next day)
    arr = assemble_times(
        movement="arrival",
        wheel=_est(120.0, method="arrival_braking_fit"),
        edge=_est(180.0, method="crossing"),
        block=_est(600.0, method="zero_speed_transition"),
    )
    assert arr.aldt is not None and arr.runway_exit is not None and arr.aibt is not None
    assert arr.aobt is None and arr.runway_entry is None and arr.atot is None
    assert arr.runway_occupancy_s == 60.0
    assert arr.taxi_in_s == 480.0
    assert arr.taxi_out_s is None
    assert arr.surface_taxi_s == 420.0
    assert arr.reasons == ()

    # Departure crosses midnight:
    # AOBT = +100s, entry = +700s, ATOT = +820s
    dep = assemble_times(
        movement="departure",
        wheel=_est(820.0, method="departure_roll_climb"),
        edge=_est(700.0, method="crossing"),
        block=_est(100.0, method="stop_departure_transition"),
    )
    assert dep.aldt is None and dep.runway_exit is None and dep.aibt is None
    assert dep.aobt is not None and dep.runway_entry is not None and dep.atot is not None
    assert dep.runway_occupancy_s == 120.0
    assert dep.taxi_in_s is None
    assert dep.taxi_out_s == 720.0
    assert dep.surface_taxi_s == 600.0
    assert dep.reasons == ()


def test_assemble_times_partial_missing_equality_and_inversion() -> None:
    # Missing middle edge still computes taxi_in_s cleanly.
    partial_ok = assemble_times(
        movement="arrival",
        wheel=_est(100.0),
        edge=_est(None),
        block=_est(500.0),
    )
    assert partial_ok.runway_occupancy_s is None
    assert partial_ok.surface_taxi_s is None
    assert partial_ok.taxi_in_s == 400.0
    assert "missing_edge" in partial_ok.reasons

    # Missing middle edge with inversion (ALDT > AIBT) MUST be caught and clear all durations.
    wheel_late = _est(500.0)
    block_early = _est(100.0)
    partial_inv = assemble_times(
        movement="arrival",
        wheel=wheel_late,
        edge=None,
        block=block_early,
    )
    assert partial_inv.aldt is wheel_late
    assert partial_inv.aibt is block_early
    assert partial_inv.runway_occupancy_s is None
    assert partial_inv.taxi_in_s is None
    assert partial_inv.surface_taxi_s is None
    assert "aldt_after_aibt" in partial_inv.reasons
    assert "time_inversion" in partial_inv.reasons

    # Equal event times are retained and flagged (non-decreasing allowed).
    equal = assemble_times(
        movement="departure",
        wheel=_est(300.0),
        edge=_est(200.0),
        block=_est(200.0),
    )
    assert equal.runway_occupancy_s == 100.0
    assert equal.taxi_out_s == 100.0
    assert equal.surface_taxi_s == 0.0
    assert "aobt_equals_entry" in equal.reasons
    assert "equal_event_times" in equal.reasons

    # Full inversion preserves original estimates verbatim and sets ALL durations to None.
    w_est = _est(100.0)
    e_est = _est(200.0)
    b_est = _est(150.0)  # AIBT < exit, even though exit > ALDT
    inv = assemble_times(movement="arrival", wheel=w_est, edge=e_est, block=b_est)
    assert inv.aldt is w_est
    assert inv.runway_exit is e_est
    assert inv.aibt is b_est
    assert inv.runway_occupancy_s is None
    assert inv.taxi_in_s is None
    assert inv.taxi_out_s is None
    assert inv.surface_taxi_s is None
    assert "exit_after_aibt" in inv.reasons
    assert "time_inversion" in inv.reasons


def test_invalid_block_config_and_arguments() -> None:
    with pytest.raises(ValueError):
        BlockConfig(min_point_count=0)
    with pytest.raises(ValueError):
        BlockConfig(min_cluster_span_s=-1.0)
    with pytest.raises(ValueError):
        BlockConfig(min_transition_gap_s=100.0, max_transition_gap_s=90.0)

    with pytest.raises(ValueError, match="near_stand"):
        estimate_block(
            None,
            movement="arrival",
            adjacent_move_time=None,
            near_stand=cast(Any, "yes"),
        )
    with pytest.raises(ValueError, match="timezone"):
        estimate_block(
            None,
            movement="arrival",
            adjacent_move_time=datetime(2024, 7, 1, 0, 0, 0),
            near_stand=True,
        )
    with pytest.raises(ValueError, match="movement"):
        assemble_times(movement=cast(Any, "taxi"), wheel=None, edge=None, block=None)
