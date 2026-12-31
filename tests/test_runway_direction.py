"""Unit tests for single-direction runway inference from matched interface geometry."""

from __future__ import annotations

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.path_map import MatchConfig, Matcher, Path, match_batch


def _north_south_runway_graph(runway_ref: str = "18L/36R") -> tuple[AirportGraph, Transformer]:
    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    coords = {
        "1": to_wgs84.transform(450_000.0, 4_428_000.0),  # stand
        "2": to_wgs84.transform(450_100.0, 4_428_000.0),  # taxiway
        "3": to_wgs84.transform(450_200.0, 4_428_000.0),  # runway interface
        "4": to_wgs84.transform(450_200.0, 4_428_500.0),  # north runway
        "5": to_wgs84.transform(450_200.0, 4_427_500.0),  # south runway
    }
    raw = nx.MultiGraph()
    for node, pos in coords.items():
        raw.add_node(node, pos=pos)
    raw.add_edge(
        "1",
        "2",
        key=0,
        aeroway="parking_position",
        ref="101",
        geometry=LineString([coords["1"], coords["2"]]),
    )
    raw.add_edge(
        "2",
        "3",
        key=0,
        aeroway="taxiway",
        geometry=LineString([coords["2"], coords["3"]]),
    )
    raw.add_edge(
        "3",
        "4",
        key=0,
        aeroway="runway",
        ref=runway_ref,
        geometry=LineString([coords["3"], coords["4"]]),
    )
    raw.add_edge(
        "3",
        "5",
        key=0,
        aeroway="runway",
        ref=runway_ref,
        geometry=LineString([coords["3"], coords["5"]]),
    )
    return AirportGraph(raw, projection), to_wgs84


def _set_edge(graph, transform, node, x, y, *, key=0):
    raw = graph.graph
    raw.nodes[node]["pos"] = transform.transform(x, y)
    raw.edges[node, "3", key]["geometry"] = LineString(
        [raw.nodes[node]["pos"], raw.nodes["3"]["pos"]]
    )


@pytest.mark.parametrize(
    ("south_distance", "arrival", "departure"),
    [
        (500, None, None),  # Perpendicular intersection at midfield.
        (180, "18L", "36R"),
        (220, None, "36R"),
        (860, "36R", "18L"),
    ],
)
def test_perpendicular_interface_position(south_distance, arrival, departure):
    graph, transform = _north_south_runway_graph()
    _set_edge(graph, transform, "5", 450200, 4428000 - south_distance)
    _set_edge(graph, transform, "4", 450200, 4429000 - south_distance)
    graph.rebuild_runway_interfaces()
    dep = Path(graph, [("1", "2", 0), ("2", "3", 0)])
    arr = Path(graph, [("3", "2", 0), ("2", "1", 0)])
    for path, direction in ((dep, departure), (arr, arrival)):
        assert path.od.runway_direction == direction
        assert path.od.runway_ref == (direction or "18L/36R")


def test_different_edges_at_one_interface_and_threshold_override():
    graph, transform = _north_south_runway_graph("36R/18L")
    raw = graph.graph
    _set_edge(graph, transform, "2", 450180, 4428080)
    raw.add_node("6")
    raw.add_edge("3", "6", key=3, aeroway="taxiway")
    _set_edge(graph, transform, "6", 450180, 4427920, key=3)
    graph.rebuild_runway_interfaces()
    north = Path(graph, [("6", "3", 3)])
    south = Path(graph, [("2", "3", 0)])
    assert north.runway_direction(is_departure=True) == "36R"
    assert south.runway_direction(is_departure=True) == "18L"
    # Near the southern threshold, choose the longer takeoff run even on a south-facing entry.
    _set_edge(graph, transform, "5", 450200, 4427970)
    graph.rebuild_runway_interfaces()
    assert Path(graph, south.edges).runway_direction(is_departure=True) == "36R"
    assert Path(graph, [("3", "2", 0)]).runway_direction(is_departure=False) == "36R"


def test_east_west_runway_does_not_depend_on_northing():
    graph, transform = _north_south_runway_graph("09/27")
    _set_edge(graph, transform, "4", 450700, 4428000)
    _set_edge(graph, transform, "5", 449700, 4428000)
    _set_edge(graph, transform, "2", 450120, 4427980)
    graph.rebuild_runway_interfaces()
    assert Path(graph, [("2", "3", 0)]).runway_direction(is_departure=True) == "09"
    assert Path(graph, [("3", "2", 0)]).runway_direction(is_departure=False) == "27"


def test_shared_runway_intersection_does_not_invent_a_combined_label():
    graph, _ = _north_south_runway_graph()
    graph.graph.edges["3", "5", 0]["ref"] = "09/27"
    graph.rebuild_runway_interfaces()
    path = Path(graph, [("1", "2", 0), ("2", "3", 0)])
    assert path.od.runway_ref is None
    assert Matcher._decode_od(path, True).runways == ()


@pytest.mark.parametrize("partial", [False, True])
def test_direction_is_independent_of_track_and_reported_label(partial):
    from tests.test_path_map import make_flight

    graph, transform = _north_south_runway_graph()
    _set_edge(graph, transform, "2", 450180, 4427920)
    graph.graph.edges["1", "2", 0]["geometry"] = LineString(
        [graph.graph.nodes[n]["pos"] for n in ("1", "2")]
    )
    graph.rebuild_runway_interfaces()
    matcher = Matcher(graph, MatchConfig(candidate_radius=2))
    points = [(450090, 4427960), (450190, 4427960), (450195, 4427980)]
    for track, reported in [(180, None), (0, "18L")]:
        flight = make_flight(transform, points[1:] if partial else points)
        flight.stand = "101"
        flight.runway = reported
        for obs in flight.observations:
            obs.metadata["track"] = track
        (outcome,) = match_batch(matcher, [("one", flight)])
        assert outcome.status == "success"
        assert outcome.path.od.runway_direction == "36R"
        assert outcome.diagnostics.decoded_od.runway == "36R"
        assert outcome.runway_ref == (reported or "36R")
        assert outcome.diagnostics.stage == ("od_bounded" if partial else "trajectory")
        assert outcome.phase1_succeeded is (not partial)
        assert outcome.phase2_succeeded is (True if partial else None)
        if not partial:
            assert outcome.diagnostics.reported_runway == reported
        assert flight.runway == reported
