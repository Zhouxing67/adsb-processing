"""Matching report shared by CLI and workbench. Read metrics after the threads join."""

from __future__ import annotations

import json
import logging
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Literal
from zoneinfo import ZoneInfo

from adsb_processing.flight.match_results import BATCH_UPSERT_SIZE
from adsb_processing.flight.observations import FLIGHT_READ_BATCH_SIZE
from adsb_processing.path_map import BatchStats

logger = logging.getLogger(__name__)
LOCAL_TIMEZONE = ZoneInfo("Asia/Shanghai")
DEFAULT_OUTPUT_DIR = Path("outputs/path_map")


@dataclass(slots=True)
class PipelineStats:
    read_seconds: float = 0.0
    read_batches: int = 0
    read_wait_seconds: float = 0.0
    write_seconds: float = 0.0
    write_batches: int = 0
    written_flights: int = 0
    write_wait_seconds: float = 0.0

    def read_inputs[T](self, batches: Iterator[Sequence[T]]) -> Iterator[T]:
        """Time only advancing the loader, excluding suspension at yield."""
        while True:
            started = perf_counter()
            try:
                batch = next(batches)
            except StopIteration:
                return
            finally:
                self.read_seconds += perf_counter() - started
            self.read_batches += 1
            yield from batch

    def merge(self, other: PipelineStats) -> None:
        self.read_seconds += other.read_seconds
        self.read_batches += other.read_batches
        self.read_wait_seconds += other.read_wait_seconds
        self.write_seconds += other.write_seconds
        self.write_batches += other.write_batches
        self.written_flights += other.written_flights
        self.write_wait_seconds += other.write_wait_seconds


@dataclass(slots=True)
class MatchReport:
    source: Literal["cli", "workbench"]
    workers: int
    stats: BatchStats = field(default_factory=BatchStats)
    performance: PipelineStats = field(default_factory=PipelineStats)
    summary: dict[str, Any] = field(default_factory=dict, init=False)
    cancelled: bool = False

    @contextmanager
    def record(
        self, output_dir: Path, graph_id: str, *, task_id: str | None = None, **details: Any
    ) -> Generator[dict[str, Any]]:
        """Enclose the pipeline so writes settle before the final snapshot."""
        started_at = datetime.now(LOCAL_TIMEZONE)
        started = perf_counter()
        directory = output_dir / started_at.strftime("%Y%m%d_%H%M%S")
        if task_id is not None:
            directory = output_dir / "workbench" / f"{directory.name}_{task_id}"
            details["task_id"] = task_id
        try:
            directory.mkdir(parents=True, exist_ok=False)
        except OSError:
            if self.source == "cli":
                raise
            logger.exception("Could not create match report directory %s", directory)
            directory = None

        status = "failed"
        try:
            yield details
            status = "cancelled" if self.cancelled else "completed"
        except KeyboardInterrupt:
            status = "cancelled"
            raise
        finally:
            self.summary = {
                "source": self.source,
                "status": status,
                "started_at": started_at.isoformat(),
                "completed_at": datetime.now(LOCAL_TIMEZONE).isoformat(),
                "graph_id": graph_id,
                "workers": self.workers,
                **self.stats.summary(),
                "elapsed_seconds": perf_counter() - started,
                "read_batch_size": FLIGHT_READ_BATCH_SIZE,
                "write_batch_size": BATCH_UPSERT_SIZE,
                "performance": asdict(self.performance),
                **details,
            }
            if directory is not None:
                try:
                    self._write(directory)
                except OSError:
                    # Preserve an in-flight exception and keep workbench reporting best effort.
                    if self.source == "cli" and status == "completed":
                        raise
                    logger.exception("Could not write match summary to %s", directory)

    def _write(self, directory: Path) -> None:
        temp = directory / "summary.json.tmp"
        temp.write_text(json.dumps(self.summary, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(directory / "summary.json")
