"""Unified matching + batched PostgreSQL persistence session shared by CLI and Workbench."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict

from airport_surface import AirportGraph, EdgeId, graph_id
from flight import Flight
from flight.match_result_repository import (
    BATCH_UPSERT_SIZE,
    FlightMatchResultRepository,
)
from path_map import (
    BatchStats,
    MatchConfig,
    Matcher,
    MatchOutcome,
    ParallelBatchMatcher,
    default_match_workers,
    match_batch,
)

from .writer import AsyncMatchResultWriter, MatchResultWriter

PREFETCH_QUEUE_SIZE = 512
_END_OF_STREAM = object()
logger = logging.getLogger(__name__)


def prefetch_flights(
    source: Iterator[Flight], *, maxsize: int = PREFETCH_QUEUE_SIZE
) -> Iterator[Flight]:
    """Read flights on a background thread so PostgreSQL I/O overlaps with matching."""
    buffer: queue.Queue[Flight | BaseException | object] = queue.Queue(maxsize=maxsize)
    stop_event = threading.Event()

    def _put(item: Flight | BaseException | object) -> bool:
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
            _put(_END_OF_STREAM)

    worker = threading.Thread(target=_producer, name="match-pipeline-prefetch", daemon=True)
    worker.start()
    try:
        while True:
            item = buffer.get()
            if item is _END_OF_STREAM:
                return
            if isinstance(item, BaseException):
                raise item
            assert isinstance(item, Flight)
            yield item
    finally:
        stop_event.set()
        worker.join(timeout=2.0)


class MatchPipelineSession:
    """Reusable matching + batched PostgreSQL persistence engine for one immutable graph."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        repository: FlightMatchResultRepository | None,
        *,
        match_config: MatchConfig | None = None,
        source: str = "batch",
        workers: int | None = None,
        batch_size: int = BATCH_UPSERT_SIZE,
        read_only: bool = False,
        matcher: Matcher | None = None,
    ) -> None:
        self.airport_graph = airport_graph
        self.match_config = match_config or MatchConfig()
        self.graph_id = graph_id(airport_graph)
        self.workers = default_match_workers() if workers is None else workers
        if self.workers < 1:
            raise ValueError("workers must be >= 1")
        self._matcher: Matcher | None = matcher
        self._parallel_matcher: ParallelBatchMatcher | None = None
        self.writer = MatchResultWriter(
            airport_graph,
            self.graph_id,
            repository,
            config=asdict(self.match_config),
            source=source,
            batch_size=batch_size,
            read_only=read_only,
        )

    @property
    def parallel_matcher(self) -> ParallelBatchMatcher | None:
        return self._parallel_matcher

    @parallel_matcher.setter
    def parallel_matcher(self, value: ParallelBatchMatcher | None) -> None:
        self._parallel_matcher = value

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

    def run_stream(
        self,
        movement: str,
        flights: Iterator[Flight],
        *,
        prefetch: bool = True,
        progress_interval: int = 0,
        on_progress: Callable[[int, BatchStats], None] | None = None,
        seen_paths: set[tuple[EdgeId, ...]] | None = None,
    ) -> BatchStats:
        """Run the 3-stage pipeline: DB prefetch thread -> loky worker pool -> async DB writer."""
        stats = BatchStats()
        runner = self.ensure_parallel_matcher()
        stream = prefetch_flights(flights) if prefetch else flights
        inputs = ((flight.flight_id, flight) for flight in stream)
        with AsyncMatchResultWriter(self.writer) as async_writer:
            for number, outcome in enumerate(runner.match_iter(inputs), start=1):
                stats.add(outcome.status, outcome.failure_type, outcome.elapsed_seconds)
                if seen_paths is not None and outcome.path is not None:
                    seen_paths.add(outcome.path.edge_ids)
                async_writer.add_outcome(movement, outcome.key, outcome)
                if progress_interval > 0 and number % progress_interval == 0:
                    async_writer.enqueue_pending()
                    if on_progress is not None:
                        on_progress(number, stats)
        return stats

    def iter_serial(
        self,
        inputs: Iterable[tuple[str, Flight | Callable[[], Flight]]],
        *,
        capture_system_errors: bool = True,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[MatchOutcome]:
        """Yield match outcomes serially via ``match_batch``."""
        yield from match_batch(
            self.matcher,
            inputs,
            capture_system_errors=capture_system_errors,
            should_stop=should_stop,
        )

    def iter_parallel_stream(
        self,
        items: Iterable[tuple[str, Flight]],
        *,
        capture_system_errors: bool = True,
        should_stop: Callable[[], bool] | None = None,
    ) -> Iterator[MatchOutcome]:
        """Yield match outcomes for a continuous stream via the warm ``ParallelBatchMatcher``."""
        runner = self.ensure_parallel_matcher()
        yield from runner.match_iter(
            items,
            capture_system_errors=capture_system_errors,
            should_stop=should_stop,
        )
