"""Focused tests for workbench route library, match issues, and slim polling."""

from __future__ import annotations

import networkx as nx
import pandas as pd
from fastapi.testclient import TestClient
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph
from airport_workbench.app import create_app
from airport_workbench.flights import FlightFilter, FlightWorkbench
from airport_workbench.graph.editor import EditorSession
from flight import Flight
from path_map import Path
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
    sample = Flight(
        pd.DataFrame(
            {
                "flight_id": ["F1"],
                "number": ["CA1"],
                "timestamp": ["2024-06-15 00:05:00+08:00"],
                "longitude": [116.59],
                "latitude": [40.07],
                "dep_stand_position": ["009"],
                "org_runway": ["01"],
            }
        ),
        movement="departure",
    )
    return create_flight_database([sample], movement_types=["departure"])


def test_route_library_endpoints_list_geometry_review_and_import():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    routes = RouteLibraryRepository(store.postgres)
    app = create_app(EditorSession(airport_graph), flight_database=store)

    with TestClient(app) as client:
        empty = client.get("/api/routes").json()
        assert empty["has_route_library"] is True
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
            params={"movement": "departure", "stand_ref": "009"},
        ).json()
        assert listed["total"] == 1
        assert listed["status_counts"]["candidate"] == 1
        assert listed["items"][0]["route_id"] == entry.route_id
        assert listed["items"][0]["matches_current_graph"] is True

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

        flight_key = client.get("/api/flights").json()["items"][0]["flight_key"]
        assert client.post("/api/matches", json={"flight_keys": [flight_key]}).status_code == 200
        for _ in range(100):
            res = client.get("/api/matches", params={"include_items": False}).json()
            progress = res["progress"]
            if progress["waiting"] == 0 and progress["running"] == 0:
                break
        imported = client.post(
            "/api/routes/import-matches",
            json={"flight_keys": [flight_key], "replace_candidates": False},
        )
        assert imported.status_code == 200
        assert imported.json()["graph_id"] == listed["current_graph_id"]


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
    app = create_app(EditorSession(airport_graph), flight_database=store)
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

    app = create_app(EditorSession(airport_graph), flight_database=store)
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

        # Filter-scoped full detection (without explicit route_ids) checks all matching routes.
        full_scan = client.post(
            "/api/routes/detect-anomalies",
            json={"movement": "departure", "stand_ref": "009"},
        )
        assert full_scan.status_code == 200
        assert full_scan.json()["checked_count"] == 3
        assert full_scan.json()["anomalous_count"] == 1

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
        assert routes.get(loop_anomaly.route_id).status == RouteStatus.REJECTED


def test_match_issues_archive_filter_remove_and_slim_polling():
    airport_graph = _mini_graph()
    store = _single_flight_db()
    app = create_app(EditorSession(airport_graph), flight_database=store)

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
        slim_empty = client.get("/api/matches", params={"include_items": False}).json()
        assert slim_empty["progress"]["total"] == 1
        assert slim_empty["tasks"][0]["items"] == []
        slim_tracked = client.get(
            "/api/matches",
            params={"include_items": False, "flight_key": [flight_key]},
        ).json()
        assert [item["flight_key"] for item in slim_tracked["tasks"][0]["items"]] == [flight_key]


def test_import_matched_routes_reuses_graph_id_and_catalogue_avoids_rescan(monkeypatch):
    airport_graph = _mini_graph()
    store = _single_flight_db()
    workbench = FlightWorkbench(airport_graph, flight_database=store)
    flight_key = next(iter(workbench.items))

    # Catalogue refresh must filter in-memory items without re-scanning flights table.
    def fail_summaries(*_args, **_kwargs):
        raise AssertionError("catalogue() must not rescan flights table")

    monkeypatch.setattr(store.catalogue, "summaries", fail_summaries)
    refreshed = workbench.catalogue(FlightFilter(query="F1"))
    assert refreshed["total"] == 1
    assert refreshed["items"][0]["flight_key"] == flight_key

    # Route import must pass graph_identity=self.graph_id instead of re-hashing per flight.
    result = workbench.results[flight_key]
    result.status = "success"
    result.graph_id = workbench.match_tasks.graph_id
    result.path = Path(airport_graph, [("1", "2", 0), ("2", "3", 0)])
    result.stand_ref = "009"
    result.runway_ref = "01"

    def fail_graph_id(_graph):
        raise AssertionError("import_matched_routes() must reuse cached graph_id")

    monkeypatch.setattr("route_library.models.graph_id", fail_graph_id)
    summary = workbench.routes_service.import_matched_routes([flight_key])
    assert summary["evaluated_flights"] == 1
    assert summary["unique_routes"] == 1
    assert summary["inserted_routes"] == 1
    assert summary["existing_routes"] == 0
    workbench.close()


def test_postgres_connection_uses_queue_pool():
    from sqlalchemy.pool import QueuePool

    store = _single_flight_db()
    try:
        assert isinstance(store.postgres._engine.pool, QueuePool)
    finally:
        store.close()


def test_route_and_flight_sorting_and_route_flights_traceability():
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

    f_early_dense = Flight(
        pd.DataFrame(
            {
                "flight_id": ["F1", "F1", "F1"],
                "number": ["CA101", "CA101", "CA101"],
                "timestamp": [
                    "2024-06-15 08:00:00+08:00",
                    "2024-06-15 08:01:00+08:00",
                    "2024-06-15 08:02:00+08:00",
                ],
                "longitude": [116.59, 116.595, 116.60],
                "latitude": [40.07, 40.07, 40.07],
                "dep_stand_position": ["009", "009", "009"],
                "org_runway": ["01", "01", "01"],
            }
        ),
        movement="departure",
    )
    f_late_sparse = Flight(
        pd.DataFrame(
            {
                "flight_id": ["F2"],
                "number": ["CA202"],
                "timestamp": ["2024-06-15 10:00:00+08:00"],
                "longitude": [116.59],
                "latitude": [40.07],
                "dep_stand_position": ["009"],
                "org_runway": ["01"],
            }
        ),
        movement="departure",
    )
    f_mid = Flight(
        pd.DataFrame(
            {
                "flight_id": ["F3", "F3"],
                "number": ["CA303", "CA303"],
                "timestamp": [
                    "2024-06-15 09:00:00+08:00",
                    "2024-06-15 09:01:00+08:00",
                ],
                "longitude": [116.59, 116.595],
                "latitude": [40.07, 40.07],
                "dep_stand_position": ["009", "009"],
                "org_runway": ["01", "01"],
            }
        ),
        movement="departure",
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
    routes.upsert_routes(
        [short_route, long_route],
        flight_matches=[
            RouteFlightMatch(route_id=short_route.route_id, movement="departure", flight_id="F1"),
            RouteFlightMatch(route_id=short_route.route_id, movement="departure", flight_id="F2"),
            RouteFlightMatch(route_id=long_route.route_id, movement="departure", flight_id="F3"),
        ],
    )

    app = create_app(EditorSession(airport_graph), flight_database=store)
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

        supporting = client.get(f"/api/routes/{short_route.route_id}/flights").json()
        assert supporting["route"]["route_id"] == short_route.route_id
        assert supporting["total"] == 2
        assert [item["flight_id"] for item in supporting["items"]] == ["F2", "F1"]

        limited = client.get(
            f"/api/routes/{short_route.route_id}/flights", params={"limit": 1}
        ).json()
        assert limited["total"] == 2
        assert [item["flight_id"] for item in limited["items"]] == ["F2"]

        missing = client.get("/api/routes/does-not-exist/flights")
        assert missing.status_code == 404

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

        interface_filters = {"stand_refs": ["009"], "runway_interface_node": "3"}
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
        f2_key = next(item["flight_key"] for item in all_items if item["flight_id"] == "F2")
        workbench.results[f1_key].status = "failed"
        workbench.results[f1_key].failure_type = "unknown_od"
        workbench.results[f2_key].status = "failed"
        workbench.results[f2_key].failure_type = "no_candidates"

        unknown_od_page = workbench.catalogue(
            FlightFilter(status="failed", failure_type="unknown_od")
        )
        assert [item["flight_id"] for item in unknown_od_page["items"]] == ["F1"]

        unknown_od_sel = workbench.filtered_keys(FlightFilter(failure_type="unknown_od"))
        assert unknown_od_sel["flight_keys"] == [f1_key]
    finally:
        workbench.close()


def test_route_reject_and_unreject_sync_match_issues():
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
        return Flight(
            pd.DataFrame(
                {
                    "flight_id": [fid, fid],
                    "number": [number, number],
                    "timestamp": ["2024-06-15 08:00:00+08:00", "2024-06-15 08:01:00+08:00"],
                    "longitude": [116.59, 116.595],
                    "latitude": [40.07, 40.07],
                    "dep_stand_position": ["009", "009"],
                    "org_runway": ["01", "01"],
                }
            ),
            movement="departure",
        )

    store = create_flight_database(
        [_make_flight("F1", "CA101"), _make_flight("F2", "CA202"), _make_flight("F3", "CA303")],
        movement_types=["departure", "departure", "departure"],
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
    # F1 belongs only to route_a; F2 is shared by route_a and route_b; F3 belongs only to route_b.
    routes.upsert_routes(
        [route_a, route_b],
        flight_matches=[
            RouteFlightMatch(route_id=route_a.route_id, movement="departure", flight_id="F1"),
            RouteFlightMatch(route_id=route_a.route_id, movement="departure", flight_id="F2"),
            RouteFlightMatch(route_id=route_b.route_id, movement="departure", flight_id="F2"),
            RouteFlightMatch(route_id=route_b.route_id, movement="departure", flight_id="F3"),
        ],
    )

    app = create_app(EditorSession(airport_graph), flight_database=store)
    with TestClient(app) as client:
        # 1. Rejecting route_a inserts F1 and F2 with the review note as reason.
        res = client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "rejected", "note": "异常检测"},
        )
        assert res.status_code == 200
        issues = {entry.flight_id: entry for entry in store.issues.list_all()}
        assert set(issues) == {"F1", "F2"}
        assert issues["F1"].reason == "异常检测"
        assert issues["F2"].reason == "异常检测"

        # 2. Rejecting route_b (without note) adds F3 with default reason and preserves F2.
        res = client.patch(
            f"/api/routes/{route_b.route_id}",
            json={"status": "rejected", "note": None},
        )
        assert res.status_code == 200
        issues = {entry.flight_id: entry for entry in store.issues.list_all()}
        assert set(issues) == {"F1", "F2", "F3"}
        assert issues["F3"].reason == "路径已驳回"
        assert issues["F2"].reason == "异常检测"

        # 3. Un-rejecting route_a removes F1, but keeps F2 because route_b is still rejected.
        res = client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "candidate", "note": None},
        )
        assert res.status_code == 200
        issues = {entry.flight_id: entry for entry in store.issues.list_all()}
        assert set(issues) == {"F2", "F3"}

        # 4. Un-rejecting route_b removes both F2 and F3.
        res = client.patch(
            f"/api/routes/{route_b.route_id}",
            json={"status": "verified", "note": None},
        )
        assert res.status_code == 200
        assert store.issues.list_all() == []

        # 5. Non-rejected -> non-rejected transition does NOT remove manually archived issues.
        store.issues.add([("departure", "F1", "人工归档", route_a.graph_id)])
        res = client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "verified", "note": None},
        )
        assert res.status_code == 200
        assert {entry.flight_id for entry in store.issues.list_all()} == {"F1"}

        # 6. Batch reject inserts all associated flights; batch un-reject removes them.
        res = client.post(
            "/api/routes/batch-review",
            json={
                "route_ids": [route_a.route_id, route_b.route_id],
                "status": "rejected",
                "note": "批量异常驳回",
            },
        )
        assert res.status_code == 200
        issues = {entry.flight_id: entry for entry in store.issues.list_all()}
        assert set(issues) == {"F1", "F2", "F3"}
        assert issues["F1"].reason == "人工归档"
        assert issues["F2"].reason == "批量异常驳回"
        assert issues["F3"].reason == "批量异常驳回"

        res = client.post(
            "/api/routes/batch-review",
            json={
                "route_ids": [route_a.route_id, route_b.route_id],
                "status": "candidate",
                "note": None,
            },
        )
        assert res.status_code == 200
        assert store.issues.list_all() == []

        # 7. Repeated reject on an already-rejected route does not re-insert into match_issues.
        res = client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "rejected", "note": "首次驳回"},
        )
        assert res.status_code == 200
        store.issues.remove([("departure", "F1")])
        res = client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "rejected", "note": "重复驳回"},
        )
        assert res.status_code == 200
        assert {entry.flight_id for entry in store.issues.list_all()} == {"F2"}

        # Reset route_a to candidate for rollback test.
        assert client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "candidate", "note": None},
        ).status_code == 200
        assert store.issues.list_all() == []

    # 8. If match_issues sync fails, route_library status update rolls back atomically.
    workbench = FlightWorkbench(airport_graph, flight_database=store)
    try:
        original_add = store.issues.add

        def _failing_add(*args, **kwargs):
            raise store.database_error("simulated match_issues write failure")

        store.issues.add = _failing_add  # type: ignore[method-assign]
        try:
            try:
                workbench.routes_service.update_review(route_a.route_id, "rejected", note="应回滚")
            except RuntimeError:
                pass
            else:
                raise AssertionError("Expected RuntimeError when match_issues sync fails")
            reloaded = routes.get(route_a.route_id)
            assert reloaded is not None
            assert reloaded.status == RouteStatus.CANDIDATE
            assert store.issues.list_all() == []
        finally:
            store.issues.add = original_add  # type: ignore[method-assign]
    finally:
        workbench.close()

    # 9. Stale rejected route from an OLD graph_id must NOT block un-rejecting in current graph.
    old_graph_route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        graph_identity="legacy-graph-v0",
        status=RouteStatus.REJECTED,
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
    with TestClient(app) as client:
        assert client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "rejected", "note": "新图驳回"},
        ).status_code == 200
        assert {entry.flight_id for entry in store.issues.list_all()} == {"F1", "F2"}

        assert client.patch(
            f"/api/routes/{route_a.route_id}",
            json={"status": "candidate", "note": None},
        ).status_code == 200
        assert store.issues.list_all() == []

        # 10. Re-importing F1 onto route_b unbinds F1 from route_a and updates flight_count,
        # while keeping legacy-graph-v0 untouched.
        routes.upsert_routes(
            [route_b],
            flight_matches=[
                RouteFlightMatch(route_id=route_b.route_id, movement="departure", flight_id="F1")
            ],
        )
        reloaded_a = routes.get(route_a.route_id)
        reloaded_b = routes.get(route_b.route_id)
        reloaded_old = routes.get(old_graph_route.route_id)
        assert reloaded_a is not None and reloaded_a.flight_count == 1
        assert routes.list_flight_ids(route_a.route_id) == ["F2"]
        assert reloaded_b is not None and reloaded_b.flight_count == 3
        assert routes.list_flight_ids(route_b.route_id) == ["F1", "F2", "F3"]
        assert reloaded_old is not None and reloaded_old.flight_count == 1

        # 11. Editing F2's stand removes its current-graph route_flight_matches and drops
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
        assert routes.list_flight_ids(route_a.route_id) == []
        assert reloaded_b is not None and reloaded_b.flight_count == 2
        assert routes.list_flight_ids(route_b.route_id) == ["F1", "F3"]
