"""Background flight matching, PostgreSQL-backed result store, and task history."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, ItemsView, Iterable, Iterator, Mapping, Sequence, ValuesView
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any

from airport_surface import AirportGraph
from flight import Flight
from flight.flight_repository import database_flight_key
from flight.match_result_repository import (
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from match_pipeline import MatchPipelineSession
from path_map import (
    BatchStats,
    MatchConfig,
    Matcher,
    MatchOutcome,
    ParallelBatchMatcher,
    Path,
    default_match_workers,
)
from route_library import deserialize_edges

_DEFAULT_MATCHER_CLS = Matcher
PARALLEL_MIN_FLIGHTS = 64
PARALLEL_WARM_MIN_FLIGHTS = 16
BATCH_LOAD_SIZE = 400
PERSIST_BATCH_SIZE = 100
logger = logging.getLogger(__name__)

type PreloadedChunk = tuple[list[str], dict[str, Flight]]
type FlightLoader = Callable[[], Flight]
type FlightInputEntry = tuple[str, Flight | FlightLoader]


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


def _record_to_public(flight_key: str, record: FlightMatchResultRecord) -> dict[str, Any]:
    return {
        "flight_key": flight_key,
        "graph_id": record.graph_id,
        "config": dict(record.config),
        "status": record.status,
        "error": record.reason,
        "error_kind": record.error_kind,
        "failure_type": record.failure_type,
        "elapsed_seconds": record.elapsed_seconds,
        "task_id": None,
        "updated_at": record.updated_at.isoformat() if record.updated_at is not None else None,
        "has_path": bool(record.edges_json) and record.status == "success",
    }


def _record_to_item(
    flight_key: str,
    record: FlightMatchResultRecord,
    airport_graph: AirportGraph,
) -> MatchResultItem:
    path: Path | None = None
    if record.status == "success" and record.edges_json:
        edges = deserialize_edges(record.edges_json)
        if edges:
            path = Path(airport_graph, edges, validate=False)
    return MatchResultItem(
        flight_key=flight_key,
        graph_id=record.graph_id,
        config=dict(record.config),
        status=record.status,
        path=path,
        stand_ref=record.stand_ref,
        runway_ref=record.runway_ref,
        error=record.reason,
        error_kind=record.error_kind,
        failure_type=record.failure_type,
        elapsed_seconds=record.elapsed_seconds,
        task_id=None,
        updated_at=record.updated_at.isoformat() if record.updated_at is not None else None,
    )


class _PersistentResultsView(Mapping[str, MatchResultItem]):
    """Read-through mapping over in-flight tasks + PostgreSQL flight_match_results."""

    def __init__(self, owner: FlightMatchTasks) -> None:
        self._owner = owner

    def get(self, key: object, default: Any = None) -> Any:
        if not isinstance(key, str):
            return default
        item = self._owner.get_result(key)
        return item if item is not None else default

    def __getitem__(self, key: str) -> MatchResultItem:
        with self._owner.lock:
            active = self._owner._active.get(key)
            if active is not None:
                return active
            ephemeral = self._owner._ephemeral.get(key)
            if ephemeral is not None:
                return ephemeral
        existing = self._owner.get_result(key)
        item = existing if existing is not None else MatchResultItem(key)
        with self._owner.lock:
            return self._owner._ephemeral.setdefault(key, item)

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return self._owner.get_result(key) is not None

    def __iter__(self) -> Iterator[str]:
        return iter(self._owner._all_results_snapshot())

    def __len__(self) -> int:
        return len(self._owner._all_results_snapshot())

    def items(self) -> ItemsView[str, MatchResultItem]:
        return self._owner._all_results_snapshot().items()

    def values(self) -> ValuesView[MatchResultItem]:
        return self._owner._all_results_snapshot().values()

    def memory_results_snapshot(self) -> dict[str, MatchResultItem]:
        return self._owner.memory_results_snapshot()

    def results_public_batch(self, keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        return self._owner.results_public_batch(keys)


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


class FlightMatchTasks:
    """Own in-flight task state and persist completed results to PostgreSQL."""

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
        read_only: bool = False,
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
        self._read_only = read_only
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
            read_only=read_only,
            matcher=self.matcher,
        )
        self.graph_id = self._pipeline.graph_id
        self._closing = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flight-match")
        self.tasks: dict[str, MatchTask] = {}
        # Active in-flight entries (queued / matching) only.
        self._active: dict[str, MatchResultItem] = {}
        # Pending completed items buffered for batched PostgreSQL upsert (single-worker executor).
        self._pending_persist: list[
            tuple[str, str, MatchResultItem, tuple[str, str] | None]
        ] = []
        # Ephemeral fallback used only when no writable PostgreSQL repository is attached.
        self._ephemeral: dict[str, MatchResultItem] = {}
        self.results: Mapping[str, MatchResultItem] = _PersistentResultsView(self)

    @property
    def _parallel_matcher(self) -> ParallelBatchMatcher | None:
        return self._pipeline.parallel_matcher

    @_parallel_matcher.setter
    def _parallel_matcher(self, value: ParallelBatchMatcher | None) -> None:
        self._pipeline.parallel_matcher = value

    def memory_results_snapshot(self) -> dict[str, MatchResultItem]:
        with self.lock:
            return {**self._ephemeral, **self._active}

    @property
    def _can_persist(self) -> bool:
        return self._pipeline.writer.can_persist and self._resolve_flight_identity is not None

    def close(self) -> None:
        with self.lock:
            self._closing = True
        self.executor.shutdown(wait=True, cancel_futures=True)
        self._pipeline.close(cancel_futures=True)
        with self.lock:
            for task in self.tasks.values():
                self._fail_pending(task.flight_keys, task.task_id, "工作台已关闭", persist=False)

    # ------------------------------------------------------------------
    # Result queries (active memory + PostgreSQL)
    # ------------------------------------------------------------------

    def get_result(self, flight_key: str) -> MatchResultItem | None:
        with self.lock:
            active = self._active.get(flight_key)
            if active is not None:
                return active
            ephemeral = self._ephemeral.get(flight_key)
            if ephemeral is not None:
                return ephemeral
        if self._result_repository is None:
            return None
        stored = self._result_repository.get_by_keys(self.graph_id, [flight_key]).get(flight_key)
        if stored is None:
            return None
        return _record_to_item(flight_key, stored, self.airport_graph)

    def get_results_batch(self, flight_keys: Sequence[str]) -> dict[str, MatchResultItem]:
        """Batch-load MatchResultItems in one DB round-trip while keeping in-memory priority."""
        unique_keys = list(dict.fromkeys(flight_keys))
        output: dict[str, MatchResultItem] = {}
        missing: list[str] = []
        with self.lock:
            for key in unique_keys:
                active = self._active.get(key)
                if active is not None:
                    output[key] = active
                    continue
                ephemeral = self._ephemeral.get(key)
                if ephemeral is not None:
                    output[key] = ephemeral
                    continue
                missing.append(key)
        if missing and self._result_repository is not None:
            stored = self._result_repository.get_by_keys(self.graph_id, missing)
            for key in missing:
                record = stored.get(key)
                if record is not None:
                    output[key] = _record_to_item(key, record, self.airport_graph)
        return output

    def compact_results_batch(
        self, flight_keys: Sequence[str]
    ) -> dict[str, tuple[dict[str, Any], list[tuple[str, str, int]] | None]]:
        """Batch-load public match summaries and raw edge tuples without building Path objects."""
        unique_keys = list(dict.fromkeys(flight_keys))
        output: dict[str, tuple[dict[str, Any], list[tuple[str, str, int]] | None]] = {}
        missing: list[str] = []
        with self.lock:
            for key in unique_keys:
                item = self._active.get(key) or self._ephemeral.get(key)
                if item is not None:
                    edges = (
                        [(str(edge.from_), str(edge.to_), int(edge.key_)) for edge in item.path]
                        if item.status == "success"
                        and item.graph_id == self.graph_id
                        and item.path is not None
                        else None
                    )
                    output[key] = (item.public(), edges)
                else:
                    missing.append(key)
        if missing and self._result_repository is not None:
            stored = self._result_repository.get_by_keys(self.graph_id, missing)
            for key in missing:
                record = stored.get(key)
                if record is None:
                    continue
                edges: list[tuple[str, str, int]] | None = None
                if record.status == "success" and record.edges_json:
                    try:
                        raw = json.loads(record.edges_json)
                        edges = [(str(e[0]), str(e[1]), int(e[2])) for e in raw]
                    except (ValueError, TypeError, IndexError):
                        edges = None
                public = {
                    "flight_key": key,
                    "graph_id": record.graph_id,
                    "config": dict(record.config),
                    "status": record.status,
                    "error": record.reason,
                    "error_kind": record.error_kind,
                    "failure_type": record.failure_type,
                    "elapsed_seconds": round(record.elapsed_seconds, 3),
                    "task_id": None,
                    "updated_at": record.updated_at.isoformat() if record.updated_at else None,
                    "has_path": bool(edges),
                }
                output[key] = (public, edges)
        return output

    def result_public(self, flight_key: str) -> dict[str, Any]:
        return self.results_public_batch([flight_key])[flight_key]

    def results_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        unique_keys = list(dict.fromkeys(flight_keys))
        output: dict[str, dict[str, Any]] = {}
        missing: list[str] = []
        with self.lock:
            for key in unique_keys:
                active = self._active.get(key)
                if active is not None:
                    output[key] = active.public()
                    continue
                ephemeral = self._ephemeral.get(key)
                if ephemeral is not None:
                    output[key] = ephemeral.public()
                    continue
                missing.append(key)
        if missing and self._result_repository is not None:
            stored = self._result_repository.get_by_keys(self.graph_id, missing)
            for key in missing:
                record = stored.get(key)
                output[key] = (
                    _record_to_public(key, record)
                    if record is not None
                    else MatchResultItem(key).public()
                )
        else:
            for key in missing:
                output[key] = MatchResultItem(key).public()
        return output

    def _all_results_snapshot(self) -> dict[str, MatchResultItem]:
        snapshot: dict[str, MatchResultItem] = {}
        if self._result_repository is not None:
            for record in self._result_repository.list_for_graph(self.graph_id):
                key = database_flight_key(record.movement, record.flight_id)
                snapshot[key] = _record_to_item(key, record, self.airport_graph)
        with self.lock:
            snapshot.update(self._ephemeral)
            snapshot.update(self._active)
        return snapshot

    def in_memory_statuses(self) -> dict[str, str]:
        with self.lock:
            return {key: item.status for key, item in (self._ephemeral | self._active).items()}

    def in_memory_public_batch(self, flight_keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        """Return public match dicts for keys currently overridden in memory (no DB queries)."""
        output: dict[str, dict[str, Any]] = {}
        with self.lock:
            for key in flight_keys:
                active = self._active.get(key)
                if active is not None:
                    output[key] = active.public()
                    continue
                ephemeral = self._ephemeral.get(key)
                if ephemeral is not None:
                    output[key] = ephemeral.public()
        return output

    def keys_with_status(self, status: str) -> list[str]:
        with self.lock:
            active_keys = set(self._active)
            override_keys = active_keys | set(self._ephemeral)
            matched_active = [
                key for key, item in self._active.items() if item.status == status
            ]
            matched_ephemeral = [
                key
                for key, item in self._ephemeral.items()
                if key not in active_keys and item.status == status
            ]
        if status in {"queued", "matching"}:
            return matched_active
        stored_keys: list[str] = []
        if self._result_repository is not None:
            stored_keys = [
                key
                for key in self._result_repository.query_flight_keys(self.graph_id, status=status)
                if key not in override_keys
            ]
        return list(dict.fromkeys([*stored_keys, *matched_active, *matched_ephemeral]))

    def keys_with_failure_type(self, failure_type: str) -> list[str]:
        with self.lock:
            active_keys = set(self._active)
            override_keys = active_keys | set(self._ephemeral)
            matched_active = [
                key
                for key, item in self._active.items()
                if item.status == "failed" and item.failure_type == failure_type
            ]
            matched_ephemeral = [
                key
                for key, item in self._ephemeral.items()
                if key not in active_keys
                and item.status == "failed"
                and item.failure_type == failure_type
            ]
        stored_keys: list[str] = []
        if self._result_repository is not None:
            stored_keys = [
                key
                for key in self._result_repository.query_flight_keys(
                    self.graph_id, status="failed", failure_type=failure_type
                )
                if key not in override_keys
            ]
        return list(dict.fromkeys([*stored_keys, *matched_active, *matched_ephemeral]))

    def non_unmatched_keys(self) -> list[str]:
        with self.lock:
            active_keys = set(self._active)
            override_keys = active_keys | set(self._ephemeral)
            mem_keys = [
                key
                for key, item in (
                    *self._active.items(),
                    *((k, v) for k, v in self._ephemeral.items() if k not in active_keys),
                )
                if item.status != "unmatched"
            ]
        stored_keys: list[str] = []
        if self._result_repository is not None:
            stored_keys = [
                key
                for key in self._result_repository.query_flight_keys(self.graph_id)
                if key not in override_keys
            ]
        return list(dict.fromkeys([*stored_keys, *mem_keys]))

    def is_active(self, flight_key: str) -> bool:
        with self.lock:
            return flight_key in self._active

    def clear_ephemeral(self, flight_key: str) -> None:
        with self.lock:
            self._ephemeral.pop(flight_key, None)

    # ------------------------------------------------------------------
    # Task submission & execution
    # ------------------------------------------------------------------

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

        stored_success_keys: set[str] = set()
        if not force and self._result_repository is not None:
            if hasattr(self._result_repository, "current_success_keys"):
                stored_success_keys = self._result_repository.current_success_keys(
                    self.graph_id, keys, config
                )
            else:
                stored_records = self._result_repository.get_by_keys(self.graph_id, keys)
                stored_success_keys = {
                    key
                    for key, record in stored_records.items()
                    if record.status == "success"
                    and record.graph_id == self.graph_id
                    and dict(record.config) == config
                }

        pending: list[str] = []
        skipped: list[dict[str, str]] = []
        repersist_items: list[tuple[str, str, MatchResultItem]] = []
        with self.lock:
            if self._closing:
                raise ValueError("航班工作台正在关闭")
            for key in keys:
                active = self._active.get(key)
                ephemeral = self._ephemeral.get(key)
                if (active is not None and active.status in {"queued", "matching"}) or (
                    ephemeral is not None and ephemeral.status in {"queued", "matching"}
                ):
                    skipped.append({"flight_key": key, "reason": "already_running"})
                    continue
                if not force:
                    if (
                        ephemeral is not None
                        and ephemeral.status == "success"
                        and ephemeral.graph_id == self.graph_id
                        and ephemeral.config == config
                    ) or key in stored_success_keys:
                        skipped.append({"flight_key": key, "reason": "current_success"})
                        continue
                    if (
                        ephemeral is not None
                        and ephemeral.failure_type == "persist_failed"
                        and ephemeral.path is not None
                        and ephemeral.graph_id == self.graph_id
                        and ephemeral.config == config
                    ):
                        self._ephemeral.pop(key, None)
                        ephemeral.status = "queued"
                        ephemeral.error = None
                        ephemeral.error_kind = None
                        ephemeral.failure_type = None
                        ephemeral.task_id = task_id
                        ephemeral.updated_at = self._now()
                        self._active[key] = ephemeral
                        repersist_items.append((task_id, key, ephemeral))
                        continue

                self._ephemeral.pop(key, None)
                self._active[key] = MatchResultItem(
                    flight_key=key,
                    graph_id=self.graph_id,
                    config=config,
                    status="queued",
                    task_id=task_id,
                    updated_at=self._now(),
                )
                pending.append(key)
            all_queued = [key for _, key, _ in repersist_items] + pending
            task_progress = TaskProgress(waiting=len(all_queued))
            self.tasks[task_id] = MatchTask(
                task_id,
                tuple(all_queued),
                self._now(),
                {key: self._active[key].public() for key in all_queued},
                task_progress,
            )
            repersist_batch: list[tuple[str, str, MatchResultItem, tuple[str, str] | None]] = []
            for tid, key, item in repersist_items:
                item.status = "success"
                repersist_batch.append((tid, key, item, self._queue_record_for_persist(key, item)))
            if pending:
                self.executor.submit(self._run, task_id, tuple(pending))
        if repersist_batch:
            self._flush_pending_persist(repersist_batch)
        return {
            "task_id": task_id,
            "requested_count": len(keys),
            "queued": all_queued,
            "queued_count": len(all_queued),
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

    def _run(self, task_id: str, keys: tuple[str, ...]) -> None:
        failure_message = "匹配任务异常终止"
        try:
            if self._use_parallel(len(keys)):
                self._run_parallel(task_id, keys)
                return
            inputs = self._batch_inputs(task_id, keys)
            for outcome in self._pipeline.iter_serial(
                inputs,
                capture_system_errors=True,
                should_stop=self._is_closing,
            ):
                self._complete(task_id, outcome)
                if len(self._pending_persist) >= PERSIST_BATCH_SIZE:
                    self._flush_pending_persist()
        except Exception as error:
            failure_message = f"系统异常（匹配任务终止）：{type(error).__name__}: {error}"
            logger.exception("Flight match task %s failed", task_id)
            self._pipeline.close(cancel_futures=True)
        finally:
            self._flush_pending_persist()
            self._fail_pending(keys, task_id, failure_message)

    def _iter_preloaded_chunks(
        self, task_id: str, keys: tuple[str, ...]
    ) -> Iterator[PreloadedChunk]:
        """Yield active key chunks paired with batch-preloaded flights when supported."""
        for offset in range(0, len(keys), BATCH_LOAD_SIZE):
            chunk = keys[offset : offset + BATCH_LOAD_SIZE]
            active_chunk: list[str] = []
            with self.lock:
                if self._closing:
                    return
                for key in chunk:
                    active = self._active.get(key)
                    if active is not None and active.task_id == task_id:
                        active_chunk.append(key)
            if not active_chunk:
                continue
            preloaded: dict[str, Flight] = (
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
            result = self._active.get(key)
            if result is None or result.task_id != task_id:
                return "skip"
            result.status = "matching"
            result.updated_at = self._now()
            self._snapshot_task_result(key, task_id, result)
            return "ok"

    def _parallel_inputs(
        self,
        task_id: str,
        keys: tuple[str, ...],
    ) -> Iterator[tuple[str, Flight]]:
        for active_chunk, preloaded in self._iter_preloaded_chunks(task_id, keys):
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
                yield key, flight

    def _run_parallel(self, task_id: str, keys: tuple[str, ...]) -> None:
        inputs = self._parallel_inputs(task_id, keys)
        for outcome in self._pipeline.iter_parallel_stream(
            inputs,
            capture_system_errors=True,
            should_stop=self._is_closing,
        ):
            self._complete(task_id, outcome)
            if len(self._pending_persist) >= PERSIST_BATCH_SIZE:
                self._flush_pending_persist()
        if self._pending_persist:
            self._flush_pending_persist()

    def _batch_inputs(
        self,
        task_id: str,
        keys: tuple[str, ...],
    ) -> Iterable[FlightInputEntry]:
        for active_chunk, preloaded in self._iter_preloaded_chunks(task_id, keys):
            for key in active_chunk:
                state = self._begin_matching_key(key, task_id)
                if state == "stop":
                    return
                if state == "skip":
                    continue
                flight = preloaded.pop(key, None)
                yield key, flight if flight is not None else partial(self.load_flight, key)

    def _queue_record_for_persist(
        self,
        key: str,
        result: MatchResultItem,
        *,
        observation_count: int | None = None,
        coverage_ratio: float | None = None,
        max_gap_m: float | None = None,
    ) -> tuple[str, str] | None:
        if not self._can_persist:
            return None
        assert self._resolve_flight_identity is not None
        identity = self._resolve_flight_identity(key)
        if identity is None:
            return None
        movement, flight_id = identity
        record = self._pipeline.writer.build_record(
            movement,
            flight_id,
            status=result.status,
            path=result.path,
            failure_type=result.failure_type,
            error_kind=result.error_kind,
            reason=result.error,
            stand_ref=result.stand_ref,
            runway_ref=result.runway_ref,
            observation_count=observation_count,
            elapsed_seconds=result.elapsed_seconds,
            coverage_ratio=coverage_ratio,
            max_gap_m=max_gap_m,
            config=result.config,
        )
        return identity if self._pipeline.writer.queue_record(record) else None

    def _flush_pending_persist(
        self,
        batch: list[tuple[str, str, MatchResultItem, tuple[str, str] | None]] | None = None,
    ) -> None:
        if batch is None:
            if not self._pending_persist:
                return
            items = list(self._pending_persist)
            self._pending_persist.clear()
        else:
            if not batch:
                return
            items = list(batch)
            batch.clear()
        persisted_ok = self._pipeline.writer.flush(suppress_errors=True)
        with self.lock:
            for task_id, key, result, queued_identity in items:
                if self._active.get(key) is result:
                    del self._active[key]
                    if not (persisted_ok and queued_identity is not None):
                        if queued_identity is not None and not persisted_ok:
                            if result.status == "success":
                                result.status = "failed"
                                result.error_kind = "system"
                                result.failure_type = "persist_failed"
                                result.error = "匹配成功，保存失败，可重试写入"
                            elif result.error:
                                result.error = f"{result.error}（保存失败）"
                            else:
                                result.error = "保存结果到数据库失败"
                        self._ephemeral[key] = result
                self._snapshot_task_result(key, task_id, result)

    def _complete(self, task_id: str, outcome: MatchOutcome) -> None:
        key = outcome.key
        with self.lock:
            result = self._active.get(key)
            if result is None or result.task_id != task_id:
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

        queued_for_db = self._queue_record_for_persist(
            key,
            result,
            observation_count=outcome.observation_count,
            coverage_ratio=outcome.coverage_ratio,
            max_gap_m=outcome.max_gap_m,
        )
        self._pending_persist.append((task_id, key, result, queued_for_db))

    def _fail_pending(
        self,
        keys: Sequence[str],
        task_id: str,
        error: str,
        *,
        persist: bool = True,
    ) -> None:
        to_flush: list[tuple[str, str, MatchResultItem, tuple[str, str] | None]] = []
        with self.lock:
            for key in keys:
                result = self._active.get(key)
                if (
                    result is not None
                    and result.task_id == task_id
                    and result.status in {"queued", "matching"}
                ):
                    result.status = "failed"
                    result.error = error
                    result.error_kind = "system"
                    result.failure_type = "system"
                    result.updated_at = self._now()
                    to_flush.append((task_id, key, result, None))
        if persist and to_flush:
            to_flush = [
                (tid, key, result, self._queue_record_for_persist(key, result))
                for tid, key, result, _ in to_flush
            ]
        self._flush_pending_persist(to_flush)

    def _snapshot_task_result(
        self, key: str, task_id: str | None, result: MatchResultItem
    ) -> None:
        """Copy the latest flight result into its owning task's immutable history."""
        if task_id is None:
            return
        task = self.tasks.get(task_id)
        if task is not None and key in task.results:
            previous = task.results[key]
            updated = result.public()
            task.results[key] = updated
            task.progress.transition(previous, updated)
