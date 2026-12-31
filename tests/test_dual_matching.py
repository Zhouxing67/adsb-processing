"""End-to-end movement selection, including unobserved bridges and worker reuse."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from flight_builders import make_flight
from test_operational_routing import BASE, airport, edge

from adsb_processing.airport_surface.routing_rules import RoutingConflict
from adsb_processing.path_map import MapMatchingError, MatchConfig, Matcher, evaluate_path_coverage
from adsb_processing.path_map.batch import ParallelBatchMatcher, match_batch
from adsb_processing.path_map.engine.recovery import observation_xy

CONFIG = MatchConfig(candidate_radius=0.4)
EXIT = {"2-5": "rapid_exit", "5-6": "rapid_exit"}


def flight(g, movement, *nodes):
    return make_flight(
        movement,
        [g.graph.nodes[str(i)]["pos"] for i in nodes],
        movement=movement,
        stand="P",
        runway="09",
    )


def test_mixed_movement_exclusive_bridge_and_gaps():
    g = airport(EXIT, edges=[*BASE, "9-3"])
    m = Matcher(g, CONFIG)
    departing = flight(g, "departure", 12, 5, 5, 4)
    arriving = flight(g, "arrival", 1, 5, 12)
    path, d = m.match_with_diagnostics(departing)
    assert edge("9-3") in path.edge_ids
    assert (d.skipped_observations, d.longest_skipped_run) == (2, 2)
    assert m.map_flight(arriving).edge_ids == tuple(map(edge, ["2-5", "5-6", "6-7", "7-12"]))
    assert m.map_flight(departing).edge_ids == path.edge_ids
    assert m.router_for("arrival") is not m.router_for("departure")
    assert not m.router_for("departure").can_reverse(edge("12-7"))
    assert m.router_for("departure").can_reverse(edge("7-6"))
    assert m.router_for("arrival").has_edge(edge("2-5"))


@pytest.mark.parametrize(
    ("role", "movement"), [("rapid_exit", "departure"), ("runway_entry", "arrival")]
)
def test_filter_before_top_k_and_no_evidence(role, movement):
    g = airport(dict.fromkeys(EXIT, role))
    f = flight(g, movement, 5, 5)
    with pytest.raises(MapMatchingError) as exc:
        Matcher(g, CONFIG).map_flight(f)
    assert exc.value.code == "no_candidates"
    assert exc.value.diagnostics.longest_skipped_run == 2
    assert not exc.value.phase2_attempted
    m = Matcher(g, replace(CONFIG, candidate_radius=8, max_candidates=1))
    layers, _ = m._prepare_observation_layers(observation_xy(g.metric, f), movement == "departure")
    assert len(layers) == 2
    assert all(
        len(layer) == 1 and layer[0].edge_id in m.router_for(movement).available_edges
        for layer in layers
    )


def test_no_usable_runway_interface_does_not_fall_back():
    g = airport(EXIT, edges=[s for s in BASE if s not in {"2-10", "3-11"}])
    f = flight(g, "departure", 12, 7)
    for method in ("map_flight", "get_od"):
        with pytest.raises(MapMatchingError, match="target runway interface") as exc:
            getattr(Matcher(g, CONFIG), method)(f)
        assert exc.value.code == "no_legal_path"
    legacy = Matcher(g, replace(CONFIG, routing_mode="legacy"))
    assert edge("5-2") in legacy.map_flight(f).edge_ids
    assert legacy.router_for("departure") is legacy.router_for("arrival")


def test_no_crossing_even_when_only_one_observation_on_far_side():
    g = airport(edges=[*BASE, "10-11", "10-13"])
    f = flight(g, "departure", 12, 10)
    legacy = Matcher(g, replace(CONFIG, routing_mode="legacy"))
    assert edge("2-10") in legacy.map_flight(f).edge_ids
    with pytest.raises(MapMatchingError) as exc:
        Matcher(g, CONFIG).map_flight(f)
    assert exc.value.code == "no_legal_path"
    assert exc.value.phase2_attempted


def test_invalid_rules_are_not_per_flight_failures():
    g = airport({"2-5": "normal"})
    with pytest.raises(RoutingConflict):
        Matcher(g, CONFIG).map_flight(flight(g, "arrival", 1, 12))


def test_workers_match_serial_in_both_directions():
    g = airport(EXIT, edges=[*BASE, "9-3"])
    inputs = [
        ("a", flight(g, "arrival", 1, 5, 12)),
        ("d", flight(g, "departure", 12, 4)),
        ("blocked", flight(g, "departure", 5)),
    ]

    def run(workers):
        with ParallelBatchMatcher(g, CONFIG, workers=workers, chunk_size=1) as pool:
            return {
                o.key: (o.path.edge_ids if o.path else o.failure_type)
                for o in pool.match_iter(inputs)
            }

    expected = run(1)
    assert expected["blocked"] == "no_candidates"
    assert edge("9-3") in expected["d"]
    assert edge("2-5") in expected["a"]
    assert run(2) == expected


def test_evaluate_uses_complete_projection_once_and_keeps_diagnostics(monkeypatch):
    graph = airport(EXIT, edges=[*BASE, "9-3"])
    matcher = Matcher(graph, CONFIG)
    item = flight(graph, "departure", 12, 5, 5, 4)
    path, diagnostics = matcher.match_with_diagnostics(item)
    expected = evaluate_path_coverage(path, item, edge_xy_lookup=matcher.index.projected_edge_xy)
    assert diagnostics.skipped_observations == 2
    project = Mock(wraps=graph.metric.project_point_arrays)
    monkeypatch.setattr(graph.metric, "project_point_arrays", project)

    result = matcher.evaluate(item)
    project.assert_called_once_with(item.observations)
    assert result.path.edge_ids == path.edge_ids
    assert result.diagnostics == diagnostics
    assert result.coverage == expected
    assert result.coverage.total_points == 4

    project.reset_mock()
    outcome = next(match_batch(matcher, [("dep", item)]))
    project.assert_called_once_with(item.observations)
    assert outcome.coverage_ratio == expected.coverage_ratio
    assert outcome.max_gap_m == expected.max_gap_m
    assert outcome.diagnostics == diagnostics

    project.reset_mock()
    with pytest.raises(MapMatchingError, match="direction"):
        matcher.evaluate(replace(item, movement=None))
    project.assert_not_called()
    with pytest.raises(MapMatchingError) as exc:
        matcher.evaluate(flight(graph, "departure", 5, 5))
    assert exc.value.code == "no_candidates"
    project.assert_called_once()


@pytest.mark.parametrize("error", [AttributeError, KeyError, ValueError, RuntimeError])
def test_coverage_failure_boundary(monkeypatch, error):
    graph = airport(EXIT, edges=[*BASE, "9-3"])
    matcher = Matcher(graph, CONFIG)
    item = flight(graph, "arrival", 1, 5, 12)
    lookup = Mock(side_effect=error("coverage"))
    monkeypatch.setattr(matcher.index, "projected_edge_xy", lookup)
    path, diagnostics = matcher.match_with_diagnostics(item)
    lookup.assert_not_called()
    if error is RuntimeError:
        with pytest.raises(RuntimeError, match="coverage"):
            next(match_batch(matcher, [("arr", item)]))
        return
    outcome = next(match_batch(matcher, [("arr", item)]))
    assert lookup.called
    assert outcome.status == "success"
    assert outcome.path.edge_ids == path.edge_ids
    assert outcome.diagnostics == diagnostics
    assert outcome.coverage_ratio is outcome.max_gap_m is None
