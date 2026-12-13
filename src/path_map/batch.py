"""Shared streaming batch execution and summary for matching callers."""

from __future__ import annotations

import gc
import logging
import os
from array import array
from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, wait
from concurrent.futures.process import BrokenProcessPool as StdlibBrokenProcessPool
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import partial
from time import perf_counter
from typing import Any

from loky import BrokenProcessPool as LokyBrokenProcessPool
from loky import ProcessPoolExecutor as LokyProcessPoolExecutor
from pyproj import Proj

from airport_surface import AirportGraph
from flight import Flight, FlightObservation

from .engine.runway_direction import infer_single_runway_ref, runway_track_sample
from .matcher import Matcher
from .models import MapMatchingError, MatchConfig, MatchDiagnostics
from .path import EdgeId, Path
from .quality import evaluate_path_coverage

DEFAULT_MAX_WORKERS = 12
DEFAULT_CHUNK_SIZE = 32
MAX_POOL_RECOVERIES = 3
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)
_POOL_BROKEN_ERRORS = (LokyBrokenProcessPool, StdlibBrokenProcessPool)
_WORKER_THREAD_ENV = {
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1",
}
logger = logging.getLogger(__name__)

type FlightSource = Flight | Callable[[], Flight]
type StopCheck = Callable[[], bool]
type _ChunkFuture = Future[list[_RawMatchOutcome]]


def default_match_workers() -> int:
    """Return a balanced default worker count for CPU-bound batch matching."""
    return max(1, min(os.cpu_count() or 1, DEFAULT_MAX_WORKERS))


# ------------------------------------------------------------------
# Outcome & summary models
# ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MatchOutcome:
    key: str
    observation_count: int | None
    elapsed_seconds: float
    path: Path | None = None
    reason: str | None = None
    failure_type: str | None = None
    error_kind: str | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    coverage_ratio: float | None = None
    max_gap_m: float | None = None
    diagnostics: MatchDiagnostics | None = None

    def diagnostics_record(self) -> dict[str, Any] | None:
        return asdict(self.diagnostics) if self.diagnostics else None

    @property
    def status(self) -> str:
        return "success" if self.failure_type is None else "failed"

    @classmethod
    def succeeded(
        cls,
        key: str,
        path: Path,
        *,
        observation_count: int | None,
        elapsed_seconds: float,
        stand_ref: str | None = None,
        runway_ref: str | None = None,
        coverage_ratio: float | None = None,
        max_gap_m: float | None = None,
        diagnostics: MatchDiagnostics | None = None,
    ) -> MatchOutcome:
        return cls(
            key=key,
            observation_count=observation_count,
            elapsed_seconds=elapsed_seconds,
            path=path,
            stand_ref=stand_ref,
            runway_ref=runway_ref,
            coverage_ratio=coverage_ratio,
            max_gap_m=max_gap_m,
            diagnostics=diagnostics,
        )

    @classmethod
    def from_matching_error(
        cls,
        key: str,
        error: MapMatchingError,
        *,
        observation_count: int | None = None,
        elapsed_seconds: float = 0.0,
        stand_ref: str | None = None,
        runway_ref: str | None = None,
    ) -> MatchOutcome:
        return cls(
            key=key,
            observation_count=observation_count,
            elapsed_seconds=elapsed_seconds,
            reason=str(error),
            diagnostics=error.diagnostics,
            failure_type=error.code.value,
            error_kind="matching",
            stand_ref=stand_ref,
            runway_ref=runway_ref,
        )

    @classmethod
    def from_system_error(
        cls,
        key: str,
        error: Exception,
        *,
        observation_count: int | None = None,
        elapsed_seconds: float = 0.0,
        stand_ref: str | None = None,
        runway_ref: str | None = None,
    ) -> MatchOutcome:
        return cls(
            key=key,
            observation_count=observation_count,
            elapsed_seconds=elapsed_seconds,
            reason=f"系统异常（非正常匹配失败）：{type(error).__name__}: {error}",
            failure_type="system",
            error_kind="system",
            stand_ref=stand_ref,
            runway_ref=runway_ref,
        )


@dataclass(slots=True)
class BatchStats:
    """Accumulate completed match outcomes (success / failed) and timing."""

    counts: Counter[str] = field(default_factory=Counter)
    failures: Counter[str] = field(default_factory=Counter)
    matching_seconds: float = 0.0

    def add(
        self, status: str, failure_type: str | None = None, elapsed_seconds: float = 0.0
    ) -> None:
        self.counts[status] += 1
        self.matching_seconds += elapsed_seconds
        if status == "failed":
            self.failures[failure_type or status] += 1

    def merge(self, other: BatchStats) -> None:
        self.counts.update(other.counts)
        self.failures.update(other.failures)
        self.matching_seconds += other.matching_seconds

    def summary(self) -> dict[str, Any]:
        matched = self.counts["success"]
        failed = self.counts["failed"]
        completed = matched + failed
        return {
            "total_flights": self.counts.total(),
            "matched_flights": matched,
            "failed_flights": failed,
            "success_rate": matched / completed if completed else None,
            "failure_counts": dict(self.failures),
            "matching_seconds": self.matching_seconds,
        }


# ------------------------------------------------------------------
# Serial streaming execution
# ------------------------------------------------------------------


def _match_one(
    matcher: Matcher,
    key: str,
    source: FlightSource,
    *,
    trajectory_only: bool,
    capture_system_errors: bool,
) -> MatchOutcome:
    started = perf_counter()
    count: int | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    try:
        flight = source if isinstance(source, Flight) else source()
        count = flight.point_count
        if not trajectory_only:
            stand_ref = flight.stand_ref
            runway_ref = flight.runway_ref
        # Reset timer after lazy loading so elapsed_seconds reflects matching time only.
        started = perf_counter()
        if trajectory_only:
            path, diagnostics = matcher.match_with_diagnostics(flight, trajectory_only=True)
            if diagnostics.phase1_result != "direction_mismatch":
                departure = flight.movement == "departure"
                stand_ref, runway = path.endpoints(is_departure=departure)
                if runway:
                    node, refs = runway
                    runway_ref = infer_single_runway_ref(
                        path.airport_graph,
                        flight,
                        refs,
                        is_departure=departure,
                        interface_node=node,
                    )
        else:
            path, diagnostics = matcher.match_with_diagnostics(flight)
        if not trajectory_only and (od := path.od) is not None:
            if not stand_ref:
                stand_ref = od.stand_ref
            if not runway_ref:
                runway_ref = (
                    infer_single_runway_ref(
                        path.airport_graph,
                        flight,
                        od.runway_refs,
                        is_departure=od.movement == "departure",
                        interface_node=od.interface_node,
                    )
                    or od.runway_ref
                )
        coverage_ratio: float | None = None
        max_gap_m: float | None = None
        try:
            coverage = evaluate_path_coverage(
                path, flight, edge_xy_lookup=matcher.index.projected_edge_xy
            )
            coverage_ratio = coverage.coverage_ratio
            max_gap_m = coverage.max_gap_m
        except (AttributeError, KeyError, ValueError):
            pass
    except MapMatchingError as error:
        return MatchOutcome.from_matching_error(
            key,
            error,
            observation_count=count,
            elapsed_seconds=perf_counter() - started,
            stand_ref=stand_ref,
            runway_ref=runway_ref,
        )
    except Exception as error:
        if not capture_system_errors:
            raise
        return MatchOutcome.from_system_error(
            key,
            error,
            observation_count=count,
            elapsed_seconds=perf_counter() - started,
            stand_ref=stand_ref,
            runway_ref=runway_ref,
        )
    return MatchOutcome.succeeded(
        key,
        path,
        observation_count=count,
        elapsed_seconds=perf_counter() - started,
        stand_ref=stand_ref,
        runway_ref=runway_ref,
        coverage_ratio=coverage_ratio,
        max_gap_m=max_gap_m,
        diagnostics=diagnostics,
    )


def match_batch(
    matcher: Matcher,
    flights: Iterable[tuple[str, FlightSource]],
    *,
    trajectory_only: bool = False,
    capture_system_errors: bool = False,
    should_stop: StopCheck | None = None,
) -> Iterator[MatchOutcome]:
    """Match ordered inputs one by one; callers can supply a lazy flight loader."""
    for key, source in flights:
        if should_stop is not None and should_stop():
            break
        yield _match_one(
            matcher,
            key,
            source,
            trajectory_only=trajectory_only,
            capture_system_errors=capture_system_errors,
        )


# ------------------------------------------------------------------
# Multiprocess worker internals (top-level for spawn pickling)
# ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _RawMatchOutcome:
    """Pickle-friendly match result carrying edge IDs instead of an AirportGraph-bound Path."""

    key: str
    observation_count: int | None
    elapsed_seconds: float
    edge_ids: tuple[EdgeId, ...] | None = None
    reason: str | None = None
    failure_type: str | None = None
    error_kind: str | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    coverage_ratio: float | None = None
    max_gap_m: float | None = None
    diagnostics: MatchDiagnostics | None = None

    @classmethod
    def from_outcome(cls, outcome: MatchOutcome) -> _RawMatchOutcome:
        return cls(
            key=outcome.key,
            observation_count=outcome.observation_count,
            elapsed_seconds=outcome.elapsed_seconds,
            edge_ids=outcome.path.edge_ids if outcome.path is not None else None,
            reason=outcome.reason,
            failure_type=outcome.failure_type,
            error_kind=outcome.error_kind,
            stand_ref=outcome.stand_ref,
            runway_ref=outcome.runway_ref,
            coverage_ratio=outcome.coverage_ratio,
            max_gap_m=outcome.max_gap_m,
            diagnostics=outcome.diagnostics,
        )

    def materialize(self, airport_graph: AirportGraph) -> MatchOutcome:
        path = (
            Path(airport_graph, self.edge_ids, validate=False)
            if self.edge_ids is not None
            else None
        )
        return MatchOutcome(
            key=self.key,
            observation_count=self.observation_count,
            elapsed_seconds=self.elapsed_seconds,
            path=path,
            reason=self.reason,
            failure_type=self.failure_type,
            error_kind=self.error_kind,
            stand_ref=self.stand_ref,
            runway_ref=self.runway_ref,
            coverage_ratio=self.coverage_ratio,
            max_gap_m=self.max_gap_m,
            diagnostics=self.diagnostics,
        )


@dataclass(frozen=True, slots=True)
class _RawMatchInput:
    """Compact pickle-friendly flight payload carrying only matching fields."""

    key: str
    flight_id: str
    movement: str | None
    org_runway: str | None
    dst_runway: str | None
    dep_stand_position: str | None
    arr_stand_position: str | None
    od_error: str | None
    longitudes: array[float]
    latitudes: array[float]
    track_sample: tuple[int, float] | None

    @classmethod
    def from_flight(cls, key: str, flight: Flight) -> _RawMatchInput:
        obs = flight.observations
        return cls(
            key=key,
            flight_id=flight.flight_id,
            movement=flight.movement,
            org_runway=flight.org_runway,
            dst_runway=flight.dst_runway,
            dep_stand_position=flight.dep_stand_position,
            arr_stand_position=flight.arr_stand_position,
            od_error=flight.od_error,
            track_sample=runway_track_sample(flight, is_departure=flight.movement == "departure"),
            longitudes=array("d", (point.longitude for point in obs)),
            latitudes=array("d", (point.latitude for point in obs)),
        )

    def to_flight(self) -> Flight:
        flight_id = self.flight_id
        observations = tuple(
            FlightObservation(
                flight_id=flight_id,
                timestamp=_EPOCH_UTC,
                longitude=lon,
                latitude=lat,
            )
            for lon, lat in zip(self.longitudes, self.latitudes)
        )
        if self.track_sample is not None:
            index, track = self.track_sample
            observations[index].metadata["track"] = track
        return Flight(
            flight_id=flight_id,
            movement=self.movement,
            observations=observations,
            org_runway=self.org_runway,
            dst_runway=self.dst_runway,
            dep_stand_position=self.dep_stand_position,
            arr_stand_position=self.arr_stand_position,
            od_error=self.od_error,
        )


_WORKER_MATCHER: Matcher | None = None


def _init_match_worker(graph_payload: tuple[Any, str], config: MatchConfig) -> None:
    global _WORKER_MATCHER
    # Disable cyclic GC in dedicated match workers: all per-flight data structures are
    # acyclic (freed immediately by refcounting), and CPython 3.13 on Windows can hit
    # spurious 0xc0000005 access violations during cyclic GC sweeps in spawned workers.
    gc.disable()
    raw_graph, projection_srs = graph_payload
    airport_graph = AirportGraph(raw_graph, Proj(projection_srs))
    matcher = Matcher(airport_graph, config)
    _ = matcher._directed_router  # Warm up dual-graph CSR once per worker process.
    _WORKER_MATCHER = matcher


def _match_worker_chunk(
    items: list[_RawMatchInput],
    capture_system_errors: bool,
    *,
    trajectory_only: bool = False,
) -> list[_RawMatchOutcome]:
    matcher = _WORKER_MATCHER
    assert matcher is not None
    flights = ((item.key, item.to_flight()) for item in items)
    return [
        _RawMatchOutcome.from_outcome(outcome)
        for outcome in match_batch(
            matcher,
            flights,
            trajectory_only=trajectory_only,
            capture_system_errors=capture_system_errors,
        )
    ]


# ------------------------------------------------------------------
# Managed parallel execution
# ------------------------------------------------------------------


class ParallelBatchMatcher:
    """Reusable multiprocess worker pool for matching many flights on one immutable graph."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        config: MatchConfig = MatchConfig(),
        *,
        workers: int | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        resolved_workers = default_match_workers() if workers is None else workers
        if resolved_workers < 1:
            raise ValueError("workers must be >= 1")
        if chunk_size < 1:
            raise ValueError("chunk_size must be >= 1")
        self.airport_graph = airport_graph
        self.config = config
        self.workers = resolved_workers
        self.chunk_size = chunk_size
        self._pool: LokyProcessPoolExecutor | None = None
        self._serial_matcher: Matcher | None = None

    def match_iter(
        self,
        flights: Iterable[tuple[str, Flight]],
        *,
        trajectory_only: bool = False,
        capture_system_errors: bool = False,
        should_stop: StopCheck | None = None,
        chunk_size: int | None = None,
    ) -> Iterator[MatchOutcome]:
        """Stream flights through serial (workers=1, ordered) or worker pool (unordered)."""
        resolved_chunk_size = self.chunk_size if chunk_size is None else chunk_size
        if resolved_chunk_size < 1:
            raise ValueError("chunk_size must be >= 1")
        if self.workers == 1:
            yield from self._match_iter_serial(
                flights,
                trajectory_only=trajectory_only,
                capture_system_errors=capture_system_errors,
                should_stop=should_stop,
            )
            return
        yield from self._match_iter_parallel(
            flights,
            chunk_size=resolved_chunk_size,
            trajectory_only=trajectory_only,
            capture_system_errors=capture_system_errors,
            should_stop=should_stop,
        )

    def close(self, *, cancel_futures: bool = True) -> None:
        pool = self._pool
        self._pool = None
        if pool is not None:
            pool.shutdown(wait=True, kill_workers=cancel_futures)

    def __enter__(self) -> ParallelBatchMatcher:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _ensure_pool(self) -> LokyProcessPoolExecutor:
        if self._pool is None:
            payload = (self.airport_graph.graph, self.airport_graph.projection.srs)
            self._pool = LokyProcessPoolExecutor(
                max_workers=self.workers,
                initializer=_init_match_worker,
                initargs=(payload, self.config),
                env=_WORKER_THREAD_ENV,
            )
        return self._pool

    def _match_iter_serial(
        self,
        flights: Iterable[tuple[str, Flight]],
        *,
        trajectory_only: bool,
        capture_system_errors: bool,
        should_stop: StopCheck | None,
    ) -> Iterator[MatchOutcome]:
        if self._serial_matcher is None:
            self._serial_matcher = Matcher(self.airport_graph, self.config)
        yield from match_batch(
            self._serial_matcher,
            flights,
            trajectory_only=trajectory_only,
            capture_system_errors=capture_system_errors,
            should_stop=should_stop,
        )

    def _match_iter_parallel(
        self,
        flights: Iterable[tuple[str, Flight]],
        *,
        chunk_size: int,
        trajectory_only: bool,
        capture_system_errors: bool,
        should_stop: StopCheck | None,
    ) -> Iterator[MatchOutcome]:
        pool = self._ensure_pool()
        max_in_flight = self.workers * 2
        in_flight: dict[_ChunkFuture, list[_RawMatchInput]] = {}
        retry_queue: deque[list[_RawMatchInput]] = deque()
        recoveries = 0
        serial_fallback = False

        def _reset_pool(failed_chunks: list[list[_RawMatchInput]]) -> None:
            nonlocal pool, recoveries, serial_fallback
            for pending_fut, pending_chunk in list(in_flight.items()):
                pending_fut.cancel()
                failed_chunks.append(pending_chunk)
            in_flight.clear()
            self.close(cancel_futures=True)
            retry_queue.extendleft(reversed(failed_chunks))
            if should_stop is not None and should_stop():
                return
            if recoveries < MAX_POOL_RECOVERIES:
                recoveries += 1
                logger.warning(
                    "loky worker terminated abruptly; rebuilding pool (%d/%d) for %d chunks",
                    recoveries,
                    MAX_POOL_RECOVERIES,
                    len(failed_chunks),
                )
                pool = self._ensure_pool()
            else:
                logger.warning(
                    "loky worker pool failed %d times; falling back to serial matching",
                    recoveries,
                )
                serial_fallback = True

        def _submit(items: list[_RawMatchInput]) -> None:
            try:
                fut = pool.submit(
                    partial(_match_worker_chunk, trajectory_only=trajectory_only),
                    items,
                    capture_system_errors,
                )
                in_flight[fut] = items
            except _POOL_BROKEN_ERRORS:
                _reset_pool([items])

        def _drain_one_wave() -> Iterator[MatchOutcome]:
            done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
            done_list = list(done)
            for idx, future in enumerate(done_list):
                chunk_items = in_flight.pop(future)
                try:
                    raw_outcomes = future.result()
                except _POOL_BROKEN_ERRORS:
                    rest = [in_flight.pop(other) for other in done_list[idx + 1 :]]
                    _reset_pool([chunk_items, *rest])
                    return
                for raw in raw_outcomes:
                    yield raw.materialize(self.airport_graph)

        def _flush_retries_serially() -> Iterator[MatchOutcome]:
            while retry_queue and not (should_stop is not None and should_stop()):
                pending = retry_queue.popleft()
                yield from self._match_iter_serial(
                    ((item.key, item.to_flight()) for item in pending),
                    trajectory_only=trajectory_only,
                    capture_system_errors=capture_system_errors,
                    should_stop=should_stop,
                )

        chunk: list[_RawMatchInput] = []
        try:
            flight_iter = iter(flights)
            for key, flight in flight_iter:
                if should_stop is not None and should_stop():
                    return
                if serial_fallback:
                    yield from _flush_retries_serially()
                    yield from self._match_iter_serial(
                        [(key, flight)],
                        trajectory_only=trajectory_only,
                        capture_system_errors=capture_system_errors,
                        should_stop=should_stop,
                    )
                    yield from self._match_iter_serial(
                        flight_iter,
                        trajectory_only=trajectory_only,
                        capture_system_errors=capture_system_errors,
                        should_stop=should_stop,
                    )
                    return
                chunk.append(_RawMatchInput.from_flight(key, flight))
                if len(chunk) >= chunk_size:
                    _submit(chunk)
                    chunk = []
                    while not serial_fallback and (len(in_flight) >= max_in_flight or retry_queue):
                        if should_stop is not None and should_stop():
                            return
                        while (
                            retry_queue and len(in_flight) < max_in_flight and not serial_fallback
                        ):
                            _submit(retry_queue.popleft())
                        if in_flight and not serial_fallback:
                            yield from _drain_one_wave()

            if should_stop is not None and should_stop():
                return
            if chunk:
                retry_queue.append(chunk) if serial_fallback else _submit(chunk)

            while in_flight or retry_queue:
                if should_stop is not None and should_stop():
                    return
                if serial_fallback:
                    yield from _flush_retries_serially()
                    return
                while retry_queue and len(in_flight) < max_in_flight and not serial_fallback:
                    _submit(retry_queue.popleft())
                if in_flight and not serial_fallback:
                    yield from _drain_one_wave()
        finally:
            for future in in_flight:
                future.cancel()
