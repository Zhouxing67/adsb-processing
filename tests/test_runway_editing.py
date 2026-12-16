"""Regression tests for manual flight runway editing and batch assignment."""

from __future__ import annotations

from datetime import datetime, timezone

import networkx as nx
import psycopg
import pytest
from fastapi.testclient import TestClient
from flight_builders import make_flight
from flight_database_fixture import create_flight_database
from flight_database_fixture import test_database_dsn as _get_test_dsn
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph, graph_id
from airport_workbench.flights import FlightWorkbench
from airport_workbench.flights.application import create_flight_app
from airport_workbench.shared.errors import ActiveMatchConflict
from flight.database import database_flight_key
from flight.match_results import FlightMatchResultRecord, FlightMatchResultRepository
from path_map import Path
from route_library import RouteEntry, RouteFlightMatch, RouteLibraryRepository


def _runway_graph() -> AirportGraph:
    graph = nx.MultiGraph()
    coords = {
        "1": (116.5800, 40.0700),
        "2": (116.5810, 40.0700),
        "3": (116.5820, 40.0700),
        "4": (116.5830, 40.0700),
        "5": (116.5820, 40.0715),
        "6": (116.5830, 40.0715),
    }
    for node_id, pos in coords.items():
        graph.add_node(node_id, pos=pos)

    for u, v, aeroway, ref in (
        ("1", "2", "parking_position", "009"),
        ("2", "3", "taxiway", "T1"),
        ("3", "4", "runway", "01/19"),
        ("5", "6", "runway", "18L/36R"),
    ):
        line = LineString([coords[u], coords[v]])
        graph.add_edge(
            u,
            v,
            key=0,
            geometry=line,
            first=u,
            last=v,
            source_type="manual",
            aeroway=aeroway,
            ref=ref,
        )
    return AirportGraph(graph, Proj("EPSG:32650"))


def _psycopg_dsn() -> str:
    dsn = _get_test_dsn()
    return (
        "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
        if dsn.startswith("postgresql+psycopg://")
        else dsn
    )


def _fetch_flight_row(movement: str, flight_id: str) -> dict[str, object]:
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT stand, runway, org_runway, dst_runway, od_review, conflict_fields, updated_at
            FROM public.flights
            WHERE movement = %s AND flight_id = %s
            """,
            (movement, flight_id),
        )
        row = cur.fetchone()
    assert row is not None
    return {
        "stand": row[0],
        "runway": row[1],
        "org_runway": row[2],
        "dst_runway": row[3],
        "od_review": row[4],
        "conflict_fields": row[5],
        "updated_at": row[6],
    }


def _seed_match_and_review(
    database,
    airport_graph: AirportGraph,
    movement: str,
    flight_id: str,
    *,
    org_runway: str | None,
    dst_runway: str | None,
    other_graph_id: str = "other-graph-v0",
    with_conflicts: bool = True,
) -> RouteEntry:
    gid = graph_id(airport_graph)
    runway = org_runway if movement == "departure" else dst_runway
    conflicts_sql = (
        """'{"stand": ["009", "010"], "runway": ["01", "19"]}'::jsonb"""
        if with_conflicts
        else "'{}'::jsonb"
    )
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE public.flights
            SET runway = %s,
                org_runway = %s,
                dst_runway = %s,
                od_review = '{{"stand": {{"action": "accepted", "value": "009"}},
                              "runway": {{"action": "rejected", "value": "19"}}}}'::jsonb,
                conflict_fields = {conflicts_sql}
            WHERE movement = %s AND flight_id = %s
            """,
            (runway, org_runway, dst_runway, movement, flight_id),
        )
        conn.commit()

    route = RouteEntry.from_path(
        airport_graph,
        Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
        movement=movement,
        stand_ref="009",
        runway_ref="01",
    )
    database.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=gid,
                movement=movement,
                flight_id=flight_id,
                status="success",
                stand_ref="009",
                runway_ref="01",
                edges_json='[["1","2",0],["2","3",0]]',
                edge_count=2,
                total_length_m=100.0,
                observation_count=2,
                elapsed_seconds=0.1,
            ),
            FlightMatchResultRecord(
                graph_id=other_graph_id,
                movement=movement,
                flight_id=flight_id,
                status="success",
                stand_ref="009",
                runway_ref="01",
                edges_json='[["1","2",0],["2","3",0]]',
                edge_count=2,
                total_length_m=100.0,
                observation_count=2,
                elapsed_seconds=0.1,
            ),
        ]
    )
    RouteLibraryRepository(database.postgres).upsert_routes(
        [route],
        flight_matches=[
            RouteFlightMatch(route_id=route.route_id, movement=movement, flight_id=flight_id)
        ],
    )
    return route


def test_update_runway_respects_movement_direction_and_preserves_other_fields() -> None:
    airport_graph = _runway_graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-1",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
        movement="departure",
        observation_metadata=[
            {"dep_stand_position": "009", "org_runway": "01", "dst_runway": "36L"},
            {"dep_stand_position": "009", "org_runway": "01", "dst_runway": "36L"},
        ],
    )
    arr = make_flight(
        "arr-1",
        [(116.5820, 40.0700), (116.5800, 40.0700)],
        start_time=datetime(2024, 9, 1, 2, 0, tzinfo=timezone.utc),
        movement="arrival",
        observation_metadata=[
            {"arr_stand_position": "009", "org_runway": "02R", "dst_runway": "18L"},
            {"arr_stand_position": "009", "org_runway": "02R", "dst_runway": "18L"},
        ],
    )
    db = create_flight_database([dep, arr], ["departure", "arrival"])
    dep_route = _seed_match_and_review(
        db, airport_graph, "departure", "dep-1", org_runway="01", dst_runway="36L"
    )
    _seed_match_and_review(
        db, airport_graph, "arrival", "arr-1", org_runway="02R", dst_runway="18L"
    )

    dep_key = database_flight_key("departure", "dep-1")
    arr_key = database_flight_key("arrival", "arr-1")
    workbench = FlightWorkbench(airport_graph, flight_database=db)
    try:
        # Departure updates runway only; raw org_runway/dst_runway remain unchanged
        workbench.update_runway(dep_key, "19")
        dep_row = _fetch_flight_row("departure", "dep-1")
        assert dep_row["runway"] == "19"
        assert dep_row["org_runway"] == "01"
        assert dep_row["dst_runway"] == "36L"
        assert dep_row["stand"] == "009"
        assert dep_row["od_review"]["stand"] == {"action": "accepted", "value": "009"}  # type: ignore[index]
        dep_runway_rev = dep_row["od_review"]["runway"]  # type: ignore[index]
        assert dep_runway_rev["original_value"] == "01"
        assert dep_runway_rev["previous_value"] == "01"
        assert dep_runway_rev["original_conflicts"] == ["01", "19"]
        assert dep_runway_rev["source"] == "manual"
        assert dep_runway_rev["legacy"] == {"action": "rejected", "value": "19"}
        assert datetime.fromisoformat(dep_runway_rev["updated_at"]).tzinfo is not None
        assert "runway" not in dep_row["conflict_fields"]  # type: ignore[operator]
        assert dep_row["conflict_fields"]["stand"] == ["009", "010"]  # type: ignore[index]
        assert dep_key not in db.match_results.get_by_keys(gid, [dep_key])
        assert dep_key in db.match_results.get_by_keys("other-graph-v0", [dep_key])
        assert RouteLibraryRepository(db.postgres).get(dep_route.route_id) is not None

        # Arrival updates runway only; raw org_runway/dst_runway remain unchanged
        workbench.update_runway(arr_key, "36R")
        arr_row = _fetch_flight_row("arrival", "arr-1")
        assert arr_row["runway"] == "36R"
        assert arr_row["dst_runway"] == "18L"
        assert arr_row["org_runway"] == "02R"
        assert arr_row["stand"] == "009"
        assert arr_row["od_review"]["stand"] == {"action": "accepted", "value": "009"}  # type: ignore[index]
        arr_runway_rev = arr_row["od_review"]["runway"]  # type: ignore[index]
        assert arr_runway_rev["original_value"] == "18L"
        assert arr_runway_rev["previous_value"] == "18L"
        assert arr_runway_rev["original_conflicts"] == ["01", "19"]
        assert arr_runway_rev["source"] == "manual"
        assert arr_runway_rev["legacy"] == {"action": "rejected", "value": "19"}
        assert datetime.fromisoformat(arr_runway_rev["updated_at"]).tzinfo is not None
        assert "runway" not in arr_row["conflict_fields"]  # type: ignore[operator]
        assert arr_row["conflict_fields"]["stand"] == ["009", "010"]  # type: ignore[index]
        assert arr_key not in db.match_results.get_by_keys(gid, [arr_key])
        assert arr_key in db.match_results.get_by_keys("other-graph-v0", [arr_key])
    finally:
        workbench.close()
        db.close()


def test_update_runway_batch_mixed_clear_validation_and_noop() -> None:
    airport_graph = _runway_graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-2",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
        movement="departure",
        observation_metadata=[
            {"dep_stand_position": "009", "org_runway": "01", "dst_runway": "REMOTE_ARR"},
            {"dep_stand_position": "009", "org_runway": "01", "dst_runway": "REMOTE_ARR"},
        ],
    )
    arr = make_flight(
        "arr-2",
        [(116.5820, 40.0700), (116.5800, 40.0700)],
        start_time=datetime(2024, 9, 1, 2, 0, tzinfo=timezone.utc),
        movement="arrival",
        observation_metadata=[
            {"arr_stand_position": "009", "org_runway": "REMOTE_DEP", "dst_runway": "18L"},
            {"arr_stand_position": "009", "org_runway": "REMOTE_DEP", "dst_runway": "18L"},
        ],
    )
    db = create_flight_database([dep, arr], ["departure", "arrival"])
    _seed_match_and_review(
        db,
        airport_graph,
        "departure",
        "dep-2",
        org_runway="01",
        dst_runway="REMOTE_ARR",
        with_conflicts=False,
    )
    _seed_match_and_review(
        db,
        airport_graph,
        "arrival",
        "arr-2",
        org_runway="REMOTE_DEP",
        dst_runway="18L",
        with_conflicts=False,
    )

    dep_key = database_flight_key("departure", "dep-2")
    arr_key = database_flight_key("arrival", "arr-2")

    with TestClient(create_flight_app(airport_graph, flight_database=db)) as client:
        cat = client.get("/api/flights")
        assert cat.status_code == 200
        assert cat.json()["graph_runway_options"] == ["01", "18L", "19", "36R"]

        # Reject invalid & bidirectional composite runway without modifying DB
        bad_unknown = client.patch(f"/api/flights/{dep_key}/runway", json={"runway": "99L"})
        assert bad_unknown.status_code == 400
        bad_combo = client.patch(
            "/api/flights/runways/batch",
            json={"flight_keys": [dep_key, arr_key], "runway": "01/19"},
        )
        assert bad_combo.status_code == 400
        bad_missing = client.patch(
            "/api/flights/runways/batch",
            json={"flight_keys": [dep_key, "departure:nope"], "runway": "19"},
        )
        assert bad_missing.status_code == 404
        assert _fetch_flight_row("departure", "dep-2")["runway"] == "01"
        assert dep_key in db.match_results.get_by_keys(gid, [dep_key])

        # No-op update does NOT write or invalidate match_results
        before_ts = _fetch_flight_row("departure", "dep-2")["updated_at"]
        noop_resp = client.patch(
            "/api/flights/runways/batch",
            json={"flight_keys": [dep_key], "runway": " 01 "},
        )
        assert noop_resp.status_code == 200
        assert noop_resp.json() == {"updated": 0, "invalidated_keys": []}
        assert _fetch_flight_row("departure", "dep-2")["updated_at"] == before_ts
        assert dep_key in db.match_results.get_by_keys(gid, [dep_key])

        # Mixed departure + arrival batch update
        mixed_resp = client.patch(
            "/api/flights/runways/batch",
            json={"flight_keys": [dep_key, arr_key], "runway": "18l"},
        )
        assert mixed_resp.status_code == 200
        # dep-2 changed ("01" -> "18L"), arr-2 was already "18L" (no-op!)
        assert mixed_resp.json() == {"updated": 1, "invalidated_keys": [dep_key]}
        assert _fetch_flight_row("departure", "dep-2")["runway"] == "18L"
        assert _fetch_flight_row("departure", "dep-2")["org_runway"] == "01"
        assert _fetch_flight_row("departure", "dep-2")["dst_runway"] == "REMOTE_ARR"
        assert dep_key not in db.match_results.get_by_keys(gid, [dep_key])
        assert arr_key in db.match_results.get_by_keys(gid, [arr_key])

        # Batch clear updates both to None and preserves raw org/dst runways
        clear_resp = client.patch(
            "/api/flights/runways/batch",
            json={"flight_keys": [dep_key, arr_key], "runway": None},
        )
        assert clear_resp.status_code == 200
        assert clear_resp.json()["updated"] == 2
        assert set(clear_resp.json()["invalidated_keys"]) == {dep_key, arr_key}
        assert _fetch_flight_row("departure", "dep-2")["runway"] is None
        assert _fetch_flight_row("departure", "dep-2")["org_runway"] == "01"
        assert _fetch_flight_row("departure", "dep-2")["dst_runway"] == "REMOTE_ARR"
        assert _fetch_flight_row("arrival", "arr-2")["runway"] is None
        assert _fetch_flight_row("arrival", "arr-2")["dst_runway"] == "18L"
        assert _fetch_flight_row("arrival", "arr-2")["org_runway"] == "REMOTE_DEP"
        assert arr_key not in db.match_results.get_by_keys(gid, [arr_key])
    db.close()


def test_update_runway_rejects_active_match_and_rolls_back_on_db_failure(monkeypatch) -> None:
    airport_graph = _runway_graph()
    gid = graph_id(airport_graph)
    dep = make_flight(
        "dep-3",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
        movement="departure",
        observation_metadata=[
            {"dep_stand_position": "009", "org_runway": "01"},
            {"dep_stand_position": "009", "org_runway": "01"},
        ],
    )
    db = create_flight_database([dep], ["departure"])
    _seed_match_and_review(
        db, airport_graph, "departure", "dep-3", org_runway="01", dst_runway=None
    )
    dep_key = database_flight_key("departure", "dep-3")

    workbench = FlightWorkbench(airport_graph, flight_database=db)
    try:
        # 1. Active match conflict -> ActiveMatchConflict (HTTP 409)
        monkeypatch.setattr(workbench.match_tasks, "is_active", lambda key: key == dep_key)
        with pytest.raises(ActiveMatchConflict):
            workbench.update_runway(dep_key, "19")
        assert _fetch_flight_row("departure", "dep-3")["runway"] == "01"
        monkeypatch.setattr(workbench.match_tasks, "is_active", lambda _key: False)

        # 2. Simulated DB error during match_results invalidation rolls back flights table too
        original_delete = FlightMatchResultRepository.delete_many
        injected_error = db.database_error("simulated runway tx failure")

        def _failing_delete(self, *args, **kwargs):
            assert original_delete(self, *args, **kwargs) == 1
            raise injected_error

        monkeypatch.setattr(FlightMatchResultRepository, "delete_many", _failing_delete)
        with pytest.raises(RuntimeError) as exc_info:
            workbench.update_runway(dep_key, "19")
        assert exc_info.value.__cause__ is injected_error

        after = _fetch_flight_row("departure", "dep-3")
        assert after["runway"] == "01"
        assert after["od_review"] == {
            "stand": {"action": "accepted", "value": "009"},
            "runway": {"action": "rejected", "value": "19"},
        }
        assert dep_key in db.match_results.get_by_keys(gid, [dep_key])
    finally:
        workbench.close()
        db.close()
