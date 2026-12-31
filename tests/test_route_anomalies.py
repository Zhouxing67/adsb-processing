"""Unit tests for closed-loop and reversal route anomaly detection."""

from __future__ import annotations

import networkx as nx
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.path_map import (
    DirectedEdge,
    Path,
    collapse_backtracks,
    find_closed_loop,
    find_reversal_indices,
)
from adsb_processing.route_library import RouteEntry, detect_route_anomalies


def _make_metric_airport_graph() -> AirportGraph:
    """Build a small WGS84 airport graph with known approximate metric edge lengths.

    At latitude 40.0N, 0.001 deg lon ~= 85.4m and 0.001 deg lat ~= 111.0m.
    """
    graph = nx.MultiGraph()
    coords = {
        "1": (116.5900, 40.0700),  # S: stand inner end
        "2": (116.5905, 40.0700),  # A: ~43m east of S (stand exit)
        "3": (116.5905, 40.0707),  # B: ~78m north of A
        "4": (116.5905, 40.0714),  # C: ~78m north of B (~156m from A)
        "5": (116.5905, 40.0760),  # LONG: ~666m north of A (single long edge 2 -> 5)
        "6": (116.5905, 40.0680),  # D: ~222m south of A
        "7": (116.5960, 40.0680),  # E: ~470m east of D (~550m from S)
        "8": (116.5960, 40.0695),  # F: ~166m north of E (far spur branch)
        "9": (116.6010, 40.0680),  # G: runway interface
        "10": (116.5930, 40.0680),  # L1: loop node 1
        "11": (116.5930, 40.0665),  # L2: loop node 2
        "12": (116.5905, 40.0665),  # L3: loop node 3
    }
    for node_id, (lon, lat) in coords.items():
        graph.add_node(node_id, pos=(lon, lat))

    def _add(u: str, v: str, *, key: int = 0, aeroway: str = "taxiway", ref: str = "") -> None:
        attrs: dict[str, object] = {
            "geometry": LineString([coords[u], coords[v]]),
            "aeroway": aeroway,
        }
        if ref:
            attrs["ref"] = ref
        graph.add_edge(u, v, key=key, **attrs)

    _add("1", "2", aeroway="parking_position", ref="101")
    _add("2", "3")
    _add("3", "4")
    _add("2", "5")
    _add("2", "6")
    _add("6", "7")
    _add("7", "8")
    _add("7", "9")
    _add("6", "10")
    _add("10", "11")
    _add("11", "12")
    _add("12", "6")
    return AirportGraph(graph, Proj("EPSG:32650"))


def _route(
    airport_graph: AirportGraph,
    edge_ids: list[tuple[str, str, int]],
    *,
    movement: str = "departure",
) -> RouteEntry:
    return RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, edge_ids, validate=False),
        movement=movement,
        stand_ref="101",
        runway_ref="01",
        flight_count=5,
    )


def test_collapse_backtracks_and_closed_loop_semantics() -> None:
    multi_edge_pushback = [
        DirectedEdge("S", "A", 0),
        DirectedEdge("A", "B", 0),
        DirectedEdge("B", "C", 0),
        DirectedEdge("C", "B", 0),
        DirectedEdge("B", "A", 0),
        DirectedEdge("A", "D", 0),
    ]
    assert collapse_backtracks(multi_edge_pushback) == (
        DirectedEdge("S", "A", 0),
        DirectedEdge("A", "D", 0),
    )
    assert find_closed_loop(multi_edge_pushback) is None
    assert find_reversal_indices(multi_edge_pushback) == (2,)

    parallel_edge_cycle = [
        DirectedEdge("A", "B", 0),
        DirectedEdge("B", "A", 1),
    ]
    assert find_closed_loop(parallel_edge_cycle) == ("A", 2)


def test_multi_edge_and_long_edge_departure_pushback_are_not_flagged() -> None:
    airport_graph = _make_metric_airport_graph()

    # Multi-edge pushback covering 2 taxiway edges (2 -> 3 -> 4 -> 3 -> 2)
    multi_edge_pushback = _route(
        airport_graph,
        [
            ("1", "2", 0),
            ("2", "3", 0),
            ("3", "4", 0),
            ("4", "3", 0),
            ("3", "2", 0),
            ("2", "6", 0),
            ("6", "7", 0),
            ("7", "9", 0),
        ],
    )
    # Single very long edge (~666m) starting near stand (~43m from node 1)
    long_edge_pushback = _route(
        airport_graph,
        [
            ("1", "2", 0),
            ("2", "5", 0),
            ("5", "2", 0),
            ("2", "6", 0),
            ("6", "7", 0),
            ("7", "9", 0),
        ],
    )

    reports = detect_route_anomalies(
        [multi_edge_pushback, long_edge_pushback],
        airport_graph=airport_graph,
    )
    assert [report.is_anomalous for report in reports] == [False, False]


def test_detects_true_closed_loop_even_after_pushback() -> None:
    airport_graph = _make_metric_airport_graph()

    pushback_then_loop = _route(
        airport_graph,
        [
            ("1", "2", 0),
            ("2", "3", 0),
            ("3", "4", 0),
            ("4", "3", 0),
            ("3", "2", 0),
            ("2", "6", 0),
            ("6", "10", 0),
            ("10", "11", 0),
            ("11", "12", 0),
            ("12", "6", 0),
            ("6", "7", 0),
            ("7", "9", 0),
        ],
    )
    reports = detect_route_anomalies([pushback_then_loop], airport_graph=airport_graph)
    assert len(reports) == 1
    assert reports[0].is_anomalous
    assert {reason.code for reason in reports[0].reasons} == {"closed_loop"}


def test_detects_invalid_reversals_for_arrival_multiple_and_mid_route() -> None:
    airport_graph = _make_metric_airport_graph()

    # 1. Arrival with any reversal is anomalous
    arrival_reversal = _route(
        airport_graph,
        [
            ("9", "7", 0),
            ("7", "6", 0),
            ("6", "2", 0),
            ("2", "3", 0),
            ("3", "2", 0),
            ("2", "1", 0),
        ],
        movement="arrival",
    )
    # 2. Departure with two distinct reversals is anomalous
    double_reversal = _route(
        airport_graph,
        [
            ("1", "2", 0),
            ("2", "3", 0),
            ("3", "2", 0),
            ("2", "6", 0),
            ("6", "7", 0),
            ("7", "8", 0),
            ("8", "7", 0),
            ("7", "9", 0),
        ],
        movement="departure",
    )
    # 3. Departure with a single reversal far away from stand (~550m > 300m)
    mid_route_reversal = _route(
        airport_graph,
        [
            ("1", "2", 0),
            ("2", "6", 0),
            ("6", "7", 0),
            ("7", "8", 0),
            ("8", "7", 0),
            ("7", "9", 0),
        ],
        movement="departure",
    )

    reports = detect_route_anomalies(
        [arrival_reversal, double_reversal, mid_route_reversal],
        airport_graph=airport_graph,
    )
    for report in reports:
        assert report.is_anomalous
        assert {reason.code for reason in report.reasons} == {"invalid_reversal"}
