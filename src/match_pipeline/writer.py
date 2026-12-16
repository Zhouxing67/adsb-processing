"""Shared buffered PostgreSQL writer for batch and workbench match outcomes."""

from __future__ import annotations

import queue
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from airport_surface import AirportGraph, EdgeId
from flight.match_results import (
    BATCH_UPSERT_SIZE,
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from path_map import MatchOutcome, Path, path_total_length
from route_library import serialize_edges

from .report import PipelineStats


class MatchResultWriter:
    """Serialize and batch-upsert match outcomes into ``public.flight_match_results``."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        graph_identity: str,
        repository: FlightMatchResultRepository,
        *,
        config: Mapping[str, Any],
        batch_size: int = BATCH_UPSERT_SIZE,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        self.airport_graph = airport_graph
        self.graph_id = graph_identity
        self.repository = repository
        self.config = dict(config)
        self.batch_size = batch_size
        self._edge_lengths: dict[EdgeId, float] = {}

    def build_record(
        self,
        movement: str,
        flight_id: str,
        *,
        status: str,
        phase1_succeeded: bool | None = None,
        phase2_succeeded: bool | None = None,
        path: Path | None = None,
        failure_type: str | None = None,
        diagnostics: dict[str, Any] | None = None,
        error_kind: str | None = None,
        reason: str | None = None,
        stand_ref: str | None = None,
        runway_ref: str | None = None,
        observation_count: int | None = None,
        elapsed_seconds: float = 0.0,
        coverage_ratio: float | None = None,
        max_gap_m: float | None = None,
    ) -> FlightMatchResultRecord:
        """Build a PostgreSQL match record."""
        if status == "success":
            assert path is not None
            edges_json: str | None = serialize_edges(path.edges)
            edge_count: int | None = len(path.edges)
            total_length_m: float | None = path_total_length(
                self.airport_graph, path.edges, self._edge_lengths
            )
        else:
            edges_json = None
            edge_count = None
            total_length_m = None

        return FlightMatchResultRecord(
            graph_id=self.graph_id,
            movement=movement,
            flight_id=flight_id,
            status=status,
            phase1_succeeded=phase1_succeeded,
            phase2_succeeded=phase2_succeeded,
            failure_type=failure_type,
            diagnostics=diagnostics,
            error_kind=error_kind,
            reason=reason,
            stand_ref=stand_ref,
            runway_ref=runway_ref,
            edges_json=edges_json,
            edge_count=edge_count,
            total_length_m=total_length_m,
            observation_count=observation_count,
            elapsed_seconds=elapsed_seconds,
            config=self.config,
            coverage_ratio=coverage_ratio,
            max_gap_m=max_gap_m,
            updated_at=datetime.now(timezone.utc),
        )

    def build_from_outcome(
        self,
        movement: str,
        flight_id: str,
        outcome: MatchOutcome,
    ) -> FlightMatchResultRecord:
        return self.build_record(
            movement,
            flight_id,
            status=outcome.status,
            phase1_succeeded=outcome.phase1_succeeded,
            phase2_succeeded=outcome.phase2_succeeded,
            path=outcome.path,
            failure_type=outcome.failure_type,
            diagnostics=outcome.diagnostics_record(),
            error_kind=outcome.error_kind,
            reason=outcome.reason,
            stand_ref=outcome.stand_ref,
            runway_ref=outcome.runway_ref,
            observation_count=outcome.observation_count,
            elapsed_seconds=outcome.elapsed_seconds,
            coverage_ratio=outcome.coverage_ratio,
            max_gap_m=outcome.max_gap_m,
        )


_WRITER_STOP = object()


class AsyncMatchResultWriter:
    """Decoupled background-thread PostgreSQL batch writer with bounded backpressure."""

    def __init__(
        self, writer: MatchResultWriter, *, max_pending_batches: int = 4,
        performance: PipelineStats | None = None,
    ) -> None:
        self.performance = performance or PipelineStats()
        self._writer = writer
        self._pending: list[FlightMatchResultRecord] = []
        self._queue: queue.Queue[list[FlightMatchResultRecord] | object] = queue.Queue(
            maxsize=max(1, max_pending_batches)
        )
        self._error: BaseException | None = None
        self._thread = threading.Thread(
            target=self._run,
            name="match-pipeline-writer",
            daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        repository = self._writer.repository
        while True:
            item = self._queue.get()
            if item is _WRITER_STOP:
                return
            assert isinstance(item, list)
            if self._error is not None:
                continue
            started = perf_counter()
            try:
                repository.upsert_many(item)
                self.performance.written_flights += len(item)
                self.performance.write_batches += 1
            except BaseException as error:
                self._error = error
            finally:
                self.performance.write_seconds += perf_counter() - started

    def _check_error(self) -> None:
        if self._error is not None:
            raise self._error

    def add_outcome(
        self, movement: str, flight_id: str, outcome: MatchOutcome,
    ) -> None:
        """Build a record and enqueue a batch asynchronously once ``batch_size`` is reached."""
        self._check_error()
        record = self._writer.build_from_outcome(movement, flight_id, outcome)
        self._pending.append(record)
        if len(self._pending) >= self._writer.batch_size:
            self.enqueue_pending()

    def enqueue_pending(self) -> None:
        """Enqueue buffered records with bounded backpressure."""
        self._check_error()
        if not self._pending:
            return
        batch = self._pending
        self._pending = []
        self._put(batch)

    def _put(self, item: object) -> None:
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            started = perf_counter()
            self._queue.put(item)
            self.performance.write_wait_seconds += perf_counter() - started

    def close(self) -> None:
        """Flush remaining records, wait for the writer thread, and propagate any DB error."""
        if self._pending:
            batch = self._pending
            self._pending = []
            self._put(batch)
        self._put(_WRITER_STOP)
        self._thread.join()
        self._check_error()

    def __enter__(self) -> AsyncMatchResultWriter:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
