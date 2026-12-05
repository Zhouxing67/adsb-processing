from __future__ import annotations

import networkx as nx
import pandas as pd
import pytest
from pyproj import Proj

from airport_surface import AirportGraph
from flight import Flight
from path_map import (
    BatchStats,
    MapMatchingError,
    MapMatchingFailure,
    MatchConfig,
    Matcher,
    MatchOutcome,
    ParallelBatchMatcher,
    Path,
    match_batch,
)
from path_map.path import DirectedEdge


def flights_with_two_flights() -> tuple[Flight, ...]:
    records = pd.DataFrame(
        {
            "flight_id": ["good", "good", "bad", "bad"],
            "timestamp": pd.date_range("2026-01-01", periods=4, freq="1min", tz="UTC"),
            "longitude": [116.0, 116.1, 116.2, 116.3],
            "latitude": [40.0, 40.1, 40.2, 40.3],
        }
    )
    return tuple(Flight(group) for _, group in records.groupby("flight_id"))


def test_batch_continues_after_expected_match_failure():
    expected_path = object()

    class FakeMatcher:
        def map_flight(self, flight):
            if flight.flight_id == "bad":
                raise MapMatchingError(
                    MapMatchingFailure.NO_CANDIDATES,
                    "This text is deliberately unrelated to the failure code",
                )
            return expected_path

    inputs = ((flight.flight_id, flight) for flight in flights_with_two_flights())
    outcomes = list(match_batch(FakeMatcher(), inputs))

    bad, good = outcomes
    assert (bad.key, bad.failure_type) == ("bad", "no_candidates")
    assert bad.reason == "This text is deliberately unrelated to the failure code"
    assert (good.key, good.path) == ("good", expected_path)
    stats = BatchStats()
    for outcome in outcomes:
        stats.add(outcome.status, outcome.failure_type, outcome.elapsed_seconds)
    assert stats.summary()["success_rate"] == 0.5
    assert stats.summary()["failure_counts"] == {"no_candidates": 1}


def test_batch_does_not_hide_programming_errors():
    class BrokenMatcher:
        def map_flight(self, flight):
            raise RuntimeError("bug")

    inputs = [(flight.flight_id, flight) for flight in flights_with_two_flights()]
    with pytest.raises(RuntimeError, match="bug"):
        list(match_batch(BrokenMatcher(), inputs))

    captured = list(match_batch(BrokenMatcher(), inputs, capture_system_errors=True))
    assert [item.failure_type for item in captured] == ["system", "system"]


def _make_od_test_flight(
    flight_id: str,
    movement: str,
    *,
    stand: str | None = None,
    runway: str | None = None,
) -> Flight:
    record: dict[str, object] = {
        "flight_id": flight_id,
        "timestamp": "2026-01-01T00:00:00+00:00",
        "longitude": 116.6,
        "latitude": 40.07,
    }
    if stand is not None:
        key = "dep_stand_position" if movement == "departure" else "arr_stand_position"
        record[key] = stand
    if runway is not None:
        key = "org_runway" if movement == "departure" else "dst_runway"
        record[key] = runway
    return Flight([record], movement=movement)


def test_batch_infers_missing_stand_and_runway_from_path():
    raw_graph = nx.MultiGraph()
    raw_graph.add_edge("1", "2", key=0, aeroway="parking_position", ref="301")
    raw_graph.add_edge("2", "3", key=0, aeroway="taxiway")
    raw_graph.add_edge("3", "4", key=0, aeroway="runway", ref="36R/18L")
    airport = AirportGraph(raw_graph, Proj("EPSG:32650"))
    dep_path = Path(airport, [("1", "2", 0), ("2", "3", 0)])
    arr_path = Path(airport, [("3", "2", 0), ("2", "1", 0)])

    class FakeMatcher:
        airport_graph = airport

        def map_flight(self, flight: Flight) -> Path:
            return dep_path if flight.movement == "departure" else arr_path

    dep_missing = _make_od_test_flight("dep_no_od", "departure")
    arr_missing = _make_od_test_flight("arr_no_od", "arrival")
    dep_reported = _make_od_test_flight("dep_reported", "departure", stand="999", runway="01")

    outcomes = list(
        match_batch(
            FakeMatcher(),  # type: ignore[arg-type]
            [
                (dep_missing.flight_id, dep_missing),
                (arr_missing.flight_id, arr_missing),
                (dep_reported.flight_id, dep_reported),
            ],
        )
    )

    assert (outcomes[0].stand_ref, outcomes[0].runway_ref) == ("301", "18L/36R")
    assert (outcomes[1].stand_ref, outcomes[1].runway_ref) == ("301", "18L/36R")
    assert (outcomes[2].stand_ref, outcomes[2].runway_ref) == ("999", "01")


def test_parallel_batch_matcher_matches_serial_results():
    from tests.test_path_map import straight_od_graph

    airport_graph, to_wgs84 = straight_od_graph()
    config = MatchConfig(candidate_radius=20.0, max_candidates=4, gps_sigma=5.0)
    pts = [to_wgs84.transform(450_000.0 + x, 4_428_000.0) for x in (2.0, 12.0, 22.0)]

    good_flights = [
        Flight(
            [
                {
                    "flight_id": f"dep-{idx}",
                    "timestamp": f"2026-01-01T00:0{step}:00+00:00",
                    "longitude": lon,
                    "latitude": lat,
                    "dep_stand_position": "009",
                    "org_runway": "01",
                }
                for step, (lon, lat) in enumerate(pts)
            ],
            movement="departure",
        )
        for idx in range(6)
    ]
    bad_flight = Flight(
        [
            {
                "flight_id": "bad-0",
                "timestamp": "2026-01-01T00:00:00+00:00",
                "longitude": 116.0,
                "latitude": 40.0,
            }
        ],
        movement="departure",
    )
    items = [(item.flight_id, item) for item in (*good_flights, bad_flight)]

    serial = {
        outcome.key: (
            outcome.status,
            outcome.failure_type,
            outcome.path.edge_ids if outcome.path is not None else None,
            outcome.stand_ref,
            outcome.runway_ref,
        )
        for outcome in match_batch(Matcher(airport_graph, config), items)
    }
    with ParallelBatchMatcher(airport_graph, config, workers=2, chunk_size=2) as runner:
        parallel_outcomes = list(runner.match_iter(items))
    parallel = {
        outcome.key: (
            outcome.status,
            outcome.failure_type,
            outcome.path.edge_ids if outcome.path is not None else None,
            outcome.stand_ref,
            outcome.runway_ref,
        )
        for outcome in parallel_outcomes
    }

    assert parallel == serial
    assert parallel["dep-0"][0] == "success"
    assert parallel["bad-0"][1] == MapMatchingFailure.NO_CANDIDATES.value


def test_path_od_resolves_departure_arrival_and_invalid_endpoints():
    from tests.test_path_map import straight_od_graph

    airport_graph, _ = straight_od_graph()
    stand_edge = next(iter(airport_graph.stand_to_edges["009"]))
    taxi_edge = next(iter(airport_graph.runway_to_edges["01"]))
    interface_node = next(
        node
        for node, iface in airport_graph.runway_interfaces.items()
        if taxi_edge in iface["taxiway"]
    )
    shared_node = next(node for node in taxi_edge[:2] if node != interface_node)
    stand_outer = next(node for node in stand_edge[:2] if node != shared_node)

    dep_path = Path(
        airport_graph,
        [
            DirectedEdge(stand_outer, shared_node, stand_edge[2]),
            DirectedEdge(shared_node, interface_node, taxi_edge[2]),
        ],
    )
    assert dep_path.od is not None
    assert dep_path.od.movement == "departure"
    assert dep_path.od.stand_ref == "009"
    assert dep_path.od.origin == "009"
    assert "01" in dep_path.od.runway_refs
    assert dep_path.od.destination == dep_path.od.runway_ref
    assert dep_path.od.interface_node == interface_node

    arr_path = Path(
        airport_graph,
        [
            DirectedEdge(interface_node, shared_node, taxi_edge[2]),
            DirectedEdge(shared_node, stand_outer, stand_edge[2]),
        ],
    )
    assert arr_path.od is not None
    assert arr_path.od.movement == "arrival"
    assert arr_path.od.stand_ref == "009"
    assert arr_path.od.origin == arr_path.od.runway_ref
    assert arr_path.od.destination == "009"

    # Empty or incomplete paths have no OD.
    assert Path(airport_graph, []).od is None
    assert Path(airport_graph, [DirectedEdge(stand_outer, shared_node, stand_edge[2])]).od is None
    assert Path(airport_graph, [DirectedEdge(shared_node, interface_node, taxi_edge[2])]).od is None


def test_path_trim_topology_features_and_to_record():
    from tests.test_path_map import straight_od_graph

    airport_graph, _ = straight_od_graph()
    stand_edge = next(iter(airport_graph.stand_to_edges["009"]))
    taxi_edge = next(iter(airport_graph.runway_to_edges["01"]))
    interface_node = next(
        node
        for node, iface in airport_graph.runway_interfaces.items()
        if taxi_edge in iface["taxiway"]
    )
    runway_edge = next(iter(airport_graph.runway_interfaces[interface_node]["runway"]))
    runway_other = next(node for node in runway_edge[:2] if node != interface_node)
    shared_node = next(node for node in taxi_edge[:2] if node != interface_node)
    stand_outer = next(node for node in stand_edge[:2] if node != shared_node)

    # trim_runway_edges without explicit runway_edges set
    dep_with_roll = Path(
        airport_graph,
        [
            DirectedEdge(stand_outer, shared_node, stand_edge[2]),
            DirectedEdge(shared_node, interface_node, taxi_edge[2]),
            DirectedEdge(interface_node, runway_other, runway_edge[2]),
        ],
    )
    dep_trimmed = dep_with_roll.trim_runway_edges(is_departure=True)
    assert len(dep_trimmed) == 2
    assert dep_trimmed.od is not None and dep_trimmed.od.movement == "departure"

    arr_with_roll = Path(
        airport_graph,
        [
            DirectedEdge(runway_other, interface_node, runway_edge[2]),
            DirectedEdge(interface_node, shared_node, taxi_edge[2]),
            DirectedEdge(shared_node, stand_outer, stand_edge[2]),
        ],
    )
    arr_trimmed = arr_with_roll.trim_runway_edges(is_departure=False)
    assert len(arr_trimmed) == 2
    assert arr_trimmed.od is not None and arr_trimmed.od.movement == "arrival"

    # to_record round-trips back to an identical Path
    record = dep_trimmed.to_record()
    assert record.resolve(airport_graph).edge_ids == dep_trimmed.edge_ids

    # 2-step reversal is reported in reversals and NOT flagged as closed_loop
    reversal_path = Path(
        airport_graph,
        [
            DirectedEdge(stand_outer, shared_node, stand_edge[2]),
            DirectedEdge(shared_node, stand_outer, stand_edge[2]),
            DirectedEdge(stand_outer, shared_node, stand_edge[2]),
        ],
        validate=False,
    )
    assert reversal_path.reversals == (shared_node, stand_outer)
    assert not reversal_path.has_closed_loop
    assert reversal_path.closed_loop is None

    # 3-edge cycle is flagged as closed_loop
    loop_path = Path(
        airport_graph,
        [
            DirectedEdge("A", "B", 0),
            DirectedEdge("B", "C", 0),
            DirectedEdge("C", "A", 0),
        ],
        validate=False,
    )
    assert loop_path.has_closed_loop
    assert loop_path.closed_loop == ("A", 3)
    assert loop_path.reversals == ()


def test_match_outcome_factories_and_match_batch_should_stop():
    matching_err = MatchOutcome.from_matching_error(
        "f1",
        MapMatchingError(MapMatchingFailure.NO_LEGAL_PATH, "no route"),
        observation_count=10,
        elapsed_seconds=0.2,
    )
    assert matching_err.status == "failed"
    assert matching_err.failure_type == "no_legal_path"
    assert matching_err.error_kind == "matching"
    assert matching_err.reason == "no route"

    sys_err = MatchOutcome.from_system_error("f2", RuntimeError("boom"))
    assert sys_err.status == "failed"
    assert sys_err.failure_type == "system"
    assert sys_err.error_kind == "system"
    assert "RuntimeError: boom" in (sys_err.reason or "")

    seen: list[str] = []

    class FakeMatcher:
        def map_flight(self, flight: Flight):
            seen.append(flight.flight_id)
            return object()

    flights = list(flights_with_two_flights())
    outcomes = list(
        match_batch(
            FakeMatcher(),  # type: ignore[arg-type]
            [(item.flight_id, item) for item in flights],
            should_stop=lambda: len(seen) >= 1,
        )
    )
    assert len(outcomes) == 1
    assert len(seen) == 1


def test_raw_match_input_roundtrip_preserves_matching_fields():
    from path_map.batch import _RawMatchInput

    dep = Flight(
        [
            {
                "flight_id": "CA100",
                "timestamp": "2026-01-01T00:00:00+00:00",
                "longitude": 116.591234,
                "latitude": 40.072345,
                "altitude": 120.0,
                "dep_stand_position": "301",
                "org_runway": "36R",
            },
            {
                "flight_id": "CA100",
                "timestamp": "2026-01-01T00:00:05+00:00",
                "longitude": 116.592345,
                "latitude": 40.073456,
                "altitude": 125.0,
                "dep_stand_position": "301",
                "org_runway": "36R",
            },
        ],
        movement="departure",
    )
    rebuilt = _RawMatchInput.from_flight("k1", dep).to_flight()
    assert rebuilt.flight_id == "CA100"
    assert rebuilt.movement == "departure"
    assert rebuilt.stand_ref == "301"
    assert rebuilt.runway_ref == "36R"
    assert rebuilt.od_error is None
    assert rebuilt.point_count == 2
    assert [(p.longitude, p.latitude) for p in rebuilt.observations] == [
        (116.591234, 40.072345),
        (116.592345, 40.073456),
    ]
    assert all(p.metadata == {} for p in rebuilt.observations)

    no_movement = Flight(
        [
            {
                "flight_id": "NONE1",
                "timestamp": "2026-01-01T00:00:00+00:00",
                "longitude": 116.6,
                "latitude": 40.07,
            }
        ],
        movement=None,
    )
    rebuilt_none = _RawMatchInput.from_flight("k2", no_movement).to_flight()
    assert rebuilt_none.movement is None
    assert rebuilt_none.stand_ref is None
    assert rebuilt_none.runway_ref is None


def test_prefetch_flights_streams_and_propagates_errors():
    from match_pipeline import prefetch_flights as _prefetch_flights

    flights = list(flights_with_two_flights())
    assert [f.flight_id for f in _prefetch_flights(iter(flights), maxsize=1)] == [
        f.flight_id for f in flights
    ]

    # Early exit must stop producer cleanly without deadlocking.
    gen = _prefetch_flights(iter(flights), maxsize=1)
    first = next(gen)
    gen.close()
    assert first.flight_id == flights[0].flight_id

    def failing_source():
        yield flights[0]
        raise RuntimeError("db disconnected")

    collected: list[str] = []
    with pytest.raises(RuntimeError, match="db disconnected"):
        for item in _prefetch_flights(failing_source(), maxsize=1):
            collected.append(item.flight_id)
    assert collected == [flights[0].flight_id]


def test_parallel_batch_matcher_recovers_from_broken_process_pool(monkeypatch):
    from concurrent.futures import Future
    from concurrent.futures.process import BrokenProcessPool
    from pathlib import Path as FilePath

    from airport_surface import load_graph
    from path_map.batch import ParallelBatchMatcher

    graph_path = FilePath("data/graphs/zbaa_final.json")
    if not graph_path.exists():
        pytest.skip("zbaa_final.json not present")

    airport_graph = load_graph(graph_path)
    flights = [(f"k{i}", flight) for i, flight in enumerate(flights_with_two_flights())]

    class BrokenSubmitPool:
        def __init__(self) -> None:
            self.shutdown_calls = 0

        def submit(self, _fn, _chunk, _capture):
            fut: Future = Future()
            fut.set_exception(BrokenProcessPool("simulated worker crash"))
            return fut

        def shutdown(self, *, wait: bool = True, kill_workers: bool = False) -> None:
            del wait, kill_workers
            self.shutdown_calls += 1

    created_pools: list[BrokenSubmitPool] = []

    def fake_ensure_pool(self: ParallelBatchMatcher):
        if self._pool is None:
            pool = BrokenSubmitPool()
            created_pools.append(pool)
            self._pool = pool  # type: ignore[assignment]
        return self._pool

    monkeypatch.setattr(ParallelBatchMatcher, "_ensure_pool", fake_ensure_pool)

    with ParallelBatchMatcher(airport_graph, workers=2, chunk_size=1) as runner:
        outcomes = list(runner.match_iter(flights, capture_system_errors=True))

    # Exhausts pool recoveries and falls back to serial matching without losing any flight.
    assert len(created_pools) == 4  # initial + 3 recoveries
    assert all(pool.shutdown_calls == 1 for pool in created_pools)
    assert {outcome.key for outcome in outcomes} == {"k0", "k1"}
    assert len(outcomes) == 2


def test_async_match_result_writer_batches_and_propagates_errors():
    from match_pipeline import AsyncMatchResultWriter, MatchResultWriter
    from path_map import MatchOutcome

    upserted: list[list[str]] = []

    class FakeRepo:
        def __init__(self, *, fail: bool = False) -> None:
            self.fail = fail

        def upsert_many(self, records):
            if self.fail:
                raise RuntimeError("pg write failed")
            upserted.append([r.flight_id for r in records])
            return len(records)

    writer = MatchResultWriter(
        airport_graph=object(),  # type: ignore[arg-type]
        graph_identity="g1",
        repository=FakeRepo(),  # type: ignore[arg-type]
        config={},
        source="batch",
        batch_size=2,
    )
    with AsyncMatchResultWriter(writer, max_pending_batches=2) as async_writer:
        for i in range(5):
            outcome = MatchOutcome(
                key=f"F{i}",
                observation_count=10,
                elapsed_seconds=0.01,
                failure_type="no_candidates",
                error_kind="matching",
                reason="none",
            )
            async_writer.add_outcome("departure", f"F{i}", outcome)
    assert upserted == [["F0", "F1"], ["F2", "F3"], ["F4"]]

    failing_writer = MatchResultWriter(
        airport_graph=object(),  # type: ignore[arg-type]
        graph_identity="g1",
        repository=FakeRepo(fail=True),  # type: ignore[arg-type]
        config={},
        source="batch",
        batch_size=1,
    )
    with pytest.raises(RuntimeError, match="pg write failed"):
        with AsyncMatchResultWriter(failing_writer) as async_writer:
            async_writer.add_outcome(
                "departure",
                "F0",
                MatchOutcome(
                    key="F0",
                    observation_count=10,
                    elapsed_seconds=0.01,
                    failure_type="no_candidates",
                    error_kind="matching",
                    reason="none",
                ),
            )
