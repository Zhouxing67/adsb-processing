from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import pytest
from fastapi.testclient import TestClient
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph
from airport_workbench.flights.application import create_flight_app
from airport_workbench.graph.application import create_graph_app
from airport_workbench.graph.editor import EditorSession


@pytest.mark.parametrize(
    "with_flights,editable",
    [(False, True), (True, False)],
)
def test_capabilities_keep_server_permissions(with_flights, editable, flight_database_factory):
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.0, 40.0))
    graph.add_node("2", pos=(116.001, 40.001))
    graph.add_edge("1", "2", geometry=LineString([(116.0, 40.0), (116.001, 40.001)]))
    session = EditorSession(AirportGraph(graph, Proj("EPSG:32650")))
    flights = (
        [
            make_flight(
                "one",
                [(116.0, 40.0), (116.001, 40.001)],
                start_time=datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
                step_seconds=60,
            )
        ]
        if with_flights
        else []
    )
    database = flight_database_factory(flights) if with_flights else None
    app = (
        create_flight_app(session.airport_graph, Path("unused.json"), flight_database=database)
        if database is not None
        else create_graph_app(session, Path("unused.json"))
    )
    with TestClient(app) as client:
        capabilities = client.get("/api/state").json()["capabilities"]
        assert capabilities == {
            "can_edit_graph": editable,
            "has_flights": with_flights,
            "can_match": with_flights,
        }
        routes = client.get("/openapi.json").json()["paths"]
        assert ("/api/flights" in routes) == with_flights
        assert ("/api/update-edge" in routes) == editable
        if editable:
            assert client.get("/api/flights").status_code == 404
            assert client.post("/api/matches", json={"flight_keys": []}).status_code in {404, 405}
        else:
            blocked = client.post("/api/undo", json={"expected_revision": 0})
            assert blocked.status_code == 405
            assert blocked.json() == {
                "detail": {
                    "code": "method_not_allowed",
                    "message": "Method Not Allowed",
                    "context": {},
                }
            }


def test_http_and_validation_errors_share_one_response_shape():
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.0, 40.0))
    session = EditorSession(AirportGraph(graph, Proj("EPSG:32650")))

    with TestClient(create_graph_app(session)) as client:
        missing = client.get("/api/not-found")
        invalid = client.post("/api/undo", json={"expected_revision": "invalid"})

    assert missing.json() == {
        "detail": {"code": "not_found", "message": "Not Found", "context": {}}
    }
    invalid_detail = invalid.json()["detail"]
    assert invalid_detail["code"] == "validation_error"
    assert invalid_detail["message"] == "请求参数验证失败"
    assert invalid_detail["context"]["errors"][0]["loc"] == ["body", "expected_revision"]


def test_graph_application_does_not_create_flight_services(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Graph editing must not initialize flight services")

    monkeypatch.setattr("airport_workbench.flights.application.FlightWorkbench", forbidden)
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.0, 40.0))
    with TestClient(
        create_graph_app(EditorSession(AirportGraph(graph, Proj("EPSG:32650"))))
    ) as client:
        assert client.get("/api/state").json()["flight_mode"] is False


def test_flight_application_does_not_create_editor_and_keeps_fixed_snapshot(
    monkeypatch, flight_database_factory, flight_samples
):
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.0, 40.0))
    airport_graph = AirportGraph(graph, Proj("EPSG:32650"))
    database = flight_database_factory(flight_samples)

    def forbidden(*args, **kwargs):
        pytest.fail("Flight application must not initialize graph editing")

    monkeypatch.setattr(EditorSession, "__init__", forbidden)
    monkeypatch.setattr("airport_workbench.graph.application.build_graph_router", forbidden)
    with TestClient(create_flight_app(airport_graph, flight_database=database)) as client:
        before = client.get("/api/state").json()
        airport_graph.graph.add_node("external", pos=(117.0, 41.0))
        after = client.get("/api/state").json()
        assert after == before
        assert after["flight_mode"] is True
        assert after["node_count"] == 1
    # Lifespan closes match resources, not the borrowed database.
    assert database.catalogue.dataset_stats()["total_flights"] > 0
