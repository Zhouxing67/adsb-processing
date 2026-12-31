from __future__ import annotations

from unittest.mock import Mock

import networkx as nx
import pytest
from pyproj import Proj

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import Flight
from adsb_processing.path_map import (
    BatchStats,
    MapMatchingError,
    MapMatchingFailure,
    MatchConfig,
    MatchDiagnostics,
    Matcher,
    MatchEvaluation,
    MatchOutcome,
    ParallelBatchMatcher,
    Path,
    match_batch,
)
from adsb_processing.path_map.path import DirectedEdge


def flights_with_two_flights() -> tuple[Flight, ...]:
    from flight_builders import make_flight

    return (
        make_flight("bad", [(116.2, 40.2), (116.3, 40.3)], step_seconds=60),
        make_flight("good", [(116.0, 40.0), (116.1, 40.1)], step_seconds=60),
    )


def test_batch_continues_after_expected_match_failure():
    expected_path = Path(AirportGraph(nx.MultiGraph(), Proj("EPSG:32650")), [])

    class FakeMatcher:
        def evaluate(self, flight):
            if flight.flight_id == "bad":
                raise MapMatchingError(
                    MapMatchingFailure.NO_CANDIDATES,
                    "This text is deliberately unrelated to the failure code",
                )
            return MatchEvaluation(expected_path, MatchDiagnostics("no_path"), None)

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
        def evaluate(self, flight):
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
    from flight_builders import make_flight

    return make_flight(flight_id, [(116.6, 40.07)], movement=movement, stand=stand, runway=runway)


def test_batch_infers_missing_stand_and_runway_from_path():
    raw_graph = nx.MultiGraph()
    raw_graph.add_edge("1", "2", key=0, aeroway="parking_position", ref="301")
    raw_graph.add_edge("2", "3", key=0, aeroway="taxiway")
    raw_graph.add_edge("3", "4", key=0, aeroway="runway", ref="36R/18L")
    airport = AirportGraph(raw_graph, Proj("EPSG:32650"))
    dep_path = Path(airport, [("1", "2", 0), ("2", "3", 0)])
    arr_path = Path(airport, [("3", "2", 0), ("2", "1", 0)])

    class FakeMatcher:
        def evaluate(self, flight: Flight):
            path = dep_path if flight.movement == "departure" else arr_path
            return MatchEvaluation(path, MatchDiagnostics("accepted"), None)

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

    from flight_builders import make_flight

    good_flights = [
        make_flight(
            f"dep-{idx}",
            pts,
            movement="departure",
            step_seconds=60,
            stand="009",
            runway="01",
        )
        for idx in range(6)
    ]
    bad_flight = make_flight("bad-0", [(116.0, 40.0)], movement="departure")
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
        good_flights[0].stand = "wrong"
        good_flights[0].runway = "99"
        ordinary, = runner.match_iter(items[:1])
        assert ordinary.status == "failed"
        assert ordinary.diagnostics.decoded_od.stand == "009"
        assert ordinary.diagnostics.decoded_od.runway != "99"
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
        iface.node
        for iface in airport_graph.iter_runway_interfaces()
        if taxi_edge in iface.taxiway_edges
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
    iface = next(
        item
        for item in airport_graph.iter_runway_interfaces()
        if taxi_edge in item.taxiway_edges
    )
    interface_node = iface.node
    runway_edge = iface.runway_edges[0]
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
        def evaluate(self, flight: Flight):
            seen.append(flight.flight_id)
            path = Path(AirportGraph(nx.MultiGraph(), Proj("EPSG:32650")), [])
            return MatchEvaluation(path, MatchDiagnostics("no_path"), None)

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
    from flight_builders import make_flight

    from adsb_processing.path_map.batch import _RawMatchInput

    dep = make_flight(
        "CA100",
        [(116.591234, 40.072345), (116.592345, 40.073456)],
        movement="departure",
        step_seconds=5,
        stand="301",
        runway="36R",
        observation_metadata=[{"altitude": 120.0}, {"altitude": 125.0}],
    )
    rebuilt = _RawMatchInput.from_flight("k1", dep).to_match_track()
    assert rebuilt.flight_id == "CA100"
    assert rebuilt.movement == "departure"
    assert rebuilt.stand_ref == "301"
    assert rebuilt.runway_ref == "36R"
    assert rebuilt.od_error is None
    assert rebuilt.point_count == 2
    assert [(p.longitude, p.latitude) for p in rebuilt.points] == [
        (116.591234, 40.072345),
        (116.592345, 40.073456),
    ]
    assert all(p.track is None for p in rebuilt.points)

    no_movement = make_flight("NONE1", [(116.6, 40.07)], movement=None)
    rebuilt_none = _RawMatchInput.from_flight("k2", no_movement).to_match_track()
    assert rebuilt_none.movement is None
    assert rebuilt_none.stand_ref is None
    assert rebuilt_none.runway_ref is None


def test_prefetch_iter_streams_and_propagates_errors():
    from adsb_processing.match_pipeline import prefetch_iter as _prefetch_iter

    flights = list(flights_with_two_flights())
    assert [f.flight_id for f in _prefetch_iter(iter(flights), maxsize=1)] == [
        f.flight_id for f in flights
    ]

    # Early exit must stop producer cleanly without deadlocking.
    gen = _prefetch_iter(iter(flights), maxsize=1)
    first = next(gen)
    gen.close()
    assert first.flight_id == flights[0].flight_id

    def failing_source():
        yield flights[0]
        raise RuntimeError("db disconnected")

    collected: list[str] = []
    with pytest.raises(RuntimeError, match="db disconnected"):
        for item in _prefetch_iter(failing_source(), maxsize=1):
            collected.append(item.flight_id)
    assert collected == [flights[0].flight_id]


def test_parallel_batch_matcher_recovers_from_broken_process_pool(monkeypatch):
    from concurrent.futures import Future
    from concurrent.futures.process import BrokenProcessPool

    from flight_builders import make_flight

    from adsb_processing.path_map.batch import ParallelBatchMatcher
    from tests.test_path_map import straight_od_graph

    airport_graph, to_wgs84 = straight_od_graph()
    config = MatchConfig(candidate_radius=20.0, max_candidates=4, gps_sigma=5.0)
    pts = [to_wgs84.transform(450_000.0 + x, 4_428_000.0) for x in (2.0, 12.0, 22.0)]
    good = make_flight(
        "good", pts, movement="departure", step_seconds=60, stand="009", runway="01"
    )
    bad = make_flight("bad", [(116.0, 40.0)], movement="departure")
    flights = [("k0", good), ("k1", bad)]

    serial_list = list(
        match_batch(Matcher(airport_graph, config), flights, capture_system_errors=True)
    )
    serial = {o.key: o for o in serial_list}
    assert serial["k0"].status == "success"
    assert serial["k1"].status == "failed" and serial["k1"].failure_type == "no_candidates"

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

    with ParallelBatchMatcher(airport_graph, config, workers=2, chunk_size=1) as runner:
        outcomes = list(runner.match_iter(flights, capture_system_errors=True))

    # Exhausts pool recoveries and falls back to serial matching without losing any flight.
    assert len(created_pools) == 4  # initial + 3 recoveries
    assert all(pool.shutdown_calls == 1 for pool in created_pools)
    assert len(outcomes) == 2
    assert {outcome.key for outcome in outcomes} == {"k0", "k1"}

    recovered = {o.key: o for o in outcomes}
    for key, s_out in serial.items():
        r_out = recovered[key]
        assert r_out.status == s_out.status
        assert (r_out.path.edge_ids if r_out.path else None) == (
            s_out.path.edge_ids if s_out.path else None
        )
        assert r_out.failure_type == s_out.failure_type
        assert r_out.failure_type != "system"
        assert r_out.diagnostics == s_out.diagnostics
        assert r_out.observation_count == s_out.observation_count
        assert (r_out.stand_ref, r_out.runway_ref) == (s_out.stand_ref, s_out.runway_ref)
        if s_out.status == "success":
            assert s_out.coverage_ratio is not None and r_out.coverage_ratio is not None
            assert s_out.max_gap_m is not None and r_out.max_gap_m is not None
            assert r_out.coverage_ratio == pytest.approx(s_out.coverage_ratio, rel=0, abs=1e-9)
            assert r_out.max_gap_m == pytest.approx(s_out.max_gap_m, rel=0, abs=1e-6)
        else:
            assert s_out.coverage_ratio is None and r_out.coverage_ratio is None
            assert s_out.max_gap_m is None and r_out.max_gap_m is None


def test_async_match_result_writer_batches_and_propagates_errors():
    from adsb_processing.match_pipeline import AsyncMatchResultWriter, MatchResultWriter
    from adsb_processing.path_map import MatchOutcome

    upserted: list[list[str]] = []

    class FakeWriter(MatchResultWriter):
        def __init__(self, *, fail: bool = False, batch_size: int = 2) -> None:
            super().__init__(
                airport_graph=object(),  # type: ignore[arg-type]
                graph_identity="g1",
                repository=object(),  # type: ignore[arg-type]
                config={},
                batch_size=batch_size,
            )
            self.fail = fail

        def write_batch(self, items):
            if self.fail:
                raise RuntimeError("pg write failed")
            upserted.append([item.record.flight_id for item in items])
            return len(items)

    writer = FakeWriter(batch_size=2)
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

    failing_writer = FakeWriter(fail=True, batch_size=1)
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


@pytest.mark.parametrize("workers", [1, 3])
def test_match_iter_rejects_invalid_per_run_chunk_size(workers):
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    with ParallelBatchMatcher(graph, workers=workers) as matcher:
        with pytest.raises(ValueError, match="chunk_size"):
            list(matcher.match_iter([], chunk_size=0))


def test_parallel_chunk_override_is_per_run(monkeypatch):
    from concurrent.futures import Future

    from adsb_processing.path_map.batch import _RawMatchOutcome

    submitted_sizes = []

    class RecordingPool:
        def submit(self, _function, chunk, _capture):
            submitted_sizes.append(len(chunk))
            future = Future()
            future.set_result([
                _RawMatchOutcome(
                    key=item.key, observation_count=2, elapsed_seconds=0,
                    failure_type="no_candidates",
                ) for item in chunk
            ])
            return future

    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    pool = RecordingPool()
    monkeypatch.setattr(ParallelBatchMatcher, "_ensure_pool", lambda _self: pool)
    flights = [(str(i), flights_with_two_flights()[0]) for i in range(7)]
    matcher = ParallelBatchMatcher(graph, workers=2, chunk_size=4)
    assert len(list(matcher.match_iter(flights, chunk_size=1))) == 7
    assert submitted_sizes == [1] * 7
    submitted_sizes.clear()
    assert len(list(matcher.match_iter(flights))) == 7
    assert sorted(submitted_sizes) == [3, 4]
    assert matcher.chunk_size == 4


@pytest.mark.parametrize("interval", [0, 1, 200, 1500])
def test_pipeline_progress_is_independent_of_transaction_size(monkeypatch, interval):
    from adsb_processing.match_pipeline import MatchPipelineSession, MatchResultWriter
    from adsb_processing.match_pipeline.report import PipelineStats

    sizes = []
    progress = []

    monkeypatch.setattr(
        MatchResultWriter,
        "write_batch",
        lambda _self, items: sizes.append(len(items)) or len(items),
    )

    def outcomes(_matcher, inputs, **_kwargs):
        for key, _flight in inputs:
            yield MatchOutcome.from_system_error(key, ValueError("bad data"))

    monkeypatch.setattr("adsb_processing.match_pipeline.runner.match_batch", outcomes)
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    perf = PipelineStats()
    flight = flights_with_two_flights()[0]
    with MatchPipelineSession(graph, object(), workers=1) as pipeline:  # type: ignore[arg-type]
        monkeypatch.setattr("adsb_processing.match_pipeline.runner.Matcher", Mock())
        stats = pipeline.run(
            ((str(i), flight) for i in range(2001)),
            resolve_identity=lambda key: ("arrival", key),
            progress_interval=interval,
            on_progress=lambda n, _stats: progress.append(n),
            performance=perf,
        )
    assert progress == (list(range(interval, 2002, interval)) if interval else [])
    assert sizes == [1000, 1000, 1]
    assert perf.written_flights == stats.counts["failed"] == 2001
    assert perf.write_batches == 3


def test_pipeline_strategy_chunking_and_cancellation(monkeypatch):
    from adsb_processing.match_pipeline import MatchPipelineSession, MatchResultWriter

    monkeypatch.setattr(MatchResultWriter, "write_batch", lambda _self, items: len(items))

    class Repository:
        pass

    from shapely.geometry import LineString

    raw = nx.MultiGraph()
    raw.add_node("1", pos=(116.0, 40.0))
    raw.add_node("2", pos=(116.001, 40.001))
    raw.add_edge("1", "2", geometry=LineString([(116.0, 40.0), (116.001, 40.001)]))
    graph = AirportGraph(raw, Proj("EPSG:32650"))
    chunk_sizes = []

    def parallel(_self, items, *, chunk_size, **_kwargs):
        chunk_sizes.append(chunk_size)
        for key, _flight in items:
            yield MatchOutcome.from_system_error(key, RuntimeError("bad input"))

    monkeypatch.setattr(ParallelBatchMatcher, "match_iter", parallel)
    monkeypatch.setattr(
        Matcher,
        "evaluate",
        lambda _self, _flight: MatchEvaluation(
            Path(graph, [("1", "2", 0)]), MatchDiagnostics("accepted"), None
        ),
    )
    session = MatchPipelineSession(graph, Repository(), workers=4)
    flights = list(flights_with_two_flights())
    for item in flights:
        item.stand = "009"
        item.runway = "01"
    def inputs():
        return iter((item.flight_id, item) for item in flights)

    def identity(key):
        return "departure", key
    with session:
        assert session.run(inputs(), resolve_identity=identity, total_hint=2).counts["success"] == 2
        assert chunk_sizes == []  # Cold, tiny work avoids starting a process pool.
        session.run(inputs(), resolve_identity=identity, total_hint=64)
        session.run(inputs(), resolve_identity=identity, total_hint=16)
        session.run(inputs(), resolve_identity=identity, total_hint=10000)
        assert chunk_sizes == [4, 1, 32]
        stats = session.run(inputs(), resolve_identity=identity, should_stop=lambda: True)
        assert stats.counts.total() == 0
        assert chunk_sizes == [4, 1, 32]


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_worker_and_serial_ignore_runway_end_track(movement):
    from adsb_processing.path_map.batch import _RawMatchInput
    from tests.test_path_map import make_flight, straight_od_graph

    airport, transform = straight_od_graph()
    points = [(450_002, 4_428_000), (450_015, 4_428_000)]
    if movement == "arrival":
        points.reverse()
    flight = make_flight(transform, points, movement=movement)
    flight.runway = None
    for obs in flight.observations:
        obs.metadata["track"] = 190
    worker = _RawMatchInput.from_flight("test", flight).to_match_track()
    assert [p.track for p in worker.points] == [190.0, 190.0]
    matcher = Matcher(airport, MatchConfig(candidate_radius=1.0))
    for sample in (flight, worker):
        outcome, = match_batch(matcher, [("test", sample)])
        assert outcome.status == "success"
        assert outcome.runway_ref == "01/19"
        assert outcome.diagnostics.decoded_od.runway is None


def test_report_io_failure_preserves_pipeline_exception_and_workbench_result(tmp_path, monkeypatch):
    from adsb_processing.match_pipeline.report import MatchReport

    def fail_write(self, directory):
        raise OSError("disk full")

    monkeypatch.setattr(MatchReport, "_write", fail_write)
    with pytest.raises(RuntimeError, match="write failed"):
        with MatchReport("cli", 1).record(tmp_path / "failed", "graph"):
            raise RuntimeError("write failed")

    with pytest.raises(OSError, match="disk full"):
        with MatchReport("cli", 1).record(tmp_path / "completed", "graph"):
            pass

    report = MatchReport("workbench", 1)
    with report.record(tmp_path, "graph", task_id="task"):
        report.stats.add("success")
    assert report.summary["status"] == "completed"
    assert report.summary["matched_flights"] == 1
