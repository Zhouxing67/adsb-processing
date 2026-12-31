"""Task-level matching over the shared pipeline and PostgreSQL result store."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import uuid4

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import MatchTrack
from adsb_processing.flight.database import parse_flight_key
from adsb_processing.flight.match_results import FlightMatchResultRepository
from adsb_processing.flight.observations import FLIGHT_READ_BATCH_SIZE
from adsb_processing.match_pipeline import MatchPipelineSession
from adsb_processing.match_pipeline.report import DEFAULT_OUTPUT_DIR, MatchReport
from adsb_processing.path_map import BatchStats, MatchConfig

from .match_result_store import CompactResultEntry, MatchResultItem, MatchResultStore
from .task_tracker import TaskTracker

logger = logging.getLogger(__name__)


class FlightMatchTasks:
    """Run one batch at a time; retain only aggregate progress after settlement."""

    def __init__(
        self,
        *,
        airport_graph: AirportGraph,
        lock: Any,
        config: MatchConfig,
        validate_keys: Callable[[Sequence[str]], set[str]],
        load_flights_batch: Callable[[Sequence[str]], dict[str, MatchTrack]],
        result_repository: FlightMatchResultRepository,
        workers: int | None = None,
        output_dir: Path | None = None,
    ) -> None:
        self.output_dir = output_dir or DEFAULT_OUTPUT_DIR
        self.lock = lock
        self.validate_keys = validate_keys
        self.load_flights_batch = load_flights_batch
        self._pipeline = MatchPipelineSession(
            airport_graph,
            result_repository,
            match_config=config,
            workers=workers,
        )
        self.graph_id = self._pipeline.graph_id
        self._store = MatchResultStore(
            graph_id=self.graph_id,
            airport_graph=airport_graph,
            repository=result_repository,
        )
        self._tracker = TaskTracker()
        self.active_keys: frozenset[str] = frozenset()
        self._closing = threading.Event()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flight-match")

    def close(self) -> None:
        self._closing.set()
        # Let the submitted task run its finally block even if it has not started.
        self.executor.shutdown(wait=True)
        self._pipeline.close(cancel_futures=True)

    def is_active(self, flight_key: str) -> bool:
        with self.lock:
            return flight_key in self.active_keys

    def get_result(self, flight_key: str) -> MatchResultItem | None:
        return self._store.get_result(flight_key)

    def compact_results_batch(self, flight_keys: Sequence[str]) -> dict[str, CompactResultEntry]:
        return self._store.compact_results_batch(flight_keys)

    def submit(
        self, flight_keys: Sequence[str], *, force: bool = False
    ) -> dict[str, Any]:
        keys = list(dict.fromkeys(flight_keys))
        if not keys:
            raise ValueError("至少选择一条航班")
        if len(self.validate_keys(keys)) != len(keys):
            raise KeyError("未知 flight_key")
        task_id = uuid4().hex
        # Serialize submission with stand/OD edits, including the persisted-success check.
        with self.lock:
            if self._closing.is_set():
                raise ValueError("航班工作台正在关闭")
            stored_success = (
                set() if force else self._pipeline.current_success_keys(keys)
            )
            pending: list[str] = []
            skipped: list[dict[str, str]] = []
            for key in keys:
                reason = (
                    "already_running"
                    if key in self.active_keys
                    else "current_success"
                    if key in stored_success
                    else None
                )
                if reason is None:
                    pending.append(key)
                else:
                    skipped.append({"flight_key": key, "reason": reason})
            if pending:
                if self.active_keys:
                    raise ValueError("匹配任务正在运行")
                self.active_keys = frozenset(pending)
                self._tracker.begin(len(pending))
                try:
                    self.executor.submit(self._run, tuple(pending), task_id, len(keys))
                except Exception as error:
                    self.active_keys = frozenset()
                    self._tracker.finish(str(error))
                    raise
        return {
            "task_id": task_id,
            "requested_count": len(keys),
            "queued": pending,
            "queued_count": len(pending),
            "skipped": skipped,
            "skipped_count": len(skipped),
        }

    def task_status(self) -> dict[str, Any]:
        with self.lock:
            return {"graph_id": self.graph_id, "progress": self._tracker.public()}

    def _batches(self, keys: tuple[str, ...]) -> Iterator[list[tuple[str, MatchTrack]]]:
        """Read-only batch loading on the prefetch thread; no workbench locks or state."""
        for offset in range(0, len(keys), FLIGHT_READ_BATCH_SIZE):
            if self._closing.is_set():
                return
            chunk = keys[offset : offset + FLIGHT_READ_BATCH_SIZE]
            loaded = self.load_flights_batch(chunk)
            yield [(key, loaded[key]) for key in chunk]

    @staticmethod
    def _identity(key: str) -> tuple[str, str]:
        identity = parse_flight_key(key)
        if identity is None:
            raise ValueError(f"未知 flight_key: {key}")
        return identity

    def _progress(self, _number: int, stats: BatchStats) -> None:
        with self.lock:
            self._tracker.record(stats)

    def _run(self, keys: tuple[str, ...], task_id: str, requested: int) -> None:
        report = MatchReport("workbench", self._pipeline.workers)
        error_message: str | None = None
        try:
            with self.lock:
                self._tracker.started = True
            with report.record(
                self.output_dir, self.graph_id, task_id=task_id,
                matching=self._pipeline.writer.config,
                requested_flights=requested, queued_flights=len(keys),
                skipped_flights=requested - len(keys),
            ):
                self._pipeline.run(
                    report.performance.read_inputs(self._batches(keys)),
                    performance=report.performance,
                    stats=report.stats,
                    resolve_identity=self._identity,
                    total_hint=len(keys),
                    should_stop=self._closing.is_set,
                    capture_system_errors=True,
                    on_progress=self._progress,
                )
                if self._closing.is_set():
                    report.cancelled = True
                    error_message = "工作台已关闭"
        except Exception as error:
            error_message = f"匹配任务失败：{type(error).__name__}: {error}"
            logger.exception("Flight match task failed")
            self._pipeline.close(cancel_futures=True)
        finally:
            with self.lock:
                self.active_keys = frozenset()
                self._tracker.finish(error_message)
