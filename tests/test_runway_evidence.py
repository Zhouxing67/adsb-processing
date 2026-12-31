from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.airport_surface.runway.direction import RunwayAxis, build_runway_axes
from adsb_processing.airport_surface.runway.evidence import (
    RunwayEvidence,
    RunwayEvidenceConfig,
    RunwayFix,
    assess_runways,
)

BASE_UTC = datetime(2024, 7, 1, 8, 0, 0, tzinfo=UTC)
CST = timezone(timedelta(hours=8))


def _fix(
    seconds: float,
    x_m: float,
    y_m: float,
    speed_kt: float | None = 80.0,
    track_deg: float | None = 0.0,
    *,
    tz: timezone = UTC,
) -> RunwayFix:
    ts = (BASE_UTC + timedelta(seconds=seconds)).astimezone(tz)
    return RunwayFix(
        timestamp=ts,
        x_m=x_m,
        y_m=y_m,
        speed_kt=speed_kt,
        track_deg=track_deg,
    )


def _by_ref(results: tuple[RunwayEvidence, ...]) -> dict[str, RunwayEvidence]:
    return {item.runway_ref: item for item in results}


def test_empty_axes_and_empty_points_never_fake_zero_error():
    axis = RunwayAxis(forward="36L", reverse="18R", start=(0.0, 0.0), vector=(0.0, 3000.0))
    assert assess_runways([], []) == ()
    assert assess_runways([], [_fix(0, 0.0, 1000.0)]) == ()

    results = assess_runways([axis], [])
    assert results == (
        RunwayEvidence("18R", None, None, 0, 0, 0),
        RunwayEvidence("36L", None, None, 0, 0, 0),
    )


def test_opposite_directions_and_no_fabricated_error_on_reverse():
    axis = RunwayAxis(forward="36L", reverse="18R", start=(0.0, 0.0), vector=(0.0, 3000.0))
    fixes = [
        _fix(0, 10.0, 500.0, 70.0, 2.0),
        _fix(5, 20.0, 900.0, 90.0, 4.0),
        _fix(10, 15.0, 1300.0, 110.0, 6.0),
    ]
    results = assess_runways([axis], fixes)
    assert [item.runway_ref for item in results] == ["18R", "36L"]
    by_ref = _by_ref(results)

    assert by_ref["36L"].lateral_err_m == pytest.approx(15.0)
    assert by_ref["36L"].heading_diff_deg == pytest.approx(4.0)
    assert (
        by_ref["36L"].forward_count,
        by_ref["36L"].reverse_count,
        by_ref["36L"].eligible_count,
    ) == (3, 0, 3)
    assert by_ref["18R"] == RunwayEvidence(
        runway_ref="18R",
        lateral_err_m=None,
        heading_diff_deg=None,
        forward_count=0,
        reverse_count=3,
        eligible_count=3,
    )


def test_parallel_and_crossing_runways():
    rwy_left = RunwayAxis("36L", "18R", (0.0, 0.0), (0.0, 3000.0))
    rwy_right = RunwayAxis("36R", "18L", (400.0, 0.0), (0.0, 3000.0))
    rwy_cross = RunwayAxis("09", "27", (-1000.0, 1500.0), (3000.0, 0.0))
    axes = [rwy_left, rwy_right, rwy_cross]

    # Aircraft rolls East along crossing runway 09, crossing both 36L and 36R perpendicularly
    fixes = [
        _fix(0, -100.0, 1505.0, 85.0, 90.0),
        _fix(5, 0.0, 1495.0, 95.0, 92.0),  # directly on 36L centerline, 90 deg off heading
        _fix(10, 400.0, 1500.0, 105.0, 88.0),  # directly on 36R centerline, 90 deg off heading
    ]
    by_ref = _by_ref(assess_runways(axes, fixes))

    assert by_ref["09"].forward_count == 3
    assert by_ref["09"].reverse_count == 0
    assert by_ref["09"].lateral_err_m == pytest.approx(5.0)
    assert by_ref["09"].heading_diff_deg == pytest.approx(2.0)

    assert by_ref["27"].forward_count == 0
    assert by_ref["27"].reverse_count == 3
    assert by_ref["27"].lateral_err_m is None

    for ref in ("36L", "18R", "36R", "18L"):
        assert by_ref[ref].forward_count == 0
        assert by_ref[ref].reverse_count == 0
        assert by_ref[ref].lateral_err_m is None
        assert by_ref[ref].heading_diff_deg is None


def test_longitudinal_extension_bounds_reject_distant_overshoot():
    axis = RunwayAxis("36L", "18R", (0.0, 0.0), (0.0, 3000.0))
    fixes = [
        _fix(0, 0.0, -300.1, 100.0, 0.0),  # just outside start extension -> excluded
        _fix(5, 0.0, -300.0, 100.0, 0.0),  # exact start boundary -> included
        _fix(10, 0.0, 3300.0, 100.0, 0.0),  # exact end boundary -> included
        _fix(15, 0.0, 3300.1, 100.0, 0.0),  # just outside end extension -> excluded
    ]
    by_ref = _by_ref(assess_runways([axis], fixes))
    assert by_ref["36L"].eligible_count == 4
    assert by_ref["36L"].forward_count == 2
    assert by_ref["36L"].lateral_err_m == pytest.approx(0.0)


def test_heading_wrap_around_359_and_1_degrees():
    # Axis pointing at 0 deg (North) with fixes at 359 deg and 1 deg
    axis_north = RunwayAxis("36", "18", (0.0, 0.0), (0.0, 3000.0))
    fixes = [
        _fix(0, 0.0, 500.0, 80.0, 359.0),
        _fix(5, 0.0, 1000.0, 85.0, 1.0),
        _fix(10, 0.0, 1500.0, 90.0, 358.0),
    ]
    by_ref = _by_ref(assess_runways([axis_north], fixes))
    assert by_ref["36"].forward_count == 3
    assert by_ref["36"].heading_diff_deg == pytest.approx(1.0)
    assert by_ref["18"].reverse_count == 3

    # Slightly tilted axis (~359 deg) evaluated against 1 deg and 359 deg tracks
    axis_359 = RunwayAxis("36", "18", (0.0, 0.0), (-52.357, 2999.543))  # ~359.0 deg
    fixes_359 = [
        _fix(0, -10.0, 600.0, 80.0, 1.0),  # ~2 deg diff across 360/0 wrap
        _fix(5, -20.0, 1200.0, 85.0, 359.0),  # ~0 deg diff
    ]
    by_ref_359 = _by_ref(assess_runways([axis_359], fixes_359))
    assert by_ref_359["36"].forward_count == 2
    assert by_ref_359["36"].heading_diff_deg == pytest.approx(1.0, abs=0.05)


def test_missing_fields_low_speed_and_same_timestamp_conflicts():
    axis = RunwayAxis("36L", "18R", (0.0, 0.0), (0.0, 3000.0))
    fixes = [
        _fix(0, 0.0, 500.0, None, 0.0),  # missing speed -> excluded
        _fix(5, 0.0, 600.0, 80.0, None),  # missing track -> excluded
        _fix(10, 0.0, 700.0, 29.9, 0.0),  # below min_speed_kt=30 -> excluded
        # Same-timestamp conflict (two different tracks at t=15) -> both excluded
        _fix(15, 0.0, 800.0, 80.0, 0.0),
        _fix(15, 0.0, 800.0, 80.0, 180.0),
        # Exact duplicate at t=20 across timezones -> collapses to 1 observation
        _fix(20, 5.0, 900.0, 80.0, 0.0, tz=UTC),
        _fix(20, 5.0, 900.0, 80.0, 0.0, tz=CST),
    ]
    # Only 1 eligible point (t=20) < min_support_points=2 -> forward_count=1, errors=None
    by_ref = _by_ref(assess_runways([axis], fixes))
    assert by_ref["36L"] == RunwayEvidence("36L", None, None, 1, 0, 1)
    assert by_ref["18R"] == RunwayEvidence("18R", None, None, 0, 1, 1)


def test_threshold_boundaries():
    axis = RunwayAxis("36L", "18R", (0.0, 0.0), (0.0, 3000.0))
    cfg = RunwayEvidenceConfig(
        min_speed_kt=30.0,
        max_lateral_err_m=60.0,
        max_heading_diff_deg=20.0,
        max_longitudinal_extension_m=300.0,
        min_support_points=2,
    )
    fixes = [
        # Exact boundary passes
        _fix(0, 60.0, 500.0, 30.0, 20.0),
        _fix(5, -60.0, 1000.0, 30.0, 340.0),
        # Just outside lateral boundary -> excluded
        _fix(10, 60.01, 1200.0, 80.0, 0.0),
        # Just outside heading boundary -> excluded
        _fix(15, 0.0, 1400.0, 80.0, 20.01),
    ]
    by_ref = _by_ref(assess_runways([axis], fixes, cfg))
    assert by_ref["36L"].lateral_err_m == pytest.approx(60.0)
    assert by_ref["36L"].heading_diff_deg == pytest.approx(20.0)
    assert (
        by_ref["36L"].forward_count,
        by_ref["36L"].reverse_count,
        by_ref["36L"].eligible_count,
    ) == (2, 0, 4)


def test_out_of_order_determinism_and_input_immutability():
    axes = [
        RunwayAxis("36R", "18L", (400.0, 0.0), (0.0, 3000.0)),
        RunwayAxis("36L", "18R", (0.0, 0.0), (0.0, 3000.0)),
    ]
    fixes = [
        _fix(0, 10.0, 500.0, 70.0, 359.0),
        _fix(5, 12.0, 900.0, 85.0, 1.0),
        _fix(10, 8.0, 1300.0, 100.0, 2.0),
        _fix(15, 395.0, 1000.0, 90.0, 181.0),
    ]
    axes_snapshot = list(axes)
    fixes_snapshot = list(fixes)

    baseline = assess_runways(axes, fixes)
    assert axes == axes_snapshot
    assert fixes == fixes_snapshot

    rng = random.Random(20261224)
    for _ in range(10):
        shuffled_axes = list(axes)
        shuffled_fixes = list(fixes)
        rng.shuffle(shuffled_axes)
        rng.shuffle(shuffled_fixes)
        assert assess_runways(shuffled_axes, shuffled_fixes) == baseline


def test_real_build_runway_axes_integration():
    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)

    # Synthetic 01/19 runway (~10 deg clockwise from North, 3000 m long)
    start_xy = (450_000.0, 4_428_000.0)
    end_xy = (450_521.0, 4_430_954.0)
    graph = nx.MultiGraph()
    graph.add_node("1", pos=to_wgs84.transform(*start_xy))
    graph.add_node("2", pos=to_wgs84.transform(*end_xy))
    graph.add_edge(
        "1",
        "2",
        key=0,
        aeroway="runway",
        ref="01/19",
        geometry=LineString([graph.nodes["1"]["pos"], graph.nodes["2"]["pos"]]),
    )
    airport_graph = AirportGraph(graph, projection)
    axes = tuple(build_runway_axes(airport_graph).values())
    assert len(axes) == 1

    # Two fixes flying along 01 (~10 deg) near runway midpoint
    mid_1 = (450_174.0, 4_428_985.0)
    mid_2 = (450_347.0, 4_429_969.0)
    fixes = [
        _fix(0, mid_1[0], mid_1[1], 110.0, 10.0),
        _fix(10, mid_2[0], mid_2[1], 125.0, 11.0),
    ]
    by_ref = _by_ref(assess_runways(axes, fixes))
    assert set(by_ref) == {"01", "19"}
    assert by_ref["01"].forward_count == 2
    assert by_ref["01"].lateral_err_m is not None and by_ref["01"].lateral_err_m < 5.0
    assert by_ref["01"].heading_diff_deg is not None and by_ref["01"].heading_diff_deg < 2.0
    assert by_ref["19"].forward_count == 0
    assert by_ref["19"].reverse_count == 2
    assert by_ref["19"].lateral_err_m is None


def test_invalid_inputs_raise_value_error():
    with pytest.raises(ValueError, match="timezone"):
        RunwayFix(datetime(2024, 7, 1, 8, 0, 0), 0.0, 0.0, 80.0, 0.0)
    for bad_xy in [(float("nan"), 0.0), (0.0, float("inf")), (True, 0.0)]:
        with pytest.raises(ValueError, match="finite"):
            RunwayFix(BASE_UTC, cast(Any, bad_xy[0]), cast(Any, bad_xy[1]), 80.0, 0.0)
    for bad_spd in [-1.0, float("nan"), float("inf"), True]:
        with pytest.raises(ValueError, match="speed_kt"):
            RunwayFix(BASE_UTC, 0.0, 0.0, cast(Any, bad_spd), 0.0)
    for bad_trk in [float("nan"), float("-inf"), True]:
        with pytest.raises(ValueError, match="track_deg"):
            RunwayFix(BASE_UTC, 0.0, 0.0, 80.0, cast(Any, bad_trk))

    with pytest.raises(ValueError):
        RunwayEvidenceConfig(min_speed_kt=-1.0)
    with pytest.raises(ValueError):
        RunwayEvidenceConfig(max_lateral_err_m=-1.0)
    with pytest.raises(ValueError):
        RunwayEvidenceConfig(max_heading_diff_deg=90.0)
    with pytest.raises(ValueError):
        RunwayEvidenceConfig(max_heading_diff_deg=-1.0)
    with pytest.raises(ValueError):
        RunwayEvidenceConfig(max_longitudinal_extension_m=-1.0)
    with pytest.raises(ValueError):
        RunwayEvidenceConfig(min_support_points=0)
    with pytest.raises(ValueError):
        RunwayEvidenceConfig(min_support_points=cast(Any, True))

    # Degenerate or duplicate axes
    with pytest.raises(ValueError):
        assess_runways([RunwayAxis("36", "18", (0.0, 0.0), (0.0, 0.0))], [])
    with pytest.raises(ValueError):
        assess_runways([RunwayAxis("36", "36", (0.0, 0.0), (0.0, 1000.0))], [])
    with pytest.raises(ValueError):
        assess_runways([RunwayAxis("36", "18", (float("nan"), 0.0), (0.0, 1000.0))], [])
    with pytest.raises(ValueError, match="Duplicate"):
        assess_runways(
            [
                RunwayAxis("36L", "18R", (0.0, 0.0), (0.0, 3000.0)),
                RunwayAxis("36L", "18L", (400.0, 0.0), (0.0, 3000.0)),
            ],
            [],
        )
