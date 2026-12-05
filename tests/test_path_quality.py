"""Tests for decoupled post-matching path coverage and gap metrics."""

from __future__ import annotations

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from airport_surface import AirportGraph
from flight import Flight
from path_map import DirectedEdge, Path, evaluate_path_coverage


def _straight_1000m_graph() -> tuple[AirportGraph, Transformer]:
    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    p0 = to_wgs84.transform(450_000.0, 4_428_000.0)
    p1 = to_wgs84.transform(451_000.0, 4_428_000.0)
    graph = nx.MultiGraph()
    graph.add_node("1", pos=p0)
    graph.add_node("2", pos=p1)
    graph.add_edge("1", "2", key=0, geometry=LineString([p0, p1]), aeroway="taxiway")
    return AirportGraph(graph, projection), to_wgs84


def _flight_at_xy(points_xy: list[tuple[float, float]], to_wgs84: Transformer) -> Flight:
    rows = []
    for idx, (x, y) in enumerate(points_xy):
        lon, lat = to_wgs84.transform(x, y)
        rows.append(
            {
                "flight_id": "F-QUAL",
                "timestamp": f"2024-06-01T00:00:{idx:02d}Z",
                "longitude": lon,
                "latitude": lat,
            }
        )
    return Flight(rows, movement="departure")


def test_full_coverage_dense_track():
    airport_graph, to_wgs84 = _straight_1000m_graph()
    path = Path(airport_graph, [DirectedEdge("1", "2", 0)])
    # Points every 50m from 0m to 1000m -> 100% covered with 50m buffer, max gap 50m.
    flight = _flight_at_xy([(450_000.0 + x, 4_428_000.0) for x in range(0, 1001, 50)], to_wgs84)

    cov = evaluate_path_coverage(path, flight, buffer_m=50.0)
    assert cov.coverage_ratio == pytest.approx(1.0, abs=1e-3)
    assert cov.head_gap_m == pytest.approx(0.0, abs=0.5)
    assert cov.tail_gap_m == pytest.approx(0.0, abs=0.5)
    assert cov.max_gap_m == pytest.approx(50.0, abs=0.5)
    assert cov.supported_points == 21
    assert cov.total_points == 21


def test_middle_and_head_tail_gaps_and_lateral_outliers():
    airport_graph, to_wgs84 = _straight_1000m_graph()
    path = Path(airport_graph, [DirectedEdge("1", "2", 0)])
    # Supported points at 100m, 200m, 700m (500m interior gap, 100m head gap, 300m tail gap)
    # plus 1 lateral outlier 200m off the path (ignored).
    flight = _flight_at_xy(
        [
            (450_100.0, 4_428_000.0),
            (450_200.0, 4_428_000.0),
            (450_450.0, 4_428_200.0),  # 200m lateral outlier -> excluded
            (450_700.0, 4_428_000.0),
        ],
        to_wgs84,
    )

    cov = evaluate_path_coverage(path, flight, buffer_m=50.0)
    assert cov.supported_points == 3
    assert cov.total_points == 4
    assert cov.head_gap_m == pytest.approx(100.0, abs=0.5)
    assert cov.tail_gap_m == pytest.approx(300.0, abs=0.5)
    assert cov.max_gap_m == pytest.approx(500.0, abs=0.5)
    # Covered intervals: [50, 250] (200m) + [650, 750] (100m) = 300m / 1000m = 0.30.
    assert cov.coverage_ratio == pytest.approx(0.30, abs=1e-2)


def test_no_supported_points_reports_zero_coverage_and_full_length_gap():
    airport_graph, to_wgs84 = _straight_1000m_graph()
    path = Path(airport_graph, [DirectedEdge("1", "2", 0)])
    flight = _flight_at_xy([(450_500.0, 4_428_500.0)], to_wgs84)

    cov = evaluate_path_coverage(path, flight, buffer_m=50.0)
    assert cov.supported_points == 0
    assert cov.coverage_ratio == 0.0
    assert cov.max_gap_m == pytest.approx(1000.0, abs=0.5)
    assert cov.head_gap_m == pytest.approx(1000.0, abs=0.5)
    assert cov.tail_gap_m == pytest.approx(1000.0, abs=0.5)
