"""Operational routing must constrain both observed states and unobserved bridges."""

import networkx as nx
import numpy as np
import pytest
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import (
    AirportGraph,
    RoutingConfig,
    graph_id,
    load_graph,
    save_graph,
)
from adsb_processing.airport_surface.models import normalize_surface_attributes
from adsb_processing.airport_surface.routing_rules import RoutingConflict

# Two runway intersections 2 and 3. 6 is the first public taxiway junction.
POINTS = {
    "1": (-10, 0),
    "2": (0, 0),
    "3": (10, 0),
    "4": (20, 0),
    "5": (0, 5),
    "6": (0, 10),
    "7": (0, 15),
    "8": (-10, 10),
    "9": (10, 10),
    "10": (0, -10),
    "11": (10, -10),
    "12": (0, 20),
    "13": (-10, -10),
}
BASE = ["1-2", "2-3", "3-4", "2-5", "5-6", "6-7", "6-8", "6-9", "2-10", "3-11", "7-12"]


def airport(roles=None, *, edges=BASE, flip=False):
    graph = nx.MultiGraph()
    for n, (x, y) in POINTS.items():
        graph.add_node(n, pos=(116 + x / 100000, 40 + y / 100000))
    for item in reversed(edges) if flip else edges:
        u, v = item.split("-")
        if flip:
            u, v = v, u
        attrs = {"aeroway": "taxiway"}
        if item in BASE[:3]:
            attrs.update(aeroway="runway", ref="09/27")
        if item == "7-12":
            attrs.update(aeroway="parking_position", ref="P")
        if item in (roles or {}):
            attrs["role"] = roles[item]
        graph.add_edge(
            u, v, key=0, geometry=LineString([graph.nodes[n]["pos"] for n in (u, v)]), **attrs
        )
    return AirportGraph(graph, Proj("EPSG:32650"))


def edge(name):
    u, v = name.split("-")
    return (u, v, 0)


def codes(g):
    return {i.code for i in g.routing_rules().issues}


@pytest.mark.parametrize("flip", [True, False])
def test_stands_and_interface_chains_are_oriented_independent_of_storage(flip):
    g = airport(flip=flip)
    dep = g.routing_graph("departure")
    arr = g.routing_graph("arrival")
    for s in ["12-7", "6-5", "5-2", "10-2", "11-3"]:
        u, v, k = edge(s)
        assert dep.directions((u, v, k)) == ((u, v, k),)
        assert arr.directions((u, v, k)) == ((v, u, k),)
    for s in ["6-7", "6-8", "6-9", "2-3"]:
        assert len(dep.directions(edge(s))) == len(arr.directions(edge(s))) == 2
    assert dep.directed_stand_edges(g.stand_to_edges["P"]) == {edge("12-7")}
    assert dep.rules is arr.rules
    assert dep.rules.edges[edge("5-6")].root == "2"
    assert dep.rules.edges[edge("5-6")].source == "inferred"


def test_no_direct_crossing_or_runway_shortcut_in_either_distance_representation():
    g = airport()
    legacy = g.routing_graph()
    assert legacy.graph.has_edge(edge("5-2"), edge("2-10"))
    assert legacy.route_tail(edge("5-2"), edge("3-11"))
    for movement in ("arrival", "departure"):
        r = g.routing_graph(movement)
        assert not r.graph.has_edge(edge("5-2"), edge("2-10"))
        assert not r.has_edge(edge("5-2")) or not r.has_edge(edge("3-11"))
        runway = edge("2-3")
        public = edge("6-7")
        start, target = (runway, public) if movement == "departure" else (public, runway)
        assert r.route_tail(start, target) is None
        assert np.isinf(r.distance_array_from_index(r.edge_index(start))[r.edge_index(target)])
        for e in r.graph:
            row = r.distance_array_from_index(r.edge_index(e))
            reachable = nx.single_source_dijkstra_path_length(r.graph, e, weight="length")
            for t in r.graph:
                assert row[r.edge_index(t)] == pytest.approx(reachable.get(t, np.inf))
    assert g.routing_graph("arrival").route_tail(edge("1-2"), edge("6-7"))
    assert g.routing_graph("departure").route_tail(edge("7-6"), edge("2-3"))


def test_exclusive_branches_and_intermediate_access_are_removed():
    g = airport(
        {"2-5": "rapid_exit", "5-6": "rapid_exit", "3-11": "runway_entry"}, edges=BASE + ["5-8"]
    )
    a = g.routing_graph("arrival")
    d = g.routing_graph("departure")
    for s in ("2-5", "5-6"):
        assert not d.directions(edge(s))
        assert a.directions(edge(s)) == (edge(s),)
        assert d.rules.edges[edge(s)].disabled_reason("departure") == "rapid_exit"
    assert not a.directions(edge("3-11"))
    assert d.directions(edge("3-11")) == (edge("11-3"),)
    assert d.directed_runway_interface_edges("2", [edge("2-5")], departure=True) == []
    assert not d.route_tail(edge("8-5"), edge("6-7"))
    assert a.route_tail(edge("1-2"), edge("5-6"))
    assert d.route_tail(edge("11-3"), edge("3-4"))


def test_explicit_tree_extension_and_normal_override():
    g = airport({"6-8": "runway_connector", "6-9": "runway_connector"})
    a = g.routing_graph("arrival")
    for e in ("6-8", "6-9"):
        assert a.directions(edge(e)) == (edge(e),)
    assert len(a.directions(edge("6-7"))) == 2
    g = airport({"5-6": "normal"})
    assert len(g.routing_graph("arrival").directions(edge("5-6"))) == 2


@pytest.mark.parametrize(
    "roles,extra,code",
    [
        ({"2-5": "normal"}, [], "normal_at_runway"),
        ({"8-9": "rapid_exit"}, ["8-9"], "orphan_connector"),
        ({"2-5": "rapid_exit", "5-6": "runway_entry"}, [], "disconnected_role"),
        (
            {"6-8": "runway_connector", "6-9": "runway_connector", "8-9": "runway_connector"},
            ["8-9"],
            "connector_cycle",
        ),
        ({"10-11": "runway_connector"}, ["10-11"], "multiple_roots"),
    ],
)
def test_conflicts_are_visible_and_cannot_be_bypassed_by_cached_preview(roles, extra, code):
    g = airport(roles, edges=BASE + extra)
    assert code in codes(g)
    preview = g.routing_graph("arrival", preview=True)
    for issue in g.routing_rules().issues:
        if issue.blocking:
            assert all(not preview.directions(e) for e in issue.edges)
    with pytest.raises(RoutingConflict):
        g.routing_graph("arrival")


def test_gap_and_unlinked_geometric_crossing_have_locations():
    g = airport({"5-6": "rapid_exit"}, edges=BASE + ["8-11"])
    assert {"unmarked_gap", "unlinked_crossing"} <= codes(g)
    assert all(i.edges for i in g.routing_rules().issues)


def test_normalization_and_storage(tmp_path):
    with pytest.raises(ValueError):
        airport({"2-5": "invalid"})
    with pytest.raises(ValueError):
        airport({"2-3": "rapid_exit"})
    assert "role" not in normalize_surface_attributes({"role": None}, edge=True)
    g = airport({"2-5": "rapid_exit", "5-6": "rapid_exit"})
    before = graph_id(g)
    assert before != graph_id(airport())
    g.routing_graph("departure")
    assert graph_id(g) == before
    save_graph(g, tmp_path / "g.json")
    other = load_graph(tmp_path / "g.json", verify_hash=True)
    assert graph_id(other) == before
    assert other.routing_rules() == g.routing_rules()


def test_cache_scoping_and_rebuild():
    g = airport()
    a = g.routing_graph("arrival")
    d = g.routing_graph("departure")
    assert g.routing_graph("arrival") is a
    assert a is not d
    assert g.routing_graph("arrival", RoutingConfig(max_turn_angle_deg=70)) is not a
    assert a._dist_rows is not d._dist_rows
    assert a._geoms[edge("1-2")] is d._geoms[edge("1-2")]
    assert g.copy().routing_graph("arrival") is not a
    assert g.__getstate__()["_routing_builder"] is None
    g.graph.edges[edge("5-6")]["role"] = "normal"
    g.rebuild_runway_interfaces()
    assert len(g.routing_graph("departure").directions(edge("5-6"))) == 2
    assert len(d.directions(edge("5-6"))) == 1
    with pytest.raises(ValueError):
        g.routing_graph("invalid")


def test_independent_marked_arms_stop_at_same_public_junction():
    g = airport({"6-9": "runway_connector", "5-6": "runway_connector"}, edges=BASE + ["3-9"])
    a = g.routing_graph("arrival")
    assert a.directions(edge("6-9")) == (edge("9-6"),)
    assert a.directions(edge("5-6")) == (edge("5-6"),)
    assert len(a.directions(edge("6-7"))) == 2


def test_parallel_edges_preserve_keys_and_do_not_count_as_unique_continuation():
    g = airport()
    g.graph.add_edge("5", "6", key=9, **g.graph.edges[edge("5-6")])
    g.rebuild_runway_interfaces()
    a = g.routing_graph("arrival")
    assert len(a.directions(edge("5-6"))) == 2
    assert len(a.directions(("5", "6", 9))) == 2


def test_submicron_rounding_at_shared_endpoint_does_not_hide_real_crossings():
    from adsb_processing.airport_surface.routing_rules import _crossings

    runway = edge("1-2")
    taxi = edge("2-5")
    r = LineString([(-10, 0), (1e-9, 0)])
    near = LineString([(0, -1e-9), (0, 1)])
    assert not _crossings(((runway, r), (taxi, near)), {runway})
    twice = LineString([(0, -1e-9), (0, 1), (-5, -1)])
    assert _crossings(((runway, r), (taxi, twice)), {runway})


def test_two_ended_stand_is_bidirectional_but_never_a_shortcut():
    g = airport(edges=BASE + ["12-8"])
    for movement in ("arrival", "departure"):
        r = g.routing_graph(movement)
        assert len(r.directions(edge("7-12"))) == 2
        for d in r.directions(edge("7-12")):
            if movement == "departure":
                assert r.graph.in_degree(d) == 0
            else:
                assert r.graph.out_degree(d) == 0
    isolated = airport(edges=[*BASE[:3], "7-12"])
    assert "ambiguous_stand" in codes(isolated)


def test_explicit_stand_node_resolves_two_connected_ends():
    g = airport(edges=BASE + ["12-8"])
    g.graph.nodes["12"]["aeroway"] = "parking_position"
    g.rebuild_stand_index()
    assert g.routing_graph("departure").directions(edge("7-12")) == (edge("12-7"),)


def test_unmarked_public_tail_is_not_an_extension_of_exclusive_segment():
    g = airport({"2-5": "rapid_exit"})
    assert not g.routing_graph("departure").directions(edge("2-5"))
    assert len(g.routing_graph("departure").directions(edge("5-6"))) == 2


def test_zbaa_preview_and_csr_agree_without_mutating_graph():
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "data" / "graphs" / "zbaa_final.json"
    if not path.is_file():
        pytest.skip("ZBAA graph fixture unavailable")
    g = load_graph(path)
    original = graph_id(g)
    rules = g.routing_rules()
    for movement in ("arrival", "departure"):
        r = g.routing_graph(movement, preview=True)
        assert r.graph.number_of_edges() == r._csr.nnz > 0
        assert set(r.graph) == {
            d for policy in rules.edges.values() for d in policy.directions(movement)
        }
        for node in rules.runway_nodes:
            for u, v in g.graph.edges(node):
                for key in g.graph[u][v]:
                    if g.graph[u][v][key].get("aeroway") == "taxiway":
                        forbidden = (u, v, key) if movement == "departure" else (v, u, key)
                        assert not r.has_edge(forbidden)
        for source, target in r.graph.edges:
            assert rules.allows(source, target, movement)
        if any(issue.blocking for issue in rules.issues):
            with pytest.raises(RoutingConflict):
                g.routing_graph(movement)
    assert graph_id(g) == original
