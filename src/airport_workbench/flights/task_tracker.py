"""In-memory task history and incremental progress tracking for flight matching."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from path_map import BatchStats

from .match_result_store import MatchResultItem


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
        self._remove(previous)
        self._add(updated)

    def _remove(self, item: dict[str, Any]) -> None:
        status = item["status"]
        if status == "queued":
            self.waiting = max(0, self.waiting - 1)
            return
        if status == "matching":
            self.running = max(0, self.running - 1)
            return
        self.batch.counts[status] -= 1
        if self.batch.counts[status] <= 0:
            del self.batch.counts[status]
        self.batch.matching_seconds -= item["elapsed_seconds"]
        if status == "failed":
            failure = item["failure_type"] or status
            self.batch.failures[failure] -= 1
            if self.batch.failures[failure] <= 0:
                del self.batch.failures[failure]

    def _add(self, item: dict[str, Any]) -> None:
        status = item["status"]
        if status == "queued":
            self.waiting += 1
        elif status == "matching":
            self.running += 1
        else:
            self.batch.add(status, item["failure_type"], item["elapsed_seconds"])

    def merge(self, other: TaskProgress) -> None:
        self.waiting += other.waiting
        self.running += other.running
        self.batch.merge(other.batch)

    def to_dict(self) -> dict[str, Any]:
        summary = self.batch.summary()
        total = (
            self.waiting
            + self.running
            + summary["matched_flights"]
            + summary["failed_flights"]
        )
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


class TaskTracker:
    """Own MatchTask snapshots and aggregate progress for frontend polling."""

    def __init__(self, lock: Any) -> None:
        self._lock = lock
        self.tasks: dict[str, MatchTask] = {}

    def register_locked(
        self,
        task_id: str,
        flight_keys: Sequence[str],
        initial_results: dict[str, dict[str, Any]],
        created_at: str,
    ) -> MatchTask:
        task = MatchTask(
            task_id=task_id,
            flight_keys=tuple(flight_keys),
            created_at=created_at,
            results=initial_results,
            progress=TaskProgress(waiting=len(flight_keys)),
        )
        self.tasks[task_id] = task
        return task

    def record_snapshot_locked(
        self,
        task_id: str | None,
        flight_key: str,
        result: MatchResultItem,
    ) -> None:
        """Copy the latest flight result into its owning task's immutable history."""
        if task_id is None:
            return
        task = self.tasks.get(task_id)
        if task is None or flight_key not in task.results:
            return
        previous = task.results[flight_key]
        updated = result.public()
        task.results[flight_key] = updated
        task.progress.transition(previous, updated)

    def status(
        self,
        graph_id: str,
        task_ids: Sequence[str] | None = None,
        *,
        include_items: bool = True,
        flight_keys: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Return progress; when include_items is False, include only requested flight_keys."""
        wanted_tasks = set(task_ids or ())
        wanted_keys = set(flight_keys or ())
        with self._lock:
            selected = [
                task
                for task_id, task in self.tasks.items()
                if not wanted_tasks or task_id in wanted_tasks
            ]
            payload = []
            total_progress = TaskProgress()
            for task in selected:
                total_progress.merge(task.progress)
                selected_keys = _select_task_keys(task, include_items, wanted_keys)
                payload.append(
                    {
                        "task_id": task.task_id,
                        "flight_keys": selected_keys,
                        **task.progress.to_dict(),
                        "items": [dict(task.results[key]) for key in selected_keys],
                    }
                )
        return {
            "graph_id": graph_id,
            "tasks": payload,
            "progress": total_progress.to_dict(),
        }


def _select_task_keys(
    task: MatchTask,
    include_items: bool,
    wanted_keys: set[str],
) -> list[str]:
    if include_items:
        return list(task.flight_keys)
    if wanted_keys:
        return [key for key in wanted_keys if key in task.results]
    return []
