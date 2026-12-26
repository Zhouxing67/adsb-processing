"""Focused tests for workbench route library, match issues, and slim polling."""

from __future__ import annotations

import time
from dataclasses import replace

import networkx as nx
import pytest
from fastapi.testclient import TestClient
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph
from airport_workbench.flights import FlightFilter, FlightWorkbench
from airport_workbench.flights.application import create_flight_app
from flight import Flight
from flight.catalogue import FlightMatchStatusFilter, FlightQuery, FlightRouteLibraryFilter
from flight.match_issues import MatchIssueRepository
from flight.match_results import FlightMatchResultRecord
from path_map import MatchDiagnostics, Matcher, Path
from route_library import RouteEntry, RouteFlightMatch, RouteLibraryRepository, RouteStatus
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


def _single_flight_db():
    from datetime import datetime, timedelta, timezone

    from flight_builders import make_flight

    beijing = timezone(timedelta(hours=8))
    sample = make_flight(
        "F1",
        [(116.59, 40.07)],
        movement="departure",
        number="CA1",
        start_time=datetime(2024, 6, 15, 0, 5, 0, tzinfo=beijing).astimezone(timezone.utc),
        stand="009",
        runway="01",
    )
    return create_flight_database([sample], movement_types=["departure"])


def test_route_library_endpoints_list_geometry_review_and_import():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    app = create_flight_app(airport_graph, flight_database=store)

    with TestClient(app) as client:
        empty = client.get("/api/routes").json()
        assert "has_route_library" not in empty
        assert "can_edit" not in empty
        assert empty["items"] == []

        entry = RouteEntry.from_path(
            airport_graph,
            Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
            movement="departure",
            stand_ref="009",
            runway_ref="01",
        )
        routes.upsert_routes([entry])

        listed = client.get(
            "/api/routes",
            params={"movement": "departure", "stand_refs": ["009"]},
        ).json()
        assert listed["total"] == 1
        assert listed["status_counts"]["candidate"] == 1
        assert listed["items"][0]["route_id"] == entry.route_id
        assert listed["items"][0]["matches_current_graph"] is True
        assert listed["items"][0]["reference_count"] is None
        stems = client.get("/api/routes/stems")
        assert stems.status_code == 200 and not stems.json()["available"]
        assert client.get("/api/flights?stem_id=missing&reference_only=true").json()["total"] == 0
        assert client.get("/api/flights?stem_id=s&route_id=r").status_code == 400
        parts = client.get("/api/path-parts", params={"route_id": entry.route_id})
        assert parts.status_code == 200 and parts.json()["stem"] == []
        assert client.get("/api/path-parts").status_code == 400
        assert client.get("/api/flights?reference_only=true").status_code == 400

        geom = client.get(f"/api/routes/{entry.route_id}/geometry").json()
        assert geom["route"]["route_id"] == entry.route_id
        assert len(geom["path"]["features"]) == 2

        updated = client.patch(
            f"/api/routes/{entry.route_id}",
            json={"status": RouteStatus.VERIFIED.value, "note": "标准滑行路线"},
        ).json()
        assert updated["status"] == "verified"
        assert updated["note"] == "标准滑行路线"

        verified = client.get("/api/routes", params={"status": "verified"}).json()
        assert verified["total"] == 1
        assert verified["status_counts"]["verified"] == 1

        unrelated_candidate = RouteEntry.from_path(
            airport_graph,
            Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
            movement="departure",
            stand_ref="009",
            runway_ref="02",
        )
        routes.upsert_routes([unrelated_candidate])

        flight_key = client.get("/api/flights").json()["items"][0]["flight_key"]
        store.match_results.upsert_many(
            [
                FlightMatchResultRecord(
                    graph_id=entry.graph_id,
                    movement="departure",
                    flight_id="F1",
                    status="success",
                    stand_ref=entry.stand_ref,
                    runway_ref=entry.runway_ref,
                    edges_json=entry.edges_json,
                )
            ]
        )
        imported = client.post(
            "/api/routes/import-matches",
            json={"flight_keys": [flight_key]},
        )
        assert imported.status_code == 200
        assert imported.json()["graph_id"] == listed["current_graph_id"]
        assert imported.json()["evaluated_flights"] == 1
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=entry.route_id)
        ) == ["departure:F1"]
        assert routes.get(unrelated_candidate.route_id) is not None


def test_clear_graph_routes_preserves_other_graphs_and_flight_matches():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    entry = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
    )
    historical = replace(entry, route_id="historical-route", graph_id="historical-graph")
    rejected = replace(entry, route_id="rejected-route", status=RouteStatus.REJECTED)
    store.match_results.upsert_many([
        FlightMatchResultRecord(
            graph_id=entry.graph_id, movement="departure", flight_id="F1",
            status="success", edges_json=entry.edges_json,
        ),
    ])
    routes.upsert_routes(
        [entry, historical, rejected],
        flight_matches=[RouteFlightMatch(entry.route_id, "departure", "F1")],
    )
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        assert routes.count_graph(entry.graph_id) == 2
        assert routes.count_graph(historical.graph_id) == 1
        wrong_graph = client.post("/api/routes/clear", json={"graph_id": "historical-graph"})
        assert wrong_graph.status_code == 400
        assert routes.get(entry.route_id) is not None
        assert client.post("/api/routes/clear", json={}).status_code == 422
        response = client.post("/api/routes/clear", json={"graph_id": entry.graph_id})
        assert response.status_code == 200
        assert response.json() == {"graph_id": entry.graph_id, "deleted_count": 2}
        assert routes.get(entry.route_id) is None
        assert routes.get(rejected.route_id) is None
        assert routes.get(historical.route_id) is not None
        assert routes.count_graph(entry.graph_id) == 0
        assert client.get("/api/routes").json()["total"] == 0
        repeated = client.post("/api/routes/clear", json={"graph_id": entry.graph_id})
        assert repeated.json()["deleted_count"] == 0
        match = store.match_results.get_by_keys(entry.graph_id, ["departure:F1"])["departure:F1"]
        assert match is not None
        assert match.status == "success"
        assert match.edges_json == entry.edges_json
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=entry.route_id)
        ) == []


@pytest.mark.parametrize("batch", [False, True])
def test_route_review_preserves_notes_unless_explicitly_cleared(batch):
    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        note="原备注",
    )
    routes.upsert_routes([route])
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        for patch, expected in [
            ({"status": "verified"}, "原备注"),
            ({"status": "candidate", "note": None}, "原备注"),
            ({"status": "verified", "note": "  "}, "原备注"),
            ({"status": "rejected", "note": " 新备注 "}, "新备注"),
            ({"status": "candidate", "clear_note": True}, None),
        ]:
            if batch:
                response = client.post(
                    "/api/routes/batch-review",
                    json={**patch, "route_ids": [route.route_id]},
                )
            else:
                response = client.patch(f"/api/routes/{route.route_id}", json=patch)
            assert response.status_code == 200
            stored = routes.get(route.route_id)
            assert stored is not None
            assert stored.status == patch["status"]
            assert stored.note == expected

        if batch:
            for patch, expected in [
                ({"note": "独立备注"}, "独立备注"),
                ({"clear_note": True}, None),
            ]:
                response = client.post(
                    "/api/routes/batch-review",
                    json={**patch, "route_ids": [route.route_id]},
                )
                assert response.status_code == 200
                assert response.json()["status"] is None
                stored = routes.get(route.route_id)
                assert stored is not None
                assert stored.status == "candidate"
                assert stored.note == expected
            response = client.post("/api/routes/batch-review", json={"route_ids": [route.route_id]})
            assert response.status_code == 400


@pytest.mark.parametrize("remove", [False, True])
def test_match_issue_mutation_rolls_back_if_response_list_fails(monkeypatch, remove):
    airport_graph = _mini_graph()
    store = _single_flight_db()
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        flight_key = client.get("/api/flights").json()["items"][0]["flight_key"]
        if remove:
            store.issues.add([("departure", "F1", "人工归档", None)])
        original_list = MatchIssueRepository.catalogue_keys
        before = store.issues.list_all()

        def fail_list_after_write(self):
            assert len(original_list(self)) == (0 if remove else 1)
            raise store.database_error("simulated issue list failure")

        with monkeypatch.context() as patch:
            patch.setattr(MatchIssueRepository, "catalogue_keys", fail_list_after_write)
            endpoint = "/api/match-issues/remove" if remove else "/api/match-issues"
            response = client.post(endpoint, json={"flight_keys": [flight_key], "reason": "手工"})
        assert response.status_code == 503
        assert store.issues.list_all() == before


def test_route_interface_options_and_multiselect_match_route_selection():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    entry = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    routes = [
        replace(entry, route_id=f"route-{node}", runway_interface_node=node)
        for node in ("12", "34", "56")
    ]
    RouteLibraryRepository(store.postgres).upsert_routes(routes)
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        params = [("runway_interface_nodes", "12"), ("runway_interface_nodes", "56")]
        listing = client.get("/api/routes", params=params).json()
        assert listing["runway_interface_options"] == ["12", "34", "56"]
        assert listing["total"] == 2
        assert {item["route_id"] for item in listing["items"]} == {"route-12", "route-56"}
        selection = client.get("/api/route-selection", params=params).json()
        assert selection["count"] == 2
        assert set(selection["route_ids"]) == {"route-12", "route-56"}

        for field in ("stand_refs", "runway_refs"):
            blank = {field: " \t "}
            assert client.get("/api/routes", params=blank).json()["total"] == 0
            assert client.get("/api/route-selection", params=blank).json() == {
                "route_ids": [], "count": 0,
            }



def test_route_coverage_endpoint_computes_fine_and_cluster_coverage():
    from airport_surface import StandCluster

    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.59, 40.07))
    graph.add_node("2", pos=(116.595, 40.07))
    graph.add_node("3", pos=(116.60, 40.07))
    graph.add_node("4", pos=(116.59, 40.075))
    graph.add_node("5", pos=(116.605, 40.07))
    graph.add_edge(
        "1", "2", key=0, geometry=LineString([(116.59, 40.07), (116.595, 40.07)]),
        aeroway="parking_position", ref="009",
    )
    graph.add_edge(
        "4", "2", key=0, geometry=LineString([(116.59, 40.075), (116.595, 40.07)]),
        aeroway="parking_position", ref="010",
    )
    graph.add_edge(
        "2", "3", key=0, geometry=LineString([(116.595, 40.07), (116.60, 40.07)]),
        aeroway="taxiway",
    )
    graph.add_edge(
        "3", "5", key=0, geometry=LineString([(116.60, 40.07), (116.605, 40.07)]),
        aeroway="runway", ref="01/19",
    )
    airport_graph = AirportGraph(
        graph,
        Proj("EPSG:32650"),
        stand_clusters=[StandCluster(c_id=1, stands=(("1", "2", 0), ("4", "2", 0)), name="A区")],
    )
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    routes.upsert_routes(
        [
            RouteEntry.from_path(
                airport_graph,
                Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
                movement="departure",
                stand_ref="009",
                runway_ref="01",
            ),
            RouteEntry.from_path(
                airport_graph,
                Path(airport_graph, [("3", "2", 0), ("2", "1", 0)]),
                movement="arrival",
                stand_ref="009",
                runway_ref="19",
                status=RouteStatus.REJECTED,
            ),
        ]
    )
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        cov = client.get("/api/routes/coverage").json()
        # 2 stands ("009", "010") x 2 runways ("01", "19") x 2 movements = 8 total ODs
        assert cov["total_stands"] == 2
        assert cov["clustered_stands"] == 2
        assert cov["cluster_count"] == 1
        assert cov["total_runways"] == 2
        assert cov["covered_runways"] == 1
        assert cov["uncovered_runways"] == ["19"]
        assert cov["total_ods"] == 8
        assert cov["fine_covered_ods"] == 1
        assert cov["effective_covered_ods"] == 2
        assert cov["fine_covered_stands"] == 1
        assert cov["effective_covered_stands"] == 2
        assert cov["uncovered_stands"] == []


def test_route_anomaly_detection_flags_obvious_anomalies_without_false_positives():
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.590, 40.070))
    graph.add_node("2", pos=(116.595, 40.070))
    graph.add_node("3", pos=(116.600, 40.070))
    graph.add_node("4", pos=(116.600, 40.075))
    graph.add_node("5", pos=(116.595, 40.075))
    graph.add_edge(
        "1", "2", key=0, geometry=LineString([(116.590, 40.070), (116.595, 40.070)]),
        aeroway="parking_position", ref="009",
    )
    graph.add_edge(
        "2", "3", key=0, geometry=LineString([(116.595, 40.070), (116.600, 40.070)]),
        aeroway="taxiway",
    )
    graph.add_edge(
        "3", "4", key=0, geometry=LineString([(116.600, 40.070), (116.600, 40.075)]),
        aeroway="taxiway",
    )
    graph.add_edge(
        "4", "5", key=0, geometry=LineString([(116.600, 40.075), (116.595, 40.075)]),
        aeroway="taxiway",
    )
    graph.add_edge(
        "5", "2", key=0, geometry=LineString([(116.595, 40.075), (116.595, 40.070)]),
        aeroway="taxiway",
    )
    airport_graph = AirportGraph(graph, Proj("EPSG:32650"))
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)

    # Normal departure with a single pushback reversal on parking edge: MUST NOT be flagged
    normal_pushback = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("2", "1", 0), ("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        flight_count=10,
    )
    # Normal clean departure: MUST NOT be flagged
    normal_clean = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        flight_count=20,
    )
    # Obvious closed loop (2 -> 3 -> 4 -> 5 -> 2 -> 3): MUST be flagged
    loop_anomaly = RouteEntry.from_path(
        airport_graph,
        Path(
            airport_graph,
            [
                ("1", "2", 0),
                ("2", "3", 0),
                ("3", "4", 0),
                ("4", "5", 0),
                ("5", "2", 0),
                ("2", "3", 0),
            ],
        ),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        flight_count=1,
    )
    routes.upsert_routes([normal_clean, normal_pushback, loop_anomaly])
    assert len(routes.query_route_ids(anomaly_status="unchecked")) == 3

    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        res = client.post(
            "/api/routes/detect-anomalies",
            json={
                "route_ids": [
                    normal_clean.route_id,
                    normal_pushback.route_id,
                    loop_anomaly.route_id,
                ],
            },
        )
        assert res.status_code == 200
        payload = res.json()
        assert payload["checked_count"] == 3
        assert payload["anomalous_count"] == 1
        assert payload["items"][0]["route_id"] == loop_anomaly.route_id
        codes = {reason["code"] for reason in payload["items"][0]["reasons"]}
        assert codes == {"closed_loop"}

        filters = {"anomaly_status": "anomalous", "status": "candidate"}
        assert client.get("/api/route-selection", params=filters).json()["route_ids"] == [
            loop_anomaly.route_id
        ]
        for sorting in [{}, {"sort_by": "flight_count", "sort_dir": "desc"}]:
            page = client.get("/api/routes", params={**filters, **sorting}).json()
            assert page["total"] == 1
            assert page["items"][0]["anomaly_reasons"] == payload["items"][0]["reasons"]
        assert client.get("/api/routes", params={"anomaly_status": "passed"}).json()["total"] == 2
        unchecked = client.get("/api/routes", params={"anomaly_status": "unchecked"})
        assert unchecked.json()["total"] == 0
        assert client.get("/api/routes", params={"anomaly_status": "bad"}).status_code == 422

        # Batch reject the detected anomaly
        rejected = client.post(
            "/api/routes/batch-review",
            json={
                "route_ids": [loop_anomaly.route_id],
                "status": "rejected",
                "note": "异常检测自动驳回",
            },
        )
        assert rejected.status_code == 200
        assert rejected.json()["updated_count"] == 1
        saved = routes.get(loop_anomaly.route_id)
        assert saved is not None
        assert saved.status == RouteStatus.REJECTED
        assert saved.anomaly_status == "anomalous"
        assert client.get("/api/routes", params=filters).json()["total"] == 0


def test_match_issues_archive_filter_remove_and_aggregate_polling():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    store.issues.add([("departure", "missing-flight", "旧记录", None)])
    app = create_flight_app(airport_graph, flight_database=store)

    with TestClient(app) as client:
        flight_key = client.get("/api/flights").json()["items"][0]["flight_key"]
        assert client.get("/api/match-issues").json() == {"flight_keys": [], "count": 0}

        added = client.post(
            "/api/match-issues",
            json={"flight_keys": [flight_key], "reason": "人工核查走偏"},
        ).json()
        assert added["inserted"] == 1
        assert added["issue_flight_keys"] == [flight_key]

        filtered = client.get("/api/flights", params={"issues_only": True}).json()
        assert filtered["total"] == 1
        assert filtered["issue_count"] == 1
        assert filtered["items"][0]["is_issue"] is True
        assert filtered["items"][0]["issue_reason"] == "人工核查走偏"

        removed = client.post(
            "/api/match-issues/remove",
            json={"flight_keys": [flight_key]},
        ).json()
        assert removed["deleted"] == 1
        assert removed["issue_flight_keys"] == []
        assert client.get("/api/flights", params={"issues_only": True}).json()["total"] == 0
        assert client.get("/api/flights").json()["total"] == 1

        client.post("/api/matches", json={"flight_keys": [flight_key]})
        status = client.get("/api/matches").json()
        assert status["progress"]["total"] == 1
        assert "tasks" not in status


def test_import_matched_routes_reuses_graph_id_and_catalogue_avoids_rescan(monkeypatch):
    airport_graph = _mini_graph()
    store = _single_flight_db()
    workbench = FlightWorkbench(airport_graph, flight_database=store)
    flight_key = workbench.filtered_keys()["flight_keys"][0]

    refreshed = workbench.catalogue(FlightFilter(query="F1"))
    assert refreshed["total"] == 1
    assert refreshed["items"][0]["flight_key"] == flight_key

    # Route import must pass graph_identity=self.graph_id instead of re-hashing per flight.
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=workbench.match_tasks.graph_id,
                movement="departure",
                flight_id="F1",
                status="success",
                edges_json='[["1", "2", 0], ["2", "3", 0]]',
                stand_ref="009",
                runway_ref="01",
            )
        ]
    )

    def fail_graph_id(_graph):
        raise AssertionError("import_matched_routes() must reuse cached graph_id")

    monkeypatch.setattr("route_library.models.graph_id", fail_graph_id)
    summary = workbench.routes_service.import_matched_routes([flight_key])
    assert summary["evaluated_flights"] == 1
    assert summary["unique_routes"] == 1
    assert summary["inserted_routes"] == 1
    assert summary["existing_routes"] == 0
    workbench.close()


def test_route_and_flight_sorting_and_catalogue_traceability():
    from route_library.models import RouteFlightMatch

    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.59, 40.07))
    graph.add_node("2", pos=(116.595, 40.07))
    graph.add_node("3", pos=(116.60, 40.07))
    graph.add_node("4", pos=(116.61, 40.07))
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
    graph.add_edge(
        "3",
        "4",
        key=0,
        geometry=LineString([(116.60, 40.07), (116.61, 40.07)]),
        aeroway="taxiway",
    )
    airport_graph = AirportGraph(graph, Proj("EPSG:32650"))

    from datetime import datetime, timedelta, timezone

    from flight_builders import make_flight

    beijing = timezone(timedelta(hours=8))
    f_early_dense = make_flight(
        "F1",
        [(116.59, 40.07), (116.595, 40.07), (116.60, 40.07)],
        movement="departure",
        number="CA101",
        start_time=datetime(2024, 6, 15, 8, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
        step_seconds=60,
        stand="009",
        runway="01",
    )
    f_late_sparse = make_flight(
        "F2",
        [(116.59, 40.07)],
        movement="departure",
        number="CA202",
        start_time=datetime(2024, 6, 15, 10, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
        stand="009",
        runway="01",
    )
    f_mid = make_flight(
        "F3",
        [(116.59, 40.07), (116.595, 40.07)],
        movement="departure",
        number="CA303",
        start_time=datetime(2024, 6, 15, 9, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
        step_seconds=60,
        stand="009",
        runway="01",
    )
    store = create_flight_database(
        [f_early_dense, f_late_sparse, f_mid],
        movement_types=["departure", "departure", "departure"],
    )
    routes = RouteLibraryRepository(store.postgres)
    short_route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    long_route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0), ("3", "4", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=short_route.graph_id,
                movement="departure",
                flight_id=flight_id,
                status="success",
            )
            for flight_id in ("F1", "F2", "F3")
        ]
    )
    routes.upsert_routes(
        [short_route, long_route],
        flight_matches=[
            RouteFlightMatch(route_id=short_route.route_id, movement="departure", flight_id="F1"),
            RouteFlightMatch(route_id=short_route.route_id, movement="departure", flight_id="F2"),
            RouteFlightMatch(route_id=long_route.route_id, movement="departure", flight_id="F3"),
        ],
    )

    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        by_points_desc = client.get(
            "/api/flights", params={"sort_by": "point_count", "sort_dir": "desc"}
        ).json()
        assert [item["flight_id"] for item in by_points_desc["items"]] == ["F1", "F3", "F2"]

        by_points_asc = client.get(
            "/api/flights", params={"sort_by": "point_count", "sort_dir": "asc"}
        ).json()
        assert [item["flight_id"] for item in by_points_asc["items"]] == ["F2", "F3", "F1"]

        by_time_desc = client.get(
            "/api/flights", params={"sort_by": "start_time", "sort_dir": "desc"}
        ).json()
        assert [item["flight_id"] for item in by_time_desc["items"]] == ["F2", "F3", "F1"]

        by_count_desc = client.get(
            "/api/routes", params={"sort_by": "flight_count", "sort_dir": "desc"}
        ).json()
        assert [item["route_id"] for item in by_count_desc["items"]] == [
            short_route.route_id,
            long_route.route_id,
        ]

        by_length_desc = client.get(
            "/api/routes", params={"sort_by": "total_length_m", "sort_dir": "desc"}
        ).json()
        assert [item["route_id"] for item in by_length_desc["items"]] == [
            long_route.route_id,
            short_route.route_id,
        ]

        by_edges_asc = client.get(
            "/api/routes", params={"sort_by": "edge_count", "sort_dir": "asc"}
        ).json()
        assert [item["route_id"] for item in by_edges_asc["items"]] == [
            short_route.route_id,
            long_route.route_id,
        ]

        supporting = client.get("/api/flights", params={
            "route_id": short_route.route_id, "sort_by": "start_time", "sort_dir": "desc",
        }).json()
        assert supporting["total"] == 2
        assert [item["flight_id"] for item in supporting["items"]] == ["F2", "F1"]

        limited = client.get("/api/flights", params={
            "route_id": short_route.route_id, "sort_by": "start_time", "sort_dir": "desc",
            "page_size": 1,
        }).json()
        assert limited["total"] == 2
        assert [item["flight_id"] for item in limited["items"]] == ["F2"]
        assert limited["total_pages"] == 2

        by_route_id = client.get(
            "/api/flights", params={"route_id": short_route.route_id}
        ).json()
        assert {item["flight_id"] for item in by_route_id["items"]} == {"F1", "F2"}

        by_route_id_prefix = client.get(
            "/api/flights", params={"route_id": short_route.route_id[:6]}
        ).json()
        assert by_route_id_prefix["total"] == 0

        by_stand_refs = client.get(
            "/api/routes", params={"stand_refs": ["009", "999"]}
        ).json()
        assert by_stand_refs["total"] == 2

        by_stand_refs_empty = client.get(
            "/api/routes", params={"stand_refs": ["999"]}
        ).json()
        assert by_stand_refs_empty["total"] == 0

        # Explicit blank-only list must return 0 rows, while mixed blank + valid matches valid only.
        assert client.get("/api/routes", params={"stand_refs": [" "]}).json()["total"] == 0
        assert client.get("/api/route-selection", params={"stand_refs": [" \t "]}).json() == {
            "count": 0,
            "route_ids": [],
        }
        assert client.get("/api/routes", params={"stand_refs": [" ", "009"]}).json()["total"] == 2
        assert client.get("/api/routes", params={"runway_refs": [" \t "]}).json()["total"] == 0
        assert client.get("/api/route-selection", params={"runway_refs": [" "]}).json() == {
            "count": 0,
            "route_ids": [],
        }
        assert client.get("/api/routes", params={"runway_refs": [" ", "01"]}).json()["total"] == 2

        selected_routes = client.get(
            "/api/route-selection", params={"stand_refs": ["009"]}
        ).json()
        assert selected_routes["count"] == 2
        assert set(selected_routes["route_ids"]) == {short_route.route_id, long_route.route_id}

        by_runway_refs = client.get(
            "/api/routes", params={"runway_refs": ["01", "99Z"]}
        ).json()
        assert by_runway_refs["total"] == 2

        by_runway_refs_empty = client.get(
            "/api/routes", params={"runway_refs": ["99Z"]}
        ).json()
        assert by_runway_refs_empty["total"] == 0

        selected_by_runways = client.get(
            "/api/route-selection", params={"runway_refs": ["01"]}
        ).json()
        assert selected_by_runways["count"] == 2

        interface_filters = {"stand_refs": ["009"], "runway_interface_nodes": ["3"]}
        by_interface = client.get("/api/routes", params=interface_filters).json()
        assert by_interface["total"] == 1
        assert [item["route_id"] for item in by_interface["items"]] == [short_route.route_id]

        selected_by_interface = client.get("/api/route-selection", params=interface_filters).json()
        assert selected_by_interface == {"count": 1, "route_ids": [short_route.route_id]}

        bad_failure = client.get("/api/flights", params={"failure_type": "not_a_real_code"})
        assert bad_failure.status_code == 400

    workbench = FlightWorkbench(airport_graph, flight_database=store)
    try:
        all_items = workbench.catalogue()["items"]
        f1_key = next(item["flight_key"] for item in all_items if item["flight_id"] == "F1")
        store.match_results.upsert_many(
            [
                FlightMatchResultRecord(
                    graph_id=workbench.match_tasks.graph_id,
                    movement="departure",
                    flight_id="F1",
                    status="failed",
                    failure_type="unknown_od",
                ),
                FlightMatchResultRecord(
                    graph_id=workbench.match_tasks.graph_id,
                    movement="departure",
                    flight_id="F2",
                    status="failed",
                    failure_type="no_candidates",
                ),
            ]
        )

        unknown_od_page = workbench.catalogue(
            FlightFilter(status="failed", failure_type="unknown_od")
        )
        assert [item["flight_id"] for item in unknown_od_page["items"]] == ["F1"]

        unknown_od_sel = workbench.filtered_keys(FlightFilter(failure_type="unknown_od"))
        assert unknown_od_sel["flight_keys"] == [f1_key]
    finally:
        workbench.close()


def test_rejected_route_filter_and_manual_issue_independence():
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.590, 40.070))
    graph.add_node("2", pos=(116.595, 40.070))
    graph.add_node("3", pos=(116.600, 40.070))
    graph.add_node("4", pos=(116.605, 40.070))
    graph.add_edge(
        "1", "2", key=0, geometry=LineString([(116.590, 40.070), (116.595, 40.070)]),
        aeroway="parking_position", ref="009",
    )
    graph.add_edge(
        "2", "3", key=0, geometry=LineString([(116.595, 40.070), (116.600, 40.070)]),
        aeroway="taxiway",
    )
    graph.add_edge(
        "3", "4", key=0, geometry=LineString([(116.600, 40.070), (116.605, 40.070)]),
        aeroway="taxiway",
    )
    airport_graph = AirportGraph(graph, Proj("EPSG:32650"))

    def _make_flight(fid: str, number: str) -> Flight:
        from datetime import datetime, timedelta, timezone

        from flight_builders import make_flight

        beijing = timezone(timedelta(hours=8))
        return make_flight(
            fid,
            [(116.59, 40.07), (116.595, 40.07)],
            movement="departure",
            number=number,
            start_time=datetime(2024, 6, 15, 8, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
            step_seconds=60,
            stand="009",
            runway="01",
        )

    store = create_flight_database(
        [
            _make_flight("F1", "CA101"),
            _make_flight("F2", "CA202"),
            _make_flight("F3", "CA303"),
            _make_flight("F4", "CA404"),
        ],
        movement_types=["departure"] * 4,
    )
    routes = RouteLibraryRepository(store.postgres)
    route_a = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    route_b = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0), ("3", "4", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=route_a.graph_id,
                movement="departure",
                flight_id=flight_id,
                status=status,
            )
            for flight_id, status in [
                ("F1", "success"),
                ("F2", "success"),
                ("F3", "failed"),
                ("F4", "success"),
            ]
        ]
    )
    # F1 belongs to route_a; F2 and F3 belong to route_b (one route per flight per graph).
    routes.upsert_routes(
        [route_a, route_b],
        flight_matches=[
            RouteFlightMatch(route_id=route_a.route_id, movement="departure", flight_id="F1"),
            RouteFlightMatch(route_id=route_b.route_id, movement="departure", flight_id="F2"),
            RouteFlightMatch(route_id=route_b.route_id, movement="departure", flight_id="F3"),
        ],
    )
    store.issues.add([("departure", "F1", "人工归档", route_a.graph_id)])
    original_issues = store.issues.list_all()
    app = create_flight_app(airport_graph, flight_database=store)

    def assert_filtered(client, expected_ids):
        params = {"route_library_status": "rejected"}
        response = client.get("/api/flights", params=params)
        assert response.status_code == 200
        catalogue = response.json()
        assert catalogue["total"] == len(expected_ids)
        assert {row["flight_id"] for row in catalogue["items"]} == set(expected_ids)
        selection = client.get("/api/flight-selection", params=params).json()
        assert selection["count"] == len(expected_ids)
        assert set(selection["flight_keys"]) == {row["flight_key"] for row in catalogue["items"]}
        assert store.issues.list_all() == original_issues

    with TestClient(app) as client:
        assert_filtered(client, [])
        assert client.patch(
            f"/api/routes/{route_a.route_id}", json={"status": "rejected", "note": "审校"}
        ).status_code == 200
        assert_filtered(client, ["F1"])

        assert client.post(
            "/api/routes/batch-review",
            json={"route_ids": [route_b.route_id], "status": "rejected"},
        ).status_code == 200
        assert_filtered(client, ["F1", "F2"])
        rows, total, _ = store.catalogue.query_catalogue_page(
            FlightQuery(
                route_library_filter=FlightRouteLibraryFilter(
                    graph_id=route_a.graph_id, status="rejected"
                ),
                match_status_filter=FlightMatchStatusFilter(
                    graph_id=route_a.graph_id, status="success",
                ),
            ),
            result_graph_id=route_a.graph_id,
        )
        assert total == 2
        assert {row.summary.flight_id for row in rows} == {"F1", "F2"}
        assert client.get(
            "/api/flights",
            params={"route_library_status": "rejected", "match_status": "failed"},
        ).status_code == 400

        assert client.patch(
            f"/api/routes/{route_a.route_id}", json={"status": "candidate"}
        ).status_code == 200
        assert_filtered(client, ["F2"])
        assert client.post(
            "/api/routes/batch-review",
            json={"route_ids": [route_b.route_id], "status": "verified"},
        ).status_code == 200
        assert_filtered(client, [])

    old_graph_route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        graph_identity="legacy-graph-v0",
        status=RouteStatus.REJECTED,
    )
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id="legacy-graph-v0",
                movement="departure",
                flight_id="F1",
                status="success",
            )
        ]
    )
    routes.upsert_routes(
        [old_graph_route],
        flight_matches=[
            RouteFlightMatch(
                route_id=old_graph_route.route_id,
                movement="departure",
                flight_id="F1",
            )
        ],
    )
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        assert_filtered(client, [])

        # Re-importing F1 moves the current graph binding and preserves the old graph.
        routes.upsert_routes(
            [route_b],
            flight_matches=[
                RouteFlightMatch(route_id=route_b.route_id, movement="departure", flight_id="F1")
            ],
        )
        reloaded_a = routes.get(route_a.route_id)
        reloaded_b = routes.get(route_b.route_id)
        reloaded_old = routes.get(old_graph_route.route_id)
        assert reloaded_a is not None and reloaded_a.flight_count == 0
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=route_a.route_id)
        ) == []
        assert reloaded_b is not None and reloaded_b.flight_count == 3
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=route_b.route_id)
        ) == ["departure:F1", "departure:F2", "departure:F3"]
        assert reloaded_old is not None and reloaded_old.flight_count == 1

        # Editing F2's stand removes its current-graph route_flight_matches and drops
        # route_a.flight_count to 0.
        catalogue = client.get("/api/flights").json()["items"]
        f2_key = next(item["flight_key"] for item in catalogue if item["flight_id"] == "F2")
        stand_res = client.patch(
            f"/api/flights/{f2_key}/stand",
            json={"stand_position": "010"},
        )
        assert stand_res.status_code == 204
        reloaded_a = routes.get(route_a.route_id)
        reloaded_b = routes.get(route_b.route_id)
        assert reloaded_a is not None and reloaded_a.flight_count == 0
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=route_a.route_id)
        ) == []
        assert reloaded_b is not None and reloaded_b.flight_count == 2
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=route_b.route_id)
        ) == ["departure:F1", "departure:F3"]

        # Re-matching F1 unbinds its stale current-graph route_flight_matches entry so it
        # does not remain falsely flagged under route_library_status=rejected.
        assert client.patch(
            f"/api/routes/{route_b.route_id}", json={"status": "rejected"}
        ).status_code == 200
        assert_filtered(client, ["F1"])
        f1_key = next(item["flight_key"] for item in catalogue if item["flight_id"] == "F1")
        submit_res = client.post(
            "/api/matches", json={"flight_keys": [f1_key], "force": True}
        )
        assert submit_res.status_code == 200
        for _ in range(100):
            status_res = client.get("/api/matches").json()
            if status_res["progress"]["complete"]:
                break
            time.sleep(0.02)
        assert status_res["progress"]["complete"] is True
        reloaded_b = routes.get(route_b.route_id)
        assert reloaded_b is not None and reloaded_b.flight_count == 1
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=route_b.route_id)
        ) == ["departure:F3"]
        assert_filtered(client, [])


def test_route_library_status_filter_matrix_and_combinations():
    from datetime import datetime, timedelta, timezone

    from flight_builders import make_flight
    from sqlalchemy import text

    graph = nx.MultiGraph()
    for node_id, lon in [
        ("1", 116.590),
        ("2", 116.595),
        ("3", 116.600),
        ("4", 116.605),
        ("5", 116.610),
        ("6", 116.615),
    ]:
        graph.add_node(node_id, pos=(lon, 40.070))
    graph.add_edge(
        "1", "2", key=0,
        geometry=LineString([(116.590, 40.070), (116.595, 40.070)]),
        aeroway="parking_position", ref="009",
    )
    for u, v, lon_u, lon_v in [
        ("2", "3", 116.595, 116.600),
        ("3", "4", 116.600, 116.605),
        ("4", "5", 116.605, 116.610),
        ("5", "6", 116.610, 116.615),
    ]:
        graph.add_edge(
            u, v, key=0,
            geometry=LineString([(lon_u, 40.070), (lon_v, 40.070)]),
            aeroway="taxiway",
        )
    airport_graph = AirportGraph(graph, Proj("EPSG:32650"))
    beijing = timezone(timedelta(hours=8))

    def _flight(
        fid: str, *, stand: str | None = "009", runway: str | None = "01"
    ) -> Flight:
        return make_flight(
            fid,
            [(116.59, 40.07), (116.595, 40.07)],
            movement="departure",
            number=f"CA{fid}",
            start_time=datetime(2024, 6, 15, 8, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
            step_seconds=60,
            stand=stand,
            runway=runway,
        )

    # 8 acceptance matrix cases:
    # F_UNMATCHED: unmatched
    # F_FAILED: failed
    # F_NULL_ROUTE: success + route_id IS NULL
    # F_MISSING_ROUTE: success + route_id pointing to nonexistent route_library record
    # F_CANDIDATE: success + candidate route (empty stand to test combination)
    # F_VERIFIED: success + verified route (empty runway to test combination)
    # F_MANUAL: success + manual route
    # F_REJECTED: success + rejected route (empty stand to verify not_rejected excludes it)
    flights = [
        _flight("F_UNMATCHED"),
        _flight("F_FAILED"),
        _flight("F_NULL_ROUTE", stand=None),
        _flight("F_MISSING_ROUTE", runway=None),
        _flight("F_CANDIDATE", stand=None, runway="01"),
        _flight("F_VERIFIED", stand="009", runway=None),
        _flight("F_MANUAL", stand="009", runway="01"),
        _flight("F_REJECTED", stand=None, runway="01"),
    ]
    store = create_flight_database(flights, movement_types=["departure"] * len(flights))
    routes = RouteLibraryRepository(store.postgres)

    route_candidate = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
        status=RouteStatus.CANDIDATE,
    )
    route_verified = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0), ("3", "4", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
        status=RouteStatus.VERIFIED,
    )
    route_manual = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0), ("3", "4", 0), ("4", "5", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
        status=RouteStatus.MANUAL,
    )
    route_rejected = RouteEntry.from_path(
        airport_graph,
        Path(
            airport_graph,
            [("1", "2", 0), ("2", "3", 0), ("3", "4", 0), ("4", "5", 0), ("5", "6", 0)],
        ),
        movement="departure", stand_ref="009", runway_ref="01",
        status=RouteStatus.REJECTED,
    )
    graph_id = route_candidate.graph_id

    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=graph_id, movement="departure", flight_id=fid, status=st
            )
            for fid, st in [
                ("F_FAILED", "failed"),
                ("F_NULL_ROUTE", "success"),
                ("F_MISSING_ROUTE", "success"),
                ("F_CANDIDATE", "success"),
                ("F_VERIFIED", "success"),
                ("F_MANUAL", "success"),
                ("F_REJECTED", "success"),
            ]
        ]
    )
    routes.upsert_routes(
        [route_candidate, route_verified, route_manual, route_rejected],
        flight_matches=[
            RouteFlightMatch(route_id=route.route_id, movement="departure", flight_id=fid)
            for route, fid in [
                (route_candidate, "F_CANDIDATE"),
                (route_verified, "F_VERIFIED"),
                (route_manual, "F_MANUAL"),
                (route_rejected, "F_REJECTED"),
            ]
        ],
    )
    # Simulate a dangling route_id whose route_library row no longer exists.
    with store.postgres.session() as session:
        session.execute(
            text(
                "ALTER TABLE public.flight_match_results "
                "DROP CONSTRAINT IF EXISTS flight_match_results_route_id_fkey"
            )
        )
        session.execute(
            text(
                "UPDATE public.flight_match_results SET route_id = 'ghost-route-id' "
                "WHERE graph_id = :graph_id AND movement = 'departure' "
                "AND flight_id = 'F_MISSING_ROUTE'"
            ),
            {"graph_id": graph_id},
        )
        session.commit()

    # Another airport graph's match + route must not interfere with current-graph filtering.
    other_graph_route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
        graph_identity="other-graph-v99",
        status=RouteStatus.VERIFIED,
    )
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id="other-graph-v99",
                movement="departure",
                flight_id=fid,
                status="success",
            )
            for fid in ("F_UNMATCHED", "F_NULL_ROUTE")
        ]
    )
    routes.upsert_routes(
        [other_graph_route],
        flight_matches=[
            RouteFlightMatch(
                route_id=other_graph_route.route_id,
                movement="departure",
                flight_id=fid,
            )
            for fid in ("F_UNMATCHED", "F_NULL_ROUTE")
        ],
    )

    app = create_flight_app(airport_graph, flight_database=store)

    def _query_ids(client: TestClient, params: dict[str, object]) -> set[str]:
        res = client.get("/api/flights", params=params)
        assert res.status_code == 200
        body = res.json()
        sel = client.get("/api/flight-selection", params=params)
        assert sel.status_code == 200
        sel_body = sel.json()
        assert sel_body["count"] == body["total"]
        assert set(sel_body["flight_keys"]) == {row["flight_key"] for row in body["items"]}
        return {row["flight_id"] for row in body["items"]}

    try:
        with TestClient(app) as client:
            success_ids = _query_ids(client, {"match_status": "success"})
            unimported_ids = _query_ids(client, {"route_library_status": "unimported"})
            imported_ids = _query_ids(client, {"route_library_status": "imported"})
            not_rejected_ids = _query_ids(client, {"route_library_status": "not_rejected"})
            rejected_ids = _query_ids(client, {"route_library_status": "rejected"})

            assert unimported_ids == {"F_NULL_ROUTE", "F_MISSING_ROUTE"}
            assert imported_ids == {"F_CANDIDATE", "F_VERIFIED", "F_MANUAL", "F_REJECTED"}
            assert not_rejected_ids == {"F_CANDIDATE", "F_VERIFIED", "F_MANUAL"}
            assert rejected_ids == {"F_REJECTED"}

            # Cardinality partition invariants
            assert len(success_ids) == len(unimported_ids) + len(imported_ids)
            assert len(imported_ids) == len(not_rejected_ids) + len(rejected_ids)
            assert unimported_ids.isdisjoint(imported_ids)
            assert not_rejected_ids.isdisjoint(rejected_ids)

            # Typical workflow combinations: not_rejected + empty stand / empty runway
            assert _query_ids(
                client, {"route_library_status": "not_rejected", "stands": [""]}
            ) == {"F_CANDIDATE"}
            assert _query_ids(
                client, {"route_library_status": "not_rejected", "runways": [""]}
            ) == {"F_VERIFIED"}

            # Route status update immediately refreshes filter results
            assert client.patch(
                f"/api/routes/{route_candidate.route_id}", json={"status": "rejected"}
            ).status_code == 200
            assert _query_ids(client, {"route_library_status": "not_rejected"}) == {
                "F_VERIFIED", "F_MANUAL"
            }
            assert _query_ids(client, {"route_library_status": "rejected"}) == {
                "F_CANDIDATE", "F_REJECTED"
            }

            # Contradictory & invalid parameters
            assert client.get(
                "/api/flights",
                params={"route_library_status": "not_rejected", "match_status": "unmatched"},
            ).status_code == 400
            assert client.get(
                "/api/flights",
                params={"route_library_status": "unimported", "match_status": "failed"},
            ).status_code == 400
            assert client.get(
                "/api/flights", params={"route_library_status": "invalid_value"}
            ).status_code == 422
    finally:
        with store.postgres.session() as session:
            session.execute(
                text(
                    "UPDATE public.flight_match_results SET route_id = NULL "
                    "WHERE graph_id = :graph_id AND movement = 'departure' "
                    "AND flight_id = 'F_MISSING_ROUTE'"
                ),
                {"graph_id": graph_id},
            )
            session.execute(
                text(
                    "ALTER TABLE public.flight_match_results "
                    "ADD CONSTRAINT flight_match_results_route_id_fkey "
                    "FOREIGN KEY (route_id) REFERENCES public.route_library(route_id) "
                    "ON DELETE SET NULL"
                )
            )
            session.commit()


def test_update_stand_rolls_back_all_three_tables_and_keeps_cache_on_failure(monkeypatch):
    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=route.graph_id,
                movement="departure",
                flight_id="F1",
                status="success",
                stand_ref="009",
                runway_ref="01",
                edges_json='[["1","2",0],["2","3",0]]',
                edge_count=2,
                total_length_m=100.0,
                observation_count=2,
                elapsed_seconds=0.1,
            )
        ]
    )
    routes.upsert_routes(
        [route],
        flight_matches=[
            RouteFlightMatch(route_id=route.route_id, movement="departure", flight_id="F1")
        ],
    )

    workbench = FlightWorkbench(airport_graph, flight_database=store)
    try:
        items = workbench.catalogue()["items"]
        flight_key = items[0]["flight_key"]
        assert items[0]["stand_position"] == "009"

        from flight.match_results import FlightMatchResultRepository

        original_delete = FlightMatchResultRepository.delete_many
        injected_error = store.database_error("simulated match_results delete failure")

        def _failing_delete(self, *args, **kwargs):
            assert original_delete(self, *args, **kwargs) == 1
            raise injected_error

        monkeypatch.setattr(FlightMatchResultRepository, "delete_many", _failing_delete)
        try:
            workbench.update_stand(flight_key, "010")
        except RuntimeError as error:
            assert error.__cause__ is injected_error
        else:
            raise AssertionError("Expected RuntimeError when match result delete fails")

        # Both tables must roll back cleanly and stay committed ("009").
        fresh_summary = store.catalogue.get_by_keys([flight_key])[flight_key]
        assert fresh_summary.stand_position == "009"
        persisted_match = store.match_results.get_by_keys(route.graph_id, [flight_key])
        assert flight_key in persisted_match
        reloaded_route = routes.get(route.route_id)
        assert reloaded_route is not None and reloaded_route.flight_count == 1
        assert store.catalogue.query_flight_keys(
            FlightQuery(route_id=route.route_id)
        ) == ["departure:F1"]
    finally:
        workbench.close()


def test_snapshot_reuses_metadata_and_invalidates_after_external_commit(monkeypatch):
    from sqlalchemy import text

    graph = _mini_graph()
    store = _single_flight_db()
    wb = FlightWorkbench(graph, store)
    repo = wb.routes_service.repository
    entry = RouteEntry.from_path(
        graph, Path(graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
    )
    repo.upsert_routes([entry])
    try:
        initial = wb.catalogue()
        initial["stand_options"].clear()
        metadata = repo.query_metadata_page(graph_id=entry.graph_id)
        metadata["status_counts"]["candidate"] = 123
        with monkeypatch.context() as patch:
            def unexpected(*args):
                pytest.fail("unchanged pages should reuse their global metadata")

            patch.setattr(store.catalogue, "_load_options", unexpected)
            patch.setattr(repo, "_load_metadata", unexpected)
            assert wb.catalogue(sort_by="runway")["stand_options"] == ["009"]
            empty = repo.query_metadata_page(graph_id=entry.graph_id, stand_refs=[])
            assert empty["total"] == 0 and empty["status_counts"]["candidate"] == 1
            assert empty["stand_options"] == ["009"]
        assert not repo.query_metadata_page(graph_id="other")["stand_options"]
        assert repo.query_metadata_page(graph_id=entry.graph_id)["stand_options"] == ["009"]
        with store.postgres.session(write=True) as session:
            session.execute(text("UPDATE flights SET runway = ' 19 '"))
            session.execute(text("UPDATE route_library SET status = 'verified'"))
            assert wb.catalogue()["runway_options"] == ["01"]
            pending = repo.query_metadata_page(graph_id=entry.graph_id)
            assert pending["status_counts"]["verified"] == 0
        assert wb.catalogue(FlightFilter(runways=("19",)))["total"] == 1
        assert wb.catalogue()["runway_options"] == ["19"]
        assert repo.query_metadata_page(graph_id=entry.graph_id)["status_counts"]["verified"] == 1
    finally:
        wb.close()
        store.close()


def test_issue_default_reason_and_mutations_use_narrow_projections(monkeypatch):
    store = _single_flight_db()
    wb = FlightWorkbench(_mini_graph(), store)
    try:
        key = "departure:F1"
        store.match_results.upsert_many([FlightMatchResultRecord(
            graph_id=wb.match_tasks.graph_id, movement="departure", flight_id="F1",
            status="failed", reason="outside", diagnostics={"detail": "x" * 1000},
        )])

        def unexpected(*args, **kwargs):
            pytest.fail("full records are unnecessary for key and reason lookups")

        monkeypatch.setattr(store.catalogue, "get_by_keys", unexpected)
        monkeypatch.setattr(store.match_results, "get_by_keys", unexpected)
        monkeypatch.setattr(MatchIssueRepository, "list_all", unexpected)
        assert wb.issues_service.add_issues([key, key])["issue_flight_keys"] == [key]
        assert wb.detail(key)["summary"]["issue_reason"] == "outside"
        assert wb.issues_service.remove_issues([key])["issue_flight_keys"] == []
        with pytest.raises(KeyError):
            wb.issues_service.add_issues([key, "departure:missing"])
        assert not wb.issues_service.list_issue_keys()["flight_keys"]
    finally:
        wb.close()
        store.close()


def test_catalogue_options_read_current_database_values_without_refresh_cache():
    from sqlalchemy import text

    airport_graph = _mini_graph()
    store = _single_flight_db()
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        initial = client.get("/api/flights").json()
        flight_key = initial["items"][0]["flight_key"]
        assert "can_edit_issues" not in initial
        assert "can_edit_stand" not in initial["items"][0]
        # External DML bypasses Workbench and therefore cannot refresh a Python cache.
        with store.postgres.session(write=True) as session:
            session.execute(text(
                "UPDATE flights SET stand = 'EXTERNAL', runway = '99'"
            ))
        updated = client.get("/api/flights").json()
        assert "EXTERNAL" in updated["stand_options"]
        assert "99" in updated["runway_options"]
        response = client.patch(
            f"/api/flights/{flight_key}/stand", json={"stand_position": "010"},
        )
        assert response.status_code == 204
        options = client.get("/api/flights").json()
        assert "010" in options["stand_options"]
        assert "EXTERNAL" not in options["stand_options"]


def test_update_stand_returns_409_while_match_task_is_active(monkeypatch):
    import threading

    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    store.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=route.graph_id,
                movement="departure",
                flight_id="F1",
                status="success",
            )
        ]
    )
    routes.upsert_routes(
        [route],
        flight_matches=[
            RouteFlightMatch(route_id=route.route_id, movement="departure", flight_id="F1")
        ],
    )

    started = threading.Event()
    release = threading.Event()

    class BlockingMatcher(Matcher):
        def match_with_diagnostics(self, flight):
            started.set()
            release.wait(timeout=5)
            path = Path(self.airport_graph, [("1", "2", 0), ("2", "3", 0)])
            return path, MatchDiagnostics("accepted")

    monkeypatch.setattr("match_pipeline.runner.Matcher", BlockingMatcher)

    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        flight_key = client.get("/api/flights").json()["items"][0]["flight_key"]
        sub = client.post("/api/matches", json={"flight_keys": [flight_key], "force": True})
        assert sub.status_code == 200
        assert started.wait(timeout=5), "BlockingMatcher did not start in time"
        try:
            conflict = client.patch(
                f"/api/flights/{flight_key}/stand",
                json={"stand_position": "010"},
            )
            assert conflict.status_code == 409
            assert conflict.json()["detail"]["code"] == "active_match_conflict"
            # Stand and route_flight_matches remain completely untouched.
            fresh_summary = store.catalogue.get_by_keys([flight_key])[flight_key]
            assert fresh_summary.stand_position == "009"
            assert store.catalogue.query_flight_keys(
                FlightQuery(route_id=route.route_id)
            ) == ["departure:F1"]
        finally:
            release.set()


def test_workbench_hides_historical_routes_and_matches_without_deleting_them():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    path = Path(airport_graph, [("1", "2", 0), ("2", "3", 0)])
    current = RouteEntry.from_path(
        airport_graph, path, movement="departure", stand_ref="009", runway_ref="01"
    )
    historical = RouteEntry.from_path(
        airport_graph, path, movement="departure", stand_ref="OLD", runway_ref="99",
        graph_identity="previous-graph", status=RouteStatus.REJECTED, note="历史备注",
    )
    routes.upsert_routes([current, historical])
    store.match_results.upsert_many([FlightMatchResultRecord(
        graph_id=historical.graph_id, movement="departure", flight_id="F1", status="success",
        edges_json=historical.edges_json,
    )])
    routes.upsert_routes(
        [historical], flight_matches=[RouteFlightMatch(historical.route_id, "departure", "F1")]
    )
    app = create_flight_app(airport_graph, flight_database=store)
    with TestClient(app) as client:
        listed = client.get("/api/routes").json()
        assert listed["total"] == 1
        assert [item["route_id"] for item in listed["items"]] == [current.route_id]
        assert listed["status_counts"]["rejected"] == 0
        assert "OLD" not in listed["stand_options"]
        assert client.get("/api/routes", params={"q": "历史备注"}).json()["total"] == 0
        assert client.get("/api/route-selection").json()["route_ids"] == [current.route_id]
        assert client.get(f"/api/routes/{historical.route_id}/geometry").status_code == 404
        assert client.patch(
            f"/api/routes/{historical.route_id}", json={"status": "verified"}
        ).status_code == 404
        assert client.post("/api/routes/compact-batch", json={
            "route_ids": [historical.route_id]
        }).json()["missing_ids"] == [historical.route_id]
        assert client.post("/api/routes/detect-anomalies", json={
            "route_ids": [historical.route_id]
        }).json()["checked_count"] == 0
        assert client.post("/api/routes/batch-review", json={
            "route_ids": [historical.route_id], "status": "verified"
        }).json()["updated_count"] == 0
        flight = client.get("/api/flights").json()["items"][0]
        assert flight["match"]["status"] == "unmatched"
        key = flight["flight_key"]
        assert client.get(f"/api/flights/{key}").json()["match"]["status"] == "unmatched"
        assert client.get(f"/api/flights/{key}/geometry").json()["path"] is None
        filters = {"route_id": historical.route_id}
        assert client.get("/api/flights", params=filters).json()["total"] == 0
        assert client.get("/api/flight-selection", params=filters).json()["count"] == 0
        assert (
            client.get(
                "/api/flights", params={"route_library_status": "rejected"}
            ).json()["total"]
            == 0
        )
    stored = routes.get(historical.route_id)
    assert stored is not None and stored.status == RouteStatus.REJECTED
    assert store.match_results.get_by_keys(historical.graph_id, [key])[key].status == "success"
    assert store.catalogue.query_flight_keys(
        FlightQuery(route_id=historical.route_id)
    ) == ["departure:F1"]


def test_route_catalogue_pages_preserve_od_fields_and_share_sorting(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from flight_builders import make_flight

    graph = _mini_graph()
    flights = [
        make_flight(
            f"F{i:03d}", [(116.59, 40.07)], movement="departure",
            start_time=datetime(2024, 6, 15, tzinfo=timezone.utc) + timedelta(minutes=i // 3),
            stand="009", runway=None if i == 202 else "01",
        )
        for i in range(203)
    ]
    store = create_flight_database(flights, movement_types=["departure"] * len(flights))
    route = RouteEntry.from_path(
        graph, Path(graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
    )
    empty_route = RouteEntry.from_path(
        graph, Path(graph, [("1", "2", 0)]),
        movement="departure", stand_ref="009", runway_ref="01",
    )
    store.match_results.upsert_many([
        FlightMatchResultRecord(
            graph_id=route.graph_id, movement="departure", flight_id=f.flight_id,
            status="success", stand_ref="009", runway_ref="01",
            edges_json='[["1","2",0],["2","3",0]]',
        )
        for f in flights
    ])
    routes = RouteLibraryRepository(store.postgres)
    routes.upsert_routes([route, empty_route], flight_matches=[
        RouteFlightMatch(route_id=route.route_id, movement="departure", flight_id=f.flight_id)
        for f in flights
    ])
    store.issues.add([("departure", "F201", "review", route.graph_id)])
    app = create_flight_app(graph, flight_database=store, display_timezone="Asia/Shanghai")
    with TestClient(app) as client:
        expected = {}
        for page in (1, 2, 3):
            response = client.get("/api/flights", params={
                "route_id": route.route_id, "page": page, "page_size": 100,
            })
            response.raise_for_status()
            expected.update({row["flight_key"]: row for row in response.json()["items"]})
        for extra, keys in [
            ({}, set(expected)),
            ({"issues_only": True}, {"departure:F201"}),
            ({"runways": [""]}, {"departure:F202"}),
        ]:
            filters = {"route_id": route.route_id, **extra}
            selection = client.get("/api/flight-selection", params=filters)
            selection.raise_for_status()
            assert set(selection.json()["flight_keys"]) == keys
            if extra:
                page = client.get("/api/flights", params=filters)
                page.raise_for_status()
                assert {row["flight_key"] for row in page.json()["items"]} == keys
        assert expected["departure:F201"]["stand_position"] == "009"
        assert expected["departure:F201"]["runway"] == "01"
        assert expected["departure:F201"]["issue_reason"] == "review"

        def reject_full_scan(*args, **kwargs):
            pytest.fail("supporting flights must use the paginated catalogue projection")

        monkeypatch.setattr(store.catalogue, "get_by_keys", reject_full_scan)
        monkeypatch.setattr("airport_workbench.routes.issues_service.MatchIssueService.issue_map",
                            reject_full_scan)
        calls = []
        query_page = store.catalogue.query_catalogue_page

        def record_page(criteria, **kwargs):
            calls.append(kwargs)
            return query_page(criteria, **kwargs)

        monkeypatch.setattr(store.catalogue, "query_catalogue_page", record_page)
        params = {"route_id": route.route_id, "sort_by": "start_time", "sort_dir": "desc"}
        ordered_ids = sorted(
            [f.flight_id for f in flights],
            key=lambda key: (-(int(key[1:]) // 3), key),
        )
        for page_size in (1, 20, 100):
            response = client.get("/api/flights", params={**params, "page_size": page_size})
            response.raise_for_status()
            payload = response.json()
            assert payload["total"] == 203
            assert payload["page"] == 1
            assert payload["page_size"] == page_size
            assert [row["flight_id"] for row in payload["items"]] == ordered_ids[:page_size]
            assert payload["items"] == [expected[row["flight_key"]] for row in payload["items"]]
            assert calls[-1]["limit"] == page_size
            assert calls[-1]["offset"] == 0
        second = client.get("/api/flights", params={**params, "page_size": 100, "page": 2})
        second.raise_for_status()
        assert [row["flight_id"] for row in second.json()["items"]] == ordered_ids[100:200]
        assert calls[-1]["offset"] == 100
        ascending = client.get("/api/flights", params={**params, "sort_dir": "asc"})
        ascending.raise_for_status()
        assert ascending.json()["items"][0]["flight_id"] == "F000"
        assert client.get("/api/flights", params={**params, "page_size": 0}).status_code == 422
        assert client.get("/api/flights", params={**params, "page_size": 101}).status_code == 400
        empty = client.get("/api/flights", params={"route_id": empty_route.route_id})
        empty.raise_for_status()
        assert empty.json()["total"] == 0
        assert empty.json()["items"] == []
        assert client.get("/api/flights", params={"route_id": "missing"}).json()["total"] == 0
        assert client.get(f"/api/routes/{route.route_id}/flights").status_code == 404
