"""Tests for compact batch route and flight geometry endpoints."""

from __future__ import annotations

import networkx as nx
import pandas as pd
from fastapi.testclient import TestClient
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph
from airport_workbench.app import create_app
from airport_workbench.graph.editor import EditorSession
from flight import Flight
from path_map import Path
from route_library import RouteEntry, RouteLibraryRepository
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
    f1 = Flight(
        pd.DataFrame(
            {
                "flight_id": ["F1", "F1", "F1"],
                "number": ["CA1", "CA1", "CA1"],
                "timestamp": [
                    "2024-06-15 00:05:00+08:00",
                    "2024-06-15 00:05:10+08:00",
                    "2024-06-15 00:05:20+08:00",
                ],
                "longitude": [116.59, 116.595, 116.60],
                "latitude": [40.07, 40.07, 40.07],
                "dep_stand_position": ["009", "009", "009"],
                "org_runway": ["01", "01", "01"],
            }
        ),
        movement="departure",
    )
    f2 = Flight(
        pd.DataFrame(
            {
                "flight_id": ["F2", "F2"],
                "number": ["CA2", "CA2"],
                "timestamp": [
                    "2024-06-15 00:10:00+08:00",
                    "2024-06-15 00:10:10+08:00",
                ],
                "longitude": [116.60, 116.59],
                "latitude": [40.07, 40.07],
                "arr_stand_position": ["009", "009"],
                "dst_runway": ["01", "01"],
            }
        ),
        movement="arrival",
    )
    return create_flight_database([f1, f2], movement_types=["departure", "arrival"])


def test_routes_compact_batch_returns_edges_in_order_and_tracks_missing():
    airport_graph = _mini_graph()
    store = _two_flights_db()
    routes = RouteLibraryRepository(store.postgres)
    entry_a = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    entry_b = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("3", "2", 0), ("2", "1", 0)]),
        movement="arrival",
        stand_ref="009",
        runway_ref="01",
    )
    routes.upsert_routes([entry_a, entry_b])

    app = create_app(EditorSession(airport_graph), flight_database=store)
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
    app = create_app(EditorSession(airport_graph), flight_database=store)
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
