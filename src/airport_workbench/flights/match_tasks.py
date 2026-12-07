"""Background flight matching orchestrator built over MatchResultStore and TaskTracker."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import partial
from typing import Any

from airport_surface import AirportGraph
from flight import Flight
from flight.match_result_repository import FlightMatchResultRepository
from match_pipeline import MatchPipelineSession
from path_map import (
    MatchConfig,
    Matcher,
    MatchOutcome,
    ParallelBatchMatcher,
    default_match_workers,
)

from .match_result_store import CompactResultEntry, MatchResultItem, MatchResultStore
from .task_tracker import MatchTask, TaskProgress, TaskTracker

_DEFAULT_MATCHER_CLS = Matcher
PARALLEL_MIN_FLIGHTS = 64
PARALLEL_WARM_MIN_FLIGHTS = 16
BATCH_LOAD_SIZE = 400
PERSIST_BATCH_SIZE = 100
logger = logging.getLogger(__name__)

type PreloadedChunk = tuple[list[str], dict[str, Flight]]
type FlightLoader = Callable[[], Flight]
type FlightInputEntry = tuple[str, Flight | FlightLoader]

__all__ = [
    "BATCH_LOAD_SIZE",
    "FlightMatchTasks",
    "MatchResultItem",
    "MatchTask",
    "PARALLEL_MIN_FLIGHTS",
    "PARALLEL_WARM_MIN_FLIGHTS",
    "PERSIST_BATCH_SIZE",
    "TaskProgress",
]


@dataclass(slots=True)
class _PendingPersist:
    """Completed match item waiting for the next batched PostgreSQL upsert."""

    task_id: str
    flight_key: str
    item: MatchResultItem
    queued_for_db: bool


class FlightMatchTasks:
    """Coordinate background matching, batched PostgreSQL persistence, and progress polling."""

    def __init__(
        self,
        load_flight: Callable[[str], Flight],
        *,
        airport_graph: AirportGraph,
        lock: Any,
        config: MatchConfig,
        validate_keys: Callable[[Sequence[str]], set[str]],
        load_flights_batch: Callable[[Sequence[str]], dict[str, Flight]] | None = None,
        result_repository: FlightMatchResultRepository | None = None,
        resolve_flight_identity: Callable[[str], tuple[str, str] | None] | None = None,
        workers: int | None = None,
    ) -> None:
        self.load_flight = load_flight
        self.load_flights_batch = load_flights_batch
        self.validate_keys = validate_keys
        self.lock = lock
        self.airport_graph = airport_graph
        self.match_config = config
        self.matcher = Matcher(airport_graph, self.match_config)
        self._result_repository = result_repository
        self._resolve_flight_identity = resolve_flight_identity
        self._workers = default_match_workers() if workers is None else workers
        if self._workers < 1:
            raise ValueError("workers must be >= 1")

        self._pipeline = MatchPipelineSession(
            airport_graph,
            result_repository,
            match_config=self.match_config,
            source="workbench",
            workers=self._workers,
            batch_size=PERSIST_BATCH_SIZE,
            matcher=self.matcher,
        )
        self.graph_id = self._pipeline.graph_id
        self._closing = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flight-match")

        self._store = MatchResultStore(
            graph_id=self.graph_id,
            airport_graph=airport_graph,
            lock=lock,
            repository=result_repository,
        )
        self._tracker = TaskTracker(lock)
        self._pending_persist: list[_PendingPersist] = []

        self.tasks: dict[str, MatchTask] = self._tracker.tasks
        self._active: dict[str, MatchResultItem] = self._store.active

    @property
    def _parallel_matcher(self) -> ParallelBatchMatcher | None:
        return self._pipeline.parallel_matcher

    @_parallel_matcher.setter
    def _parallel_matcher(self, value: ParallelBatchMatcher | None) -> None:
        self._pipeline.parallel_matcher = value

    @property
    def _can_persist(self) -> bool:
        return self._pipeline.writer.can_persist and self._resolve_flight_identity is not None

    def close(self) -> None:
        with self.lock:
            self._closing = True
        self.executor.shutdown(wait=True, cancel_futures=True)
        self._pipeline.close(cancel_futures=True)
        with self.lock:
            tasks = list(self.tasks.values())
        for task in tasks:
            self._fail_pending(task.flight_keys, task.task_id, "工作台已关闭", persist=False)

    # ------------------------------------------------------------------
    # Result queries (delegated to MatchResultStore)
    # ------------------------------------------------------------------

    def get_result(self, flight_key: str) -> MatchResultItem | None:
        return self._store.get_result(flight_key)

    def compact_results_batch(
        self, flight_keys: Sequence[str]
    ) -> dict[str, CompactResultEntry]:
        return self._store.compact_results_batch(flight_keys)

    def result_public(self, flight_key: str) -> dict[str, Any]:
        return self._store.result_public(flight_key)

    def results_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        return self._store.results_public_batch(flight_keys)

    def in_flight_statuses(self) -> dict[str, str]:
        return self._store.in_flight_statuses()

    def in_flight_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        return self._store.in_flight_public_batch(flight_keys)

    def is_active(self, flight_key: str) -> bool:
        return self._store.is_active(flight_key)

    # ------------------------------------------------------------------
    # Task submission & status
    # ------------------------------------------------------------------

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _find_stored_success_keys(
        self,
        keys: Sequence[str],
        config: dict[str, Any],
        *,
        force: bool,
    ) -> set[str]:
        if force or self._result_repository is None:
            return set()
        if hasattr(self._result_repository, "current_success_keys"):
            return self._result_repository.current_success_keys(self.graph_id, keys, config)
        stored = self._result_repository.get_by_keys(self.graph_id, keys)
        return {
            key
            for key, record in stored.items()
            if record.status == "success"
            and record.graph_id == self.graph_id
            and dict(record.config) == config
        }

    def submit(self, flight_keys: Sequence[str], *, force: bool = False) -> dict[str, Any]:
        keys = list(dict.fromkeys(flight_keys))
        if not keys:
            raise ValueError("至少选择一条航班")
        if len(self.validate_keys(keys)) != len(keys):
            raise KeyError("未知 flight_key")

        task_id = hashlib.sha256(
            f"{self.graph_id}:{keys}:{self._now()}".encode()
        ).hexdigest()[:20]
        config = asdict(self.match_config)
        stored_success_keys = self._find_stored_success_keys(keys, config, force=force)

        pending: list[str] = []
        skipped: list[dict[str, str]] = []
        now = self._now()
        with self.lock:
            if self._closing:
                raise ValueError("航班工作台正在关闭")
            for key in keys:
                if self._store.is_running_locked(key):
                    skipped.append({"flight_key": key, "reason": "already_running"})
                elif not force and key in stored_success_keys:
                    skipped.append({"flight_key": key, "reason": "current_success"})
                else:
                    self._store.enqueue_locked(key, task_id, config, now)
                    pending.append(key)
            self._tracker.register_locked(
                task_id,
                pending,
                {key: self._store.active[key].public() for key in pending},
                now,
            )
            if pending:
                self.executor.submit(self._run, task_id, tuple(pending))

        return {
            "task_id": task_id,
            "requested_count": len(keys),
            "queued": pending,
            "queued_count": len(pending),
            "skipped": skipped,
            "skipped_count": len(skipped),
        }

    def task_status(
        self,
        task_ids: Sequence[str] | None = None,
        *,
        include_items: bool = True,
        flight_keys: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        return self._tracker.status(
            self.graph_id,
            task_ids,
            include_items=include_items,
            flight_keys=flight_keys,
        )

    # ------------------------------------------------------------------
    # Background execution & chunked flight preloading
    # ------------------------------------------------------------------

    def _use_parallel(self, count: int) -> bool:
        min_flights = (
            PARALLEL_WARM_MIN_FLIGHTS
            if self._parallel_matcher is not None
            else PARALLEL_MIN_FLIGHTS
        )
        return (
            self._workers > 1
            and count >= min_flights
            and self.load_flights_batch is not None
            and Matcher is _DEFAULT_MATCHER_CLS
            and type(self.matcher) is _DEFAULT_MATCHER_CLS
        )

    def _is_closing(self) -> bool:
        with self.lock:
            return self._closing

    def _run(self, task_id: str, keys: tuple[str, ...]) -> None:
        failure_message = "匹配任务异常终止"
        try:
            if self._use_parallel(len(keys)):
                self._run_parallel(task_id, keys)
                return
            for outcome in self._pipeline.iter_serial(
                self._batch_inputs(task_id, keys),
                capture_system_errors=True,
                should_stop=self._is_closing,
            ):
                self._record_outcome(task_id, outcome)
        except Exception as error:
            failure_message = f"系统异常（匹配任务终止）：{type(error).__name__}: {error}"
            logger.exception("Flight match task %s failed", task_id)
            self._pipeline.close(cancel_futures=True)
        finally:
            self._flush_pending_persist()
            self._fail_pending(keys, task_id, failure_message)

    def _run_parallel(self, task_id: str, keys: tuple[str, ...]) -> None:
        for outcome in self._pipeline.iter_parallel_stream(
            self._parallel_inputs(task_id, keys),
            capture_system_errors=True,
            should_stop=self._is_closing,
        ):
            self._record_outcome(task_id, outcome)
        if self._pending_persist:
            self._flush_pending_persist()

    def _iter_preloaded_chunks(
        self, task_id: str, keys: tuple[str, ...]
    ) -> Iterator[PreloadedChunk]:
        """Yield active key chunks paired with batch-preloaded flights when supported."""
        for offset in range(0, len(keys), BATCH_LOAD_SIZE):
            chunk = keys[offset : offset + BATCH_LOAD_SIZE]
            with self.lock:
                if self._closing:
                    return
                active_chunk = self._store.active_keys_for_task_locked(chunk, task_id)
            if not active_chunk:
                continue
            preloaded = (
                self.load_flights_batch(active_chunk)
                if self.load_flights_batch is not None
                else {}
            )
            yield active_chunk, preloaded

    def _begin_matching_key(self, key: str, task_id: str) -> str:
        """Mark ``key`` as matching; returns ``'ok'``, ``'skip'``, or ``'stop'``."""
        with self.lock:
            if self._closing:
                return "stop"
            item = self._store.begin_matching_locked(key, task_id, self._now())
            if item is None:
                return "skip"
            self._tracker.record_snapshot_locked(task_id, key, item)
            return "ok"

    def _iter_ready_keys(
        self, task_id: str, keys: tuple[str, ...]
    ) -> Iterator[tuple[str, Flight | None]]:
        for active_chunk, preloaded in self._iter_preloaded_chunks(task_id, keys):
            for key in active_chunk:
                state = self._begin_matching_key(key, task_id)
                if state == "stop":
                    return
                if state == "skip":
                    continue
                yield key, preloaded.pop(key, None)

    def _parallel_inputs(
        self, task_id: str, keys: tuple[str, ...]
    ) -> Iterator[tuple[str, Flight]]:
        for key, flight in self._iter_ready_keys(task_id, keys):
            if flight is None:
                try:
                    flight = self.load_flight(key)
                except Exception as error:
                    self._complete(task_id, MatchOutcome.from_system_error(key, error))
                    continue
            yield key, flight

    def _batch_inputs(
        self, task_id: str, keys: tuple[str, ...]
    ) -> Iterable[FlightInputEntry]:
        for key, flight in self._iter_ready_keys(task_id, keys):
            yield key, flight if flight is not None else partial(self.load_flight, key)

    # ------------------------------------------------------------------
    # Completion, batched persistence & failure settlement
    # ------------------------------------------------------------------

    def _record_outcome(self, task_id: str, outcome: MatchOutcome) -> None:
        self._complete(task_id, outcome)
        if len(self._pending_persist) >= PERSIST_BATCH_SIZE:
            self._flush_pending_persist()

    def _queue_record_for_persist(
        self,
        key: str,
        item: MatchResultItem,
        *,
        observation_count: int | None = None,
        coverage_ratio: float | None = None,
        max_gap_m: float | None = None,
    ) -> bool:
        if not self._can_persist:
            return False
        assert self._resolve_flight_identity is not None
        identity = self._resolve_flight_identity(key)
        if identity is None:
            return False
        movement, flight_id = identity
        record = self._pipeline.writer.build_record(
            movement,
            flight_id,
            status=item.status,
            path=item.path,
            failure_type=item.failure_type,
            error_kind=item.error_kind,
            reason=item.error,
            stand_ref=item.stand_ref,
            runway_ref=item.runway_ref,
            observation_count=observation_count,
            elapsed_seconds=item.elapsed_seconds,
            coverage_ratio=coverage_ratio,
            max_gap_m=max_gap_m,
            config=item.config,
        )
        return bool(self._pipeline.writer.queue_record(record))

    def _complete(self, task_id: str, outcome: MatchOutcome) -> None:
        with self.lock:
            item = self._store.apply_outcome_locked(task_id, outcome, self._now())
            if item is None:
                return
        queued_for_db = self._queue_record_for_persist(
            outcome.key,
            item,
            observation_count=outcome.observation_count,
            coverage_ratio=outcome.coverage_ratio,
            max_gap_m=outcome.max_gap_m,
        )
        self._pending_persist.append(
            _PendingPersist(
                task_id=task_id,
                flight_key=outcome.key,
                item=item,
                queued_for_db=queued_for_db,
            )
        )

    def _flush_pending_persist(
        self,
        batch: list[_PendingPersist] | None = None,
    ) -> None:
        source = self._pending_persist if batch is None else batch
        if not source:
            return
        entries = list(source)
        source.clear()

        persisted_ok = self._pipeline.writer.flush(suppress_errors=True)
        with self.lock:
            for entry in entries:
                if entry.queued_for_db and not persisted_ok:
                    entry.item.status = "failed"
                    entry.item.error_kind = "system"
                    entry.item.failure_type = "persist_failed"
                    entry.item.error = "保存结果到数据库失败"
                self._store.release_active_locked(entry.flight_key, entry.item)
                self._tracker.record_snapshot_locked(
                    entry.task_id, entry.flight_key, entry.item
                )

    def _fail_pending(
        self,
        keys: Sequence[str],
        task_id: str,
        error: str,
        *,
        persist: bool = True,
    ) -> None:
        with self.lock:
            failed_items = self._store.fail_pending_locked(keys, task_id, error, self._now())
        if not failed_items:
            return
        batch = [
            _PendingPersist(
                task_id=task_id,
                flight_key=item.flight_key,
                item=item,
                queued_for_db=(
                    self._queue_record_for_persist(item.flight_key, item) if persist else False
                ),
            )
            for item in failed_items
        ]
        self._flush_pending_persist(batch)
