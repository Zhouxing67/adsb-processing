"""Tests for compact batch route and flight geometry endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import networkx as nx
from fastapi.testclient import TestClient
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.match_pipeline import MatchResultWriter
from adsb_processing.path_map import Path
from adsb_processing.route_library import RouteEntry
from airport_workbench.flights.application import create_flight_app
from tests.flight_database_fixture import create_flight_database


def _mini_graph() -> AirportGraph:
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.59, 40.07))
    graph.add_node("2", pos=(116.595, 40.07))
    graph.add_node("3", pos=(116.60, 40.07))
    graph.add_edge(
        "1",
        "2",
        key=0,
        geometry=LineString([(116.59, 40.07), (116.595, 40.07)]),
        aeroway="parking_position",
        ref="009",
    )
    graph.add_edge(
        "2",
        "3",
        key=0,
        geometry=LineString([(116.595, 40.07), (116.60, 40.07)]),
        aeroway="taxiway",
    )
    return AirportGraph(graph, Proj("EPSG:32650"))


def _two_flights_db():
    beijing = timezone(timedelta(hours=8))
    f1 = make_flight(
        "F1",
        [(116.59, 40.07), (116.595, 40.07), (116.60, 40.07)],
        movement="departure",
        number="CA1",
        start_time=datetime(2024, 6, 15, 0, 5, 0, tzinfo=beijing).astimezone(timezone.utc),
        step_seconds=10,
        stand="009",
        runway="01",
    )
    f2 = make_flight(
        "F2",
        [(116.60, 40.07), (116.59, 40.07)],
        movement="arrival",
        number="CA2",
        start_time=datetime(2024, 6, 15, 0, 10, 0, tzinfo=beijing).astimezone(timezone.utc),
        step_seconds=10,
        stand="009",
        runway="01",
    )
    return create_flight_database([f1, f2], movement_types=["departure", "arrival"])


def test_routes_compact_batch_returns_edges_in_order_and_tracks_missing():
    airport_graph = _mini_graph()
    store = _two_flights_db()
    path_a = Path(airport_graph, [("1", "2", 0), ("2", "3", 0)])
    path_b = Path(airport_graph, [("3", "2", 0), ("2", "1", 0)])
    entry_a = RouteEntry.from_path(
        airport_graph, path_a, movement="departure", stand_ref="009", runway_ref="01"
    )
    entry_b = RouteEntry.from_path(
        airport_graph, path_b, movement="arrival", stand_ref="009", runway_ref="01"
    )
    writer = MatchResultWriter(airport_graph, entry_a.graph_id, store.match_results, config={})
    writer.write_batch(
        [
            writer.build_item(
                "departure", "DEP1", status="success", path=path_a, stand_ref="009", runway_ref="01"
            ),
            writer.build_item(
                "arrival", "ARR1", status="success", path=path_b, stand_ref="009", runway_ref="01"
            ),
        ]
    )

    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        response = client.post(
            "/api/routes/compact-batch",
            json={"route_ids": [entry_b.route_id, "missing-route", entry_a.route_id]},
        )
        assert response.status_code == 200
        payload = response.json()
        assert [item["route"]["route_id"] for item in payload["items"]] == [
            entry_b.route_id,
            entry_a.route_id,
        ]
        assert payload["items"][0]["edges"] == [["3", "2", 0], ["2", "1", 0]]
        assert payload["items"][1]["edges"] == [["1", "2", 0], ["2", "3", 0]]
        assert payload["missing_ids"] == ["missing-route"]


def test_flights_geometry_batch_returns_compact_trajectories_and_missing():
    airport_graph = _mini_graph()
    store = _two_flights_db()
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        catalogue = client.get("/api/flights").json()
        keys = [item["flight_key"] for item in catalogue["items"]]
        assert len(keys) == 2

        response = client.post(
            "/api/flights/geometry-batch",
            json={"flight_keys": [keys[1], "departure:MISSING", keys[0]]},
        )
        assert response.status_code == 200
        payload = response.json()
        assert [item["flight_key"] for item in payload["items"]] == [keys[1], keys[0]]
        assert payload["missing_keys"] == ["departure:MISSING"]
        for item in payload["items"]:
            assert len(item["trajectory"]) >= 2
            assert item["origin"] == item["trajectory"][0]
            assert "match" in item
