from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import Mock

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString, Point

from adsb_processing.airport_surface import AirportGraph, graph_id, load_graph, save_graph
from adsb_processing.flight import Flight, MatchTrack, MovementType
from adsb_processing.path_map import (
    MapMatchingError,
    MapMatchingFailure,
    MatchConfig,
    Matcher,
    Path,
    PathGraphMismatch,
    PathRecord,
    get_od,
)
from tests.flight_database_fixture import create_flight_database


def straight_airport_graph() -> tuple[AirportGraph, Transformer]:
    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    projected_positions = {
        "1": (450_000.0, 4_428_000.0),
        "2": (450_010.0, 4_428_000.0),
        "3": (450_020.0, 4_428_000.0),
    }
    positions = {
        node: to_wgs84.transform(*position) for node, position in projected_positions.items()
    }
    graph = nx.MultiGraph()
    for node, position in positions.items():
        graph.add_node(node, pos=position)
    graph.add_edge("1", "2", key=0, geometry=LineString([positions["1"], positions["2"]]))
    graph.add_edge("2", "3", key=1, geometry=LineString([positions["2"], positions["3"]]))
    return AirportGraph(graph, projection), to_wgs84


def straight_od_graph() -> tuple[AirportGraph, Transformer]:
    airport_graph, transform = straight_airport_graph()
    graph = airport_graph.graph
    graph.edges["1", "2", 0].update(aeroway="parking_position", ref="009")
    graph.edges["2", "3", 1]["aeroway"] = "taxiway"
    graph.add_node("5", pos=transform.transform(450_030, 4_428_000))
    graph.add_edge(
        "3",
        "5",
        aeroway="runway",
        ref="01/19",
        geometry=LineString([graph.nodes["3"]["pos"], graph.nodes["5"]["pos"]]),
    )
    airport_graph.rebuild_stand_index()
    airport_graph.rebuild_runway_interfaces()
    return airport_graph, transform


@pytest.mark.parametrize("direction", [MovementType.ARRIVAL, MovementType.DEPARTURE])
def test_get_od_uses_direction_and_preserves_physical_runway(direction):
    from dataclasses import replace

    graph, transform = straight_od_graph()
    points = [(450_001, 4_428_000), (450_026, 4_428_000)]
    departure = direction == MovementType.DEPARTURE
    flight = make_flight(transform, points if departure else points[::-1], movement=direction.value)
    config = MatchConfig(candidate_radius=1)
    reported = get_od(graph, replace(flight, movement=None), direction, config=config)
    expected = ("009", "01") if departure else ("01", "009")
    assert (reported.origin, reported.destination) == expected
    assert reported.runway_source == "reported"
    inferred = Matcher(graph, config).get_od(replace(flight, runway=None))
    assert inferred.runway_source == "inferred"
    assert inferred.runway_ref == "01/19"
    assert graph.graph.edges[inferred.runway_hit_edge]["aeroway"] == "runway"

    with pytest.raises(MapMatchingError) as conflict:
        get_od(
            graph,
            replace(flight, movement=None, od_error="Conflicting OD fields: runway"),
            direction,
        )
    assert conflict.value.code == MapMatchingFailure.INVALID_OD
    with pytest.raises(MapMatchingError) as mismatch:
        get_od(graph, flight, "arrival" if departure else "departure")
    assert mismatch.value.code == MapMatchingFailure.INVALID_OD


def test_reusing_matcher_does_not_mutate_graph_or_change_result():
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(
        to_wgs84,
        [(x, 4_428_000.0) for x in (450_001.0, 450_009.0, 450_019.0)],
        movement="departure",
    )
    matcher = Matcher(
        airport_graph,
        MatchConfig(candidate_radius=3, max_candidates=3, gps_sigma=2),
    )
    original_nodes = tuple(airport_graph.graph.nodes)
    original_edges = tuple(airport_graph.graph.edges(keys=True))

    results = [matcher.map_flight(flight).edge_ids for _ in range(20)]

    assert all(result == results[0] for result in results)
    assert tuple(airport_graph.graph.nodes) == original_nodes
    assert tuple(airport_graph.graph.edges(keys=True)) == original_edges
    assert nx.is_frozen(matcher.router_for("departure").graph)


def make_flight(
    to_wgs84: Transformer, points: list[tuple[float, float]], *, movement="departure"
) -> Flight:
    from flight_builders import make_flight as build_flight

    lon_lat = [to_wgs84.transform(x, y) for x, y in points]
    resolved_movement = movement.value if isinstance(movement, MovementType) else movement
    return build_flight(
        "test",
        lon_lat,
        movement=resolved_movement,
        step_seconds=5,
        stand="009",
        runway="01",
    )


def robust_matcher(airport_graph: AirportGraph) -> Matcher:
    return Matcher(
        airport_graph,
        MatchConfig(
            candidate_radius=30,
            max_candidates=10,
            gps_sigma=5,
        ),
    )


@pytest.mark.parametrize("departure", [True, False])
@pytest.mark.parametrize("detour", [True, False])
def test_fixed_od_finds_legal_alternative_or_reports_failure(departure, detour):
    airport_graph, to_wgs84 = straight_airport_graph()
    graph = airport_graph.graph
    x, y = 450_000, 4_428_000
    positions = {"3": (x + 2, y + 1), "4": (x + 10, y + 10), "5": (x - 8, y + 1)}
    for node, position in positions.items():
        graph.add_node(node, pos=to_wgs84.transform(*position))
    graph.edges["1", "2", 0].update(aeroway="parking_position", ref="009")
    links = [("2", "3", 1, "taxiway"), ("3", "5", 2, "runway")]
    if detour:
        links.extend([("2", "4", 3, "taxiway"), ("4", "3", 4, "taxiway")])
    for u, v, key, kind in links:
        graph.add_edge(
            u,
            v,
            key=key,
            aeroway=kind,
            geometry=LineString([graph.nodes[u]["pos"], graph.nodes[v]["pos"]]),
        )
    for _, _, data in graph.edges(data=True):
        if data.get("aeroway") == "runway":
            data["ref"] = "01/19"
    airport_graph.rebuild_stand_index()
    airport_graph.rebuild_runway_interfaces()
    expected = [("1", "2", 0), ("2", "4", 3), ("4", "3", 4)]
    # The only observation lies inside the stand edge. Neither endpoint is observed.
    if not departure:
        expected = [(v, u, key) for u, v, key in reversed(expected)]
    flight = make_flight(to_wgs84, [(x + 6, y)], movement="departure" if departure else "arrival")
    matcher = Matcher(
        airport_graph,
        MatchConfig(candidate_radius=0.5, max_transition_turn_angle_deg=150.0),
    )

    if detour:
        path = matcher.map_flight(flight)
        assert path.edge_ids == tuple(expected)
    else:
        with pytest.raises(MapMatchingError, match="No turn-constrained path"):
            matcher.map_flight(flight)


@pytest.mark.parametrize(
    "movement,suffix",
    [
        ("departure", "dep"),
        ("arrival", "arr"),
    ],
)
def test_database_flight_matches_using_its_od(tmp_path, movement, suffix):
    airport_graph, to_wgs84 = straight_airport_graph()
    graph = airport_graph.graph
    graph.edges["1", "2", 0].update(aeroway="parking_position", ref="009")
    graph.edges["2", "3", 1]["aeroway"] = "taxiway"
    x, y = 450_000, 4_428_000
    graph.add_node("5", pos=to_wgs84.transform(x + 30, y))
    graph.add_edge(
        "3",
        "5",
        aeroway="runway",
        ref="01/19",
        geometry=LineString([graph.nodes["3"]["pos"], graph.nodes["5"]["pos"]]),
    )
    graph.add_edge(
        "2",
        "5",
        aeroway="taxiway",
        geometry=LineString(
            [graph.nodes["2"]["pos"], to_wgs84.transform(x + 20, y + 10), graph.nodes["5"]["pos"]]
        ),
    )
    airport_graph.rebuild_stand_index()
    airport_graph.rebuild_runway_interfaces()

    del suffix, tmp_path
    points = [x + 12, x + 18, x + 26]
    expected = (("1", "2", 0), ("2", "3", 1))
    if movement == "arrival":
        points.reverse()
        expected = tuple((v, u, key) for u, v, key in reversed(expected))
    from dataclasses import replace

    from flight_builders import make_flight as build_flight

    sample_flight = build_flight(
        "flight",
        [to_wgs84.transform(px, y) for px in points],
        movement=movement,
        start_time=datetime(2025, 12, 31, 16, 0, 0, tzinfo=timezone.utc),
        step_seconds=1,
        number="CA123",
        observation_metadata=[{}, {"track": 190.0}, {}],
        sche_dep=datetime(2026, 1, 1, tzinfo=timezone.utc),
        stand="009",
        runway="01",
    )
    database = create_flight_database(
        [sample_flight],
        movement_types=[movement],
    )
    try:
        matcher = Matcher(airport_graph, MatchConfig(candidate_radius=0.5))
        full_flight = database.observations.flight(movement, "flight")
        assert (full_flight.stand_ref, full_flight.runway_ref) == ("009", "01")
        assert full_flight.number == "CA123"
        assert full_flight.sche_dep == datetime(2026, 1, 1, tzinfo=timezone.utc)
        assert full_flight.observations[0].timestamp == datetime(
            2025, 12, 31, 16, tzinfo=timezone.utc
        )
        assert full_flight.actual_dep is None
        assert matcher.map_flight(full_flight).edge_ids == expected

        flight = next(database.observations.iterate(movement, None))
        assert isinstance(flight, MatchTrack)
        assert flight.points[1].track == 190.0
        assert (flight.stand_ref, flight.runway_ref) == ("009", "01")
        assert matcher.map_flight(flight).edge_ids == expected
    finally:
        database.close()
    missing_runway = replace(flight, runway=None)
    assert matcher.map_flight(missing_runway).edge_ids == expected
    missing_stand = replace(flight, stand=None)
    with pytest.raises(MapMatchingError, match="Missing flight OD"):
        matcher.map_flight(missing_stand)


@pytest.mark.parametrize(
    "missing_points",
    [
        [(450_010, 4_428_500)],
        [(450_005, 4_428_500), (450_015, 4_428_500)],
    ],
)
def test_observations_without_candidates_are_skipped(missing_points):
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(
        to_wgs84,
        [
            (450_001, 4_428_000),
            *missing_points,
            (450_019, 4_428_000),
        ],
    )

    path = robust_matcher(airport_graph).map_flight(flight)

    assert path.edge_ids == (("1", "2", 0), ("2", "3", 1))


def test_candidate_radius_finds_candidates_across_the_complete_range():
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(
        to_wgs84,
        [(450_001, 4_428_010), (450_019, 4_428_010)],
    )

    path = robust_matcher(airport_graph).map_flight(flight)

    assert path.edge_ids == (("1", "2", 0), ("2", "3", 1))


def test_complete_radius_keeps_farther_candidate_when_near_candidate_exists():
    airport_graph, _ = straight_airport_graph()
    matcher = robust_matcher(airport_graph)

    candidates = matcher._candidates(0, Point(450_001, 4_428_000))

    assert [candidate.edge_id for candidate in candidates] == [
        ("1", "2", 0),
        ("2", "3", 1),
    ]
    assert [candidate.distance for candidate in candidates] == pytest.approx([0, 9])


def test_candidate_search_respects_max_candidates_after_distance_sorting():
    airport_graph, _ = straight_airport_graph()
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=30, max_candidates=1))

    candidates = matcher._candidates(0, Point(450_001, 4_428_000))

    assert len(candidates) == 1
    assert candidates[0].edge_id == ("1", "2", 0)


def test_self_loop_edges_are_excluded_by_candidate_index():
    airport_graph, _ = straight_airport_graph()
    pos = airport_graph.graph.nodes["1"]["pos"]
    airport_graph.graph.add_edge(
        "1",
        "1",
        key=2,
        geometry=LineString([pos, (pos[0] + 0.0001, pos[1]), pos]),
    )
    matcher = robust_matcher(airport_graph)
    assert all(edge[0] != edge[1] for edge in matcher.index.edge_ids)


def test_all_observations_without_candidates_still_fail():
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(
        to_wgs84,
        [(450_001, 4_428_500), (450_019, 4_428_500)],
    )

    with pytest.raises(MapMatchingError, match="got 0"):
        robust_matcher(airport_graph).map_flight(flight)


def test_one_observation_can_match_with_od():
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(
        to_wgs84,
        [(450_001, 4_428_000), (450_019, 4_428_500)],
    )

    assert robust_matcher(airport_graph).map_flight(flight).nodes == ("1", "2", "3")


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_distance_configuration_must_be_finite_and_positive(value):
    with pytest.raises(ValueError, match="finite and positive"):
        MatchConfig(candidate_radius=value)


@pytest.mark.parametrize("value", [0, -1, 181, float("inf"), float("nan")])
def test_turn_angle_configuration_must_be_finite_and_bounded(value):
    with pytest.raises(ValueError, match="max_transition_turn_angle_deg"):
        MatchConfig(max_transition_turn_angle_deg=value)


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_turn_sample_configuration_must_be_finite_and_positive(value):
    with pytest.raises(ValueError, match="finite and positive"):
        MatchConfig(turn_tangent_sample_m=value)


@pytest.mark.parametrize("value", [True, 0, -1, 1.5])
def test_max_candidates_must_be_a_positive_integer(value):
    with pytest.raises(ValueError, match="positive integer"):
        MatchConfig(max_candidates=value)


def test_path_geometry_preserves_forward_reverse_and_repeated_order():
    airport_graph, _ = straight_airport_graph()
    path = Path(
        airport_graph,
        [("1", "2", 0), ("2", "1", 0), ("1", "2", 0)],
    )

    assert list(path.geometry.coords) == [
        airport_graph.graph.nodes[node]["pos"] for node in ("1", "2", "1", "2")
    ]


def test_path_geometry_preserves_closed_loop_and_repeated_edge_order():
    airport_graph, _ = straight_airport_graph()
    positions = nx.get_node_attributes(airport_graph.graph, "pos")
    airport_graph.graph.add_edge(
        "3", "1", key=2, geometry=LineString([positions["3"], positions["1"]])
    )
    path = Path(
        airport_graph,
        [("1", "2", 0), ("2", "3", 1), ("3", "1", 2), ("1", "2", 0)],
    )

    assert list(path.geometry.coords) == [positions[node] for node in ("1", "2", "3", "1", "2")]


def test_path_rejects_ambiguous_self_loop_direction():
    airport_graph, _ = straight_airport_graph()
    position = airport_graph.graph.nodes["1"]["pos"]
    airport_graph.graph.add_edge(
        "1",
        "1",
        key=2,
        geometry=LineString([position, (position[0] + 0.00001, position[1]), position]),
    )

    with pytest.raises(ValueError, match="Self-loop path direction is not supported"):
        Path(airport_graph, [("1", "1", 2)])


@pytest.mark.parametrize(
    "offsets",
    [
        [8, 7, 7, 6],
        [8, 8, 7, 6],
        [8, 7, 6, 6],
    ],
)
def test_repeated_positions_do_not_add_false_traversals(offsets):
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(
        to_wgs84,
        [(450_000 + offset, 4_428_000) for offset in offsets],
        movement="arrival",
    )

    path = robust_matcher(airport_graph).map_flight(flight)

    assert path.edge_ids == (("3", "2", 1), ("2", "1", 0))


def test_stationary_observations_can_match_with_od():
    airport_graph, to_wgs84 = straight_od_graph()
    flight = make_flight(to_wgs84, [(450_007, 4_428_000)] * 3)

    assert robust_matcher(airport_graph).map_flight(flight).nodes == ("1", "2", "3")


def test_path_record_round_trip_resolves_against_same_graph(tmp_path):
    airport_graph, _ = straight_airport_graph()
    path = Path(airport_graph, [("1", "2", 0), ("2", "3", 1)])
    record = PathRecord.from_path(path)
    encoded = json.loads(json.dumps(record.to_dict()))

    graph_file = tmp_path / "graph.json"
    save_graph(airport_graph, graph_file)
    loaded_graph = load_graph(graph_file)
    restored = PathRecord.from_dict(encoded).resolve(loaded_graph)

    assert restored.edge_ids == path.edge_ids
    assert record.graph_id == graph_id(loaded_graph)


def test_path_record_rejects_modified_graph():
    airport_graph, _ = straight_airport_graph()
    record = PathRecord.from_path(Path(airport_graph, [("1", "2", 0)]))
    airport_graph.graph.edges["1", "2", 0]["ref"] = "1"

    with pytest.raises(PathGraphMismatch, match="Path requires graph"):
        record.resolve(airport_graph)


def pushback_airport_graph(*, with_detour_loop: bool) -> tuple[AirportGraph, Transformer]:
    projection = Proj(proj="utm", zone=50, ellps="WGS84")
    to_wgs84 = Transformer.from_proj(projection, AirportGraph.wgs84, always_xy=True)
    x0, y0 = 450_000.0, 4_428_000.0
    coords = {
        "1": (x0, y0 - 60),  # stand end
        "2": (x0, y0),  # junction A
        "3": (x0, y0 + 100),  # pushback point P
        "4": (x0 - 120, y0),  # runway interface R
        "5": (x0 - 220, y0),  # runway
    }
    graph = nx.MultiGraph()
    for node, (x, y) in coords.items():
        graph.add_node(node, pos=to_wgs84.transform(x, y))

    def add_line(u: str, v: str, key: int, pts: list[tuple[float, float]], **attrs) -> None:
        graph.add_edge(
            u,
            v,
            key=key,
            geometry=LineString([to_wgs84.transform(x, y) for x, y in pts]),
            **attrs,
        )

    add_line("1", "2", 0, [coords["1"], coords["2"]], aeroway="parking_position", ref="009")
    add_line("2", "3", 0, [coords["2"], coords["3"]], aeroway="taxiway")
    add_line("2", "4", 0, [coords["2"], coords["4"]], aeroway="taxiway")
    add_line("4", "5", 0, [coords["4"], coords["5"]], aeroway="runway", ref="01/19")
    if with_detour_loop:
        # A 300m detour bulb east of P that returns to P heading south.
        d1 = (x0 + 60, y0 + 160)
        d2 = (x0 + 120, y0 + 80)
        graph.add_node("6", pos=to_wgs84.transform(*d1))
        graph.add_node("7", pos=to_wgs84.transform(*d2))
        add_line("3", "6", 0, [coords["3"], d1], aeroway="taxiway")
        add_line("6", "7", 0, [d1, d2], aeroway="taxiway")
        add_line("7", "3", 0, [d2, coords["3"]], aeroway="taxiway")
    return AirportGraph(graph, projection), to_wgs84


def test_departure_allows_single_pushback_reversal_without_detour_loop():
    airport_graph, to_wgs84 = pushback_airport_graph(with_detour_loop=True)
    x0, y0 = 450_000.0, 4_428_000.0
    # Push back north to y0+80, reverse in place, then taxi south to A and west to R.
    flight = make_flight(
        to_wgs84,
        [(x0, y0 + 20), (x0, y0 + 80), (x0, y0 + 40), (x0 - 60, y0)],
        movement="departure",
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=20))

    path = matcher.map_flight(flight)

    assert path.edge_ids == (("1", "2", 0), ("2", "3", 0), ("3", "2", 0), ("2", "4", 0))


def test_arrival_does_not_allow_in_place_reversal():
    airport_graph, to_wgs84 = pushback_airport_graph(with_detour_loop=False)
    x0, y0 = 450_000.0, 4_428_000.0
    flight = make_flight(
        to_wgs84,
        [(x0 - 60, y0), (x0, y0 + 40), (x0, y0 + 80), (x0, y0 + 20)],
        movement="arrival",
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=20))

    with pytest.raises(MapMatchingError, match="No turn-constrained path"):
        matcher.map_flight(flight)


def test_runway_roll_observations_disambiguate_symmetric_runway_entries():
    projection = Proj(proj="utm", zone=50, ellps="WGS84")
    to_wgs84 = Transformer.from_proj(projection, AirportGraph.wgs84, always_xy=True)
    x0, y0 = 450_000.0, 4_428_000.0
    coords = {
        "1": (x0 - 150, y0),  # stand
        "2": (x0 - 80, y0),  # taxiway junction
        "3": (x0, y0 + 50),  # north runway entry (slightly longer curved branch)
        "4": (x0, y0 - 40),  # south runway entry (slightly shorter branch)
        "5": (x0, y0 + 250),  # runway north end
        "6": (x0, y0 - 250),  # runway south end
    }
    graph = nx.MultiGraph()
    for node, (x, y) in coords.items():
        graph.add_node(node, pos=to_wgs84.transform(x, y))

    def add_line(u: str, v: str, key: int, pts: list[tuple[float, float]], **attrs) -> None:
        graph.add_edge(
            u,
            v,
            key=key,
            geometry=LineString([to_wgs84.transform(x, y) for x, y in pts]),
            **attrs,
        )

    add_line("1", "2", 0, [coords["1"], coords["2"]], aeroway="parking_position", ref="009")
    add_line("2", "3", 0, [coords["2"], (x0 - 20, y0 + 10), coords["3"]], aeroway="taxiway")
    add_line("2", "4", 0, [coords["2"], (x0 - 20, y0 - 10), coords["4"]], aeroway="taxiway")
    add_line("6", "4", 0, [coords["6"], coords["4"]], aeroway="runway", ref="01/19")
    add_line("4", "3", 0, [coords["4"], coords["3"]], aeroway="runway", ref="01/19")
    add_line("3", "5", 0, [coords["3"], coords["5"]], aeroway="runway", ref="01/19")
    airport_graph = AirportGraph(graph, projection)

    from dataclasses import replace

    # Departure rolls north on the runway; missing runway_ref should still match north entry
    # and trim runway edges from the returned path.
    flight = replace(
        make_flight(
            to_wgs84,
            [(x0 - 110, y0), (x0 - 85, y0), (x0, y0 + 80), (x0, y0 + 160)],
            movement="departure",
        ),
        runway=None,
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=30))

    path = matcher.map_flight(flight)

    assert path.edge_ids == (("1", "2", 0), ("2", "3", 0))


def test_missing_runway_ref_requires_runway_end_observation():
    from dataclasses import replace

    airport_graph, to_wgs84 = pushback_airport_graph(with_detour_loop=False)
    x0, y0 = 450_000.0, 4_428_000.0
    # Track stops on a non-interface taxiway (2->3) without reaching the runway interface,
    # and runway_ref is missing.
    flight = replace(
        make_flight(
            to_wgs84,
            [(x0, y0 - 20), (x0, y0 + 40)],
            movement="departure",
        ),
        runway=None,
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=20, runway_inference_radius_m=20))

    with pytest.raises(MapMatchingError, match="Missing flight OD") as exc_info:
        matcher.map_flight(flight)

    assert exc_info.value.code is MapMatchingFailure.MISSING_OD


def test_missing_runway_ref_infers_nearby_runway_within_inference_radius():
    from dataclasses import replace

    airport_graph, to_wgs84 = pushback_airport_graph(with_detour_loop=False)
    x0, y0 = 450_000.0, 4_428_000.0
    # Endpoint (x0, y0 + 40) is ~126.5m from runway (4->5): outside candidate_radius=20,
    # but within default runway_inference_radius_m=300.
    flight = replace(
        make_flight(
            to_wgs84,
            [(x0, y0 - 20), (x0, y0 + 40)],
            movement="departure",
        ),
        runway=None,
    )
    matcher = Matcher(
        airport_graph,
        MatchConfig(candidate_radius=20, runway_inference_radius_m=300),
    )

    od = matcher.get_od(flight)
    path = matcher.map_flight(flight)

    assert od.runway_source == "inferred"
    assert od.runway_ref == "01/19"
    assert path.od is not None
    assert path.od.stand_ref == "009"
    assert path.od.runway_refs == frozenset({"01", "19"})


@pytest.mark.parametrize("movement", ["departure", "arrival"])
def test_phase1_pure_trajectory_succeeds_without_od_labels(movement):
    from dataclasses import replace

    airport_graph, to_wgs84 = straight_od_graph()
    # Points traverse stand (1->2), runway-interface taxiway (2->3), and runway roll (3->5).
    points = [(450_002, 4_428_000), (450_015, 4_428_000), (450_026, 4_428_000)]
    expected = (("1", "2", 0), ("2", "3", 1))
    if movement == "arrival":
        points = points[::-1]
        expected = (("3", "2", 1), ("2", "1", 0))
    base = make_flight(to_wgs84, points, movement=movement)
    unlabeled = replace(
        base,
        stand=None,
        runway=None,
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=1.0))

    path, diagnostics = matcher.match_with_diagnostics(unlabeled)

    assert path.edge_ids == expected
    assert diagnostics.decoded_od.stand == "009"
    assert diagnostics.decoded_od.runway is None  # Physical 01/19, ambiguous direction.


@pytest.mark.parametrize("label", ["01/19", "01/99"])
def test_reported_runway_must_be_a_single_designator(label):
    graph, transform = straight_od_graph()
    flight = make_flight(transform, [(450_002, 4_428_000), (450_015, 4_428_000)])
    flight.runway = label
    matcher = Matcher(graph, MatchConfig(candidate_radius=2.0))
    with pytest.raises(MapMatchingError) as exc_info:
        matcher.match_with_diagnostics(flight)
    assert exc_info.value.code == MapMatchingFailure.UNKNOWN_OD
    assert exc_info.value.diagnostics.conflicts == ("runway",)
    assert exc_info.value.diagnostics.decoded_od.runways == ("01", "19")


def test_conflicting_source_labels_keep_phase1_evidence_but_fail_formal_match():
    from adsb_processing.path_map import match_batch

    graph, transform = straight_od_graph()
    flight = make_flight(transform, [(450_002, 4_428_000), (450_015, 4_428_000)])
    flight.od_error = "Conflicting OD fields: stand"
    matcher = Matcher(graph, MatchConfig(candidate_radius=1.0))

    outcome, = match_batch(matcher, [("A", flight)])
    assert outcome.failure_type == "invalid_od"
    assert outcome.phase1_succeeded is False
    assert outcome.phase2_succeeded is None
    assert outcome.path is None
    assert outcome.diagnostics.decoded_od.stand == "009"


def test_phase1_runway_only_evidence_survives_missing_stand_failure():
    from adsb_processing.path_map import match_batch

    graph, transform = straight_od_graph()
    flight = make_flight(transform, [(450_012, 4_428_000), (450_018, 4_428_000)])
    flight.stand = None
    flight.observations[-1].metadata["track"] = 190
    matcher = Matcher(graph, MatchConfig(candidate_radius=1.0))

    outcome, = match_batch(matcher, [("A", flight)])
    assert outcome.status == "failed"
    assert outcome.phase1_succeeded is False
    assert outcome.phase2_succeeded is False
    assert outcome.runway_ref == "01"
    assert outcome.diagnostics.phase1_result == "incomplete_od"
    assert outcome.diagnostics.decoded_od.stand is None
    assert outcome.diagnostics.decoded_od.runway is None
    assert outcome.diagnostics.decoded_od.runways == ("01", "19")


def test_phase1_falls_back_to_phase2_when_pure_path_conflicts_with_reported_stand(monkeypatch):
    airport_graph, to_wgs84 = straight_od_graph()
    graph = airport_graph.graph
    x, y = 450_000.0, 4_428_000.0
    # Add a second stand "010" attached to junction "2" so Phase 1 naturally lands on "010".
    graph.add_node("6", pos=to_wgs84.transform(x + 10, y - 10))
    graph.add_edge(
        "6",
        "2",
        key=0,
        aeroway="parking_position",
        ref="010",
        geometry=LineString([graph.nodes["6"]["pos"], graph.nodes["2"]["pos"]]),
    )
    airport_graph.rebuild_stand_index()
    airport_graph.rebuild_runway_interfaces()

    # Observations clearly lie on stand "010" -> taxiway "2->3", but label reports stand "009".
    flight = make_flight(
        to_wgs84,
        [(x + 10, y - 5), (x + 15, y)],
        movement="departure",
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=2.0))

    # Label is trusted: Phase 1 (stand "010") is rejected and Phase 2 enforces stand "009".
    project = Mock(wraps=airport_graph.metric.project_point_arrays)
    monkeypatch.setattr(airport_graph.metric, "project_point_arrays", project)
    result = matcher.evaluate(flight)
    project.assert_called_once()
    assert result.coverage is not None and result.coverage.total_points == 2
    path, diagnostics = result.path, result.diagnostics
    assert diagnostics.stage == "od_bounded"
    assert diagnostics.conflicts == ("stand",)
    assert diagnostics.decoded_od.stand == "010"
    assert diagnostics.skipped_observations == diagnostics.longest_skipped_run == 1
    only_wrong_stand = make_flight(to_wgs84, [(x + 10, y - 5)], movement="departure")
    with pytest.raises(MapMatchingError) as exc:
        matcher.map_flight(only_wrong_stand)
    assert exc.value.code == "no_candidates"
    assert exc.value.phase2_attempted
    # With more radius a valid neighbour is available behind the top-1 stand.
    wider = Matcher(airport_graph, MatchConfig(candidate_radius=6, max_candidates=1))
    assert wider.match_with_diagnostics(flight)[1].skipped_observations == 0
    assert path.od.stand_ref == "009"
    assert diagnostics.reported_stand == "009"

    flight.runway = "99"
    from adsb_processing.path_map.batch import match_batch

    result = next(match_batch(matcher, [("A", flight)]))
    assert result.status == "failed" and result.path is None
    assert result.phase1_succeeded is False
    assert result.phase2_succeeded is False
    assert result.diagnostics.decoded_od.stand == "010"
    assert result.diagnostics.decoded_od.runway != "99"
    assert result.diagnostics.stage is None
    assert result.diagnostics.phase1_result == "label_conflict"
    with pytest.raises(MapMatchingError) as rejected:
        matcher.map_flight(flight)
    assert rejected.value.diagnostics is not None
    assert rejected.value.diagnostics.stage is None
    assert rejected.value.diagnostics.conflicts == ("stand", "runway")

    assert path.edge_ids[0] == ("1", "2", 0)
    assert path.edge_ids[-1] == ("2", "3", 1)


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_pushback_radius_configuration_must_be_finite_and_positive(value):
    with pytest.raises(ValueError, match="finite and positive"):
        MatchConfig(max_pushback_radius_m=value)


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_length_scale_configuration_must_be_finite_and_positive(value):
    with pytest.raises(ValueError, match="finite and positive"):
        MatchConfig(length_scale_m=value)


def _rapid_exit_reversal_graph() -> tuple[AirportGraph, Transformer]:
    projection = Proj(proj="utm", zone=50, ellps="WGS84")
    to_wgs84 = Transformer.from_proj(projection, AirportGraph.wgs84, always_xy=True)
    x0, y0 = 450_000.0, 4_428_000.0
    coords = {
        "1": (x0, y0),  # stand start
        "2": (x0, y0 + 60),  # stand exit onto northbound taxiway
        "3": (x0, y0 + 500),  # junction with backward-angled rapid-exit taxiway
        "4": (x0, y0 + 800),  # north taxiway turn into runway
        "5": (x0 - 80, y0 + 800),  # north runway interface
        "6": (x0 - 80, y0 + 360),  # rapid-exit runway interface (~150 deg from northbound)
    }
    graph = nx.MultiGraph()
    for node, (x, y) in coords.items():
        graph.add_node(node, pos=to_wgs84.transform(x, y))

    def add_line(u: str, v: str, key: int, **attrs) -> None:
        graph.add_edge(
            u,
            v,
            key=key,
            geometry=LineString([graph.nodes[u]["pos"], graph.nodes[v]["pos"]]),
            **attrs,
        )

    add_line("1", "2", 0, aeroway="parking_position", ref="009")
    add_line("2", "3", 0, aeroway="taxiway")
    add_line("3", "4", 0, aeroway="taxiway")
    add_line("4", "5", 0, aeroway="taxiway")
    add_line("3", "6", 0, aeroway="taxiway")
    add_line("6", "5", 0, aeroway="runway", ref="01/19")
    return AirportGraph(graph, projection), to_wgs84


def test_departure_blocks_reversal_outside_pushback_radius_near_runway():
    airport_graph, to_wgs84 = _rapid_exit_reversal_graph()
    x0, y0 = 450_000.0, 4_428_000.0
    flight = make_flight(
        to_wgs84,
        [(x0, y0 + 20), (x0, y0 + 300), (x0, y0 + 540)],
        movement="departure",
    )

    gated = Matcher(airport_graph, MatchConfig(candidate_radius=20))
    assert gated.map_flight(flight).edge_ids == (
        ("1", "2", 0),
        ("2", "3", 0),
        ("3", "4", 0),
        ("4", "5", 0),
    )


def test_departure_pushback_radius_is_anchored_to_stand_when_early_observations_missing():
    airport_graph, to_wgs84 = _rapid_exit_reversal_graph()
    x0, y0 = 450_000.0, 4_428_000.0
    # First observation is already 270m north of the stand (only 240m from y0+540);
    # Phase 2 must anchor pushback radius to the stand, not observations[0].
    flight = make_flight(
        to_wgs84,
        [(x0, y0 + 300), (x0, y0 + 540)],
        movement="departure",
    )

    gated = Matcher(airport_graph, MatchConfig(candidate_radius=20))
    assert gated.map_flight(flight).edge_ids == (
        ("1", "2", 0),
        ("2", "3", 0),
        ("3", "4", 0),
        ("4", "5", 0),
    )


def test_phase2_rejects_path_terminating_on_intersecting_other_runway():
    projection = Proj(proj="utm", zone=50, ellps="WGS84")
    to_wgs84 = Transformer.from_proj(projection, AirportGraph.wgs84, always_xy=True)
    x0, y0 = 450_000.0, 4_428_000.0
    coords = {
        "1": (x0, y0),  # stand end
        "2": (x0 + 60, y0),  # stand junction
        "3": (x0 + 140, y0),  # interface onto runway 09/27
        "4": (x0 + 260, y0),  # intersection of runway 09/27 and runway 18/36
        "5": (x0 + 260, y0 - 160),  # runway 18/36 south end
    }
    graph = nx.MultiGraph()
    for node, (x, y) in coords.items():
        graph.add_node(node, pos=to_wgs84.transform(x, y))

    def add_line(u: str, v: str, key: int, **attrs) -> None:
        graph.add_edge(
            u,
            v,
            key=key,
            geometry=LineString([graph.nodes[u]["pos"], graph.nodes[v]["pos"]]),
            **attrs,
        )

    add_line("1", "2", 0, aeroway="parking_position", ref="009")
    add_line("2", "3", 0, aeroway="taxiway")
    add_line("3", "4", 0, aeroway="runway", ref="09/27")
    add_line("4", "5", 0, aeroway="runway", ref="18/36")
    airport_graph = AirportGraph(graph, projection)

    from dataclasses import replace

    # Only path to reported runway 18 traverses runway 09/27 (3->4) into runway intersection 4.
    # After trimming runway 18 edges, the path ends on runway 09/27 with od=None and must fail.
    flight = replace(
        make_flight(
            to_wgs84,
            [(x0 + 30, y0), (x0 + 100, y0), (x0 + 200, y0)],
            movement="departure",
        ),
        runway="18",
    )
    matcher = Matcher(airport_graph, MatchConfig(candidate_radius=20))

    with pytest.raises(MapMatchingError, match="target runway interface") as exc_info:
        matcher.map_flight(flight)

    assert exc_info.value.code is MapMatchingFailure.NO_LEGAL_PATH


def _decode_tied_arrival():
    from adsb_processing.path_map.engine.candidates import Candidate, CandidateIndex
    from adsb_processing.path_map.engine.edge_dtw import decode_arrival_route
    from adsb_processing.path_map.engine.router import DirectedNetworkRouter

    airport, transform = straight_airport_graph()
    graph = airport.graph
    # Two equally good boundary edges, followed by two equal-length taxiways.
    graph.add_node("4", pos=graph.nodes["1"]["pos"])
    graph.add_edge("4", "2", key=0, geometry=graph.edges["1", "2", 0]["geometry"])
    graph.add_edge("2", "3", key=0, geometry=graph.edges["2", "3", 1]["geometry"])
    graph.add_node("5", pos=transform.transform(450_030, 4_428_000))
    end = LineString([graph.nodes[n]["pos"] for n in ("3", "5")])
    graph.add_edge("3", "5", key=0, geometry=end)
    router = DirectedNetworkRouter(CandidateIndex(airport))
    route = decode_arrival_route(
        [[Candidate(0, ("3", "5", 0), 0.0)]], [Point(0, 0)], router, 5.0,
        start_edges=frozenset({("4", "2", 0), ("1", "2", 0)}),
    )
    return [edge.id for edge in route]


def test_tied_arrival_and_shortest_path_ignore_hash_seed():
    import os
    import subprocess
    import sys

    code = (
        "from tests.test_path_map import _decode_tied_arrival; "
        "import json; print(json.dumps(_decode_tied_arrival()))"
    )
    for seed in ("1", "2"):
        output = subprocess.check_output(
            [sys.executable, "-c", code], env={**os.environ, "PYTHONHASHSEED": seed}, text=True
        )
        assert json.loads(output) == [["1", "2", 0], ["2", "3", 0], ["3", "5", 0]]
