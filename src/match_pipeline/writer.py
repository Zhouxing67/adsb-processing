"""Shared buffered PostgreSQL writer for batch and workbench match outcomes."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from airport_surface import AirportGraph, EdgeId
from flight.match_result_repository import (
    BATCH_UPSERT_SIZE,
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from path_map import MatchOutcome, Path, path_total_length
from route_library import serialize_edges

logger = logging.getLogger(__name__)


class MatchResultWriter:
    """Serialize and batch-upsert match outcomes into ``public.flight_match_results``."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        graph_identity: str,
        repository: FlightMatchResultRepository | None,
        *,
        config: Mapping[str, Any],
        source: str,
        batch_size: int = BATCH_UPSERT_SIZE,
        read_only: bool = False,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        self.airport_graph = airport_graph
        self.graph_id = graph_identity
        self.repository = repository
        self.config = dict(config)
        self.source = source
        self.batch_size = batch_size
        self.read_only = read_only
        self._edge_lengths: dict[EdgeId, float] = {}
        self._buffer: list[FlightMatchResultRecord] = []

    @property
    def can_persist(self) -> bool:
        return self.repository is not None and not self.read_only

    def __len__(self) -> int:
        return len(self._buffer)

    def build_record(
        self,
        movement: str,
        flight_id: str,
        *,
        status: str,
        path: Any | None = None,
        failure_type: str | None = None,
        error_kind: str | None = None,
        reason: str | None = None,
        stand_ref: str | None = None,
        runway_ref: str | None = None,
        observation_count: int | None = None,
        elapsed_seconds: float = 0.0,
        coverage_ratio: float | None = None,
        max_gap_m: float | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> FlightMatchResultRecord | None:
        """Build a persistable record; returns ``None`` for non-Path test doubles."""
        if not self.can_persist:
            return None
        if isinstance(path, Path) and status == "success":
            edges_json: str | None = serialize_edges(path.edges)
            edge_count: int | None = len(path.edges)
            total_length_m: float | None = path_total_length(
                self.airport_graph, path.edges, self._edge_lengths
            )
        elif path is not None and status == "success":
            return None
        else:
            edges_json = None
            edge_count = None
            total_length_m = None

        return FlightMatchResultRecord(
            graph_id=self.graph_id,
            movement=movement,
            flight_id=flight_id,
            status=status,
            failure_type=failure_type,
            error_kind=error_kind,
            reason=reason,
            stand_ref=stand_ref,
            runway_ref=runway_ref,
            edges_json=edges_json,
            edge_count=edge_count,
            total_length_m=total_length_m,
            observation_count=observation_count,
            elapsed_seconds=elapsed_seconds,
            source=self.source,
            config=dict(config) if config is not None else self.config,
            coverage_ratio=coverage_ratio,
            max_gap_m=max_gap_m,
            updated_at=datetime.now(timezone.utc),
        )

    def build_from_outcome(
        self,
        movement: str,
        flight_id: str,
        outcome: MatchOutcome,
        *,
        config: Mapping[str, Any] | None = None,
    ) -> FlightMatchResultRecord | None:
        return self.build_record(
            movement,
            flight_id,
            status=outcome.status,
            path=outcome.path,
            failure_type=outcome.failure_type,
            error_kind=outcome.error_kind,
            reason=outcome.reason,
            stand_ref=outcome.stand_ref,
            runway_ref=outcome.runway_ref,
            observation_count=outcome.observation_count,
            elapsed_seconds=outcome.elapsed_seconds,
            coverage_ratio=outcome.coverage_ratio,
            max_gap_m=outcome.max_gap_m,
            config=config,
        )

    def queue_record(self, record: FlightMatchResultRecord | None) -> bool:
        """Append ``record`` to the pending batch without auto-flushing."""
        if record is None:
            return False
        self._buffer.append(record)
        return True

    def add_record(self, record: FlightMatchResultRecord | None) -> bool:
        """Append ``record`` and auto-flush when ``batch_size`` is reached."""
        if record is None:
            return False
        self._buffer.append(record)
        if len(self._buffer) >= self.batch_size:
            self.flush()
            return True
        return False

    def add_outcome(self, movement: str, flight_id: str, outcome: MatchOutcome) -> bool:
        """Build a record from ``outcome``, buffer it, and auto-flush if full."""
        return self.add_record(self.build_from_outcome(movement, flight_id, outcome))

    def flush(self, *, suppress_errors: bool = False) -> bool:
        """Upsert all buffered records in one PostgreSQL batch."""
        if not self._buffer:
            return True
        batch = list(self._buffer)
        self._buffer.clear()
        if not self.can_persist or self.repository is None:
            return False
        try:
            self.repository.upsert_many(batch)
            return True
        except Exception:
            if not suppress_errors:
                raise
            logger.exception("Failed to persist batch of %d match results", len(batch))
            return False

    def __enter__(self) -> MatchResultWriter:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.flush()


_WRITER_STOP = object()


class AsyncMatchResultWriter:
    """Decoupled background-thread PostgreSQL batch writer with bounded backpressure."""

    def __init__(self, writer: MatchResultWriter, *, max_pending_batches: int = 4) -> None:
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
            if self._error is not None or not self._writer.can_persist or repository is None:
                continue
            try:
                repository.upsert_many(item)
            except BaseException as error:
                self._error = error

    def _check_error(self) -> None:
        if self._error is not None:
            raise self._error

    def add_outcome(self, movement: str, flight_id: str, outcome: MatchOutcome) -> None:
        """Build a record and enqueue a batch asynchronously once ``batch_size`` is reached."""
        self._check_error()
        record = self._writer.build_from_outcome(movement, flight_id, outcome)
        if record is None:
            return
        self._pending.append(record)
        if len(self._pending) >= self._writer.batch_size:
            self.enqueue_pending()

    def enqueue_pending(self) -> None:
        """Hand off currently buffered records to the background writer thread without blocking."""
        self._check_error()
        if not self._pending:
            return
        batch = self._pending
        self._pending = []
        self._queue.put(batch)

    def close(self) -> None:
        """Flush remaining records, wait for the writer thread, and propagate any DB error."""
        if self._pending:
            batch = self._pending
            self._pending = []
            self._queue.put(batch)
        self._queue.put(_WRITER_STOP)
        self._thread.join()
        self._check_error()

    def __enter__(self) -> AsyncMatchResultWriter:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
