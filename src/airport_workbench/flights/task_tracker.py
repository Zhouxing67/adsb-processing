"""Aggregate progress for the current or most recent matching task."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from adsb_processing.path_map import BatchStats


@dataclass(slots=True)
class TaskTracker:
    """Callers hold the workbench lock for all reads and updates."""

    total: int = 0
    started: bool = False
    complete: bool = True
    error: str | None = None
    batch: BatchStats = field(default_factory=BatchStats)

    def begin(self, total: int) -> None:
        self.total = total
        self.started = False
        self.complete = total == 0
        self.error = None
        self.batch = BatchStats()

    def record(self, stats: BatchStats) -> None:
        # The pipeline owns and continues mutating its BatchStats.
        snapshot = BatchStats()
        snapshot.merge(stats)
        self.batch = snapshot

    def finish(self, error: str | None) -> None:
        self.error = error
        if error is not None:
            remaining = max(0, self.total - self.batch.counts.total())
            self.batch.counts["failed"] += remaining
        self.complete = True

    def public(self) -> dict[str, Any]:
        remaining = max(0, self.total - self.batch.counts.total())
        return {
            "total": self.total,
            "waiting": remaining if not self.started and not self.complete else 0,
            "running": remaining if self.started and not self.complete else 0,
            "success": self.batch.counts["success"],
            "failed": self.batch.counts["failed"],
            "complete": self.complete,
            "error": self.error,
        }
