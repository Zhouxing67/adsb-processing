from __future__ import annotations

import json
import threading
from dataclasses import asdict

import networkx as nx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pyproj import Proj, Transformer
from shapely.geometry import LineString
from sqlalchemy import event
from sqlalchemy.engine import Engine

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import Flight
from adsb_processing.flight.database import database_flight_key
from adsb_processing.flight.match_results import FlightMatchResultRecord
from adsb_processing.path_map import (
    MapMatchingError,
    MapMatchingFailure,
    MatchDiagnostics,
    Matcher,
    MatchEvaluation,
    Path,
)
from airport_workbench.flights import (
    CataloguePageOutOfRange,
    FlightFilter,
)
from airport_workbench.flights import (
    FlightWorkbench as DatabaseFlightWorkbench,
)
from airport_workbench.flights.application import create_flight_app
from airport_workbench.graph.editor import EditorSession


class SmallGraph(AirportGraph):
    def __init__(self) -> None:
        graph = nx.MultiGraph()
        graph.add_node("1", pos=(116.0, 40.0))
        graph.add_node("2", pos=(116.001, 40.001))
        graph.add_edge(
            "1",
            "2",
            geometry=LineString([(116.0, 40.0), (116.001, 40.001)]),
        )
        super().__init__(graph, Proj("EPSG:32650"))


_flight_database_factory = None


def _all_keys(workbench: DatabaseFlightWorkbench) -> list[str]:
    return workbench.filtered_keys()["flight_keys"]


def _ensure_test_route(
    postgres,
    graph_id: str,
    movement: str = "departure",
    stand_ref: str = "009",
    runway_ref: str = "01",
    edges_json: str = '[["1","2",0]]',
) -> str:
    from sqlalchemy import text

    from adsb_processing.route_library.models import make_route_id

    rid = make_route_id(graph_id, movement, stand_ref, runway_ref, edges_json)
    with postgres.session(write=True) as session:
        session.execute(
            text(
                """
                INSERT INTO public.route_library (
                    route_id, graph_id, movement, stand_ref, runway_ref,
                    runway_interface_node, edges_json, edge_count, total_length_m, support_count
                ) VALUES (
                    :rid, :gid, :mov, :stand, :rwy, '3', :edges, 2, 100.0, 0
                )
                ON CONFLICT (route_id) DO NOTHING
                """
            ),
            {
                "rid": rid,
                "gid": graph_id,
                "mov": movement,
                "stand": stand_ref,
                "rwy": runway_ref,
                "edges": edges_json,
            },
        )
    return rid


def _seed_match_result(
    workbench: DatabaseFlightWorkbench,
    flight_key: str,
    *,
    status: str = "success",
    failure_type: str | None = None,
    diagnostics: dict | None = None,
    config: dict[str, object] | None = None,
) -> None:
    item = workbench._resolve_item(flight_key)
    assert item is not None
    gid = workbench.match_tasks.graph_id
    rid = (
        _ensure_test_route(
            workbench.flight_database.postgres,
            gid,
            item.movement_type,
            item.stand_position or "009",
            item.runway or "01",
        )
        if status == "success"
        else None
    )
    workbench.flight_database.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=gid,
                movement=item.movement_type,
                flight_id=item.flight_id,
                status=status,
                failure_type=failure_type,
                route_id=rid,
                diagnostics=diagnostics,
                config=config if config is not None else asdict(workbench.match_config),
            )
        ]
    )


_created_workbenches: list[DatabaseFlightWorkbench] = []


@pytest.fixture(autouse=True)
def configure_flight_database_factory(flight_database_factory, monkeypatch, tmp_path):
    monkeypatch.setattr("airport_workbench.flights.match_tasks.DEFAULT_OUTPUT_DIR", tmp_path)
    global _flight_database_factory
    _flight_database_factory = flight_database_factory
    _created_workbenches.clear()
    try:
        yield
    finally:
        for wb in reversed(_created_workbenches):
            wb.close()
        _created_workbenches.clear()
        _flight_database_factory = None


def FlightWorkbench(
    airport_graph,
    flights=(),
    *,
    movement_types=None,
    flight_database=None,
    **kwargs,
):
    database = flight_database or _flight_database_factory(flights, movement_types)
    wb = DatabaseFlightWorkbench(airport_graph, database, **kwargs)
    _created_workbenches.append(wb)
    return wb


def flight(
    identifier: str,
    numbers: tuple[str, str] | None = None,
    *,
    stand: str | None = None,
    runway: str | None = None,
) -> Flight:
    from datetime import datetime, timezone

    from flight_builders import make_flight

    metadata = [{"number": n} for n in numbers] if numbers else None
    return make_flight(
        identifier,
        [(116.0, 40.0), (116.001, 40.001)],
        start_time=datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        step_seconds=60,
        stand=stand,
        runway=runway,
        observation_metadata=metadata,
    )


def flight_with_points(identifier: str, point_count: int) -> Flight:
    from datetime import datetime, timezone

    from flight_builders import make_flight

    lons = np.linspace(116.0, 116.01, point_count)
    lats = np.linspace(40.0, 40.01, point_count)
    return make_flight(
        identifier,
        [(float(lon), float(lat)) for lon, lat in zip(lons, lats)],
        start_time=datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        step_seconds=60,
    )


def test_catalogue_point_filter_is_closed_and_precedes_pagination() -> None:
    workbench = FlightWorkbench(
        SmallGraph(),
        [
            flight_with_points("two", 2),
            flight_with_points("three", 3),
            flight_with_points("four", 4),
        ],
        movement_types=["arrival", "arrival", "departure"],
    )

    first = workbench.catalogue(FlightFilter(min_points=2, max_points=3), page=1, page_size=1)
    second = workbench.catalogue(FlightFilter(min_points=2, max_points=3), page=2, page_size=1)
    exact = workbench.catalogue(FlightFilter(min_points=3, max_points=3))

    assert first["dataset_max_points"] == 4
    assert first["total"] == 2
    assert first["total_pages"] == 2
    assert first["items"][0]["point_count"] == 3
    assert second["items"][0]["point_count"] == 2
    assert [item["flight_id"] for item in exact["items"]] == ["three"]


def test_catalogue_empty_result_and_dataset_maximum_are_stable() -> None:
    workbench = FlightWorkbench(
        SmallGraph(), [flight_with_points("short", 2), flight_with_points("long", 5)]
    )

    empty = workbench.catalogue(FlightFilter(query="missing"))
    filtered = workbench.catalogue(FlightFilter(max_points=2))

    assert empty["items"] == []
    assert empty["page"] == 0
    assert empty["total_pages"] == 0
    assert empty["dataset_max_points"] == 5
    assert filtered["dataset_max_points"] == 5


def test_catalogue_combines_search_movement_status_and_point_range() -> None:
    workbench = FlightWorkbench(
        SmallGraph(),
        [flight_with_points("target-arrival", 3), flight_with_points("target-departure", 3)],
        movement_types=["arrival", "departure"],
    )
    arrival_key = database_flight_key("arrival", "target-arrival")
    _seed_match_result(workbench, arrival_key, status="success")

    result = workbench.catalogue(
        FlightFilter(
            query="target",
            movement_type="arrival",
            status="success",
            min_points=3,
            max_points=3,
        )
    )

    assert [item["flight_id"] for item in result["items"]] == ["target-arrival"]


def test_filtered_key_selection_covers_all_pages_and_is_fixed() -> None:
    workbench = FlightWorkbench(
        SmallGraph(),
        [flight_with_points(f"arrival-{index}", 3) for index in range(25)],
        movement_types=["arrival"] * 25,
    )

    selected = workbench.filtered_keys(
        FlightFilter(query="arrival", movement_type="arrival", min_points=3, max_points=3)
    )

    assert selected["count"] == 25
    assert len(selected["flight_keys"]) == 25
    _seed_match_result(workbench, selected["flight_keys"][0], status="success")
    assert len(selected["flight_keys"]) == 25


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"min_points": -1}, "min_points"),
        ({"max_points": -1}, "max_points"),
        ({"min_points": 4, "max_points": 3}, "greater"),
    ],
)
@pytest.mark.parametrize("operation", ["catalogue", "filtered_keys"])
def test_flight_filters_share_point_range_validation(
    kwargs: dict, message: str, operation: str
) -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("five", 5)])

    with pytest.raises(ValueError, match=message):
        getattr(workbench, operation)(FlightFilter(**kwargs))

    # A stale or larger max_points above current dataset_max_points stays valid.
    assert workbench.catalogue(FlightFilter(max_points=6))["total"] == 1


def test_catalogue_rejects_page_beyond_filtered_last_page() -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("two", 2)])

    with pytest.raises(CataloguePageOutOfRange) as error:
        workbench.catalogue(page=2)

    assert error.value.total_pages == 1


def test_batch_submission_is_not_limited_by_map_capacity_and_conflicts_are_explicit() -> None:
    flights = [flight(str(index)) for index in range(5)]
    flights.append(flight("5", ("CCA1", "CCA2")))
    workbench = FlightWorkbench(SmallGraph(), flights)
    try:
        keys = _all_keys(workbench)

        submitted = workbench.submit(keys)
        assert submitted["queued_count"] == 6

        detail = workbench.detail(keys[-1])
        assert detail["fields"]["number"] is None
        assert detail["inconsistent_fields"] == {}
    finally:
        workbench.close()


def test_partial_match_failure_keeps_other_success(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMatcher(Matcher):
        def evaluate(self, item: Flight) -> MatchEvaluation:
            if item.flight_id == "bad":
                raise MapMatchingError(MapMatchingFailure.NO_CANDIDATES, "no candidate")
            return MatchEvaluation(
                Path(self.airport_graph, [("1", "2", 0)]), MatchDiagnostics("no_path"), None
            )

    monkeypatch.setattr("adsb_processing.match_pipeline.runner.Matcher", FakeMatcher)
    workbench = FlightWorkbench(
        SmallGraph(), [flight("good", stand="009", runway="01"), flight("bad")]
    )
    keys = _all_keys(workbench)
    key_by_id = {
        row["flight_id"]: row["flight_key"] for row in workbench.catalogue()["items"]
    }
    workbench.submit(keys)
    workbench.match_tasks.executor.shutdown(wait=True)

    assert workbench.detail(key_by_id["good"])["match"]["status"] == "success"
    failed = workbench.detail(key_by_id["bad"])["match"]
    assert failed["status"] == "failed"
    assert failed["error"] == "no candidate"
    status = workbench.task_status()
    progress = status["progress"]
    assert (progress["total"], progress["success"], progress["failed"]) == (2, 1, 1)
    assert progress["complete"] is True
    assert progress["error"] is None
    assert "tasks" not in status


def test_batch_rejects_unknown_atomically_and_reports_skip_reasons() -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight("one"), flight("two")])
    first, second = _all_keys(workbench)

    with pytest.raises(KeyError, match="flight_key"):
        workbench.submit([first, "missing", second])
    assert all(
        workbench.detail(key)["match"]["status"] == "unmatched"
        for key in (first, second)
    )

    with workbench.lock:
        workbench.match_tasks.active_keys = frozenset({first})
    _seed_match_result(workbench, second, status="success")
    result = workbench.submit([first, second])

    assert result["queued_count"] == 0
    assert result["skipped"] == [
        {"flight_key": first, "reason": "already_running"},
        {"flight_key": second, "reason": "current_success"},
    ]


def test_resume_and_workbench_reuse_have_distinct_policies():
    wb = FlightWorkbench(SmallGraph(), [flight(name) for name in ("ok", "old", "bad")])
    try:
        keys = {key.split(":")[1]: key for key in _all_keys(wb)}
        _seed_match_result(wb, keys["ok"])
        _seed_match_result(wb, keys["old"], config={"candidate_radius": 1.0})
        _seed_match_result(wb, keys["bad"], status="failed")
        repository = wb.flight_database.match_results
        graph = wb.match_tasks.graph_id
        movement = keys["ok"].split(":")[0]
        assert repository.existing_flight_ids(graph, movement) == set(keys)
        assert repository.existing_flight_ids("other", movement) == set()
        config = asdict(wb.match_config)
        assert repository.existing_flight_ids(graph, movement, config) == {"ok", "bad"}
        for override in ({"routing_mode": "legacy"}, {"routing_rule_version": -1}):
            assert not repository.existing_flight_ids(graph, movement, config | override)
            assert not repository.current_success_keys(
                graph, list(keys.values()), config | override
            )
        assert repository.current_success_keys(
            graph, list(keys.values()), asdict(wb.match_config)
        ) == {keys["ok"]}
        assert wb.submit([keys["ok"]])["queued_count"] == 0
        assert wb.submit([keys["ok"]], force=True)["queued_count"] == 1
    finally:
        wb.close()


def test_observation_detail_loads_all_points_and_can_expand_fields() -> None:
    item = flight_with_points("many", 205)
    for obs in item.observations:
        obs.metadata["source_month"] = "2024-06"
    workbench = FlightWorkbench(SmallGraph(), [item])
    key = _all_keys(workbench)[0]

    detail = workbench.detail(key)
    expanded = workbench.detail(key, all_fields=True)

    assert len(detail["observations"]) == 205
    assert detail["observations"][-1]["record_index"] == 205
    assert "source_month" not in detail["observation_columns"]
    assert len(expanded["observations"]) == 205
    assert "source_month" in expanded["observation_columns"]


def test_real_path_and_nan_fields_serialize_through_all_endpoints(monkeypatch) -> None:
    from threading import Event
    from time import sleep

    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    a, b = to_wgs84.transform(450_000.0, 4_428_000.0), to_wgs84.transform(450_010.0, 4_428_000.0)
    graph = nx.MultiGraph()
    graph.add_node("1", pos=a)
    graph.add_node("2", pos=b)
    graph.add_edge("1", "2", key=0, geometry=LineString([a, b]))
    airport_graph = AirportGraph(graph, projection)
    from datetime import datetime, timezone

    from flight_builders import make_flight

    item = make_flight(
        "real",
        [a, b],
        start_time=datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        step_seconds=60,
        number="CCA123",
        stand="009",
        runway="01",
        observation_metadata=[{"altitude": np.nan}, {"altitude": np.nan}],
    )
    key = database_flight_key("departure", item.flight_id)
    store = _flight_database_factory([item], ["departure"])
    matched = Event()

    class FakeMatcher(Matcher):
        def evaluate(self, _flight):
            matched.set()
            return MatchEvaluation(
                Path(self.airport_graph, [("1", "2", 0)]), MatchDiagnostics("no_path"), None
            )

    monkeypatch.setattr("adsb_processing.match_pipeline.runner.Matcher", FakeMatcher)
    app = create_flight_app(airport_graph, flight_database=store)

    with TestClient(app) as client:
        statuses = client.get("/api/matches").json()
        client.post("/api/matches", json={"flight_keys": [key]}).raise_for_status()
        assert matched.wait(5)
        for _ in range(100):
            catalogue = client.get("/api/flights").json()
            if catalogue["items"][0]["match"]["status"] == "success":
                break
            sleep(0.01)
        store.issues.add([("departure", item.flight_id, "review", catalogue["graph_id"])])
        detail = client.get(f"/api/flights/{key}").json()
        surface = client.get(f"/api/flights/{key}/surface")
        assert surface.status_code == 200
        assert surface.json()["graph_id"] == catalogue["graph_id"]
        assert surface.json()["timing"] is None and surface.json()["candidate"] is None
        geometry = client.get(f"/api/flights/{key}/geometry").json()
        compact = client.post("/api/flights/geometry-batch", json={"flight_keys": [key]}).json()
        client.post("/api/matches", json={"flight_keys": [key]}).raise_for_status()
        status = client.get("/api/matches").json()
        assert "tasks" not in status


    assert catalogue["items"][0]["flight_number"] == "CCA123"
    assert geometry["flight_number"] == "CCA123"
    assert compact["items"][0]["flight_number"] == "CCA123"
    assert catalogue["items"][0]["match"]["status"] == "success"
    assert detail["summary"]["is_issue"] is True
    assert detail["summary"]["issue_reason"] == "review"
    assert detail["observations"][0]["altitude"] is None
    assert geometry["path"]["features"]
    assert geometry["flight"]["features"][1]["properties"]["altitude"] is None
    assert statuses["progress"]["complete"] is True
    assert geometry["match"]["has_path"] is True
    json.dumps([catalogue, detail, geometry, statuses], allow_nan=False)


def test_postgres_workbench_reads_full_catalogue_and_filters_in_beijing():
    from datetime import date

    import psycopg

    from adsb_processing.flight.catalogue import BEIJING
    from adsb_processing.flight.database import FlightDatabase, database_flight_key
    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = dsn.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(pg_dsn) as connection:
        with connection.cursor() as cur:
            for movement in ("arrival", "departure"):
                pk = cur.execute(
                    """
                    INSERT INTO public.flights (
                        movement, flight_id, number,
                        start_time, end_time, point_count, source_month
                    ) VALUES (
                        %s, 'same', 'CA1',
                        TIMESTAMPTZ '2024-06-15 00:05:00+08',
                        TIMESTAMPTZ '2024-06-15 00:06:00+08',
                        2, '2024-06'
                    ) RETURNING flight_pk
                    """,
                    (movement,),
                ).fetchone()[0]
                cur.execute(
                    """
                    INSERT INTO public.adsb_observations (
                        flight_pk, ts, rk, longitude, latitude, source_month
                    ) VALUES
                        (%s, TIMESTAMPTZ '2024-06-15 00:05:00+08', 0, 116.0, 40.0, '2024-06'),
                        (%s, TIMESTAMPTZ '2024-06-15 00:06:00+08', 1024, 116.1, 40.0, '2024-06')
                    """,
                    (pk, pk),
                )
        connection.commit()

    store = FlightDatabase(dsn)
    try:
        workbench = FlightWorkbench(
            SmallGraph(),
            flight_database=store,
            display_timezone=BEIJING,
        )
        arrival = database_flight_key("arrival", "same")
        departure = database_flight_key("departure", "same")
        criteria = {"start_date": date(2024, 6, 15), "end_date": date(2024, 6, 15), "stands": [""]}
        filters = FlightFilter(**criteria)
        paged = {
            row["flight_key"]
            for page in (1, 2)
            for row in workbench.catalogue(filters, page=page, page_size=1)["items"]
        }
        assert paged == set(workbench.filtered_keys(filters)["flight_keys"]) == {arrival, departure}
        assert workbench.catalogue(FlightFilter(end_date=date(2024, 6, 14)))["total"] == 0
        assert (
            workbench.catalogue(FlightFilter(movement_type="arrival"))["items"][0]["flight_key"]
            == arrival
        )
        detail = workbench.detail(arrival)
        assert detail["summary"]["start_time"] == "2024-06-15T00:05:00+08:00"
        assert detail["observations"][1]["timestamp"] == "2024-06-14T16:06:00+00:00"
        assert detail["observations"][1]["record_index"] == 2
        assert detail["observation_total"] == 2
        assert len(workbench.geometry(arrival)["flight"]["features"]) == 3

        workbench.update_stand(arrival, "009")
        assert workbench.filtered_keys(FlightFilter(**criteria))["flight_keys"] == [departure]
        assert workbench.detail(arrival)["fields"]["stand"] == "009"
        assert workbench.detail(departure)["fields"]["stand"] is None
        assert [flight.point_count for flight in store.observations.iterate("arrival", None)] == [2]
        assert list(store.observations.iterate("arrival", 0)) == []

        with psycopg.connect(pg_dsn) as db:
            assert db.execute(
                "SELECT stand FROM public.flights "
                "WHERE movement = 'arrival' AND flight_id = 'same'"
            ).fetchall() == [("009",)]
        restarted = FlightWorkbench(SmallGraph(), flight_database=store)
        assert restarted.detail(arrival)["fields"]["stand"] == "009"

        graph = SmallGraph().graph
        graph.add_node("2", pos=(116.001, 40.001))
        graph.add_edge("1", "2", geometry=LineString([(116.0, 40.0), (116.001, 40.001)]))
        editor = EditorSession(AirportGraph(graph, Proj("EPSG:32650")))
        with TestClient(create_flight_app(editor.airport_graph, flight_database=store)) as client:
            response = client.patch(f"/api/flights/{arrival}/stand", json={"stand_position": None})
            assert response.status_code == 204
            assert client.get("/api/flight-selection", params={"stands": ""}).json()["count"] == 2
            assert (
                client.get(f"/api/flights/{arrival}").json()["fields"]["stand"] is None
            )
    finally:
        store.close()


def test_legacy_decode_is_unmatched_until_standard_match():
    wb = FlightWorkbench(SmallGraph(), [flight_with_points("legacy", 3)])
    try:
        key, = _all_keys(wb)
        _seed_match_result(wb, key, config={"trajectory_only": True})
        assert wb.filtered_keys(FlightFilter(status="success"))["count"] == 0
        page = wb.catalogue(FlightFilter(status="unmatched"))
        assert page["items"][0]["match"]["status"] == "unmatched"
        assert wb.geometry(key)["match"]["status"] == "unmatched"
        assert wb.od.preview([key])[0].match_updated_at is None
    finally:
        wb.close()


def test_failed_match_and_backfill_http_round_trip():
    import time

    from fastapi import FastAPI
    from test_path_map import make_flight, straight_od_graph

    from adsb_processing.path_map import MatchConfig
    from airport_workbench.flights.router import build_flights_router

    graph, transform = straight_od_graph()
    item = make_flight(transform, [(450_003, 4_428_000), (450_015, 4_428_000)])
    item.stand = "wrong"
    item.runway = "99"
    wb = FlightWorkbench(
        graph, [item], movement_types=["departure"],
        match_config=MatchConfig(candidate_radius=2), match_workers=1,
    )
    key = _all_keys(wb)[0]
    app = FastAPI()
    app.include_router(build_flights_router(wb))
    keys = {"flight_keys": [key]}
    try:
        with TestClient(app) as client:
            response = client.post("/api/matches", json={**keys, "trajectory_only": True})
            assert response.status_code == 422
            response = client.post("/api/matches", json=keys)
            assert response.json()["queued_count"] == 1
            for _ in range(100):
                if client.get("/api/matches").json()["progress"]["complete"]:
                    break
                time.sleep(0.02)
            geometry = client.get(f"/api/flights/{key}/geometry").json()
            assert geometry["match"]["status"] == "failed"
            assert not geometry["match"]["has_path"]
            assert wb.filtered_keys(FlightFilter(status="failed"))["flight_keys"] == [key]
            url = "/api/od-backfill"
            snapshot, = client.post(url + "/preview", json=keys).json()
            assert snapshot["match_updated_at"].replace("Z", "+00:00") == (
                geometry["match"]["updated_at"]
            )
            assert snapshot["stand"] == "wrong"
            assert snapshot["decoded_stand"] == "009"
            assert snapshot["decoded_runway"] is None
            repo = wb.flight_database.match_results
            record = repo.get_by_keys(wb.match_tasks.graph_id, [key])[key]
            assert record.diagnostics
            assert record.diagnostics["decoded_od"] == {
                "stand": "009", "runway": None, "runways": ["01", "19"]
            }
            assert "stand" not in record.diagnostics and "runways" not in record.diagnostics
            target = {"flight_key": key, "token": snapshot["token"]}
            request = {"field": "stand", "targets": [target]}
            assert client.post(url, json=request).json() == {
                "updated": 1,
                "preserved": 0,
                "invalidated": 1,
                "skipped": 0,
                "invalidated_keys": [key],
            }
            assert client.post(url, json=request).json() == {
                "updated": 0,
                "preserved": 0,
                "invalidated": 0,
                "skipped": 1,
                "invalidated_keys": [],
            }
            fresh, = client.post(url + "/preview", json=keys).json()
            assert fresh["stand"] == "009" and fresh["runway"] == "99"
            assert fresh["match_updated_at"] is None
            assert wb.filtered_keys(FlightFilter(status="unmatched"))["flight_keys"] == [key]
            assert "F1" not in repo.existing_flight_ids(wb.match_tasks.graph_id, "departure")
            rematch = client.post("/api/matches", json=keys).json()
            assert rematch["queued_count"] == 1
            wb.match_tasks.executor.shutdown(wait=True)
            assert client.get(f"/api/flights/{key}/geometry").json()["path"] is None
    finally:
        wb.close()


def test_backfill_uses_each_trajectory_and_preserves_matches():
    from sqlalchemy import text
    from test_runway_editing import _runway_graph

    keys = ["departure:D", "arrival:A", "arrival:B", "arrival:C"]
    wb = FlightWorkbench(
        _runway_graph(), [flight_with_points(k[-1], 3) for k in keys],
        movement_types=["departure", "arrival", "arrival", "arrival"],
    )
    graph = wb.match_tasks.graph_id
    try:
        with wb.flight_database.postgres.session(write=True) as session:
            session.execute(
                text(
                    "UPDATE public.flights SET stand = CASE flight_id "
                    "WHEN 'D' THEN NULL WHEN 'B' THEN NULL ELSE 'wrong' END, "
                    "runway = CASE flight_id WHEN 'D' THEN '01' WHEN 'B' THEN '01' ELSE '19' END"
                )
            )
        repo = wb.flight_database.match_results
        pg = wb.flight_database.postgres
        r_d = _ensure_test_route(pg, graph, "departure", "009", "01/19")
        r_a = _ensure_test_route(pg, graph, "arrival", "009", "01")
        r_b = _ensure_test_route(pg, graph, "arrival", "009", "01/19")
        repo.upsert_many([
            # D: phase-1 accepted + trajectory + missing stand -> preserved after stand backfill
            FlightMatchResultRecord(
                graph_id=graph, movement="departure", flight_id="D", status="success",
                stand_ref="009", runway_ref="01/19", route_id=r_d,
                coverage_ratio=0.42,
                diagnostics={
                    "phase1_result": "accepted",
                    "stage": "trajectory",
                    "decoded_od": {"stand": "009", "runway": "01", "runways": ["01", "19"]},
                },
            ),
            # A: phase-2 od_bounded + label_conflict -> invalidated after backfill
            FlightMatchResultRecord(
                graph_id=graph, movement="arrival", flight_id="A", status="success",
                stand_ref="009", runway_ref="01", route_id=r_a,
                coverage_ratio=0.42,
                diagnostics={
                    "phase1_result": "label_conflict",
                    "stage": "od_bounded",
                    "decoded_od": {"stand": "009", "runway": "01", "runways": ["01"]},
                },
            ),
            # B: phase-1 accepted + trajectory + bidirectional runway_ref="01/19" ->
            # missing stand backfilled, decoded_runway is None -> preserved
            FlightMatchResultRecord(
                graph_id=graph, movement="arrival", flight_id="B", status="success",
                stand_ref="009", runway_ref="01/19", route_id=r_b,
                coverage_ratio=0.42,
                diagnostics={
                    "phase1_result": "accepted",
                    "stage": "trajectory",
                    "decoded_od": {"stand": "009", "runway": None, "runways": ["01", "19"]},
                },
            ),
            # C: no decoded_od -> use both final path endpoints and invalidate
            FlightMatchResultRecord(
                graph_id=graph, movement="arrival", flight_id="C", status="success",
                stand_ref="009", runway_ref="01", route_id=r_a,
                coverage_ratio=0.42,
                diagnostics={"phase1_result": "label_conflict", "stage": "od_bounded"},
            ),
        ])
        before = repo.get_by_keys(graph, keys)
        snapshots = {s.flight_key: s for s in wb.od.preview(keys)}
        assert snapshots[keys[0]].preserves_match is True
        assert snapshots[keys[1]].preserves_match is False
        assert snapshots[keys[2]].preserves_match is True
        assert snapshots[keys[2]].decoded_runway is None
        assert snapshots[keys[3]].decoded_stand == "009"
        assert snapshots[keys[3]].decoded_runway == "01"
        tokens = {k: s.token for k, s in snapshots.items()}
        wb.match_tasks.active_keys = frozenset([keys[0]])
        first = wb.backfill(tokens, "both")
        assert (first.updated, first.preserved, first.invalidated) == (3, 1, 2)
        wb.match_tasks.active_keys = frozenset()
        second = wb.backfill(tokens, "stand")
        assert (second.updated, second.preserved, second.invalidated) == (1, 1, 0)
        third = wb.backfill(tokens, "both")
        assert (third.updated, third.preserved, third.invalidated) == (0, 0, 0)
        after = repo.get_by_keys(graph, keys)
        assert keys[1] not in after  # A invalidated
        assert after[keys[0]].edges_json == before[keys[0]].edges_json  # D preserved
        assert after[keys[2]].edges_json == before[keys[2]].edges_json  # B preserved
        assert keys[3] not in after  # C invalidated
        with wb.flight_database.postgres.session() as session:
            rows = session.execute(text(
                "SELECT flight_id,stand,runway FROM public.flights "
                "ORDER BY flight_id"
            )).all()
        assert rows == [("A", "009", "01"), ("B", "009", "01"),
                        ("C", "009", "01"), ("D", "009", "01")]
    finally:
        wb.close()


def test_label_conflict_filter_counts_and_selects_before_pagination():
    ids = ["stand", "runway", "both", "none"]
    workbench = FlightWorkbench(
        SmallGraph(), [flight_with_points(i, 3) for i in ids], movement_types=["departure"] * 4
    )
    try:
        for item in workbench.catalogue()["items"]:
            kind = item["flight_id"]
            conflicts = {"both": ["stand", "runway"], "none": []}.get(kind, [kind])
            diagnostics = {
                "phase1_result": "label_conflict" if conflicts else "accepted",
                "stage": "od_bounded" if conflicts else "trajectory",
                "conflicts": conflicts, "movement": "departure", "stand": "010",
                "reported_stand": "009", "runways": ["09", "27"], "reported_runway": "18",
            }
            _seed_match_result(workbench, item["flight_key"], diagnostics=diagnostics)

        for kind, expected in [
            ("any", {"stand", "runway", "both"}), ("stand", {"stand", "both"}),
            ("runway", {"runway", "both"}), ("both", {"both"}),
        ]:
            filters = FlightFilter(conflict_type=kind, status="success")
            page = workbench.catalogue(filters, page_size=1)
            assert page["total"] == len(expected)
            assert len(page["items"]) == 1
            item = page["items"][0]
            detail = workbench.detail(item["flight_key"])
            geometry = workbench.geometry(item["flight_key"])
            compact = workbench.geometries_batch([item["flight_key"]])["items"][0]
            assert item["match"] == detail["match"] == geometry["match"] == compact["match"]
            assert item["match"]["diagnostics"]["decoded_od"]["stand"] == "010"
            assert workbench.od.preview([item["flight_key"]])[0].decoded_stand is None
            selected = workbench.filtered_keys(filters)
            assert set(selected["flight_keys"]) == {
                database_flight_key("departure", i) for i in expected
            }
        failed = FlightFilter(conflict_type="any", status="failed")
        assert workbench.filtered_keys(failed)["count"] == 0
    finally:
        workbench.close()


def test_od_filters_preserve_legacy_whitespace_and_conflicts(flight_database_factory):
    from sqlalchemy import text

    from adsb_processing.flight.catalogue import FlightQuery

    store = flight_database_factory([flight(k) for k in ("A", "B", "C", "D")])
    with store.postgres.session(write=True) as session:
        session.execute(text("""
            UPDATE flights SET
              runway = CASE flight_id WHEN 'A' THEN ' 01 ' WHEN 'B' THEN ' ' ELSE NULL END,
              stand = CASE flight_id WHEN 'A' THEN '009' WHEN 'B' THEN '' ELSE NULL END,
              conflict_fields = CASE WHEN flight_id = 'D'
                THEN jsonb_build_object('stand', true, 'runway', true) ELSE '{}'::jsonb END
        """))

    def ids(**kwargs):
        return store.catalogue.query_flight_keys(FlightQuery(**kwargs))

    assert ids(stands=("009", "")) == ["departure:A", "departure:B", "departure:C"]
    assert ids(runways=("01",)) == ["departure:A"]
    assert ids(runways=("",)) == ["departure:B", "departure:C"]
    assert ids(od_field="stand") == ids(od_field="runway") == [
        "departure:B", "departure:C", "departure:D"
    ]


def test_catalogue_and_selection_filter_by_multiple_runways_and_empty_runway() -> None:
    dep_01 = flight_with_points("dep-01", 3)
    dep_01.runway = "01"
    arr_36r = flight_with_points("arr-36r", 3)
    arr_36r.runway = "36R"
    dep_empty = flight_with_points("dep-empty", 3)

    workbench = FlightWorkbench(
        SmallGraph(),
        [dep_01, arr_36r, dep_empty],
        movement_types=["departure", "arrival", "departure"],
    )
    try:
        full = workbench.catalogue()
        assert full["runway_options"] == ["01", "36R"]
        assert {item["flight_id"]: item["runway"] for item in full["items"]} == {
            "dep-01": "01",
            "arr-36r": "36R",
            "dep-empty": None,
        }

        multi = workbench.catalogue(FlightFilter(runways=("01", "36R")))
        assert [item["flight_id"] for item in multi["items"]] == ["arr-36r", "dep-01"]
        assert multi["total"] == 2

        empty_only = workbench.catalogue(FlightFilter(runways=("",)))
        assert [item["flight_id"] for item in empty_only["items"]] == ["dep-empty"]

        selected = workbench.filtered_keys(FlightFilter(runways=("01", "")))
        assert selected["count"] == 2
    finally:
        workbench.close()


def test_invalid_stand_filter_and_batch_stand_update_endpoint(monkeypatch) -> None:
    graph = SmallGraph().graph
    graph.add_node("2", pos=(116.001, 40.001))
    graph.add_node("3", pos=(116.002, 40.002))
    graph.add_edge(
        "1", "2", aeroway="parking_position", ref="201A",
        geometry=LineString([(116.0, 40.0), (116.001, 40.001)]),
    )
    graph.add_edge(
        "2", "3", aeroway="parking_position", ref="202B",
        geometry=LineString([(116.001, 40.001), (116.002, 40.002)]),
    )
    airport_graph = AirportGraph(graph, Proj("EPSG:32650"))

    valid_dep = flight_with_points("valid-dep", 3)
    for obs in valid_dep.observations:
        obs.metadata["dep_stand_position"] = "201A"
    old_dep = flight_with_points("old-dep", 3)
    for obs in old_dep.observations:
        obs.metadata["dep_stand_position"] = "OLD99"
    empty_arr = flight_with_points("empty-arr", 3)

    workbench = FlightWorkbench(
        airport_graph,
        [valid_dep, old_dep, empty_arr],
        movement_types=["departure", "departure", "arrival"],
    )
    try:
        full = workbench.catalogue()
        assert full["graph_stand_options"] == ["201A", "202B"]
        assert set(full["stand_options"]) == {"201A", "OLD99"}

        invalid = workbench.catalogue(FlightFilter(invalid_stand_only=True))
        assert {item["flight_id"] for item in invalid["items"]} == {"old-dep"}
        assert workbench.filtered_keys(FlightFilter(invalid_stand_only=True))["count"] == 1

        old_key = database_flight_key("departure", "old-dep")
        empty_key = database_flight_key("arrival", "empty-arr")

        editor = EditorSession(airport_graph)
        with TestClient(
            create_flight_app(editor.airport_graph, flight_database=workbench.flight_database)
        ) as client:
            invalid_resp = client.get("/api/flights", params={"invalid_stand_only": "true"})
            assert invalid_resp.status_code == 200
            assert invalid_resp.json()["graph_stand_options"] == ["201A", "202B"]
            assert invalid_resp.json()["total"] == 1

            missing_stand_field_resp = client.patch(
                "/api/flights/stands/batch",
                json={"flight_keys": [old_key]},
            )
            assert missing_stand_field_resp.status_code == 422
            unchanged_fields = client.get(f"/api/flights/{old_key}").json()["fields"]
            assert unchanged_fields["stand"] == "OLD99"

            missing_resp = client.patch(
                "/api/flights/stands/batch",
                json={"flight_keys": [old_key, "missing-key"], "stand_position": "202B"},
            )
            assert missing_resp.status_code == 404

            ok_resp = client.patch(
                "/api/flights/stands/batch",
                json={"flight_keys": [old_key, empty_key], "stand_position": "202B"},
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["updated"] == 2
            assert set(ok_resp.json()["invalidated_keys"]) == {old_key, empty_key}

            after_invalid = client.get("/api/flights", params={"invalid_stand_only": "true"})
            assert after_invalid.status_code == 200
            assert after_invalid.json()["total"] == 0
            old_fields = client.get(f"/api/flights/{old_key}").json()["fields"]
            empty_fields = client.get(f"/api/flights/{empty_key}").json()["fields"]
            assert old_fields["stand"] == "202B"
            assert empty_fields["stand"] == "202B"

            clear_resp = client.patch(
                "/api/flights/stands/batch",
                json={"flight_keys": [empty_key], "stand_position": None},
            )
            assert clear_resp.status_code == 200
            assert clear_resp.json() == {"updated": 1, "invalidated_keys": [empty_key]}
            cleared_fields = client.get(f"/api/flights/{empty_key}").json()["fields"]
            assert cleared_fields["stand"] is None

        from airport_workbench.shared.errors import ActiveMatchConflict

        monkeypatch.setattr(workbench.match_tasks, "is_active", lambda key: key == old_key)
        with pytest.raises(ActiveMatchConflict):
            workbench.update_stands_batch([old_key, empty_key], "201A")
    finally:
        workbench.close()


@pytest.mark.parametrize("fail_write", [False, True])
def test_task_stays_active_until_writer_drains_and_can_retry(monkeypatch, fail_write, tmp_path):
    from threading import Event

    from adsb_processing.path_map import Matcher

    graph = SmallGraph()
    monkeypatch.setattr(
        Matcher, "evaluate",
        lambda _self, _flight: MatchEvaluation(
            Path(graph, [("1", "2", 0)]), MatchDiagnostics("accepted"), None
        ),
    )
    workbench = FlightWorkbench(
        graph, [flight("persist", stand="009", runway="01")], match_workers=1
    )
    tasks = workbench.match_tasks
    key = _all_keys(workbench)[0]
    from adsb_processing.match_pipeline import MatchResultWriter

    entered, release = Event(), Event()
    original_write_batch = MatchResultWriter.write_batch

    def blocked_write_batch(self, items):
        entered.set()
        assert release.wait(5)
        if fail_write:
            raise RuntimeError("pg write failed")
        return original_write_batch(self, items)

    monkeypatch.setattr(MatchResultWriter, "write_batch", blocked_write_batch)
    try:
        task = tasks.submit([key])
        assert entered.wait(5)
        assert not list(tmp_path.rglob("summary.json"))
        progress = tasks.task_status()["progress"]
        assert progress["success"] == 1
        assert progress["complete"] is False
        assert tasks.active_keys == frozenset({key})
        assert workbench.catalogue()["items"][0]["match"]["status"] == "unmatched"
        assert tasks.submit([key], force=True)["skipped"][0]["reason"] == "already_running"
        from airport_workbench.shared.errors import ActiveMatchConflict
        with pytest.raises(ActiveMatchConflict):
            workbench.update_stand(key, "301")
        release.set()
        # Queue a barrier without replacing or shutting down the production executor.
        tasks.executor.submit(lambda: None).result(timeout=5)
        progress = tasks.task_status()["progress"]
        assert progress["complete"] is True
        assert not tasks.active_keys
        summary, = (tmp_path / "workbench").glob("*/summary.json")
        report = json.loads(summary.read_text(encoding="utf-8"))
        assert report["task_id"] == task["task_id"]
        assert report["source"] == "workbench"
        assert report["status"] == ("failed" if fail_write else "completed")
        assert report["total_flights"] == report["matched_flights"] == 1
        assert report["performance"]["read_batches"] == 1
        assert report["performance"]["written_flights"] == int(not fail_write)
        assert report["performance"]["write_batches"] == int(not fail_write)
        assert report["read_batch_size"] == report["write_batch_size"] == 1000
        assert report["performance"]["write_seconds"] > 0
        assert report["performance"]["read_seconds"] > 0
        if fail_write:
            assert "pg write failed" in progress["error"]
            assert workbench.detail(key)["match"]["status"] == "unmatched"
            monkeypatch.setattr(MatchResultWriter, "write_batch", original_write_batch)
            tasks.submit([key])
            tasks.executor.submit(lambda: None).result(timeout=5)
            assert tasks.task_status()["progress"]["error"] is None
        else:
            assert progress["error"] is None
        assert workbench.detail(key)["match"]["status"] == "success"
        assert "tasks" not in tasks.task_status()
    finally:
        release.set()
        workbench.close()


def test_close_cancels_remaining_inputs_and_drains_completed_writes(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from adsb_processing.path_map import Matcher

    graph = SmallGraph()
    entered, release, closing = Event(), Event(), Event()
    calls = []

    def match(_self, item):
        calls.append(item.flight_id)
        entered.set()
        assert release.wait(5)
        return MatchEvaluation(Path(graph, [("1", "2", 0)]), MatchDiagnostics("accepted"), None)

    monkeypatch.setattr(Matcher, "evaluate", match)
    workbench = FlightWorkbench(
        graph,
        [flight("a", stand="009", runway="01"), flight("b", stand="009", runway="01")],
        match_workers=1,
    )
    tasks = workbench.match_tasks
    keys = _all_keys(workbench)
    tasks.submit(keys)
    shutdown = tasks.executor.shutdown

    def observe_shutdown(**kwargs):
        closing.set()
        shutdown(**kwargs)

    monkeypatch.setattr(tasks.executor, "shutdown", observe_shutdown)
    with ThreadPoolExecutor() as pool:
        try:
            assert entered.wait(5)
            stopped = pool.submit(tasks.close)
            assert closing.wait(5)
            assert not stopped.done()
            with pytest.raises(ValueError, match="正在关闭"):
                tasks.submit(keys)
        finally:
            release.set()
        stopped.result(timeout=5)
    assert calls == ["a"]
    summary, = tmp_path.rglob("summary.json")
    report = json.loads(summary.read_text(encoding="utf-8"))
    assert report["status"] == "cancelled"
    assert report["queued_flights"] == 2
    assert report["total_flights"] == report["performance"]["written_flights"] == 1
    assert not tasks.active_keys
    progress = tasks.task_status()["progress"]
    assert progress["complete"] is True
    assert progress["error"] == "工作台已关闭"
    assert progress["success"] == 1
    assert progress["failed"] == 1
    assert workbench.detail(keys[0])["match"]["status"] == "success"
    assert workbench.detail(keys[1])["match"]["status"] == "unmatched"


def test_batch_loading_is_read_only_and_load_failure_settles_task(monkeypatch):
    from adsb_processing.path_map import Matcher

    graph = SmallGraph()
    workbench = FlightWorkbench(graph, [flight("a")], match_workers=1)
    tasks = workbench.match_tasks
    key = _all_keys(workbench)[0]
    loader = tasks.load_flights_batch
    read_threads = []

    def load(keys):
        assert not workbench.lock._is_owned()
        read_threads.append(threading.current_thread().name)
        return loader(keys)

    monkeypatch.setattr(tasks, "load_flights_batch", load)
    monkeypatch.setattr(
        Matcher,
        "evaluate",
        lambda _self, _flight: MatchEvaluation(Path(graph, []), MatchDiagnostics("no_path"), None),
    )
    try:
        tasks.submit([key])
        tasks.executor.submit(lambda: None).result(timeout=5)
        assert read_threads == ["match-pipeline-prefetch"]
        assert tasks.task_status()["progress"]["complete"] is True

        def fail_load(_keys):
            raise RuntimeError("batch load failed")

        monkeypatch.setattr(tasks, "load_flights_batch", fail_load)
        tasks.submit([key], force=True)
        tasks.executor.submit(lambda: None).result(timeout=5)
        progress = tasks.task_status()["progress"]
        assert progress["total"] == 1
        assert progress["success"] == 0
        assert progress["failed"] == 1
        assert progress["complete"] is True
        assert "batch load failed" in progress["error"]
        assert not tasks.active_keys
    finally:
        workbench.close()


@pytest.mark.parametrize("criteria", [
    {"status": "success", "failure_type": "missing_od"},
    {"status": "failed", "route_library_status": "rejected"},
    {"status": "unmatched", "route_library_status": "not_rejected"},
    {"failure_type": "missing_od", "route_library_status": "unimported"},
    {"status": "unmatched", "route_id": "R1"},
    {"failure_type": "missing_od", "route_id": "R1"},
    {"status": "unmatched", "conflict_type": "any"},
    {"status": "unmatched", "decoded_od_type": "stand"},
    {"status": "unmatched", "decoded_od_type": "none"},
])
def test_contradictory_flight_filters_are_rejected(criteria):
    with pytest.raises(ValueError):
        FlightFilter(**criteria).validate(100)


@pytest.mark.parametrize("criteria", [
    {"status": "failed", "failure_type": "missing_od"},
    {"failure_type": "missing_od"},
    {"status": "success", "route_library_status": "rejected"},
    {"status": "success", "route_library_status": "not_rejected"},
    {"route_library_status": "unimported"},
    {"route_library_status": "imported"},
    {"status": "success", "conflict_type": "both"},
    {"status": "failed", "conflict_type": "any"},
    {"status": "failed", "failure_type": "missing_od", "decoded_od_type": "stand"},
    {"status": "success", "decoded_od_type": "both"},
    {"route_library_status": "not_rejected", "decoded_od_type": "runway"},
    {"decoded_od_type": "none"},
    {"issues_only": True, "status": "unmatched"},
])
def test_compatible_flight_filters_remain_available(criteria):
    assert FlightFilter(**criteria).validate(100).max_points == 100


def test_no_label_conflict_requires_explicit_assessment_and_filters_before_pagination():
    ids = [
        "clear",
        "failed-clear",
        "conflict",
        "unknown",
        "no-path",
        "incomplete",
        "no-list",
        "unmatched",
    ]
    wb = FlightWorkbench(
        SmallGraph(),
        [flight_with_points(i, 3) for i in ids],
        movement_types=["departure"] * len(ids),
    )
    try:
        for identifier, status, diagnostics in [
            ("clear", "success", {"phase1_result": "accepted", "conflicts": []}),
            ("failed-clear", "failed", {"phase1_result": "accepted", "conflicts": []}),
            ("conflict", "success", {"phase1_result": "label_conflict", "conflicts": ["stand"]}),
            ("unknown", "success", None),
            ("no-path", "failed", {"phase1_result": "no_path", "conflicts": []}),
            ("incomplete", "success", {"phase1_result": "incomplete_od", "conflicts": []}),
            ("no-list", "success", {"phase1_result": "accepted"}),
        ]:
            _seed_match_result(
                wb,
                database_flight_key("departure", identifier),
                status=status,
                diagnostics=diagnostics,
            )
        filters = FlightFilter(conflict_type="none")
        assert wb.catalogue(filters, page_size=1)["total"] == 2
        assert len(wb.catalogue(filters, page_size=1)["items"]) == 1
        assert set(wb.filtered_keys(filters)["flight_keys"]) == {
            database_flight_key("departure", "clear"),
            database_flight_key("departure", "failed-clear"),
        }
        assert wb.filtered_keys(FlightFilter(conflict_type="none", status="failed"))[
            "flight_keys"
        ] == [database_flight_key("departure", "failed-clear")]
        with pytest.raises(ValueError, match="标签冲突不能与未匹配组合"):
            wb.filtered_keys(FlightFilter(conflict_type="none", status="unmatched"))
    finally:
        wb.close()


def test_detail_and_resume_query_costs() -> None:
    wb = FlightWorkbench(SmallGraph(), [flight(k) for k in ("A", "B", "C", "D")])
    statements: list[str] = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.lower())

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        for raw in (False, True):
            statements.clear()
            assert wb.detail("departure:A", all_fields=raw)["observation_total"] == 2
            assert len(statements) == 2
            assert "count(" not in statements[0]
            assert "adsb_observations" in statements[1]

        repo = wb.flight_database.observations
        statements.clear()
        excluded = {"A", "C", "unknown"}
        assert [f.flight_id for f in repo.iterate("departure", 1, exclude_flight_ids=excluded)] == [
            "B"
        ]
        assert "unnest" in statements[0] and "limit" in statements[0]
        remaining = repo.iterate("departure", None, exclude_flight_ids=excluded)
        assert [f.flight_id for f in remaining] == ["B", "D"]
        assert list(repo.iterate("departure", 0, exclude_flight_ids=excluded)) == []
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
        wb.close()


def test_observation_edit_moves_by_anchor_and_invalidates_all_graph_results(monkeypatch) -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("edit", 205)])
    key = _all_keys(workbench)[0]
    detail = workbench.detail(key)
    assert len(detail["observations"]) == 205
    ids = [row["observation_id"] for row in detail["observations"]]
    _seed_match_result(workbench, key)
    workbench.flight_database.match_results.upsert_many([
        FlightMatchResultRecord(graph_id="other-graph", movement="departure", flight_id="edit",
                                status="failed"),
    ])
    with monkeypatch.context() as patch:
        patch.setattr(
            workbench.flight_database.catalogue, "dataset_stats",
            lambda **kwargs: pytest.fail("rank-only moves must not refresh dataset bounds"),
        )
        workbench.edit_observation(key, int(ids[2]), anchor_id=int(ids[0]), placement="before")
    moved = workbench.detail(key)
    assert [row["observation_id"] for row in moved["observations"]] == [ids[2], *ids[:2], *ids[3:]]
    assert moved["match"]["status"] == "unmatched"
    assert moved["summary"]["point_count"] == 205
    # Moving by rk preserves original timestamps and flight start/end times.
    assert moved["summary"]["start_time"] == detail["summary"]["start_time"]
    assert moved["observations"][0]["timestamp"] == detail["observations"][2]["timestamp"]
    assert workbench.flight_database.match_results.get_by_keys("other-graph", [key]) == {}
    assert workbench.geometry(key)["flight"] != {}
    workbench.close()


def test_observation_delete_is_exact_and_updates_summary() -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("edit", 6)])
    key = _all_keys(workbench)[0]
    rows = workbench.detail(key)["observations"]
    client = TestClient(create_flight_app(SmallGraph(), flight_database=workbench.flight_database))
    url = f"/api/flights/{key}/observations/{rows[0]['observation_id']}"
    assert client.delete(url).status_code == 204
    updated = workbench.detail(key)
    assert updated["observation_total"] == 5
    assert updated["summary"]["effective_point_count"] == 5
    assert updated["summary"]["start_time"] == rows[1]["timestamp"]
    assert client.delete(url).status_code == 404
    assert workbench.detail(key)["observation_total"] == 5
    workbench.close()


def test_observation_edit_rejects_foreign_anchor_and_active_match() -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight("edit"), flight("other")])
    key, other = _all_keys(workbench)
    point = workbench.detail(key)["observations"][0]["observation_id"]
    anchor = workbench.detail(other)["observations"][0]["observation_id"]
    with pytest.raises(KeyError):
        workbench.edit_observation(key, int(point), anchor_id=int(anchor))
    workbench.match_tasks.active_keys = frozenset([key])
    from airport_workbench.shared.errors import ActiveMatchConflict
    with pytest.raises(ActiveMatchConflict):
        workbench.edit_observation(key, int(point))
    workbench.match_tasks.active_keys = frozenset()
    workbench.close()


def test_observation_logical_point_groups_move_and_delete_together() -> None:
    item = flight_with_points("stationary", 6)
    # Points 0, 1, 2 and mis-timestamped point 4 share coordinate A; points 3 and 5 are distinct.
    coord_a = (item.observations[0].longitude, item.observations[0].latitude)
    for idx in (1, 2, 4):
        item.observations[idx].longitude = coord_a[0]
        item.observations[idx].latitude = coord_a[1]
    workbench = FlightWorkbench(SmallGraph(), [item])
    key = _all_keys(workbench)[0]
    raw = workbench.detail(key, all_fields=True)
    ids = [row["observation_id"] for row in raw["observations"]]
    assert raw["observation_total"] == 6
    initial = workbench.detail(key)
    assert initial["observation_total"] == 3
    assert [row["record_count"] for row in initial["observations"]] == [4, 1, 1]
    assert [row["observation_id"] for row in initial["observations"]] == [ids[0], ids[3], ids[5]]
    assert initial["observations"][0]["timestamp"] == raw["observations"][0]["timestamp"]

    # Moving a non-representative member moves its entire group, preserving the raw timeline.
    workbench.edit_observation(key, int(ids[1]), anchor_id=int(ids[5]), placement="after")
    moved = workbench.detail(key)["observations"]
    assert [row["observation_id"] for row in moved] == [ids[3], ids[5], ids[0]]
    assert moved[2]["record_count"] == 4
    assert workbench.detail(key, all_fields=True)["observations"] == raw["observations"]

    workbench.edit_observation(key, int(ids[2]))
    detail = workbench.detail(key)
    assert detail["observation_total"] == 2
    assert detail["summary"]["effective_point_count"] == 2
    assert [row["observation_id"] for row in detail["observations"]] == [ids[3], ids[5]]
    history = workbench.detail(key, all_fields=True)
    assert history["observation_total"] == 6
    assert [row["deleted"] for row in history["observations"]] == [
        True, True, True, False, True, False,
    ]
    assert [row["observation_id"] for row in history["observations"]] == ids
    workbench.close()


def test_observation_failure_rolls_back_edit_summary_and_results(monkeypatch) -> None:
    from adsb_processing.flight.observations import FlightObservationRepository

    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("rollback", 6)])
    key = _all_keys(workbench)[0]
    _seed_match_result(workbench, key)
    original = workbench.detail(key)
    edit = FlightObservationRepository.edit

    def fail_after_edit(repository, *args, **kwargs):
        edit(repository, *args, **kwargs)
        raise RuntimeError("rollback probe")

    monkeypatch.setattr(FlightObservationRepository, "edit", fail_after_edit)
    with pytest.raises(RuntimeError, match="rollback probe"):
        workbench.edit_observation(key, int(original["observations"][0]["observation_id"]))
    assert workbench.detail(key) == original
    workbench.close()


def test_decoded_od_type_filter_matrix_special_cases_and_invariants() -> None:
    from datetime import datetime, timedelta, timezone

    from fastapi.testclient import TestClient
    from flight_builders import make_flight

    from adsb_processing.flight.match_results import FlightMatchResultRecord
    from airport_workbench.flights.application import create_flight_app

    beijing = timezone(timedelta(hours=8))

    def _flight(fid: str, *, stand: str | None, runway: str | None):
        return make_flight(
            fid,
            [(116.59, 40.07), (116.595, 40.07), (116.60, 40.07)],
            movement="departure",
            number=f"CA{fid}",
            start_time=datetime(2024, 6, 15, 8, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
            step_seconds=60,
            stand=stand,
            runway=runway,
        )

    flights = [
        _flight("F_BOTH", stand="999", runway="01"),
        _flight("F_STAND_ONLY", stand=None, runway="01"),
        _flight("F_RUNWAY_ONLY", stand="501", runway=None),
        _flight("F_EMPTY_DECODED", stand="501", runway="36R"),
        _flight("F_NO_DIAG", stand="501", runway="36R"),
        _flight("F_UNMATCHED", stand="501", runway="36R"),
        _flight("F_TRAJ_ONLY", stand="501", runway="36R"),
    ]
    workbench = FlightWorkbench(SmallGraph(), flights, movement_types=["departure"] * len(flights))
    graph_id = workbench.match_tasks.graph_id
    store = workbench.flight_database
    try:
        r_curr = _ensure_test_route(store.postgres, graph_id, "departure", "501", "36R")
        r_other = _ensure_test_route(store.postgres, "other-graph-v99", "departure", "501", "36R")
        store.match_results.upsert_many(
            [
                # Both stand and runway decoded with label_conflict (conflict is independent)
                FlightMatchResultRecord(
                    graph_id=graph_id,
                    movement="departure",
                    flight_id="F_BOTH",
                    status="success",
                    stand_ref="501",
                    runway_ref="36R",
                    route_id=r_curr,
                    diagnostics={
                        "phase1_result": "label_conflict",
                        "conflicts": ["stand"],
                        "decoded_od": {"stand": "501", "runway": "36R", "runways": ["36R"]},
                    },
                ),
                # Phase 1 incomplete_od + final match failed + missing_od + empty stand;
                # runways has bidirectional refs but runway is null -> stand_only, NOT runway.
                FlightMatchResultRecord(
                    graph_id=graph_id,
                    movement="departure",
                    flight_id="F_STAND_ONLY",
                    status="failed",
                    failure_type="missing_od",
                    diagnostics={
                        "phase1_result": "incomplete_od",
                        "decoded_od": {
                            "stand": "501",
                            "runway": None,
                            "runways": ["18L", "36R"],
                        },
                    },
                ),
                # Phase 2 succeeded with stand_ref="501", but phase 1 only decoded runway ->
                # runway_only, must NOT count as decoded stand.
                FlightMatchResultRecord(
                    graph_id=graph_id,
                    movement="departure",
                    flight_id="F_RUNWAY_ONLY",
                    status="success",
                    stand_ref="501",
                    runway_ref="36R",
                    route_id=r_curr,
                    diagnostics={
                        "phase1_result": "incomplete_od",
                        "decoded_od": {"stand": None, "runway": "36R", "runways": ["36R"]},
                    },
                ),
                # Phase 2 succeeded with stand_ref & runway_ref, but decoded_od has empty/whitespace
                # strings and bidirectional runways -> none.
                FlightMatchResultRecord(
                    graph_id=graph_id,
                    movement="departure",
                    flight_id="F_EMPTY_DECODED",
                    status="success",
                    stand_ref="501",
                    runway_ref="36R",
                    route_id=r_curr,
                    diagnostics={
                        "phase1_result": "no_path",
                        "decoded_od": {
                            "stand": "",
                            "runway": "   ",
                            "runways": ["18L", "36R"],
                        },
                    },
                ),
                # Matched record with missing diagnostics -> none.
                FlightMatchResultRecord(
                    graph_id=graph_id,
                    movement="departure",
                    flight_id="F_NO_DIAG",
                    status="failed",
                    failure_type="no_legal_path",
                    diagnostics=None,
                ),
                # Historical trajectory_only record on current graph -> excluded as non-standard.
                FlightMatchResultRecord(
                    graph_id=graph_id,
                    movement="departure",
                    flight_id="F_TRAJ_ONLY",
                    status="success",
                    route_id=r_curr,
                    config={"trajectory_only": True},
                    diagnostics={
                        "decoded_od": {"stand": "501", "runway": "36R", "runways": ["36R"]},
                    },
                ),
                # Another graph's match record for F_UNMATCHED -> must not interfere.
                FlightMatchResultRecord(
                    graph_id="other-graph-v99",
                    movement="departure",
                    flight_id="F_UNMATCHED",
                    status="success",
                    route_id=r_other,
                    diagnostics={
                        "decoded_od": {"stand": "501", "runway": "36R", "runways": ["36R"]},
                    },
                ),
            ]
        )

        app = create_flight_app(SmallGraph(), flight_database=store)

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

        with TestClient(app) as client:
            stand_ids = _query_ids(client, {"decoded_od_type": "stand"})
            runway_ids = _query_ids(client, {"decoded_od_type": "runway"})
            both_ids = _query_ids(client, {"decoded_od_type": "both"})
            stand_only_ids = _query_ids(client, {"decoded_od_type": "stand_only"})
            runway_only_ids = _query_ids(client, {"decoded_od_type": "runway_only"})
            none_ids = _query_ids(client, {"decoded_od_type": "none"})

            assert both_ids == {"F_BOTH"}
            assert stand_only_ids == {"F_STAND_ONLY"}
            assert runway_only_ids == {"F_RUNWAY_ONLY"}
            assert none_ids == {"F_EMPTY_DECODED", "F_NO_DIAG"}
            assert stand_ids == {"F_BOTH", "F_STAND_ONLY"}
            assert runway_ids == {"F_BOTH", "F_RUNWAY_ONLY"}

            # Cardinality invariants
            assert len(stand_ids) == len(both_ids) + len(stand_only_ids)
            assert len(runway_ids) == len(both_ids) + len(runway_only_ids)
            matched_standard = _query_ids(client, {"match_status": "success"}) | _query_ids(
                client, {"match_status": "failed"}
            )
            assert len(matched_standard) == (
                len(both_ids) + len(stand_only_ids) + len(runway_only_ids) + len(none_ids)
            )

            # Key rescue workflow: failed + missing_od + empty stand + decoded stand
            assert _query_ids(
                client,
                {
                    "match_status": "failed",
                    "failure_type": "missing_od",
                    "stands": [""],
                    "decoded_od_type": "stand",
                },
            ) == {"F_STAND_ONLY"}

            # Contradictory & invalid parameters
            assert client.get(
                "/api/flights",
                params={"decoded_od_type": "stand", "match_status": "unmatched"},
            ).status_code == 400
            assert client.get(
                "/api/flights", params={"decoded_od_type": "invalid_value"}
            ).status_code == 422
    finally:
        workbench.close()


def test_catalogue_sorts_by_flight_number_stand_and_runway_with_nulls_last() -> None:
    from datetime import datetime, timedelta, timezone

    from fastapi.testclient import TestClient
    from flight_builders import make_flight

    from airport_workbench.flights.application import create_flight_app

    beijing = timezone(timedelta(hours=8))

    def _flight(
        fid: str,
        *,
        movement: str = "departure",
        number: str | None = None,
        stand: str | None = None,
        runway: str | None = None,
    ):
        return make_flight(
            fid,
            [(116.59, 40.07), (116.595, 40.07)],
            movement=movement,
            number=number,
            start_time=datetime(2024, 6, 15, 8, 0, 0, tzinfo=beijing).astimezone(timezone.utc),
            step_seconds=60,
            stand=stand,
            runway=runway,
        )

    flights = [
        _flight("F1", movement="departure", number="MU200", stand="502", runway="18L"),
        _flight("F2", movement="arrival", number="CA100", stand="101", runway="36R"),
        _flight("F3", movement="departure", number="ZH300", stand=None, runway=None),
        _flight("F4", movement="arrival", number=None, stand="305", runway="01"),
    ]
    workbench = FlightWorkbench(
        SmallGraph(),
        flights,
        movement_types=["departure", "arrival", "departure", "arrival"],
    )
    try:
        app = create_flight_app(SmallGraph(), flight_database=workbench.flight_database)
        with TestClient(app) as client:
            def _order(sort_by: str, sort_dir: str) -> list[str]:
                res = client.get("/api/flights", params={"sort_by": sort_by, "sort_dir": sort_dir})
                assert res.status_code == 200
                return [item["flight_id"] for item in res.json()["items"]]

            assert _order("flight_number", "asc") == ["F2", "F1", "F3", "F4"]
            assert _order("flight_number", "desc") == ["F3", "F1", "F2", "F4"]
            assert _order("stand", "asc") == ["F2", "F4", "F1", "F3"]
            assert _order("stand", "desc") == ["F1", "F4", "F2", "F3"]
            assert _order("runway", "asc") == ["F4", "F1", "F2", "F3"]
            assert _order("runway", "desc") == ["F2", "F1", "F4", "F3"]
    finally:
        workbench.close()
