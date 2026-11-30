"""Background flight matching, lazy result caching and task history."""

from __future__ import annotations

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any, Callable, Iterable, Iterator, Sequence

from airport_surface import AirportGraph, graph_id
from flight import Flight
from path_map import (
    BatchStats,
    MatchConfig,
    Matcher,
    MatchOutcome,
    ParallelBatchMatcher,
    Path,
    default_match_workers,
    match_batch,
)

_DEFAULT_MATCHER_CLS = Matcher
PARALLEL_MIN_FLIGHTS = 64
PARALLEL_WARM_MIN_FLIGHTS = 16
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class MatchResultItem:
    flight_key: str
    graph_id: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    status: str = "unmatched"
    path: Path | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    error: str | None = None
    error_kind: str | None = None
    failure_type: str | None = None
    elapsed_seconds: float = 0.0
    task_id: str | None = None
    updated_at: str | None = None

    def public(self) -> dict[str, Any]:
        # Return a lightweight dictionary representation of match results for API responses.
        return {
            "flight_key": self.flight_key,
            "graph_id": self.graph_id,
            "config": dict(self.config),
            "status": self.status,
            "error": self.error,
            "error_kind": self.error_kind,
            "failure_type": self.failure_type,
            "elapsed_seconds": self.elapsed_seconds,
            "task_id": self.task_id,
            "updated_at": self.updated_at,
            "has_path": self.path is not None and self.status == "success",
        }


class LazyMatchResults(dict[str, MatchResultItem]):
    """Create MatchResultItem entries on demand so unmatched flights consume no RAM."""

    def __missing__(self, key: str) -> MatchResultItem:
        item = MatchResultItem(key)
        self[key] = item
        return item


@dataclass(slots=True)
class TaskProgress:
    """Workbench task lifecycle counters composed over BatchStats."""

    batch: BatchStats = field(default_factory=BatchStats)
    waiting: int = 0
    running: int = 0

    def transition(
        self,
        previous: dict[str, Any],
        updated: dict[str, Any],
    ) -> None:
        prev_status = previous["status"]
        if prev_status == "queued":
            self.waiting = max(0, self.waiting - 1)
        elif prev_status == "matching":
            self.running = max(0, self.running - 1)
        else:
            self.batch.counts[prev_status] -= 1
            if self.batch.counts[prev_status] <= 0:
                del self.batch.counts[prev_status]
            self.batch.matching_seconds -= previous["elapsed_seconds"]
            if prev_status == "failed":
                prev_failure = previous["failure_type"] or prev_status
                self.batch.failures[prev_failure] -= 1
                if self.batch.failures[prev_failure] <= 0:
                    del self.batch.failures[prev_failure]

        new_status = updated["status"]
        if new_status == "queued":
            self.waiting += 1
        elif new_status == "matching":
            self.running += 1
        else:
            self.batch.add(new_status, updated["failure_type"], updated["elapsed_seconds"])

    def merge(self, other: TaskProgress) -> None:
        self.waiting += other.waiting
        self.running += other.running
        self.batch.merge(other.batch)

    def to_dict(self) -> dict[str, Any]:
        summary = self.batch.summary()
        total = self.waiting + self.running + summary["matched_flights"] + summary["failed_flights"]
        summary["total_flights"] = total
        return {
            "total": total,
            "waiting": self.waiting,
            "running": self.running,
            "success": summary["matched_flights"],
            "failed": summary["failed_flights"],
            "complete": not (self.waiting or self.running),
            "summary": summary,
        }


@dataclass(slots=True)
class MatchTask:
    task_id: str
    flight_keys: tuple[str, ...]
    created_at: str
    results: dict[str, dict[str, Any]]
    progress: TaskProgress = field(default_factory=TaskProgress)


BATCH_LOAD_SIZE = 200


class FlightMatchTasks:
    """Own match results and the serial matching worker for one immutable graph."""

    def __init__(
        self,
        load_flight: Callable[[str], Flight],
        *,
        airport_graph: AirportGraph,
        lock: Any,
        config: MatchConfig,
        validate_keys: Callable[[Sequence[str]], set[str]],
        load_flights_batch: Callable[[Sequence[str]], dict[str, Flight]] | None = None,
        workers: int | None = None,
    ) -> None:
        self.load_flight = load_flight
        self.load_flights_batch = load_flights_batch
        self.validate_keys = validate_keys
        self.lock = lock
        self.airport_graph = airport_graph
        self.match_config = config
        self.graph_id = graph_id(airport_graph)
        self.matcher = Matcher(airport_graph, self.match_config)
        self._workers = default_match_workers() if workers is None else workers
        if self._workers < 1:
            raise ValueError("workers must be >= 1")
        self._parallel_matcher: ParallelBatchMatcher | None = None
        self._closing = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flight-match")
        self.tasks: dict[str, MatchTask] = {}
        self.results: dict[str, MatchResultItem] = LazyMatchResults()

    def close(self) -> None:
        with self.lock:
            self._closing = True
        self.executor.shutdown(wait=True, cancel_futures=True)
        parallel_matcher = self._parallel_matcher
        self._parallel_matcher = None
        if parallel_matcher is not None:
            parallel_matcher.close(cancel_futures=True)
        with self.lock:
            for task in self.tasks.values():
                self._fail_pending(task.flight_keys, task.task_id, "工作台已关闭")

    def result_public(self, flight_key: str) -> dict[str, Any]:
        existing = dict.get(self.results, flight_key)
        if existing is None:
            return MatchResultItem(flight_key).public()
        return existing.public()

    def keys_with_status(self, status: str) -> list[str]:
        return [key for key, item in self.results.items() if item.status == status]

    def keys_with_failure_type(self, failure_type: str) -> list[str]:
        return [
            key
            for key, item in self.results.items()
            if item.status == "failed" and item.failure_type == failure_type
        ]

    def non_unmatched_keys(self) -> list[str]:
        return [key for key, item in self.results.items() if item.status != "unmatched"]

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def submit(self, flight_keys: Sequence[str], *, force: bool = False) -> dict[str, Any]:
        keys = list(dict.fromkeys(flight_keys))
        if not keys:
            raise ValueError("至少选择一条航班")
        known = self.validate_keys(keys)
        if len(known) != len(keys):
            raise KeyError("未知 flight_key")
        task_id = hashlib.sha256(
            f"{self.graph_id}:{keys}:{self._now()}".encode()
        ).hexdigest()[:20]
        config = asdict(self.match_config)
        pending = []
        skipped: list[dict[str, str]] = []
        with self.lock:
            if self._closing:
                raise ValueError("航班工作台正在关闭")
            for key in keys:
                result = self.results[key]
                if result.status in {"queued", "matching"}:
                    skipped.append({"flight_key": key, "reason": "already_running"})
                    continue
                cache_hit = (
                    not force
                    and result.status == "success"
                    and result.graph_id == self.graph_id
                    and result.config == config
                )
                if cache_hit:
                    skipped.append({"flight_key": key, "reason": "current_success"})
                    continue
                result.graph_id = self.graph_id
                result.config = config
                result.status = "queued"
                result.path = None
                result.stand_ref = None
                result.runway_ref = None
                result.error = None
                result.error_kind = None
                result.failure_type = None
                result.elapsed_seconds = 0.0
                result.task_id = task_id
                result.updated_at = self._now()
                pending.append(key)
            task_progress = TaskProgress(waiting=len(pending))
            self.tasks[task_id] = MatchTask(
                task_id,
                tuple(pending),
                self._now(),
                {key: self.results[key].public() for key in pending},
                task_progress,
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
        """Return progress; when include_items is False, include only requested flight_keys."""
        wanted_tasks = set(task_ids or ())
        wanted_keys = set(flight_keys or ())
        with self.lock:
            tasks = [
                task for task_id, task in self.tasks.items()
                if not wanted_tasks or task_id in wanted_tasks
            ]
            payload = []
            total_progress = TaskProgress()
            for task in tasks:
                total_progress.merge(task.progress)
                if include_items:
                    task_flight_keys = list(task.flight_keys)
                    items = [dict(task.results[key]) for key in task.flight_keys]
                elif wanted_keys:
                    matched_keys = [key for key in wanted_keys if key in task.results]
                    task_flight_keys = matched_keys
                    items = [dict(task.results[key]) for key in matched_keys]
                else:
                    task_flight_keys = []
                    items = []
                payload.append(
                    {
                        "task_id": task.task_id,
                        "flight_keys": task_flight_keys,
                        **task.progress.to_dict(),
                        "items": items,
                    }
                )
        return {"graph_id": self.graph_id, "tasks": payload, "progress": total_progress.to_dict()}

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

    def _ensure_parallel_matcher(self) -> ParallelBatchMatcher:
        if self._parallel_matcher is None:
            self._parallel_matcher = ParallelBatchMatcher(
                self.airport_graph,
                self.match_config,
                workers=self._workers,
            )
        return self._parallel_matcher

    def _run(self, task_id: str, keys: tuple[str, ...]) -> None:
        failure_message = "匹配任务异常终止"
        try:
            if self._use_parallel(len(keys)):
                self._run_parallel(task_id, keys)
                return
            inputs = self._batch_inputs(task_id, keys)
            for outcome in match_batch(
                self.matcher,
                inputs,
                capture_system_errors=True,
                should_stop=self._is_closing,
            ):
                self._complete(task_id, outcome)
        except Exception as error:
            failure_message = f"系统异常（匹配任务终止）：{type(error).__name__}: {error}"
            logger.exception("Flight match task %s failed", task_id)
            parallel_matcher = self._parallel_matcher
            self._parallel_matcher = None
            if parallel_matcher is not None:
                try:
                    parallel_matcher.close(cancel_futures=True)
                except Exception:
                    logger.exception("Failed to close broken parallel matcher")
        finally:
            self._fail_pending(keys, task_id, failure_message)

    def _iter_preloaded_chunks(
        self, task_id: str, keys: tuple[str, ...]
    ) -> Iterator[tuple[list[str], dict[str, Flight]]]:
        """Yield active key chunks paired with batch-preloaded flights when supported."""
        for offset in range(0, len(keys), BATCH_LOAD_SIZE):
            chunk = keys[offset : offset + BATCH_LOAD_SIZE]
            active_chunk: list[str] = []
            with self.lock:
                if self._closing:
                    return
                for key in chunk:
                    if self.results[key].task_id == task_id:
                        active_chunk.append(key)
            if not active_chunk:
                continue
            preloaded: dict[str, Flight] = {}
            if self.load_flights_batch is not None:
                try:
                    preloaded = self.load_flights_batch(active_chunk)
                except Exception:
                    preloaded = {}
            yield active_chunk, preloaded

    def _begin_matching_key(self, key: str, task_id: str) -> str:
        """Mark ``key`` as matching; returns ``'ok'``, ``'skip'``, or ``'stop'``."""
        with self.lock:
            if self._closing:
                return "stop"
            result = self.results[key]
            if result.task_id != task_id:
                return "skip"
            result.status = "matching"
            result.updated_at = self._now()
            self._snapshot_task_result(key, task_id)
            return "ok"

    def _run_parallel(self, task_id: str, keys: tuple[str, ...]) -> None:
        runner = self._ensure_parallel_matcher()
        for active_chunk, preloaded in self._iter_preloaded_chunks(task_id, keys):
            ready_items: list[tuple[str, Flight]] = []
            for key in active_chunk:
                state = self._begin_matching_key(key, task_id)
                if state == "stop":
                    return
                if state == "skip":
                    continue
                flight = preloaded.pop(key, None)
                if flight is None:
                    try:
                        flight = self.load_flight(key)
                    except Exception as error:
                        self._complete(task_id, MatchOutcome.from_system_error(key, error))
                        continue
                ready_items.append((key, flight))

            if not ready_items:
                continue
            for outcome in runner.match_chunk(
                ready_items,
                capture_system_errors=True,
                should_stop=self._is_closing,
            ):
                self._complete(task_id, outcome)

    def _batch_inputs(
        self,
        task_id: str,
        keys: tuple[str, ...],
    ) -> Iterable[tuple[str, Flight | Callable[[], Flight]]]:
        for active_chunk, preloaded in self._iter_preloaded_chunks(task_id, keys):
            for key in active_chunk:
                state = self._begin_matching_key(key, task_id)
                if state == "stop":
                    return
                if state == "skip":
                    continue
                flight = preloaded.pop(key, None)
                yield key, flight if flight is not None else partial(self.load_flight, key)

    def _complete(self, task_id: str, outcome: MatchOutcome) -> None:
        key = outcome.key
        with self.lock:
            result = self.results[key]
            if result.task_id != task_id:
                return
            result.status = outcome.status
            result.path = outcome.path
            result.stand_ref = outcome.stand_ref
            result.runway_ref = outcome.runway_ref
            result.error = outcome.reason
            result.error_kind = outcome.error_kind
            result.failure_type = outcome.failure_type
            result.elapsed_seconds = outcome.elapsed_seconds
            result.updated_at = self._now()
            self._snapshot_task_result(key, task_id)

    def _fail_pending(self, keys: Sequence[str], task_id: str, error: str) -> None:
        with self.lock:
            for key in keys:
                result = self.results[key]
                if result.task_id == task_id and result.status in {"queued", "matching"}:
                    result.status = "failed"
                    result.error = error
                    result.error_kind = "system"
                    result.failure_type = "system"
                    result.updated_at = self._now()
                    self._snapshot_task_result(key, task_id)

    def _snapshot_task_result(self, key: str, task_id: str | None) -> None:
        """Copy the latest flight result into its owning task's immutable history."""
        if task_id is None:
            return
        task = self.tasks.get(task_id)
        if task is not None and key in task.results:
            previous = task.results[key]
            updated = self.results[key].public()
            task.results[key] = updated
            task.progress.transition(previous, updated)
