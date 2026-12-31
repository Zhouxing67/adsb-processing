"""Regression checks for the bidirectional airport router before role filtering."""

import networkx as nx
import pytest
from shapely.geometry import LineString

from adsb_processing.airport_surface import DirectedEdge, RoutingConfig, graph_id
from adsb_processing.airport_surface.routing import RoutingGraph
from adsb_processing.path_map import MatchConfig, Matcher
from tests.test_path_map import straight_airport_graph


def test_airport_routing_without_candidate_index():
    airport, _ = straight_airport_graph()
    before = graph_id(airport)
    router = airport.routing_graph()
    ab, ba, bc, cb = ("1", "2", 0), ("2", "1", 0), ("2", "3", 1), ("3", "2", 1)
    assert list(router.graph) == [ab, ba, bc, cb]
    assert list(router.graph.edges) == [(ab, bc), (cb, ba)]
    assert nx.is_frozen(router.graph)
    assert router.route_tail(ab, bc) == (DirectedEdge(*bc),)
    assert router.route_tail(ab, ba) is None
    row = router.distance_array_from_index(router.edge_index(ab))
    assert row[router.edge_index(bc)] == pytest.approx(10)
    assert row[router.edge_index(ba)] == float("inf")
    relaxed = airport.routing_graph(RoutingConfig(max_turn_angle_deg=180))
    assert relaxed.graph.has_edge(ab, ba)
    assert not router.graph.has_edge(ab, ba)
    assert graph_id(airport) == before


def test_projection_preserves_parallel_keys_skips_degenerate_edges_and_orders_ties():
    airport, _ = straight_airport_graph()
    graph = airport.graph
    a, b = graph.nodes["1"]["pos"], graph.nodes["2"]["pos"]
    graph.add_edge("2", "1", key=3, geometry=LineString([b, a]))
    graph.add_edge("1", "1", key=2, geometry=LineString([a, b, a]))
    graph.add_edge("1", "2", key=4, geometry=LineString([a, a]))
    expected = [("1", "2", 0), ("1", "2", 3), ("2", "3", 1)]
    matcher = Matcher(airport)
    assert matcher.index.edge_ids == expected
    assert list(matcher.router_for("departure").lengths)[::2] == expected


def test_matcher_projects_once_and_reuses_router(monkeypatch):
    airport, _ = straight_airport_graph()
    config = MatchConfig(max_transition_turn_angle_deg=125, turn_tangent_sample_m=3)
    matcher = Matcher(airport, config)
    assert not matcher._routers
    monkeypatch.setattr(airport, "projected_edges", lambda: pytest.fail("duplicate projection"))
    router = matcher.router_for("departure")
    assert type(router) is RoutingGraph
    assert matcher.router_for("departure") is router
    assert router.max_turn_angle_deg == 125
    assert router.tangent_sample_m == 3
