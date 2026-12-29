"""Boundary tests for pure spatial primitives in airport_surface."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock

import networkx as nx
import pytest
from pyproj import Proj

from airport_surface import AirportGraph
from airport_surface.geometry import project_lonlat, stand_anchors
from airport_surface.runway.direction import DirectedAxis, RunwayAxis
from flight.models import TimedFix
from flight.timing.models import GroundPoint
from surface_enrichment.shared.geometry import runway_time_point
from surface_enrichment.shared.ground import ground_points, project_fixes

T = datetime(2024, 7, 1, 12, 0, 0, tzinfo=UTC)


def test_directed_axis_orient_offsets_and_runway_time_point() -> None:
    """Verify forward/reverse signs, diagonal axis, errors, and TimedFix assembly."""
    ns_axis = RunwayAxis("36", "18", (1.0, 5.0), (0.0, 3000.0))
    d36 = DirectedAxis.orient(ns_axis, "36")
    d18 = DirectedAxis.orient(ns_axis, "18")
    assert d36.offsets((21.0, -995.0)) == (-1000.0, -20.0)
    assert d18.offsets((21.0, -995.0)) == (4000.0, 20.0)
    assert d36.offsets((1.0, 1505.0)) == (1500.0, 0.0)
    assert d18.offsets((1.0, 1505.0)) == (1500.0, 0.0)

    # Diagonal axis (3-4-5 triangle): unit=(0.6, 0.8), length=500.0
    diag = RunwayAxis("04", "22", (10.0, 20.0), (300.0, 400.0))
    d04 = DirectedAxis.orient(diag, "04")
    d22 = DirectedAxis.orient(diag, "22")
    assert d04.start == (10.0, 20.0) and d04.unit == pytest.approx((0.6, 0.8))
    assert d22.start == (310.0, 420.0) and d22.unit == pytest.approx((-0.6, -0.8))
    # Point 100m along and 50m to the left (+lateral = dy*u - dx*v = 50 -> (-40, 30) offset)
    pt = (10.0 + 60.0 - 40.0, 20.0 + 80.0 + 30.0)
    assert d04.offsets(pt) == pytest.approx((100.0, 50.0))
    assert d22.offsets(pt) == pytest.approx((400.0, -50.0))

    with pytest.raises(ValueError, match="invalid runway direction or length"):
        DirectedAxis.orient(ns_axis, "01")
    with pytest.raises(ValueError, match="invalid runway direction or length"):
        DirectedAxis.orient(RunwayAxis("36", "18", (0.0, 0.0), (0.0, 0.0)), "36")

    fix_full = TimedFix(T, 116.0, 40.0, 100.0, 12.0, True)
    rtp = runway_time_point(d36, fix_full, (21.0, -995.0))
    assert (rtp.timestamp, rtp.along_m, rtp.lateral_m, rtp.altitude_m, rtp.speed_kt) == (
        T,
        -1000.0,
        -20.0,
        12.0,
        100.0,
    )
    fix_nulls = TimedFix(T, 116.0, 40.0, None, None, False)
    rtp_null = runway_time_point(d18, fix_nulls, (21.0, -995.0))
    assert (rtp_null.along_m, rtp_null.lateral_m, rtp_null.altitude_m, rtp_null.speed_kt) == (
        4000.0,
        20.0,
        None,
        None,
    )


def test_stand_anchors_topology_order_and_coordinate_modes() -> None:
    """Verify unique dead-end, parallel edges, cycle, multi-end, missing/non-finite pos."""
    raw = nx.MultiGraph()
    # S_OK: unique dead-end node "3" (connected to hub "1" of degree > 1)
    raw.add_node("1", pos=(116.58, 40.07))
    raw.add_node("2", pos=(116.59, 40.07))
    raw.add_edge("1", "2", key=0, aeroway="taxiway")
    raw.add_node("3", pos=(116.581, 40.071))
    raw.add_edge("1", "3", key=0, aeroway="parking_position", ref="S_OK")

    # S_PAR: parallel edges between "1" and "4" -> degree("4")=2 in MultiGraph, excluded!
    raw.add_node("4", pos=(116.582, 40.072))
    raw.add_edge("1", "4", key=0, aeroway="parking_position", ref="S_PAR")
    raw.add_edge("1", "4", key=1, aeroway="parking_position", ref="S_PAR")

    # S_CYCLE: no degree-1 endpoint
    raw.add_node("5", pos=(116.583, 40.073))
    raw.add_node("6", pos=(116.584, 40.073))
    raw.add_edge("1", "5", key=0, aeroway="parking_position", ref="S_CYCLE")
    raw.add_edge("5", "6", key=0, aeroway="parking_position", ref="S_CYCLE")
    raw.add_edge("6", "1", key=0, aeroway="parking_position", ref="S_CYCLE")

    # S_TWO: isolated edge -> two degree-1 endpoints
    raw.add_node("7", pos=(116.585, 40.075))
    raw.add_node("8", pos=(116.586, 40.075))
    raw.add_edge("7", "8", key=0, aeroway="parking_position", ref="S_TWO")

    # S_NOPOS: unique dead-end without pos attribute
    raw.add_node("9")
    raw.add_edge("1", "9", key=0, aeroway="parking_position", ref="S_NOPOS")

    # S_NAN: unique dead-end with non-finite coordinates
    raw.add_node("10", pos=(float("nan"), 40.076))
    raw.add_edge("1", "10", key=0, aeroway="parking_position", ref="S_NAN")

    # S_SECOND: second valid dead-end to verify key order preservation
    raw.add_node("11", pos=(116.587, 40.077))
    raw.add_edge("1", "11", key=0, aeroway="parking_position", ref="S_SECOND")

    graph = AirportGraph(raw, Proj("EPSG:32650"))
    geo = stand_anchors(graph, geographic=True)
    proj = stand_anchors(graph, geographic=False)

    assert list(geo.keys()) == ["S_OK", "S_SECOND"]
    assert list(proj.keys()) == ["S_OK", "S_SECOND"]
    assert geo["S_OK"] == (116.581, 40.071)
    assert geo["S_SECOND"] == (116.587, 40.077)
    assert proj["S_OK"] == pytest.approx(
        graph.project.transform(116.581, 40.071), rel=0, abs=1e-6
    )
    assert proj["S_SECOND"] == pytest.approx(
        graph.project.transform(116.587, 40.077), rel=0, abs=1e-6
    )


def test_project_lonlat_and_project_fixes_batch_contract() -> None:
    """Verify empty no-op, length mismatch, single-call batching, duplicates, and reuse."""
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))

    spy_graph = Mock()
    spy_graph.project.transform.side_effect = graph.project.transform

    assert project_lonlat(spy_graph, [], []) == []
    assert project_fixes([], spy_graph) == []
    assert spy_graph.project.transform.call_count == 0

    with pytest.raises(ValueError, match="equal length"):
        project_lonlat(spy_graph, [116.5, 116.6], [40.0])

    # Single point, duplicate points, and out-of-order coordinates in one transform call.
    coords = [(116.60, 40.08), (116.58, 40.07), (116.60, 40.08)]
    expected = [graph.project.transform(lon, lat) for lon, lat in coords]
    got = project_lonlat(spy_graph, (c[0] for c in coords), (c[1] for c in coords))
    assert spy_graph.project.transform.call_count == 1
    assert len(got) == len(expected)
    for actual_xy, exp_xy in zip(got, expected, strict=True):
        assert actual_xy == pytest.approx(exp_xy, rel=0, abs=1e-6)

    fixes = [TimedFix(T, lon, lat, 10.0, 0.0, False) for lon, lat in coords[:1]]
    spy_graph.project.transform.reset_mock()
    assert project_fixes(fixes, spy_graph)[0] == pytest.approx(expected[0], rel=0, abs=1e-6)
    assert spy_graph.project.transform.call_count == 1

    # ground_points reuses supplied projected coordinates without re-projecting.
    spy_graph.project.transform.reset_mock()
    gp = ground_points(fixes, spy_graph, projected=[expected[0]])
    assert spy_graph.project.transform.call_count == 0
    assert gp == [GroundPoint(T, expected[0], 10.0 * 1.852)]
