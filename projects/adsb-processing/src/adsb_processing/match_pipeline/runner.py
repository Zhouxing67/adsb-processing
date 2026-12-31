"""Unified matching + batched PostgreSQL persistence session shared by CLI and Workbench."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Generator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from math import ceil
from time import perf_counter
from typing import cast

from adsb_processing.airport_surface import AirportGraph, EdgeId, graph_id
from adsb_processing.flight import MatchInput
from adsb_processing.flight.match_results import (
    BATCH_UPSERT_SIZE,
    FlightMatchResultRepository,
)
from adsb_processing.path_map import (
    BatchStats,
    MatchConfig,
    Matcher,
    ParallelBatchMatcher,
    default_match_workers,
    match_batch,
)
from adsb_processing.path_map.batch import DEFAULT_CHUNK_SIZE

from .report import PipelineStats
from .writer import AsyncMatchResultWriter, MatchResultWriter

PREFETCH_QUEUE_SIZE = 512
_END_OF_STREAM = object()
logger = logging.getLogger(__name__)


def prefetch_iter[T](
    source: Iterator[T], *, maxsize: int = PREFETCH_QUEUE_SIZE,
    performance: PipelineStats | None = None,
) -> Iterator[T]:
    """Prefetch a read-only source and join its producer on exhaustion or early close."""
    buffer: queue.Queue[object] = queue.Queue(maxsize=maxsize)
    stop_event = threading.Event()

    def _put(item: object) -> bool:
        while not stop_event.is_set():
            try:
                buffer.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def _producer() -> None:
        try:
            for flight in source:
                if not _put(flight):
                    return
        except BaseException as error:
            _put(error)
        finally:
            try:
                close = getattr(source, "close", None)
                if close is not None:
                    close()
            except BaseException as error:
                _put(error)
            finally:
                _put(_END_OF_STREAM)

    worker = threading.Thread(target=_producer, name="match-pipeline-prefetch", daemon=True)
    worker.start()
    try:
        while True:
            try:
                item = buffer.get_nowait()
            except queue.Empty:
                started = perf_counter()
                item = buffer.get()
                if performance is not None:
                    performance.read_wait_seconds += perf_counter() - started
            if item is _END_OF_STREAM:
                return
            if isinstance(item, BaseException):
                raise item
            yield cast(T, item)
    finally:
        stop_event.set()
        worker.join()


@contextmanager
def _managed_iter[T](source: Iterator[T]) -> Generator[Iterator[T]]:
    try:
        yield source
    finally:
        close = getattr(source, "close", None)
        if close is not None:
            close()


class MatchPipelineSession:
    """Reusable matching + batched PostgreSQL persistence engine for one immutable graph."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        repository: FlightMatchResultRepository,
        *,
        match_config: MatchConfig | None = None,
        workers: int | None = None,
        batch_size: int = BATCH_UPSERT_SIZE,
    ) -> None:
        self.airport_graph = airport_graph
        self.match_config = match_config or MatchConfig()
        self.graph_id = graph_id(airport_graph)
        self.workers = default_match_workers() if workers is None else workers
        if self.workers < 1:
            raise ValueError("workers must be >= 1")
        self._matcher: Matcher | None = None
        self._parallel_matcher: ParallelBatchMatcher | None = None
        self.writer = MatchResultWriter(
            airport_graph,
            self.graph_id,
            repository,
            config=asdict(self.match_config),
            batch_size=batch_size,
        )

    def current_success_keys(self, keys: Sequence[str]) -> set[str]:
        """Use exactly the graph and configuration persisted by this session."""
        return self.writer.repository.current_success_keys(
            self.graph_id, keys, self.writer.config
        )

    @property
    def matcher(self) -> Matcher:
        if self._matcher is None:
            self._matcher = Matcher(self.airport_graph, self.match_config)
        return self._matcher

    def ensure_parallel_matcher(self) -> ParallelBatchMatcher:
        if self._parallel_matcher is None:
            self._parallel_matcher = ParallelBatchMatcher(
                self.airport_graph,
                self.match_config,
                workers=self.workers,
            )
        return self._parallel_matcher

    def close(self, *, cancel_futures: bool = False) -> None:
        parallel = self._parallel_matcher
        self._parallel_matcher = None
        if parallel is not None:
            try:
                parallel.close(cancel_futures=cancel_futures)
            except Exception:
                logger.exception("Failed to close parallel matcher")

    def __enter__(self) -> MatchPipelineSession:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def run(
        self,
        inputs: Iterator[tuple[str, MatchInput]],
        *,
        resolve_identity: Callable[[str], tuple[str, str]],
        total_hint: int | None = None,
        prefetch: bool = True,
        should_stop: Callable[[], bool] | None = None,
        capture_system_errors: bool = False,
        progress_interval: int = 1,
        performance: PipelineStats | None = None,
        stats: BatchStats | None = None,
        on_progress: Callable[[int, BatchStats], None] | None = None,
        seen_paths: set[tuple[EdgeId, ...]] | None = None,
    ) -> BatchStats:
        """Prefetch read-only inputs, match, and drain all writes before returning.

        Progress describes matching; callers settle task completion only after this
        method returns or raises, including the writer and prefetch thread joins.
        """
        # A broken snapshot is a task configuration error. Never upsert per-flight failures.
        if self.match_config.routing_mode == "dual":
            self.airport_graph.routing_rules().validate()
        if stats is None:
            stats = BatchStats()
        stream = prefetch_iter(inputs, performance=performance) if prefetch else inputs
        warm = self._parallel_matcher is not None
        parallel = self.workers > 1 and (total_hint is None or total_hint >= (16 if warm else 64))
        chunk_size = (
            DEFAULT_CHUNK_SIZE
            if total_hint is None
            else max(1, min(DEFAULT_CHUNK_SIZE, ceil(total_hint / (self.workers * 4))))
        )
        with _managed_iter(stream):
            if should_stop is not None and should_stop():
                return stats
            outcomes = (
                self.ensure_parallel_matcher().match_iter(
                    stream,
                    capture_system_errors=capture_system_errors,
                    should_stop=should_stop,
                    chunk_size=chunk_size,
                )
                if parallel
                else match_batch(
                    self.matcher,
                    stream,
                    capture_system_errors=capture_system_errors,
                    should_stop=should_stop,
                )
            )
            with (
                _managed_iter(outcomes),
                AsyncMatchResultWriter(self.writer, performance=performance) as async_writer,
            ):
                for number, outcome in enumerate(outcomes, start=1):
                    movement, flight_id = resolve_identity(outcome.key)
                    async_writer.add_outcome(movement, flight_id, outcome)
                    stats.add(outcome.status, outcome.failure_type, outcome.elapsed_seconds)
                    if seen_paths is not None and outcome.path is not None:
                        seen_paths.add(outcome.path.edge_ids)
                    if progress_interval > 0 and number % progress_interval == 0:
                        if on_progress is not None:
                            on_progress(number, stats)
        return stats
