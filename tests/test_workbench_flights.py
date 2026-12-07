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

from airport_surface import AirportGraph
from airport_workbench.app import create_app
from airport_workbench.flights import (
    CataloguePageOutOfRange,
    FlightFilter,
)
from airport_workbench.flights import (
    FlightWorkbench as DatabaseFlightWorkbench,
)
from airport_workbench.flights.match_tasks import FlightMatchTasks
from airport_workbench.graph.editor import EditorSession
from flight import Flight
from flight.flight_repository import database_flight_key
from flight.match_result_repository import FlightMatchResultRecord
from path_map import MapMatchingError, MapMatchingFailure, MatchConfig, Path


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


def _seed_match_result(
    workbench: DatabaseFlightWorkbench,
    flight_key: str,
    *,
    status: str = "success",
    failure_type: str | None = None,
    config: dict[str, object] | None = None,
) -> None:
    item = workbench._resolve_item(flight_key)
    assert item is not None
    workbench.flight_database.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=workbench.match_tasks.graph_id,
                movement=item.movement_type,
                flight_id=item.flight_id,
                status=status,
                failure_type=failure_type,
                config=config if config is not None else asdict(workbench.match_config),
            )
        ]
    )


@pytest.fixture(autouse=True)
def configure_flight_database_factory(flight_database_factory):
    global _flight_database_factory
    _flight_database_factory = flight_database_factory
    yield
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
    return DatabaseFlightWorkbench(airport_graph, database, **kwargs)


def flight(identifier: str, numbers: tuple[str, str] | None = None) -> Flight:
    from datetime import datetime, timezone

    from flight_builders import make_flight

    metadata = [{"number": n} for n in numbers] if numbers else None
    return make_flight(
        identifier,
        [(116.0, 40.0), (116.001, 40.001)],
        start_time=datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        step_seconds=60,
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
        ({"max_points": 6}, "dataset maximum"),
    ],
)
@pytest.mark.parametrize("operation", ["catalogue", "filtered_keys"])
def test_flight_filters_share_point_range_validation(
    kwargs: dict, message: str, operation: str
) -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("five", 5)])

    with pytest.raises(ValueError, match=message):
        getattr(workbench, operation)(FlightFilter(**kwargs))


def test_catalogue_rejects_page_beyond_filtered_last_page() -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight_with_points("two", 2)])

    with pytest.raises(CataloguePageOutOfRange) as error:
        workbench.catalogue(page=2)

    assert error.value.total_pages == 1


def test_batch_submission_is_not_limited_by_map_capacity_and_conflicts_are_explicit() -> None:
    flights = [flight(str(index)) for index in range(5)]
    flights.append(flight("5", ("CCA1", "CCA2")))
    workbench = FlightWorkbench(SmallGraph(), flights)
    keys = _all_keys(workbench)

    submitted = workbench.submit(keys)
    assert submitted["queued_count"] == 6

    detail = workbench.detail(keys[-1])
    assert detail["fields"]["number"] is None
    assert detail["inconsistent_fields"]["number"] == ["CCA1", "CCA2"]


def test_partial_match_failure_keeps_other_success(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMatcher:
        def __init__(self, graph: SmallGraph, _config: object) -> None:
            self._graph = graph

        def map_flight(self, item: Flight) -> Path:
            if item.flight_id == "bad":
                raise MapMatchingError(MapMatchingFailure.NO_CANDIDATES, "no candidate")
            return Path(self._graph, [("1", "2", 0)])

    monkeypatch.setattr("airport_workbench.flights.match_tasks.Matcher", FakeMatcher)
    workbench = FlightWorkbench(SmallGraph(), [flight("good"), flight("bad")])
    keys = _all_keys(workbench)
    key_by_id = {
        row["flight_id"]: row["flight_key"] for row in workbench.catalogue()["items"]
    }
    submitted = workbench.submit(keys)
    workbench.match_tasks.executor.shutdown(wait=True)

    assert workbench.match_tasks.result_public(key_by_id["good"])["status"] == "success"
    assert workbench.match_tasks.result_public(key_by_id["bad"])["status"] == "failed"
    assert workbench.match_tasks.result_public(key_by_id["bad"])["error"] == "no candidate"
    status = workbench.task_status([submitted["task_id"]])
    progress = status["tasks"][0]
    assert (progress["total"], progress["success"], progress["failed"]) == (2, 1, 1)
    assert progress["complete"] is True
    assert status["progress"]["summary"] == progress["summary"]
    assert progress["summary"]["success_rate"] == 0.5
    assert progress["summary"]["failure_counts"] == {"no_candidates": 1}


def test_background_match_failure_marks_pending_and_resets_parallel_matcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenRunner:
        closed = False

        def close(self, *, cancel_futures: bool = True) -> None:
            assert cancel_futures is True
            self.closed = True

    runner = BrokenRunner()

    def fail_parallel(tasks, _task_id: str, _keys: tuple[str, ...]) -> None:
        tasks._parallel_matcher = runner
        raise OSError("worker pool unavailable")

    monkeypatch.setattr(
        "airport_workbench.flights.match_tasks.FlightMatchTasks._use_parallel",
        lambda _tasks, _count: True,
    )
    monkeypatch.setattr(
        "airport_workbench.flights.match_tasks.FlightMatchTasks._run_parallel",
        fail_parallel,
    )
    flights = {key: flight(key) for key in ("one", "two")}
    tasks = FlightMatchTasks(
        flights.__getitem__,
        airport_graph=SmallGraph(),
        lock=threading.RLock(),
        config=MatchConfig(),
        validate_keys=lambda keys: set(keys) & flights.keys(),
        workers=2,
    )
    keys = list(flights)

    submitted = tasks.submit(keys)
    tasks.executor.shutdown(wait=True)

    assert runner.closed is True
    assert tasks._parallel_matcher is None
    task_items = tasks.task_status([submitted["task_id"]])["tasks"][0]["items"]
    assert all(item["status"] == "failed" for item in task_items)
    assert all("OSError: worker pool unavailable" in (item["error"] or "") for item in task_items)
    assert tasks.task_status([submitted["task_id"]])["progress"]["complete"] is True


def test_retry_does_not_rewrite_completed_task_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    class FakeMatcher:
        def __init__(self, _graph: SmallGraph, _config: object) -> None:
            pass

        def map_flight(self, _item: Flight) -> object:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise MapMatchingError(MapMatchingFailure.NO_LEGAL_PATH, "first attempt failed")
            return object()

    class InlineExecutor:
        def submit(self, function: object, *args: object) -> None:
            function(*args)  # type: ignore[operator]

    monkeypatch.setattr("airport_workbench.flights.match_tasks.Matcher", FakeMatcher)
    workbench = FlightWorkbench(SmallGraph(), [flight("retry")])
    workbench.match_tasks.executor.shutdown(wait=True)
    workbench.match_tasks.executor = InlineExecutor()  # type: ignore[assignment]
    key = _all_keys(workbench)[0]

    first = workbench.submit([key])
    first_before_retry = workbench.task_status([first["task_id"]])["tasks"][0]
    second = workbench.submit([key])
    first_after_retry = workbench.task_status([first["task_id"]])["tasks"][0]
    second_status = workbench.task_status([second["task_id"]])["tasks"][0]

    assert first_before_retry["complete"] is True
    assert first_before_retry["failed"] == 1
    assert first_after_retry == first_before_retry
    assert second_status["complete"] is True
    assert second_status["success"] == 1
    assert workbench.task_status([first["task_id"]])["tasks"][0] == first_before_retry
    preserved_second = workbench.task_status([second["task_id"]])["tasks"][0]
    assert preserved_second["success"] == 1
    assert preserved_second["complete"] is True


def test_batch_rejects_unknown_atomically_and_reports_skip_reasons() -> None:
    workbench = FlightWorkbench(SmallGraph(), [flight("one"), flight("two")])
    first, second = _all_keys(workbench)

    with pytest.raises(KeyError, match="flight_key"):
        workbench.submit([first, "missing", second])
    assert all(
        workbench.match_tasks.result_public(key)["status"] == "unmatched"
        for key in (first, second)
    )

    with workbench.lock:
        active_item = workbench.match_tasks._store.enqueue_locked(
            first, "t-active", asdict(workbench.match_config), "2026-01-01T00:00:00Z"
        )
        active_item.status = "matching"
    _seed_match_result(workbench, second, status="success")
    result = workbench.submit([first, second])

    assert result["queued_count"] == 0
    assert result["skipped"] == [
        {"flight_key": first, "reason": "already_running"},
        {"flight_key": second, "reason": "current_success"},
    ]


def test_observation_detail_is_paginated_and_can_expand_fields() -> None:
    item = flight_with_points("many", 205)
    for obs in item.observations:
        obs.metadata["source_month"] = "2024-06"
    workbench = FlightWorkbench(SmallGraph(), [item])
    key = _all_keys(workbench)[0]

    second = workbench.detail(key, observation_page=2)
    expanded = workbench.detail(key, observation_page=3, all_fields=True)

    assert len(second["observations"]) == 100
    assert second["observations"][0]["record_index"] == 101
    assert "source_month" not in second["observation_columns"]
    assert len(expanded["observations"]) == 5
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
        observation_metadata=[{"altitude": np.nan}, {"altitude": np.nan}],
    )
    key = database_flight_key("departure", item.flight_id)
    store = _flight_database_factory([item], ["departure"])
    matched = Event()

    class FakeMatcher:
        def __init__(self, graph, _config):
            self.graph = graph

        def map_flight(self, _flight):
            matched.set()
            return Path(self.graph, [("1", "2", 0)])

    monkeypatch.setattr("airport_workbench.flights.match_tasks.Matcher", FakeMatcher)
    app = create_app(EditorSession(airport_graph), flight_database=store)

    with TestClient(app) as client:
        statuses = client.get("/api/matches").json()
        first = client.post("/api/matches", json={"flight_keys": [key]}).json()
        assert matched.wait(5)
        for _ in range(100):
            catalogue = client.get("/api/flights").json()
            if catalogue["items"][0]["match"]["status"] == "success":
                break
            sleep(0.01)
        detail = client.get(f"/api/flights/{key}").json()
        geometry = client.get(f"/api/flights/{key}/geometry").json()
        client.post("/api/matches", json={"flight_keys": [key]}).raise_for_status()
        filtered = client.get("/api/matches", params={"task_id": first["task_id"]}).json()
        assert [task["task_id"] for task in filtered["tasks"]] == [first["task_id"]]

    assert catalogue["items"][0]["flight_number"] == "CCA123"
    assert catalogue["items"][0]["match"]["status"] == "success"
    assert detail["observations"][0]["altitude"] is None
    assert geometry["path"]["features"]
    assert geometry["flight"]["features"][1]["properties"]["altitude"] is None
    assert statuses["tasks"] == []
    assert geometry["match"]["has_path"] is True
    json.dumps([catalogue, detail, geometry, statuses], allow_nan=False)


def test_postgres_workbench_reads_full_catalogue_and_filters_in_beijing():
    from datetime import date

    import psycopg

    from flight.flight_catalogue_repository import BEIJING
    from flight.flight_repository import FlightDatabase, database_flight_key
    from tests.flight_database_fixture import reset_test_database

    dsn = reset_test_database()
    pg_dsn = dsn.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(pg_dsn) as connection:
        with connection.cursor() as cur:
            for movement in ("arrival", "departure"):
                pk = cur.execute(
                    """
                    INSERT INTO public.flights (
                        movement, flight_id, number, number_count,
                        start_time, end_time, point_count, source_month
                    ) VALUES (
                        %s, 'same', 'CA1', 1,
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
                        flight_pk, ts, longitude, latitude, source_month
                    ) VALUES
                        (%s, TIMESTAMPTZ '2024-06-15 00:05:00+08', 116.0, 40.0, '2024-06'),
                        (%s, TIMESTAMPTZ '2024-06-15 00:06:00+08', 116.1, 40.0, '2024-06')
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
            input_time_semantics=BEIJING,
        )
        arrival = database_flight_key("arrival", "same")
        departure = database_flight_key("departure", "same")
        criteria = {"start_date": date(2024, 6, 15), "end_date": date(2024, 6, 15), "stands": [""]}
        assert workbench.catalogue(FlightFilter(**criteria))["total"] == 2
        assert workbench.catalogue(FlightFilter(end_date=date(2024, 6, 14)))["total"] == 0
        assert (
            workbench.catalogue(FlightFilter(movement_type="arrival"))["items"][0]["flight_key"]
            == arrival
        )
        detail = workbench.detail(arrival, observation_page=2, observation_page_size=1)
        assert detail["summary"]["start_time"] == "2024-06-15T00:05:00+08:00"
        assert detail["observations"][0]["timestamp"] == "2024-06-14T16:06:00+00:00"
        assert detail["observations"][0]["record_index"] == 2
        assert detail["observation_total"] == 2
        assert len(workbench.geometry(arrival)["flight"]["features"]) == 3

        workbench.update_stand(arrival, "009")
        assert workbench.filtered_keys(FlightFilter(**criteria))["flight_keys"] == [departure]
        assert workbench.detail(arrival)["fields"]["arr_stand_position"] == "009"
        assert workbench.detail(departure)["fields"]["dep_stand_position"] is None
        assert [flight.point_count for flight in store.observations.iterate("arrival", None)] == [2]
        assert list(store.observations.iterate("arrival", 0)) == []

        with psycopg.connect(pg_dsn) as db:
            assert db.execute(
                "SELECT stand, stand_count FROM public.flights "
                "WHERE movement = 'arrival' AND flight_id = 'same'"
            ).fetchall() == [("009", 1)]
        restarted = FlightWorkbench(SmallGraph(), flight_database=store)
        assert restarted.detail(arrival)["fields"]["arr_stand_position"] == "009"

        graph = SmallGraph().graph
        graph.add_node("2", pos=(116.001, 40.001))
        graph.add_edge("1", "2", geometry=LineString([(116.0, 40.0), (116.001, 40.001)]))
        editor = EditorSession(AirportGraph(graph, Proj("EPSG:32650")))
        with TestClient(create_app(editor, flight_database=store)) as client:
            response = client.patch(f"/api/flights/{arrival}/stand", json={"stand_position": None})
            assert response.status_code == 204
            assert client.get("/api/flight-selection", params={"stands": ""}).json()["count"] == 2
            assert (
                client.get(f"/api/flights/{arrival}").json()["fields"]["arr_stand_position"] is None
            )
    finally:
        store.close()


def test_close_finishes_current_flight_and_cancels_queued_work(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, release, closing = Event(), Event(), Event()
    calls = []

    class BlockingMatcher:
        def __init__(self, _graph, _config):
            pass

        def map_flight(self, item):
            calls.append(item.flight_id)
            started.set()
            if not release.wait(5):
                raise RuntimeError("test did not release matcher")
            return object()

    monkeypatch.setattr("airport_workbench.flights.match_tasks.Matcher", BlockingMatcher)
    workbench = FlightWorkbench(SmallGraph(), [flight("active"), flight("next"), flight("queued")])
    active, following, queued = _all_keys(workbench)
    workbench.submit([active, following])
    workbench.submit([queued])
    shutdown = workbench.match_tasks.executor.shutdown

    def observe_shutdown(**options):
        closing.set()
        shutdown(**options)

    monkeypatch.setattr(workbench.match_tasks.executor, "shutdown", observe_shutdown)
    with ThreadPoolExecutor() as pool:
        try:
            assert started.wait(5)
            stopped = pool.submit(workbench.close)
            assert closing.wait(5)
            assert not stopped.done()
            with pytest.raises(ValueError, match="正在关闭"):
                workbench.submit([queued])
        finally:
            release.set()
        stopped.result(timeout=5)

    assert calls == ["active"]
    items_by_key = {
        item["flight_key"]: item["status"]
        for task in workbench.task_status()["tasks"]
        for item in task["items"]
    }
    assert [items_by_key[key] for key in [active, following, queued]] == [
        "success",
        "failed",
        "failed",
    ]


def test_flight_match_tasks_tracks_progress_and_preload_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeMatcher:
        def __init__(self, _graph: SmallGraph, _config: object) -> None:
            pass

        def map_flight(self, item: Flight) -> object:
            if item.flight_id == "bad":
                raise MapMatchingError(MapMatchingFailure.NO_LEGAL_PATH, "blocked")
            return object()

    monkeypatch.setattr("airport_workbench.flights.match_tasks.Matcher", FakeMatcher)
    flights = {"good": flight("good"), "bad": flight("bad")}

    def load_one(key: str) -> Flight:
        if key == "broken":
            raise RuntimeError("corrupt flight")
        return flights[key]

    tasks = FlightMatchTasks(
        load_one,
        airport_graph=SmallGraph(),
        lock=threading.RLock(),
        config=MatchConfig(),
        validate_keys=lambda keys: set(keys) & {"good", "bad", "broken"},
        load_flights_batch=lambda _keys: {"good": flights["good"]},
        workers=1,
    )
    submitted = tasks.submit(["good", "bad", "broken"])
    tasks.executor.shutdown(wait=True)

    status = tasks.task_status([submitted["task_id"]])
    progress = status["progress"]
    assert progress["total"] == 3
    assert progress["waiting"] == 0
    assert progress["running"] == 0
    assert progress["success"] == 1
    assert progress["failed"] == 2

    # Whole-batch loader failure must surface the original exception without per-flight retries.
    load_one_calls = 0

    def fail_if_called(_key: str) -> Flight:
        nonlocal load_one_calls
        load_one_calls += 1
        raise AssertionError("should not fall back to per-flight loads on batch failure")

    failing_tasks = FlightMatchTasks(
        fail_if_called,
        airport_graph=SmallGraph(),
        lock=threading.RLock(),
        config=MatchConfig(),
        validate_keys=lambda keys: set(keys) & {"good", "bad"},
        load_flights_batch=lambda _keys: (_ for _ in ()).throw(RuntimeError("batch fail")),
        workers=1,
    )
    failed_sub = failing_tasks.submit(["good", "bad"])
    failing_tasks.executor.shutdown(wait=True)
    failed_status = failing_tasks.task_status([failed_sub["task_id"]])
    assert load_one_calls == 0
    assert failed_status["progress"]["failed"] == 2
    failed_items = {item["flight_key"]: item for item in failed_status["tasks"][0]["items"]}
    assert "batch fail" in (failed_items["good"]["error"] or "")
    assert progress["complete"] is True
    assert progress["summary"]["total_flights"] == 3
    assert progress["summary"]["failure_counts"] == {"no_legal_path": 1, "system": 1}
    first_items = {item["flight_key"]: item for item in status["tasks"][0]["items"]}
    assert first_items["broken"]["error_kind"] == "system"
    assert "RuntimeError: corrupt flight" in (first_items["broken"]["error"] or "")


def test_catalogue_and_selection_filter_by_multiple_runways_and_empty_runway() -> None:
    dep_01 = flight_with_points("dep-01", 3)
    dep_01.org_runway = "01"
    arr_36r = flight_with_points("arr-36r", 3)
    arr_36r.dst_runway = "36R"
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
        with TestClient(create_app(editor, flight_database=workbench.flight_database)) as client:
            invalid_resp = client.get("/api/flights", params={"invalid_stand_only": "true"})
            assert invalid_resp.status_code == 200
            assert invalid_resp.json()["graph_stand_options"] == ["201A", "202B"]
            assert invalid_resp.json()["total"] == 1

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
            assert ok_resp.json() == {"updated": 2}

            after_invalid = client.get("/api/flights", params={"invalid_stand_only": "true"})
            assert after_invalid.status_code == 200
            assert after_invalid.json()["total"] == 0
            old_fields = client.get(f"/api/flights/{old_key}").json()["fields"]
            empty_fields = client.get(f"/api/flights/{empty_key}").json()["fields"]
            assert old_fields["dep_stand_position"] == "202B"
            assert empty_fields["arr_stand_position"] == "202B"

        from airport_workbench.shared.errors import ActiveMatchConflict

        monkeypatch.setattr(workbench.match_tasks, "is_active", lambda key: key == old_key)
        with pytest.raises(ActiveMatchConflict):
            workbench.update_stands_batch([old_key, empty_key], "201A")
    finally:
        workbench.close()


def test_core_schema_upgrades_legacy_flights_table_and_creates_indexes() -> None:
    import psycopg
    from flight_database_fixture import _psycopg_dsn, apply_core_schema, test_database_dsn

    dsn = test_database_dsn()
    with psycopg.connect(_psycopg_dsn(dsn), autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS public.flight_match_results CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.route_library CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.match_issues CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.adsb_observations CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.ingest_batches CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.airports_od CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.flights CASCADE")
        conn.execute(
            """
            CREATE TABLE public.flights (
                flight_pk BIGSERIAL PRIMARY KEY,
                movement TEXT NOT NULL CHECK (movement IN ('arrival', 'departure')),
                flight_id TEXT NOT NULL,
                number TEXT,
                a_num TEXT,
                r_type TEXT,
                org_name TEXT,
                dst_name TEXT,
                org_runway TEXT,
                dst_runway TEXT,
                raw_stand_position TEXT,
                stand_override TEXT,
                stand_is_overridden BOOLEAN NOT NULL DEFAULT FALSE,
                sche_dep TIMESTAMPTZ,
                sche_arr TIMESTAMPTZ,
                actual_dep TIMESTAMPTZ,
                actual_arr TIMESTAMPTZ,
                start_time TIMESTAMPTZ,
                end_time TIMESTAMPTZ,
                point_count INTEGER NOT NULL DEFAULT 0,
                number_count INTEGER NOT NULL DEFAULT 0,
                stand_count INTEGER NOT NULL DEFAULT 0,
                conflict_fields JSONB NOT NULL DEFAULT '{}'::jsonb,
                source_month TEXT,
                stand_updated_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (movement, flight_id)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO public.flights (
                movement, flight_id, raw_stand_position, stand_override,
                stand_is_overridden, start_time, end_time, point_count, stand_count
            ) VALUES
                ('arrival', 'LEG1', 'A01', NULL, FALSE, now(), now(), 5, 1),
                ('departure', 'LEG2', 'A01', 'B02', TRUE, now(), now(), 6, 1)
            """
        )

    with psycopg.connect(_psycopg_dsn(dsn)) as conn:
        apply_core_schema(conn)

    with psycopg.connect(_psycopg_dsn(dsn)) as conn:
        migrated = dict(
            conn.execute(
                "SELECT flight_id, stand FROM public.flights ORDER BY flight_id"
            ).fetchall()
        )
        assert migrated == {"LEG1": "A01", "LEG2": "B02"}
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename = 'flights'"
            ).fetchall()
        }
        assert "idx_flights_stand" in indexes
        assert "idx_flights_effective_point_count" in indexes


def test_persist_failure_surfaces_error_and_reuses_path_on_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    from path_map import Path as MatchedPath

    graph = SmallGraph()
    match_calls = 0

    class FakeMatcher:
        def __init__(self, _graph: SmallGraph, _config: object) -> None:
            pass

        def map_flight(self, _item: Flight) -> MatchedPath:
            nonlocal match_calls
            match_calls += 1
            return MatchedPath(edges=[], airport_graph=graph)

    monkeypatch.setattr("airport_workbench.flights.match_tasks.Matcher", FakeMatcher)
    workbench = FlightWorkbench(
        graph,
        [flight_with_points("PF1", 3)],
        movement_types=["arrival"],
    )
    try:
        key = workbench.catalogue()["items"][0]["flight_key"]

        def poll_done(task_id: str) -> dict[str, object]:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                status = workbench.task_status([task_id])
                if status["tasks"][0]["complete"]:
                    return status
                time.sleep(0.02)
            raise AssertionError(f"Task {task_id} did not finish")

        real_flush = workbench.match_tasks._pipeline.writer.flush
        monkeypatch.setattr(
            workbench.match_tasks._pipeline.writer,
            "flush",
            lambda *, suppress_errors=False: False,
        )

        first = workbench.submit([key])
        first_status = poll_done(first["task_id"])
        first_item = first_status["tasks"][0]["items"][0]
        assert first_item["status"] == "failed"
        assert first_item["failure_type"] == "persist_failed"
        assert "保存结果到数据库失败" in (first_item["error"] or "")
        assert match_calls == 1
        assert workbench.match_tasks.get_result(key) is None

        # After DB recovery, retrying without force re-matches and persists cleanly.
        monkeypatch.setattr(workbench.match_tasks._pipeline.writer, "flush", real_flush)
        retry = workbench.submit([key])
        assert retry["queued_count"] == 1
        assert retry["skipped_count"] == 0
        poll_done(retry["task_id"])
        item_retry = workbench.match_tasks.get_result(key)
        assert item_retry is not None
        assert item_retry.status == "success"
        assert match_calls == 2
    finally:
        workbench.close()


@pytest.mark.parametrize(
    "legacy_links",
    [
        [("R1", "departure", "FAIL1")],
        [("R1", "departure", "ORPHAN1")],
        [("R1", "departure", "OTHER"), ("R2", "departure", "OTHER")],
        [("R1", "arrival", "OTHER")],
    ],
    ids=["failed", "orphan", "ambiguous-success", "wrong-route-movement"],
)
def test_core_schema_preserves_unmappable_route_links(
    legacy_links: list[tuple[str, str, str]],
) -> None:
    import psycopg
    from flight_database_fixture import _psycopg_dsn, apply_core_schema, reset_test_database

    dsn = reset_test_database()
    with psycopg.connect(_psycopg_dsn(dsn)) as conn:
        conn.execute(
            """
            INSERT INTO public.route_library (
                route_id, graph_id, movement, stand_ref, runway_ref,
                runway_interface_node, edges_json, edge_count, total_length_m
            ) VALUES
                ('R1', 'G1', 'departure', '009', '01', '3', '[]', 1, 10.0),
                ('R2', 'G1', 'departure', '009', '01', '3', '[]', 1, 12.0)
            """
        )
        conn.execute(
            """
            INSERT INTO public.flight_match_results (
                graph_id, movement, flight_id, status
            ) VALUES
                ('G1', 'departure', 'OK1', 'success'),
                ('G1', 'departure', 'OTHER', 'success'),
                ('G1', 'arrival', 'OTHER', 'success'),
                ('G1', 'departure', 'FAIL1', 'failed')
            """
        )
        conn.execute(
            """
            CREATE TABLE public.route_flight_matches (
                route_id TEXT NOT NULL,
                movement TEXT NOT NULL,
                flight_id TEXT NOT NULL,
                PRIMARY KEY (route_id, movement, flight_id)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO public.route_flight_matches (route_id, movement, flight_id) VALUES
                ('R1', 'departure', 'OK1')
            """
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO public.route_flight_matches VALUES (%s, %s, %s)", legacy_links
            )
        conn.commit()

    with psycopg.connect(_psycopg_dsn(dsn)) as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="Cannot drop"):
            apply_core_schema(conn)
        conn.rollback()

    with psycopg.connect(_psycopg_dsn(dsn)) as conn:
        assert (
            conn.execute("SELECT to_regclass('public.route_flight_matches')").fetchone()[0]
            is not None
        )
        assert set(conn.execute("SELECT * FROM public.route_flight_matches")) == {
            ("R1", "departure", "OK1"), *legacy_links,
        }
        assert conn.execute(
            "SELECT COUNT(*) FROM public.flight_match_results WHERE route_id IS NOT NULL"
        ).fetchone() == (0,)
        conn.execute("DELETE FROM public.route_flight_matches WHERE flight_id <> 'OK1'")
        conn.commit()

    with psycopg.connect(_psycopg_dsn(dsn)) as conn:
        apply_core_schema(conn)
        rows = dict(
            conn.execute(
                "SELECT flight_id, route_id FROM public.flight_match_results ORDER BY flight_id"
            ).fetchall()
        )
        assert rows == {"FAIL1": None, "OTHER": None, "OK1": "R1"}
        legacy_table = conn.execute("SELECT to_regclass('public.route_flight_matches')").fetchone()
        assert legacy_table is not None and legacy_table[0] is None
