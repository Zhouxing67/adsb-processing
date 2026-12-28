"""Shared buffered PostgreSQL writer for batch and workbench match outcomes."""

from __future__ import annotations

import queue
import threading
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from airport_surface import AirportGraph, EdgeId
from flight.match_results import (
    BATCH_UPSERT_SIZE,
    FlightMatchResultRecord,
    FlightMatchResultRepository,
    lock_existing_route_ids,
    upsert_match_records_in_session,
)
from flight.surface_builds import mark_surface_stale
from path_map import DirectedEdge, MatchOutcome, Path, path_total_length
from route_library import (
    RouteEntry,
    decrement_route_support_in_session,
    detect_route_anomalies,
    upsert_route_support_in_session,
)
from route_library.models import (
    normalize_movement,
    normalize_runway_ref,
    normalize_stand_ref,
)

from .report import PipelineStats


@dataclass(frozen=True, slots=True)
class MatchWriteItem:
    """One match result paired with its deduplicated RouteEntry when successful."""

    record: FlightMatchResultRecord
    route: RouteEntry | None = None


class MatchResultWriter:
    """Build and atomically persist match outcomes and route_library support counts."""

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
        self._route_cache: dict[tuple[str, str, str, tuple[DirectedEdge, ...]], RouteEntry] = {}

    def _resolve_route_entry(
        self,
        movement: str,
        stand_ref: str,
        runway_ref: str,
        path: Path,
    ) -> RouteEntry:
        normalized_movement = normalize_movement(movement)
        normalized_stand = normalize_stand_ref(stand_ref)
        normalized_runway = normalize_runway_ref(runway_ref)
        cache_key = (normalized_movement, normalized_stand, normalized_runway, path.edges)
        cached = self._route_cache.get(cache_key)
        if cached is not None:
            return cached
        entry = RouteEntry.from_path(
            self.airport_graph,
            path,
            movement=normalized_movement,
            stand_ref=normalized_stand,
            runway_ref=normalized_runway,
            graph_identity=self.graph_id,
            total_length_m=path_total_length(self.airport_graph, path.edges, self._edge_lengths),
        )
        reports = detect_route_anomalies(
            [entry], airport_graph=self.airport_graph, graph_identity=self.graph_id
        )
        if reports:
            report = reports[0]
            entry = replace(
                entry,
                anomaly_status=report.status,
                anomaly_reasons=tuple(report.reason_records()),
            )
        self._route_cache[cache_key] = entry
        return entry

    def build_item(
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
    ) -> MatchWriteItem:
        """Build a PostgreSQL match record and its deduplicated RouteEntry outside DB locks."""
        route_entry: RouteEntry | None = None
        if status == "success":
            if path is None or not path.edges:
                raise ValueError("Successful match outcome must include a non-empty path")
            if not stand_ref or not stand_ref.strip() or not runway_ref or not runway_ref.strip():
                raise ValueError(
                    "Successful match outcome must include non-empty stand_ref and runway_ref"
                )
            route_entry = self._resolve_route_entry(movement, stand_ref, runway_ref, path)

        record = FlightMatchResultRecord(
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
            stand_ref=route_entry.stand_ref if route_entry is not None else stand_ref,
            runway_ref=route_entry.runway_ref if route_entry is not None else runway_ref,
            route_id=route_entry.route_id if route_entry is not None else None,
            observation_count=observation_count,
            elapsed_seconds=elapsed_seconds,
            config=self.config,
            coverage_ratio=coverage_ratio,
            max_gap_m=max_gap_m,
            updated_at=datetime.now(timezone.utc),
        )
        return MatchWriteItem(record=record, route=route_entry)

    def build_from_outcome(
        self,
        movement: str,
        flight_id: str,
        outcome: MatchOutcome,
    ) -> MatchWriteItem:
        return self.build_item(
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

    def write_batch(self, items: Sequence[MatchWriteItem]) -> int:
        """Atomically persist match results and maintain route_library support_count."""
        if not items:
            return 0
        deduped = list(
            {
                (item.record.graph_id, item.record.movement, item.record.flight_id): item
                for item in items
            }.values()
        )
        route_entries: dict[str, RouteEntry] = {
            item.route.route_id: item.route for item in deduped if item.route is not None
        }
        now = datetime.now(timezone.utc)
        with self.repository.database.session(write=True) as session:
            existing = lock_existing_route_ids(
                session,
                [
                    (item.record.graph_id, item.record.movement, item.record.flight_id)
                    for item in deduped
                ],
            )
            increments: Counter[str] = Counter()
            decrements: Counter[str] = Counter()
            for item in deduped:
                rec = item.record
                old_rid = existing.get((rec.graph_id, rec.movement, rec.flight_id))
                new_rid = rec.route_id
                if old_rid == new_rid:
                    continue
                if new_rid is not None:
                    increments[new_rid] += 1
                if old_rid is not None:
                    decrements[old_rid] += 1

            upsert_route_support_in_session(session, route_entries, increments, now=now)
            upsert_match_records_in_session(session, [item.record for item in deduped], now=now)
            decrement_route_support_in_session(session, decrements)
            for gid in sorted({item.record.graph_id for item in deduped}):
                mark_surface_stale(session, graph_id=gid, reason="matches_updated")
        return len(deduped)


_WRITER_STOP = object()


class AsyncMatchResultWriter:
    """Decoupled background-thread PostgreSQL batch writer with bounded backpressure."""

    def __init__(
        self,
        writer: MatchResultWriter,
        *,
        max_pending_batches: int = 4,
        performance: PipelineStats | None = None,
    ) -> None:
        self.performance = performance or PipelineStats()
        self._writer = writer
        self._pending: list[MatchWriteItem] = []
        self._queue: queue.Queue[list[MatchWriteItem] | object] = queue.Queue(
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
        while True:
            item = self._queue.get()
            if item is _WRITER_STOP:
                return
            assert isinstance(item, list)
            if self._error is not None:
                continue
            started = perf_counter()
            try:
                self._writer.write_batch(item)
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
        self,
        movement: str,
        flight_id: str,
        outcome: MatchOutcome,
    ) -> None:
        """Build a write item and enqueue a batch asynchronously once ``batch_size`` is reached."""
        self._check_error()
        item = self._writer.build_from_outcome(movement, flight_id, outcome)
        self._pending.append(item)
        if len(self._pending) >= self._writer.batch_size:
            self.enqueue_pending()

    def enqueue_pending(self) -> None:
        """Enqueue buffered items with bounded backpressure."""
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
        """Flush remaining items, wait for the writer thread, and propagate any DB error."""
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
