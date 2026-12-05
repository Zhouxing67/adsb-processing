"""Unit tests for single-direction runway inference from trajectory motion."""

from __future__ import annotations

import networkx as nx
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from airport_surface import AirportGraph
from flight import Flight, MovementType
from path_map.runway_direction import infer_single_runway_ref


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


def _make_flight(
    to_wgs84: Transformer,
    xy_points: list[tuple[float, float]],
    *,
    movement: MovementType,
    track: float | None = None,
) -> Flight:
    rows = []
    for idx, (x, y) in enumerate(xy_points):
        lon, lat = to_wgs84.transform(x, y)
        rows.append(
            {
                "flight_id": "TEST1",
                "timestamp": f"2024-01-01 00:00:{idx:02d}",
                "longitude": lon,
                "latitude": lat,
                "track": track,
            }
        )
    return Flight(rows, movement=movement)


def test_infer_single_runway_ref_departure_north_and_south():
    graph, to_wgs84 = _north_south_runway_graph("18L/36R")

    # Departure rolling north from interface (even if it later turns east while airborne)
    dep_north = _make_flight(
        to_wgs84,
        [
            (450_000.0, 4_428_000.0),
            (450_200.0, 4_428_000.0),  # interface
            (450_200.0, 4_428_250.0),  # north takeoff roll
            (451_500.0, 4_428_300.0),  # later eastbound turn
        ],
        movement=MovementType.DEPARTURE,
    )
    assert (
        infer_single_runway_ref(
            graph, dep_north, {"18L", "36R"}, is_departure=True, interface_node="3"
        )
        == "36R"
    )

    # Departure rolling south from interface
    dep_south = _make_flight(
        to_wgs84,
        [
            (450_000.0, 4_428_000.0),
            (450_200.0, 4_428_000.0),
            (450_200.0, 4_427_750.0),
        ],
        movement=MovementType.DEPARTURE,
    )
    assert (
        infer_single_runway_ref(
            graph, dep_south, {"18L", "36R"}, is_departure=True, interface_node="3"
        )
        == "18L"
    )


def test_infer_single_runway_ref_arrival_north_and_south():
    graph, to_wgs84 = _north_south_runway_graph("01/19")

    # Arrival landing north (01) and vacating at interface
    arr_north = _make_flight(
        to_wgs84,
        [
            (450_180.0, 4_427_700.0),
            (450_200.0, 4_428_000.0),  # interface
            (450_000.0, 4_428_000.0),  # stand
        ],
        movement=MovementType.ARRIVAL,
    )
    assert (
        infer_single_runway_ref(
            graph, arr_north, {"01", "19"}, is_departure=False, interface_node="3"
        )
        == "01"
    )

    # Arrival landing south (19) and vacating at interface
    arr_south = _make_flight(
        to_wgs84,
        [
            (450_220.0, 4_428_300.0),
            (450_200.0, 4_428_000.0),
            (450_000.0, 4_428_000.0),
        ],
        movement=MovementType.ARRIVAL,
    )
    assert (
        infer_single_runway_ref(
            graph, arr_south, {"01", "19"}, is_departure=False, interface_node="3"
        )
        == "19"
    )


def test_infer_single_runway_ref_falls_back_to_track_and_paired_ref():
    graph, to_wgs84 = _north_south_runway_graph("18L/36R")

    # Stationary points with valid ADS-B track pointing south
    stationary = _make_flight(
        to_wgs84,
        [(450_200.0, 4_428_000.0), (450_200.0, 4_428_000.0)],
        movement=MovementType.DEPARTURE,
        track=178.0,
    )
    assert (
        infer_single_runway_ref(
            graph, stationary, {"18L", "36R"}, is_departure=True, interface_node="3"
        )
        == "18L"
    )

    # Purely perpendicular motion with no track falls back to paired ref
    orthogonal = _make_flight(
        to_wgs84,
        [(450_000.0, 4_428_000.0), (450_200.0, 4_428_000.0)],
        movement=MovementType.DEPARTURE,
    )
    assert (
        infer_single_runway_ref(
            graph, orthogonal, {"18L", "36R"}, is_departure=True, interface_node="3"
        )
        == "18L/36R"
    )
