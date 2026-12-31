"""Synthetic unit tests with hand-calculated expectations for Phase 2B runway times."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from math import sqrt
from typing import Any, cast

import pytest

from adsb_processing.flight.timing.runway import (
    KMH_TO_MPS,
    KNOT_TO_MPS,
    EdgeConfig,
    EventEstimate,
    RunwayTimePoint,
    WheelConfig,
    estimate_edge,
    estimate_wheel,
)

BASE_UTC = datetime(2024, 7, 1, 23, 59, 30, tzinfo=UTC)  # Crosses midnight naturally
CST = timezone(timedelta(hours=8))
MPS_TO_KT = 1.0 / KNOT_TO_MPS
MPS_TO_KMH = 1.0 / KMH_TO_MPS


def _ts(seconds: float, *, tz: timezone = UTC) -> datetime:
    return (BASE_UTC + timedelta(seconds=seconds)).astimezone(tz)


def _pt(
    seconds: float,
    along_m: float,
    lateral_m: float = 0.0,
    altitude_m: float | None = 0.0,
    speed_mps: float | None = None,
    *,
    speed_kt: float | None = None,
    tz: timezone = UTC,
) -> RunwayTimePoint:
    if speed_kt is None and speed_mps is not None:
        speed_kt = speed_mps * MPS_TO_KT
    return RunwayTimePoint(
        timestamp=_ts(seconds, tz=tz),
        along_m=along_m,
        lateral_m=lateral_m,
        altitude_m=altitude_m,
        speed_kt=speed_kt,
    )


def _seconds_from_base(dt: datetime | None) -> float:
    assert dt is not None
    assert dt.tzinfo == UTC
    return (dt - BASE_UTC).total_seconds()


def test_unit_conversion_constants_and_speed_threshold() -> None:
    assert KNOT_TO_MPS == pytest.approx(1852.0 / 3600.0, abs=1e-12)
    assert KMH_TO_MPS == pytest.approx(1.0 / 3.6, abs=1e-12)

    # 167 km/h = 46.3888... m/s = 90.173... kt.
    # Point at 90.1 kt (below 167 km/h) must NOT qualify as primary high approach speed.
    # Point at 90.3 kt (above 167 km/h) DOES qualify.
    pts_below = [
        _pt(0, -700.0, 0.0, 35.0, speed_kt=90.1),
        _pt(10, -236.0, 0.0, 12.0, speed_kt=90.1),
    ]
    res_below = estimate_wheel(
        pts_below,
        movement="arrival",
        event_hint=_ts(15),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert res_below.time is None
    assert "no_approach_points" in res_below.reasons

    pts_above = [
        _pt(0, -700.0, 0.0, None, speed_kt=90.3),
        _pt(10, -235.0, 0.0, None, speed_kt=90.3),
    ]
    res_above = estimate_wheel(
        pts_above,
        movement="arrival",
        event_hint=_ts(15),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert res_above.time is not None
    assert res_above.method == "arrival_approach"
    assert "missing_field_elevation" in res_above.reasons


def test_aldt_approach_level_roll_and_braking_fit_hand_calculated() -> None:
    # Constant speed v = 70 m/s, threshold crossing at t = 10 s (along = 0 at t = 10):
    # - t=0, along=-700 m
    # - t=10, along=0 m
    # Approach only (no altitude baseline -> disables descent & near_roll checks):
    # land = 450 m prior -> ALDT = 10 + 450 / 70 = 16.428571... s, low confidence, width=9.
    approach_pts = [
        _pt(0, -700.0, 0.0, 54.4, speed_mps=70.0),
        _pt(10, 0.0, 0.0, 18.0, speed_mps=70.0),
    ]
    snapshot = list(approach_pts)
    est_no_elev = estimate_wheel(
        approach_pts,
        movement="arrival",
        event_hint=_ts(20),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert approach_pts == snapshot
    expected_approach_s = 10.0 + 450.0 / 70.0
    assert est_no_elev.method == "arrival_approach"
    assert est_no_elev.source == "track_fit"
    assert est_no_elev.confidence == "low"
    assert _seconds_from_base(est_no_elev.time) == pytest.approx(expected_approach_s, abs=1e-4)
    assert _seconds_from_base(est_no_elev.lower) == pytest.approx(
        expected_approach_s - 9.0, abs=1e-4
    )
    assert _seconds_from_base(est_no_elev.upper) == pytest.approx(
        expected_approach_s + 9.0, abs=1e-4
    )
    assert "fit_uncertainty" in est_no_elev.reasons
    assert "missing_field_elevation" in est_no_elev.reasons

    # Add field_elevation_m = 30 m and a near-ground roll point at t=17 s, along=490 m, alt=30 m.
    # For descent points: alt - h0 + 0.052*along = 18.0 exact -> tangent = along + (alt - h0)/0.052
    #   at along = -700: alt = 30 + 18 + 36.4 = 84.4 -> tangent = -700 + 54.4/0.052 = 346.1538...
    #   at along = 0:    alt = 30 + 18 = 48.0        -> tangent = 0 + 18/0.052 = 346.1538...
    #   tangent + 115 = 461.153846... (within [190, 770])
    #   land = 0.55 * 450 + 0.45 * 461.153846... = 455.019231...
    #   ALDT = 10 + 455.019231 / 70 = 16.500275... s
    tangent = 18.0 / 0.052
    expected_land_descent = 0.55 * 450.0 + 0.45 * (tangent + 115.0)
    expected_level_s = 10.0 + expected_land_descent / 70.0
    level_pts = [
        _pt(0, -700.0, 0.0, 30.0 + 18.0 + 0.052 * 700.0, speed_mps=70.0, tz=CST),
        _pt(10, 0.0, 0.0, 30.0 + 18.0, speed_mps=70.0, tz=UTC),
        _pt(17, 490.0, 0.0, 30.0, speed_mps=65.0, tz=CST),
    ]
    est_level = estimate_wheel(
        level_pts,
        movement="arrival",
        event_hint=_ts(100),  # far from result; hint never returned as event
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_level.method == "arrival_level_roll"
    assert est_level.confidence == "medium"
    assert _seconds_from_base(est_level.time) == pytest.approx(expected_level_s, abs=1e-4)
    assert _seconds_from_base(est_level.lower) == pytest.approx(expected_level_s - 6.0, abs=1e-4)
    assert _seconds_from_base(est_level.upper) == pytest.approx(expected_level_s + 6.0, abs=1e-4)

    # Add braking rollout point at t=30 s (dt=20 s from t0=10):
    # Suppose constant decel a = 2.0 m/s^2 for brake=10 s starting at onset=700 m (t=20 s):
    #   loss = 20 m/s -> speed = 50 m/s; along = 700 + 70*10 - 0.5*2*100 = 1300 m.
    #   Check formula: brake = 2*(70*20 - 1300)/20 = 10 s; loss/brake = 2.0 m/s^2; onset = 700 m.
    #   land = 0.65 * expected_land_descent + 0.35 * (700 - 110) = 0.65*455.019231 + 0.35*590
    expected_land_brake = 0.65 * expected_land_descent + 0.35 * (700.0 - 110.0)
    expected_brake_s = 10.0 + expected_land_brake / 70.0
    brake_pts = [*level_pts, _pt(30, 1300.0, 0.0, 30.0, speed_mps=50.0)]
    est_brake = estimate_wheel(
        brake_pts,
        movement="arrival",
        event_hint=_ts(100),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_brake.method == "arrival_braking_fit"
    assert est_brake.confidence == "medium"
    assert _seconds_from_base(est_brake.time) == pytest.approx(expected_brake_s, abs=1e-4)


def test_aldt_rejects_single_unconnected_approach_point() -> None:
    single = [_pt(10, -200.0, 0.0, 50.0, speed_mps=70.0)]
    est = estimate_wheel(
        single,
        movement="arrival",
        event_hint=_ts(15),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est.time is None
    assert est.method == "missing"
    assert "insufficient_points" in est.reasons

    unconnected = [
        _pt(0, -1000.0, 0.0, 90.0, speed_mps=70.0),
        _pt(2, -1000.0, 0.0, 90.0, speed_mps=70.0),  # 0 m/s rate -> unconnected
    ]
    est2 = estimate_wheel(
        unconnected,
        movement="arrival",
        event_hint=_ts(15),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est2.time is None
    assert "unconnected_approach" in est2.reasons


def test_atot_roll_climb_climb_and_single_climb_hand_calculated() -> None:
    # field_elevation_m = 30.0 -> ground baseline with no flats = 38.0 m.
    # Provide one flat roll point at alt = 38.0 m so ground == 38.0 m exactly.
    # Roll point:   t=10, along=1100, alt=38, speed=60 m/s
    # Airborne 1:   t=20, along=1800, alt=98 (agl=60), speed=70 m/s
    # Airborne 2:   t=30, along=2600, alt=198 (agl=160), speed=80 m/s
    # Mode 0 slope: (198 - 98) / (30 - 20) = 10.0 m/s
    # back = 60 / 10 + 1.5 = 7.5 s -> ATOT = 20 - 7.5 = 12.5 s
    # pos = 1100 + (1800 - 1100) * (12.5 - 10) / 10 = 1275 m (in [710, 3170])
    # close = True (roll gap 10 <= 24, back 7.5 <= 16) -> departure_roll_climb, medium, width=6.
    pts_roll = [
        _pt(10, 1100.0, 0.0, 38.0, speed_mps=60.0),
        _pt(20, 1800.0, 0.0, 98.0, speed_mps=70.0),
        _pt(30, 2600.0, 0.0, 198.0, speed_mps=80.0),
    ]
    est_roll = estimate_wheel(
        pts_roll,
        movement="departure",
        event_hint=_ts(0),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_roll.method == "departure_roll_climb"
    assert est_roll.source == "track_fit"
    assert est_roll.confidence == "medium"
    assert _seconds_from_base(est_roll.time) == pytest.approx(12.5, abs=1e-4)
    assert _seconds_from_base(est_roll.lower) == pytest.approx(6.5, abs=1e-4)
    assert _seconds_from_base(est_roll.upper) == pytest.approx(18.5, abs=1e-4)
    assert "fit_uncertainty" in est_roll.reasons

    # Without field_elevation_m, flats still establish ground == 38.0 m!
    est_no_elev = estimate_wheel(
        pts_roll,
        movement="departure",
        event_hint=None,
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert est_no_elev.method == "departure_roll_climb"
    assert _seconds_from_base(est_no_elev.time) == pytest.approx(12.5, abs=1e-4)
    assert "missing_field_elevation" in est_no_elev.reasons

    # Climb without roll support (airborne points only, field_elevation_m=30 -> ground=38):
    # back = 7.5 s -> ATOT = 12.5 s, pos = 1800 - 70 * 7.5 = 1275 m, departure_climb, low, width=9.
    pts_climb = pts_roll[1:]
    est_climb = estimate_wheel(
        pts_climb,
        movement="departure",
        event_hint=_ts(0),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_climb.method == "departure_climb"
    assert est_climb.confidence == "low"
    assert _seconds_from_base(est_climb.time) == pytest.approx(12.5, abs=1e-4)
    assert _seconds_from_base(est_climb.lower) == pytest.approx(3.5, abs=1e-4)
    assert _seconds_from_base(est_climb.upper) == pytest.approx(21.5, abs=1e-4)

    # Single low climb point with nearby roll -> mode 2 prior slope = 13.0 m/s:
    # Roll:     t=10, along=1000, alt=38, speed=60 m/s
    # Airborne: t=20, along=1700, alt=168 (agl=130 <= 200), speed=70 m/s (>= 230 km/h)
    # back = 130 / 13 + 1.5 = 11.5 s -> raw result = 8.5 s, clamped to prior.t - 1 = 9.0 s!
    # width = (9 + 2*2) + int((11.5 - 10)/3) = 13 + 0 = 13 s.
    pts_single = [
        _pt(10, 1000.0, 0.0, 38.0, speed_mps=60.0),
        _pt(20, 1700.0, 0.0, 168.0, speed_mps=70.0),
    ]
    est_single = estimate_wheel(
        pts_single,
        movement="departure",
        event_hint=_ts(0),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_single.method == "departure_single_climb"
    assert est_single.confidence == "low"
    assert _seconds_from_base(est_single.time) == pytest.approx(9.0, abs=1e-4)
    assert _seconds_from_base(est_single.lower) == pytest.approx(-4.0, abs=1e-4)
    assert _seconds_from_base(est_single.upper) == pytest.approx(22.0, abs=1e-4)
    assert "single_climb_prior" in est_single.reasons

    # Single climb point WITHOUT roll support must be rejected.
    est_unsupported = estimate_wheel(
        [pts_single[1]],
        movement="departure",
        event_hint=_ts(0),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_unsupported.time is None

    # Missing altitude entirely must return missing_altitude.
    est_no_alt = estimate_wheel(
        [_pt(10, 1000.0, 0.0, None, speed_mps=60.0), _pt(20, 1700.0, 0.0, None, speed_mps=70.0)],
        movement="departure",
        event_hint=_ts(0),
        runway_length_m=3200.0,
        field_elevation_m=30.0,
    )
    assert est_no_alt.time is None
    assert "missing_altitude" in est_no_alt.reasons

    # Missing field elevation AND no flat roll points must return missing_ground_elevation.
    est_no_ground = estimate_wheel(
        pts_climb,
        movement="departure",
        event_hint=_ts(0),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert est_no_ground.time is None
    assert "missing_ground_elevation" in est_no_ground.reasons


def test_wheel_duplicates_conflicts_and_ambiguous_segments() -> None:
    # Exact duplicate point deduplicated cleanly.
    p0 = _pt(0, -700.0, 0.0, 54.4, speed_mps=70.0)
    p1 = _pt(10, 0.0, 0.0, 18.0, speed_mps=70.0)
    est_dup = estimate_wheel(
        [p1, p0, p0],  # unsorted + duplicate
        movement="arrival",
        event_hint=_ts(20),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert est_dup.time is not None
    assert "duplicate_point" in est_dup.reasons
    assert _seconds_from_base(est_dup.time) == pytest.approx(10.0 + 450.0 / 70.0, abs=1e-4)

    # Conflicting timestamp in the middle splits and refuses to bridge across conflict.
    est_conflict = estimate_wheel(
        [
            _pt(0, -700.0, 0.0, 54.4, speed_mps=70.0),
            _pt(5, -350.0, 0.0, 36.2, speed_mps=70.0),
            _pt(5, -200.0, 0.0, 36.2, speed_mps=70.0),  # conflict at t=5
            _pt(10, 0.0, 0.0, 18.0, speed_mps=70.0),
        ],
        movement="arrival",
        event_hint=_ts(20),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert est_conflict.time is None
    assert "timestamp_conflict" in est_conflict.reasons

    # Two valid segments separated by >= 110 s gap with NO event_hint -> ambiguous_segments.
    two_passes = [
        _pt(0, -700.0, 0.0, 54.4, speed_mps=70.0),
        _pt(10, 0.0, 0.0, 18.0, speed_mps=70.0),
        _pt(130, -700.0, 0.0, 54.4, speed_mps=70.0),
        _pt(140, 0.0, 0.0, 18.0, speed_mps=70.0),
    ]
    est_amb = estimate_wheel(
        two_passes,
        movement="arrival",
        event_hint=None,
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert est_amb.time is None
    assert "ambiguous_segments" in est_amb.reasons

    # With event_hint near the second pass, selects the closer tied-length segment.
    est_hinted = estimate_wheel(
        two_passes,
        movement="arrival",
        event_hint=_ts(145),
        runway_length_m=3200.0,
        field_elevation_m=None,
    )
    assert est_hinted.time is not None
    assert "multiple_segments" in est_hinted.reasons
    assert _seconds_from_base(est_hinted.time) == pytest.approx(140.0 + 450.0 / 70.0, abs=1e-4)


def test_edge_arrival_side_and_accel_blend_hand_calculated() -> None:
    # Arrival crossing side boundary (half_width=30 m) with constant deceleration blend:
    # - Fast roll: t=0, along=800, lat=0, speed=40 m/s
    # - Inside:    t=20, along=1400, lat=0, speed=20 m/s (<= 155 km/h = 43.06 m/s)
    # - Outside:   t=30, along=1520, lat=60, speed=10 m/s (<= 98 km/h = 27.22 m/s)
    # Hand calculation:
    #   f = (30 - 0) / (60 - 0) = 0.5
    #   rate = hypot(120, 60) / 10 = 13.4164... m/s
    #   mean_speed = (20 + 10) / 2 = 15.0 m/s -> rate/mean_speed = 0.8944 in (0.45, 1.85)
    #   accel_dur = (sqrt(20^2 + 0.5*(10^2 - 20^2)) - 20) / (10 - 20) = (sqrt(250) - 20) / -10
    #   dur = 0.5 * 0.5 + 0.5 * accel_dur
    #   event_t = 20 + dur * 10
    f = 0.5
    accel_dur = (sqrt(250.0) - 20.0) / -10.0
    expected_s = 20.0 + (0.5 * f + 0.5 * accel_dur) * 10.0

    pts = [
        _pt(0, 800.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1400.0, 0.0, 0.0, speed_mps=20.0),
        _pt(30, 1520.0, 60.0, 0.0, speed_mps=10.0),
    ]
    est = estimate_edge(
        pts,
        movement="arrival",
        event_hint=_ts(0),
        runway_length_m=3000.0,
        half_width_m=30.0,
    )
    assert est.method == "crossing"
    assert est.source == "track_observed"
    assert est.confidence == "medium"
    assert _seconds_from_base(est.time) == pytest.approx(expected_s, abs=1e-4)
    assert _seconds_from_base(est.lower) == 20.0
    assert _seconds_from_base(est.upper) == 30.0
    assert "observation_bracket" in est.reasons
    assert "boundary_side" in est.reasons
    assert "support_roll" in est.reasons


def test_edge_end_exit_and_simultaneous_earlier_boundary() -> None:
    # End exits earlier than side:
    # runway_length=2000, half_width=30.
    # a: t=20, along=1950, lat=0, speed=15 m/s
    # b: t=30, along=2050, lat=40, speed=15 m/s
    #   end_frac = (2000 - 1950) / (2050 - 1950) = 0.5
    #   side_frac = (30 - 0) / (40 - 0) = 0.75
    #   earlier = end (0.5) -> t = 25.0 s
    pts_end = [
        _pt(0, 1500.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1950.0, 0.0, 0.0, speed_mps=15.0),
        _pt(30, 2050.0, 40.0, 0.0, speed_mps=15.0),
    ]
    est_end = estimate_edge(
        pts_end,
        movement="arrival",
        event_hint=_ts(0),
        runway_length_m=2000.0,
        half_width_m=30.0,
    )
    assert est_end.method == "crossing"
    assert _seconds_from_base(est_end.time) == pytest.approx(25.0, abs=1e-4)
    assert "boundary_end" in est_end.reasons

    # Side exits earlier than end:
    # side_frac = 30 / 100 = 0.3 < end_frac = 0.5 -> t = 23.0 s
    pts_side = [
        _pt(0, 1500.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1950.0, 0.0, 0.0, speed_mps=15.0),
        _pt(30, 2050.0, 100.0, 0.0, speed_mps=15.0),
    ]
    est_side = estimate_edge(
        pts_side,
        movement="arrival",
        event_hint=_ts(0),
        runway_length_m=2000.0,
        half_width_m=30.0,
    )
    assert _seconds_from_base(est_side.time) == pytest.approx(23.0, abs=1e-4)
    assert "boundary_side" in est_side.reasons


def test_edge_30s_and_120s_bracket_boundaries() -> None:
    def run_gap(gap_s: float) -> EventEstimate:
        # Mean speed = 15 m/s, travel distance = 15 * gap_s (keep <= 950 m for crossing check)
        along_out = min(1400.0 + 5.0 * gap_s, 2200.0)
        pts = [
            _pt(0, 800.0, 0.0, 0.0, speed_mps=40.0),
            _pt(20, 1400.0, 0.0, 0.0, speed_mps=15.0),
            _pt(20 + gap_s, along_out, 60.0, 0.0, speed_mps=15.0),
        ]
        return estimate_edge(
            pts,
            movement="arrival",
            event_hint=_ts(0),
            runway_length_m=3000.0,
            half_width_m=30.0,
        )

    assert run_gap(30.0).method == "crossing"
    assert run_gap(30.0).confidence == "medium"
    assert run_gap(31.0).method == "wide_bracket"
    assert run_gap(31.0).confidence == "low"
    assert run_gap(120.0).method == "wide_bracket"
    assert run_gap(121.0).time is None
    assert "no_connected_crossing" in run_gap(121.0).reasons


def test_edge_departure_reverse_scan_restores_utc_time_and_bracket() -> None:
    # Runway length = 3000 m, half_width = 30 m.
    # True forward timeline:
    # - t=10: taxiway outside runway: along=150, lat=60, speed=12 m/s
    # - t=20: entered runway:         along=210, lat=0,  speed=12 m/s (<= 110 km/h = 30.56 m/s)
    # - t=40: accelerating roll:      along=800, lat=0,  speed=50 m/s
    # Linear side crossing at lat=30 is halfway between t=10 and t=20 -> exact UTC = t=15.0 s!
    # True chronological bracket MUST be [10 s, 20 s] (lower < upper).
    pts = [
        _pt(10, 150.0, 60.0, 0.0, speed_mps=12.0, tz=CST),
        _pt(20, 210.0, 0.0, 0.0, speed_mps=12.0, tz=UTC),
        _pt(40, 800.0, 0.0, 0.0, speed_mps=50.0, tz=CST),
    ]
    est = estimate_edge(
        pts,
        movement="departure",
        event_hint=_ts(60),
        runway_length_m=3000.0,
        half_width_m=30.0,
    )
    assert est.method == "crossing"
    assert est.source == "track_observed"
    assert est.confidence == "medium"
    assert _seconds_from_base(est.time) == pytest.approx(15.0, abs=1e-4)
    assert _seconds_from_base(est.lower) == pytest.approx(10.0, abs=1e-4)
    assert _seconds_from_base(est.upper) == pytest.approx(20.0, abs=1e-4)


def test_edge_rejects_return_cross_hop_multiple_crossings_and_conflict() -> None:
    # Return to runway within 35 s after exit -> rejected.
    returned = [
        _pt(0, 800.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1400.0, 0.0, 0.0, speed_mps=20.0),
        _pt(30, 1500.0, 60.0, 0.0, speed_mps=10.0),
        _pt(45, 1600.0, 5.0, 0.0, speed_mps=10.0),  # back inside (< 22 m) within 15 s
    ]
    est_ret = estimate_edge(
        returned,
        movement="arrival",
        event_hint=_ts(0),
        runway_length_m=3000.0,
        half_width_m=30.0,
    )
    assert est_ret.time is None
    assert "no_connected_crossing" in est_ret.reasons

    # Cross-runway opposite-side hop: a.lat = -15, b.lat = +50 -> rejected.
    cross_hop = [
        _pt(0, 800.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1400.0, -15.0, 0.0, speed_mps=20.0),
        _pt(30, 1500.0, 50.0, 0.0, speed_mps=10.0),
    ]
    assert (
        estimate_edge(
            cross_hop,
            movement="arrival",
            event_hint=_ts(0),
            runway_length_m=3000.0,
            half_width_m=30.0,
        ).time
        is None
    )

    # Multiple crossings separated by > 15 s -> multiple_crossings.
    multi = [
        _pt(0, 800.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1400.0, 0.0, 0.0, speed_mps=20.0),
        _pt(30, 1500.0, 60.0, 0.0, speed_mps=10.0),
        _pt(70, 1700.0, 0.0, 0.0, speed_mps=20.0),  # re-enter later (> 35 s)
        _pt(80, 1800.0, 60.0, 0.0, speed_mps=10.0),
    ]
    est_multi = estimate_edge(
        multi,
        movement="arrival",
        event_hint=_ts(0),
        runway_length_m=3000.0,
        half_width_m=30.0,
    )
    assert est_multi.time is None
    assert "multiple_crossings" in est_multi.reasons

    # Conflict at the exit timestamp prevents crossing across conflict.
    conflict = [
        _pt(0, 800.0, 0.0, 0.0, speed_mps=40.0),
        _pt(20, 1400.0, 0.0, 0.0, speed_mps=20.0),
        _pt(30, 1500.0, 60.0, 0.0, speed_mps=10.0),
        _pt(30, 1500.0, 80.0, 0.0, speed_mps=10.0),
    ]
    est_conf = estimate_edge(
        conflict,
        movement="arrival",
        event_hint=_ts(0),
        runway_length_m=3000.0,
        half_width_m=30.0,
    )
    assert est_conf.time is None
    assert "timestamp_conflict" in est_conf.reasons


def test_invalid_inputs_and_configs_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        RunwayTimePoint(datetime(2024, 7, 1, 0, 0, 0), 0.0, 0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="speed_kt"):
        RunwayTimePoint(_ts(0), 0.0, 0.0, 0.0, -1.0)
    with pytest.raises(ValueError, match="finite"):
        RunwayTimePoint(_ts(0), float("nan"), 0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="lower"):
        EventEstimate(_ts(5), "m", "s", "low", _ts(10), _ts(5))

    with pytest.raises(ValueError):
        WheelConfig(max_lateral_m=0.0)
    with pytest.raises(ValueError):
        WheelConfig(descent_weight=1.5)
    with pytest.raises(ValueError):
        EdgeConfig(crossing_max_bracket_s=150.0, max_bracket_s=120.0)
    with pytest.raises(ValueError):
        EdgeConfig(support_lookback_points=cast(Any, True))

    with pytest.raises(ValueError, match="movement"):
        estimate_wheel(
            [],
            movement=cast(Any, "taxi"),
            event_hint=None,
            runway_length_m=3000.0,
            field_elevation_m=None,
        )
    with pytest.raises(ValueError, match="half_width_m"):
        estimate_edge(
            [],
            movement="arrival",
            event_hint=None,
            runway_length_m=3000.0,
            half_width_m=0.0,
        )
