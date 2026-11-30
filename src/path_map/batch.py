"""Shared streaming batch execution and summary for matching callers."""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from pyproj import Proj

from airport_surface import AirportGraph
from flight import Flight

from .matcher import Matcher
from .models import MapMatchingError, MatchConfig
from .path import EdgeId, Path
from .recovery import parse_runway_refs


def _infer_stand_ref(
    airport_graph: AirportGraph,
    path: Path,
    movement: str | None,
) -> str | None:
    if not path.edges or movement not in ("departure", "arrival"):
        return None
    stand_edge = path.edges[0] if movement == "departure" else path.edges[-1]
    return airport_graph.stand_for_edge(stand_edge.id)


def _infer_runway_ref(
    airport_graph: AirportGraph,
    path: Path,
    movement: str | None,
) -> str | None:
    if not path.edges or movement not in ("departure", "arrival"):
        return None
    if movement == "departure":
        interface_node = path.edges[-1].to_
        boundary_edge = path.edges[-1].id
    else:
        interface_node = path.edges[0].from_
        boundary_edge = path.edges[0].id
    refs: set[str] = set()
    interface = airport_graph.runway_interfaces.get(interface_node)
    if interface is not None:
        for edge_id in interface["runway"]:
            refs.update(parse_runway_refs(airport_graph.graph.edges[edge_id].get("ref")))
    if not refs:
        edge_runways = airport_graph.runways_for_edge(boundary_edge)
        if edge_runways:
            refs.update(edge_runways)
    return "/".join(sorted(refs)) if refs else None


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

    @property
    def status(self) -> str:
        return "success" if self.failure_type is None else "failed"


def match_batch(
    matcher: Matcher,
    flights: Iterable[tuple[str, Flight | Callable[[], Flight]]],
    *,
    capture_system_errors: bool = False,
) -> Iterator[MatchOutcome]:
    """Match ordered inputs one by one; callers can supply a lazy flight loader."""
    for key, source in flights:
        started = perf_counter()
        count = None
        stand_ref = None
        runway_ref = None
        try:
            flight = source if isinstance(source, Flight) else source()
            count = flight.point_count
            stand_ref = flight.stand_ref
            runway_ref = flight.runway_ref
            started = perf_counter()
            path = matcher.map_flight(flight)
            if hasattr(matcher, "airport_graph") and isinstance(path, Path):
                if not stand_ref:
                    stand_ref = _infer_stand_ref(matcher.airport_graph, path, flight.movement)
                if not runway_ref:
                    runway_ref = _infer_runway_ref(matcher.airport_graph, path, flight.movement)
        except MapMatchingError as error:
            reason = str(error)
            yield MatchOutcome(
                key,
                count,
                perf_counter() - started,
                reason=reason,
                failure_type=error.code.value,
                error_kind="matching",
                stand_ref=stand_ref,
                runway_ref=runway_ref,
            )
        except Exception as error:
            if not capture_system_errors:
                raise
            yield MatchOutcome(
                key,
                count,
                perf_counter() - started,
                reason=f"系统异常（非正常匹配失败）：{type(error).__name__}: {error}",
                failure_type="system",
                error_kind="system",
                stand_ref=stand_ref,
                runway_ref=runway_ref,
            )
        else:
            yield MatchOutcome(
                key,
                count,
                perf_counter() - started,
                path=path,
                stand_ref=stand_ref,
                runway_ref=runway_ref,
            )


DEFAULT_MAX_WORKERS = 8
DEFAULT_CHUNK_SIZE = 16


def default_match_workers() -> int:
    """Return a balanced default worker count for CPU-bound batch matching."""
    return max(1, min(os.cpu_count() or 1, DEFAULT_MAX_WORKERS))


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


_WORKER_MATCHER: Matcher | None = None


def _init_match_worker(graph_payload: tuple[Any, str], config: MatchConfig) -> None:
    global _WORKER_MATCHER
    raw_graph, projection_srs = graph_payload
    airport_graph = AirportGraph(raw_graph, Proj(projection_srs))
    matcher = Matcher(airport_graph, config)
    _ = matcher._directed_router  # Warm up dual-graph CSR once per worker process.
    _WORKER_MATCHER = matcher


def _match_worker_chunk(
    items: list[tuple[str, Flight]],
    capture_system_errors: bool,
) -> list[_RawMatchOutcome]:
    matcher = _WORKER_MATCHER
    assert matcher is not None
    results: list[_RawMatchOutcome] = []
    for outcome in match_batch(matcher, items, capture_system_errors=capture_system_errors):
        results.append(
            _RawMatchOutcome(
                key=outcome.key,
                observation_count=outcome.observation_count,
                elapsed_seconds=outcome.elapsed_seconds,
                edge_ids=outcome.path.edge_ids if outcome.path is not None else None,
                reason=outcome.reason,
                failure_type=outcome.failure_type,
                error_kind=outcome.error_kind,
                stand_ref=outcome.stand_ref,
                runway_ref=outcome.runway_ref,
            )
        )
    return results


def _materialize_outcome(airport_graph: AirportGraph, raw: _RawMatchOutcome) -> MatchOutcome:
    path = (
        Path(airport_graph, raw.edge_ids, validate=False)
        if raw.edge_ids is not None
        else None
    )
    return MatchOutcome(
        key=raw.key,
        observation_count=raw.observation_count,
        elapsed_seconds=raw.elapsed_seconds,
        path=path,
        reason=raw.reason,
        failure_type=raw.failure_type,
        error_kind=raw.error_kind,
        stand_ref=raw.stand_ref,
        runway_ref=raw.runway_ref,
    )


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
        self._pool: ProcessPoolExecutor | None = None
        self._serial_matcher: Matcher | None = None

    def _ensure_pool(self) -> ProcessPoolExecutor:
        if self._pool is None:
            payload = (self.airport_graph.graph, self.airport_graph.projection.srs)
            self._pool = ProcessPoolExecutor(
                max_workers=self.workers,
                initializer=_init_match_worker,
                initargs=(payload, self.config),
            )
        return self._pool

    def match_iter(
        self,
        flights: Iterable[tuple[str, Flight]],
        *,
        capture_system_errors: bool = False,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[MatchOutcome]:
        """Stream flights through the worker pool with bounded in-flight chunks."""
        if self.workers == 1:
            if self._serial_matcher is None:
                self._serial_matcher = Matcher(self.airport_graph, self.config)
            for item in flights:
                if should_stop is not None and should_stop():
                    break
                yield from match_batch(
                    self._serial_matcher,
                    (item,),
                    capture_system_errors=capture_system_errors,
                )
            return

        pool = self._ensure_pool()
        max_in_flight = self.workers * 2
        in_flight: set[Future[list[_RawMatchOutcome]]] = set()
        chunk: list[tuple[str, Flight]] = []

        def _drain_ready(block_for_one: bool) -> Iterator[MatchOutcome]:
            nonlocal in_flight
            if not in_flight:
                return
            done, pending = wait(
                in_flight,
                timeout=None if block_for_one else 0,
                return_when=FIRST_COMPLETED,
            )
            in_flight = pending
            for future in done:
                for raw in future.result():
                    yield _materialize_outcome(self.airport_graph, raw)

        try:
            for key, flight in flights:
                if should_stop is not None and should_stop():
                    return
                chunk.append((key, flight))
                if len(chunk) >= self.chunk_size:
                    in_flight.add(pool.submit(_match_worker_chunk, chunk, capture_system_errors))
                    chunk = []
                    if len(in_flight) >= max_in_flight:
                        yield from _drain_ready(block_for_one=True)

            if should_stop is not None and should_stop():
                return
            if chunk:
                in_flight.add(pool.submit(_match_worker_chunk, chunk, capture_system_errors))

            while in_flight:
                yield from _drain_ready(block_for_one=True)
        finally:
            for future in in_flight:
                future.cancel()

    def match_chunk(
        self,
        items: Sequence[tuple[str, Flight]],
        *,
        capture_system_errors: bool = False,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[MatchOutcome]:
        """Match an in-memory batch of flights across worker processes."""
        yield from self.match_iter(
            items,
            capture_system_errors=capture_system_errors,
            should_stop=should_stop,
        )

    def close(self, *, cancel_futures: bool = True) -> None:
        pool = self._pool
        self._pool = None
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=cancel_futures)

    def __enter__(self) -> ParallelBatchMatcher:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def match_batch_parallel(
    airport_graph: AirportGraph,
    flights: Iterable[tuple[str, Flight]],
    *,
    config: MatchConfig = MatchConfig(),
    workers: int | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    capture_system_errors: bool = False,
) -> Iterator[MatchOutcome]:
    """Match flights in parallel using a managed worker pool."""
    with ParallelBatchMatcher(
        airport_graph,
        config,
        workers=workers,
        chunk_size=chunk_size,
    ) as runner:
        yield from runner.match_iter(flights, capture_system_errors=capture_system_errors)


@dataclass(slots=True)
class BatchStats:
    """Accumulate outcomes or snapshots including pending work."""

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

    def summary(self) -> dict:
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

    def progress(self) -> dict:
        summary = self.summary()
        waiting, running = self.counts["queued"], self.counts["matching"]
        return {
            "total": summary["total_flights"],
            "waiting": waiting,
            "running": running,
            "success": summary["matched_flights"],
            "failed": summary["failed_flights"],
            "complete": not (waiting or running),
            "summary": summary,
        }
