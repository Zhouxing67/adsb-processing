"""Paired runway crossings are through routes, never runway endpoints."""

import math
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_dual_matching import CONFIG, flight
from test_operational_routing import BASE, airport, edge

from adsb_processing.airport_surface import RoutingConfig, load_graph, save_graph
from adsb_processing.airport_surface.routing_rules import RoutingConflict
from adsb_processing.path_map import MapMatchingError, Matcher, Path, PathRecord
from adsb_processing.path_map.batch import ParallelBatchMatcher
from airport_workbench.graph.application import create_graph_app
from airport_workbench.graph.editor import EditorSession

ROLE = "runway_crossing"
PAIR = {"2-5": ROLE, "2-10": ROLE}


@pytest.mark.parametrize("flip", [True, False])
@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_only_paired_transitions_survive_at_runway(flip, movement):
    g = airport(PAIR, edges=BASE + ["2-8"], flip=flip)
    r = g.routing_graph(movement)
    assert len(r.directions(edge("5-6"))) == 2
    for name in PAIR:
        assert len(r.directions(edge(name))) == 2
        assert not r.can_reverse(edge(name))
    for left, right in [("5-2", "2-10"), ("10-2", "2-5")]:
        start, end = edge(left), edge(right)
        assert set(r.graph.successors(start)) == {end}
        assert set(r.graph.predecessors(end)) == {start}
        assert tuple(e.id for e in r.route_tail(start, end)) == (end,)
        row = r.distance_array_from_index(r.edge_index(start))
        assert row[r.edge_index(end)] == pytest.approx(r.lengths[end])
        runway = edge("2-3")
        if movement == "departure" and left == "10-2":
            # An unmarked third arm is still a legal entrance via the public taxiway.
            tail = r.route_tail(start, runway)
            assert [e.id for e in tail] == list(map(edge, ["2-5", "5-6", "6-8", "8-2", "2-3"]))
            assert row[r.edge_index(runway)] == pytest.approx(sum(r.lengths[e.id] for e in tail))
        else:
            assert math.isinf(row[r.edge_index(runway)])
    assert r.graph.has_edge(edge("1-2"), edge("2-3"))
    assert r.graph.has_edge(edge("3-2"), edge("2-1"))
    interface = g.runway_interface_at("2")
    dep = movement == "departure"
    assert r.directed_runway_interface_edges("2", interface.taxiway_edges, departure=dep) == [
        edge("8-2" if dep else "2-8")
    ]


@pytest.mark.parametrize(
    ("names", "extra", "code"),
    [
        (["2-5"], [], "incomplete_crossing"),
        (["5-6"], [], "orphan_crossing"),
        (["2-5", "2-8"], ["2-8"], "same_side_crossing"),
        ([*PAIR, "2-8"], ["2-8"], "ambiguous_crossing"),
        ([*PAIR, "10-11", "3-11"], ["10-11"], "ambiguous_crossing"),
        ([*PAIR, "5-6", "6-7", "6-8"], [], "ambiguous_crossing"),
    ],
)
def test_invalid_pairs_fail_closed(names, extra, code):
    g = airport(dict.fromkeys(names, ROLE), edges=BASE + extra)
    assert code in {issue.code for issue in g.routing_rules().issues if issue.blocking}
    for movement in ("arrival", "departure"):
        preview = g.routing_graph(movement, preview=True)
        assert all(not preview.directions(edge(name)) for name in names)
        with pytest.raises(RoutingConflict):
            g.routing_graph(movement)


def test_crossing_respects_turn_limit():
    g = airport({"2-8": ROLE, "2-10": ROLE}, edges=BASE + ["2-8"])
    r = g.routing_graph("arrival", RoutingConfig(max_turn_angle_deg=10))
    assert not r.graph.has_edge(edge("8-2"), edge("2-10"))


@pytest.mark.parametrize("dep", [True, False])
def test_matching_crosses_then_uses_separate_interface(dep):
    g = airport({**PAIR, "5-6": ROLE}, edges=BASE + ["10-11", "10-13"])
    movement = "departure" if dep else "arrival"
    nodes = [12, 5, 10, 11, 4]
    f = flight(g, movement, *(nodes if dep else nodes[::-1]))
    path = Matcher(g, CONFIG).map_flight(f)
    assert path.od.interface_node == "3"
    assert path.nodes == (
        ("12", "7", "6", "5", "2", "10", "11", "3")
        if dep
        else ("3", "11", "10", "2", "5", "6", "7", "12")
    )
    assert not g.routing_graph(movement).can_reverse(edge("5-6"))


@pytest.mark.parametrize("dep", [True, False])
def test_crossing_cannot_be_an_od_in_either_phase(dep):
    g = airport(PAIR, edges=[s for s in BASE if s != "3-11"])
    movement = "departure" if dep else "arrival"
    ids = ["12-7", "7-6", "6-5", "5-2"] if dep else ["2-5", "5-6", "6-7", "7-12"]
    partial = Path(g, list(map(edge, ids)))
    assert partial.od is None
    assert partial.endpoints(is_departure=dep) == ("P", None)
    assert partial.runway_direction(is_departure=dep) is None
    f = flight(g, movement, *([12, 5, 2] if dep else [2, 5, 12]))
    m = Matcher(g, CONFIG)
    for method in (m.get_od, m.map_flight):
        with pytest.raises(MapMatchingError, match="target runway interface"):
            method(f)
    assert Matcher(g, replace(CONFIG, routing_mode="legacy")).map_flight(f).od


def test_parallel_and_serial_comparison_preserve_endpoint_policy():
    g = airport(PAIR, edges=[s for s in BASE if s != "3-11"])
    f = flight(g, "departure", 12, 5, 2)
    for workers in (1, 2):
        with ParallelBatchMatcher(
            g, replace(CONFIG, routing_mode="legacy"), workers=workers
        ) as pool:
            (result,) = pool.match_iter([("legacy", f)])
            assert result.path.od.interface_node == "2"
            record = PathRecord.from_dict(result.path.to_record().to_dict())
            assert record.resolve(g).od == result.path.od
        with ParallelBatchMatcher(g, CONFIG, workers=workers) as pool:
            (result,) = pool.match_iter([("dual", f)])
            assert result.failure_type == "no_legal_path"


def test_workbench_preview_apply_reload_undo(tmp_path):
    editor = EditorSession(airport())
    before = editor.airport_graph.routing_graph("departure")
    edges = [dict(u="5", v="2", key=0), dict(u="2", v="10", key=0)]
    body = dict(expected_revision=0, edges=edges, role=ROLE)
    preview = "/api/graph/routing-preview"
    with TestClient(create_graph_app(editor)) as client:
        invalid = client.post(preview, json={**body, "edges": edges[:1]}).raise_for_status().json()
        assert invalid["issues"][0]["code"] == "incomplete_crossing"
        draft = client.post(preview, json=body).raise_for_status().json()
        marked = [r for r in draft["edges"] if r["role"] == ROLE]
        assert not draft["issues"] and len(marked) == 2
        for rule in marked:
            assert (
                set(rule["arrival"])
                == set(rule["departure"])
                == {rule["edge"]["u"], rule["edge"]["v"]}
            )
        assert editor.revision == 0
        client.post("/api/graph/edge-roles", json=body).raise_for_status()
        after = editor.airport_graph.routing_graph("departure")
        assert after is not before and after.graph.has_edge(edge("5-2"), edge("2-10"))
        saved = tmp_path / "crossing.json"
        save_graph(editor.airport_graph, saved)
        assert load_graph(saved, verify_hash=True).routing_rules() == after.rules
        client.post("/api/undo", json={"expected_revision": 1}).raise_for_status()
        assert not editor.airport_graph.routing_graph("arrival").graph.has_edge(
            edge("5-2"), edge("2-10")
        )
