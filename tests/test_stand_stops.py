from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast

import pytest

from adsb_processing.flight.turnaround.stops import (
    StopCluster,
    StopConfig,
    StopPoint,
    find_stop_clusters,
)

BASE_UTC = datetime(2024, 7, 1, 8, 0, 0, tzinfo=UTC)
CST = timezone(timedelta(hours=8))


def _pt(
    seconds: float,
    x_m: float,
    y_m: float = 0.0,
    speed_kt: float | None = 0.0,
    *,
    tz: timezone = UTC,
) -> StopPoint:
    ts = (BASE_UTC + timedelta(seconds=seconds)).astimezone(tz)
    return StopPoint(timestamp=ts, x_m=x_m, y_m=y_m, speed_kt=speed_kt)


def _utc(seconds: float) -> datetime:
    return BASE_UTC + timedelta(seconds=seconds)


def test_empty_and_single_point():
    assert find_stop_clusters([], "arrival") == ()
    assert find_stop_clusters((), "departure") == ()
    assert find_stop_clusters([_pt(0, 10.0, 20.0, 0.0)], "arrival") == ()
    assert find_stop_clusters([_pt(0, 10.0, 20.0, 0.0)], "departure") == ()


def test_arrival_and_departure_transition_asymmetry():
    # Moving -> 3 stationary points (with repeated position) -> moving
    points = [
        _pt(0, 0.0, 0.0, 12.0),
        _pt(10, 50.0, 0.0, 2.0),
        _pt(20, 50.0, 0.0, 0.0),
        _pt(30, 50.0, 0.0, 0.0),
        _pt(40, 80.0, 0.0, 6.0),
    ]
    snapshot = list(points)

    arr = find_stop_clusters(points, "arrival")
    assert arr == (
        StopCluster(
            start=_utc(10),
            end=_utc(30),
            x_m=50.0,
            y_m=0.0,
            point_count=3,
            zero_count=2,
            transition=_utc(10),
        ),
    )

    dep = find_stop_clusters(points, "departure")
    assert dep == (
        StopCluster(
            start=_utc(10),
            end=_utc(30),
            x_m=50.0,
            y_m=0.0,
            point_count=3,
            zero_count=2,
            transition=_utc(40),
        ),
    )
    assert points == snapshot


def test_transition_none_when_no_adjacent_motion_evidence():
    stopped_only = [_pt(10, 0.0, 0.0, 0.0), _pt(20, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(stopped_only, "arrival")[0].transition is None
    assert find_stop_clusters(stopped_only, "departure")[0].transition is None

    # Arrival with only trailing motion (no preceding motion) -> transition is None
    trailing_motion = [_pt(10, 0.0, 0.0, 0.0), _pt(20, 0.0, 0.0, 0.0), _pt(30, 30.0, 0.0, 8.0)]
    assert find_stop_clusters(trailing_motion, "arrival")[0].transition is None
    assert find_stop_clusters(trailing_motion, "departure")[0].transition == _utc(30)

    # Departure with only preceding motion (no trailing motion) -> transition is None
    preceding_motion = [_pt(0, -30.0, 0.0, 8.0), _pt(10, 0.0, 0.0, 0.0), _pt(20, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(preceding_motion, "arrival")[0].transition == _utc(10)
    assert find_stop_clusters(preceding_motion, "departure")[0].transition is None


def test_speed_gap_and_radius_exact_boundaries():
    # Exact max_speed_kt=2.0 and exact max_gap_s=75.0 included
    pts = [
        _pt(0, -10.0, 0.0, 2.01),
        _pt(75, 0.0, 0.0, 2.0),
        _pt(150, 0.0, 0.0, 0.0),
        _pt(225, 10.0, 0.0, 2.01),
    ]
    arr = find_stop_clusters(pts, "arrival")
    assert len(arr) == 1
    assert arr[0].point_count == 2
    assert arr[0].zero_count == 1
    assert arr[0].transition == _utc(75)

    dep = find_stop_clusters(pts, "departure")
    assert len(dep) == 1
    assert dep[0].transition == _utc(225)

    # Exact max_radius_m=20.0 around median (0, 0): (-20, 0), (0, 0), (20, 0)
    radius_ok = [
        _pt(0, -20.0, 0.0, 0.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(20, 20.0, 0.0, 0.0),
    ]
    res_ok = find_stop_clusters(radius_ok, "arrival")
    assert len(res_ok) == 1
    assert (res_ok[0].x_m, res_ok[0].y_m) == (0.0, 0.0)
    assert res_ok[0].point_count == 3

    # Exceeding radius (20.1 m from median) splits before the third point
    radius_split = [
        _pt(0, -20.1, 0.0, 0.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(20, 20.1, 0.0, 0.0),
    ]
    res_split = find_stop_clusters(radius_split, "arrival")
    assert len(res_split) == 1
    assert res_split[0].end == _utc(10)
    assert res_split[0].point_count == 2


def test_long_gap_breaks_cluster_and_blocks_transition():
    # 76 s gap > 75 s default max_gap_s
    points = [
        _pt(0, -20.0, 0.0, 10.0),
        _pt(76, 0.0, 0.0, 0.0),
        _pt(86, 0.0, 0.0, 0.0),
        _pt(162, 0.0, 0.0, 0.0),
        _pt(172, 0.0, 0.0, 0.0),
        _pt(248, 20.0, 0.0, 10.0),
    ]
    arr = find_stop_clusters(points, "arrival")
    assert len(arr) == 2
    assert (arr[0].start, arr[0].end, arr[0].transition) == (_utc(76), _utc(86), None)
    assert (arr[1].start, arr[1].end, arr[1].transition) == (_utc(162), _utc(172), None)

    dep = find_stop_clusters(points, "departure")
    assert len(dep) == 2
    assert dep[0].transition is None
    assert dep[1].transition is None

    # Custom transition_max_gap_s=90 allows transition across 76 s while keeping 75 s cluster split
    cfg = StopConfig(max_gap_s=75.0, transition_max_gap_s=90.0)
    assert find_stop_clusters(points, "arrival", cfg)[0].transition == _utc(76)
    assert find_stop_clusters(points, "departure", cfg)[1].transition == _utc(248)


def test_robust_median_center_resists_outlier_jitter():
    # Four points at (100, 200) and one jitter point at (118, 200) within 20 m radius
    points = [
        _pt(0, 100.0, 200.0, 0.0),
        _pt(10, 100.0, 200.0, 0.0),
        _pt(20, 118.0, 200.0, 1.0),
        _pt(30, 100.0, 200.0, 0.0),
        _pt(40, 100.0, 200.0, 0.0),
    ]
    clusters = find_stop_clusters(points, "arrival")
    assert len(clusters) == 1
    assert clusters[0].x_m == 100.0
    assert clusters[0].y_m == 200.0
    assert clusters[0].point_count == 5
    assert clusters[0].zero_count == 4


def test_duplicate_timestamps_do_not_form_or_bridge_clusters():
    # Two points at the same timestamp -> 0 clusters
    same_ts = [_pt(10, 0.0, 0.0, 0.0), _pt(10, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(same_ts, "arrival") == ()

    # Duplicate timestamp in the middle splits instead of bridging
    mid_dup = [
        _pt(0, 0.0, 0.0, 0.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(20, 0.0, 0.0, 0.0),
    ]
    clusters = find_stop_clusters(mid_dup, "arrival")
    assert len(clusters) == 2
    assert (clusters[0].start, clusters[0].end) == (_utc(0), _utc(10))
    assert (clusters[1].start, clusters[1].end) == (_utc(10), _utc(20))

    # Simultaneous moving & stopped timestamp cannot produce arrival transition
    sim_trans = [_pt(10, -5.0, 0.0, 10.0), _pt(10, 0.0, 0.0, 0.0), _pt(20, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(sim_trans, "arrival")[0].transition is None


def test_time_reversal_breaks_cluster_and_blocks_transition():
    # Out-of-order pair forms no cluster
    reversed_only = [_pt(20, 0.0, 0.0, 0.0), _pt(10, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(reversed_only, "arrival") == ()

    # Reversal in the middle splits without bridging
    mid_reversal = [
        _pt(0, 0.0, 0.0, 0.0),
        _pt(20, 0.0, 0.0, 0.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(30, 0.0, 0.0, 0.0),
    ]
    clusters = find_stop_clusters(mid_reversal, "arrival")
    assert len(clusters) == 2
    assert (clusters[0].start, clusters[0].end) == (_utc(0), _utc(20))
    assert (clusters[1].start, clusters[1].end) == (_utc(10), _utc(30))

    # Reversed moving point cannot confirm transition
    rev_arr = [_pt(20, -10.0, 0.0, 10.0), _pt(10, 0.0, 0.0, 0.0), _pt(20, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(rev_arr, "arrival")[0].transition is None

    rev_dep = [_pt(10, 0.0, 0.0, 0.0), _pt(20, 0.0, 0.0, 0.0), _pt(15, 10.0, 0.0, 10.0)]
    assert find_stop_clusters(rev_dep, "departure")[0].transition is None


def test_missing_speed_breaks_cluster_and_blocks_transition():
    points = [
        _pt(0, -10.0, 0.0, 8.0),
        _pt(5, -5.0, 0.0, None),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(20, 0.0, 0.0, 0.0),
        _pt(25, 0.0, 0.0, None),
        _pt(30, 0.0, 0.0, 0.0),
        _pt(40, 0.0, 0.0, 0.0),
        _pt(45, 5.0, 0.0, None),
        _pt(50, 20.0, 0.0, 8.0),
    ]
    arr = find_stop_clusters(points, "arrival")
    assert len(arr) == 2
    assert all(cluster.transition is None for cluster in arr)

    dep = find_stop_clusters(points, "departure")
    assert len(dep) == 2
    assert all(cluster.transition is None for cluster in dep)


def test_kinematic_jump_blocks_clustering_and_transition():
    # Transition boundary: 1 s step of 86 m > 40*1 + 45 = 85 m -> rejected; 85 m -> accepted
    jump_arr = [_pt(0, -86.0, 0.0, 10.0), _pt(1, 0.0, 0.0, 0.0), _pt(11, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(jump_arr, "arrival")[0].transition is None

    ok_arr = [_pt(0, -85.0, 0.0, 10.0), _pt(1, 0.0, 0.0, 0.0), _pt(11, 0.0, 0.0, 0.0)]
    assert find_stop_clusters(ok_arr, "arrival")[0].transition == _utc(1)

    # Intra-cluster jump even when max_radius_m is relaxed
    wide_cfg = StopConfig(max_radius_m=500.0)
    jump_inside = [
        _pt(0, 0.0, 0.0, 0.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(11, 100.0, 0.0, 0.0),  # 100 m in 1 s > 85 m
        _pt(21, 100.0, 0.0, 0.0),
    ]
    clusters = find_stop_clusters(jump_inside, "arrival", wide_cfg)
    assert len(clusters) == 2
    assert clusters[0].x_m == 0.0
    assert clusters[1].x_m == 100.0


def test_mixed_timezones_normalize_to_utc():
    points = [
        _pt(0, -30.0, 0.0, 10.0, tz=CST),
        _pt(15, 0.0, 0.0, 1.0, tz=UTC),
        _pt(30, 0.0, 0.0, 0.0, tz=CST),
        _pt(45, 30.0, 0.0, 9.0, tz=UTC),
    ]
    arr = find_stop_clusters(points, "arrival")
    assert len(arr) == 1
    assert arr[0].start == _utc(15) and arr[0].start.tzinfo == UTC
    assert arr[0].end == _utc(30) and arr[0].end.tzinfo == UTC
    assert arr[0].transition is not None
    assert arr[0].transition == _utc(15) and arr[0].transition.tzinfo == UTC

    dep = find_stop_clusters(points, "departure")
    assert len(dep) == 1
    assert dep[0].transition is not None
    assert dep[0].transition == _utc(45) and dep[0].transition.tzinfo == UTC


def test_multiple_stops_and_slow_creep_splitting():
    # Taxiway hold at (0, 0) -> taxiing -> stand stop at (300, 0)
    points = [
        _pt(0, -50.0, 0.0, 12.0),
        _pt(10, 0.0, 0.0, 0.0),
        _pt(25, 1.0, 0.0, 0.0),
        _pt(40, 60.0, 0.0, 10.0),
        _pt(70, 260.0, 0.0, 9.0),
        _pt(85, 300.0, 0.0, 1.5),
        _pt(100, 300.0, 0.0, 0.0),
        _pt(115, 300.0, 0.0, 0.0),
    ]
    arr = find_stop_clusters(points, "arrival")
    assert len(arr) == 2
    assert (arr[0].x_m, arr[0].transition) == (0.5, _utc(10))
    assert (arr[1].x_m, arr[1].transition) == (300.0, _utc(85))

    # Slow creep at 1.5 kt covering 60 m in 10 m steps must split to enforce max_radius_m=20
    creep = [_pt(i * 10, i * 10.0, 0.0, 1.5) for i in range(7)]
    creep_clusters = find_stop_clusters(creep, "arrival")
    assert len(creep_clusters) == 2
    assert creep_clusters[0].point_count == 5  # x = 0..40, median 20, radius 20
    assert creep_clusters[1].point_count == 2  # x = 50..60, median 55, radius 5
    # Split between slow points has no moving point in between -> transition is None
    assert creep_clusters[1].transition is None


def test_custom_min_distinct_timestamps():
    points = [_pt(0, 0.0, 0.0, 0.0), _pt(10, 0.0, 0.0, 0.0)]
    assert len(find_stop_clusters(points, "arrival", StopConfig(min_distinct_timestamps=2))) == 1
    assert find_stop_clusters(points, "arrival", StopConfig(min_distinct_timestamps=3)) == ()


def test_invalid_inputs_and_config_raise_value_error():
    with pytest.raises(ValueError, match="timezone"):
        StopPoint(datetime(2024, 7, 1, 8, 0, 0), 0.0, 0.0, 0.0)
    for bad_xy in [(float("nan"), 0.0), (0.0, float("inf")), (True, 0.0)]:
        with pytest.raises(ValueError, match="finite"):
            StopPoint(BASE_UTC, cast(Any, bad_xy[0]), cast(Any, bad_xy[1]), 0.0)
    for bad_spd in [-0.1, float("nan"), float("inf"), True]:
        with pytest.raises(ValueError, match="speed_kt"):
            StopPoint(BASE_UTC, 0.0, 0.0, cast(Any, bad_spd))

    with pytest.raises(ValueError):
        StopConfig(max_speed_kt=-1.0)
    with pytest.raises(ValueError):
        StopConfig(max_speed_kt=2.0, zero_speed_kt=2.5)
    with pytest.raises(ValueError):
        StopConfig(max_gap_s=0.0)
    with pytest.raises(ValueError):
        StopConfig(max_radius_m=-1.0)
    with pytest.raises(ValueError):
        StopConfig(min_distinct_timestamps=0)
    with pytest.raises(ValueError):
        StopConfig(min_distinct_timestamps=cast(Any, True))
    with pytest.raises(ValueError):
        StopConfig(jump_speed_limit_mps=0.0)
    with pytest.raises(ValueError):
        StopConfig(jump_margin_m=-1.0)
    with pytest.raises(ValueError):
        StopConfig(transition_max_gap_s=0.0)

    with pytest.raises(ValueError, match="movement"):
        find_stop_clusters([], cast(Any, "taxi"))
    with pytest.raises(ValueError, match="StopConfig"):
        find_stop_clusters([], "arrival", cast(Any, object()))
