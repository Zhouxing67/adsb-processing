"""Thin CLI runner delegating batch matching and persistence to ``match_pipeline``."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from airport_surface import EdgeId, load_graph
from flight import Flight, MovementType
from flight.database import FlightDatabase, flight_source_name
from flight.match_results import FlightMatchResultRepository
from match_pipeline import MatchPipelineSession
from path_map import BatchStats, MatchConfig, default_match_workers

LOCAL_TIMEZONE = ZoneInfo("Asia/Shanghai")


@dataclass(frozen=True, slots=True)
class DatabaseDataset:
    name: str
    movement_type: MovementType
    database: FlightDatabase

    @property
    def source(self) -> str:
        return flight_source_name(self.movement_type.value)

    def iterate(
        self,
        limit: int | None = None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
    ) -> Iterator[Flight]:
        yield from self.database.observations.iterate(
            self.movement_type.value,
            limit,
            exclude_flight_ids=exclude_flight_ids,
        )


class BatchMatchingRunner:
    """Thin CLI adapter running ``MatchPipelineSession`` and writing ``summary.json``."""

    def __init__(
        self,
        graph_path: Path,
        datasets: tuple[DatabaseDataset, ...],
        output_dir: Path,
        *,
        match_config: MatchConfig | None = None,
        limit: int | None = None,
        workers: int | None = None,
        progress_interval: int = 100,
        result_repository: FlightMatchResultRepository | None = None,
        resume: bool = False,
    ) -> None:
        self.graph_path = graph_path
        self.output_dir = output_dir
        self.match_config = match_config or MatchConfig()
        self.limit = limit
        self.workers = default_match_workers() if workers is None else workers
        if self.workers < 1:
            raise ValueError("workers must be >= 1")
        if progress_interval < 0:
            raise ValueError("progress_interval must be >= 0")
        self.progress_interval = progress_interval
        self.datasets = datasets
        self._result_repository = result_repository
        self.resume = resume

    def _resolve_repository(self) -> FlightMatchResultRepository:
        if self._result_repository is not None:
            return self._result_repository
        if not self.datasets:
            raise ValueError("At least one dataset or explicit result_repository is required")
        return self.datasets[0].database.match_results

    def run(self) -> dict[str, Any]:
        if not self.graph_path.exists():
            raise FileNotFoundError(f"Airport graph does not exist: {self.graph_path}")
        repository = self._resolve_repository()
        airport_graph = load_graph(self.graph_path)
        run_started_at = datetime.now(LOCAL_TIMEZONE)
        run_dir = self.output_dir / run_started_at.strftime("%Y%m%d_%H%M%S")
        run_dir.mkdir(parents=True, exist_ok=False)

        summaries: list[dict[str, Any]] = []
        stats = BatchStats()
        seen_paths: set[tuple[EdgeId, ...]] = set()
        started = time.perf_counter()

        with MatchPipelineSession(
            airport_graph,
            repository,
            match_config=self.match_config,
            source="batch",
            workers=self.workers,
        ) as pipeline:
            graph_identity = pipeline.graph_id
            for dataset in self.datasets:
                ds_started = time.perf_counter()

                def _log_progress(
                    number: int, ds_stats: BatchStats, name: str = dataset.name
                ) -> None:
                    print(
                        f"[{name}] processed={number} "
                        f"matched={ds_stats.counts['success']} failed={ds_stats.counts['failed']}"
                    )

                skip_ids: set[str] | None = None
                if self.resume:
                    skip_ids = repository.existing_flight_ids(
                        graph_identity, dataset.movement_type.value
                    )
                    if skip_ids:
                        print(f"[{dataset.name}] resume: skipping {len(skip_ids)} matched flights")

                batch_stats = pipeline.run(
                    (
                        (flight.flight_id, flight)
                        for flight in dataset.iterate(limit=self.limit, exclude_flight_ids=skip_ids)
                    ),
                    resolve_identity=lambda key: (dataset.movement_type.value, key),
                    total_hint=self.limit,
                    progress_interval=self.progress_interval,
                    flush_on_progress=True,
                    on_progress=_log_progress,
                    seen_paths=seen_paths,
                )
                ds_elapsed = time.perf_counter() - ds_started
                ds_summary = batch_stats.summary()
                total = ds_summary["total_flights"]
                print(
                    f"[{dataset.name}] total={total} matched={ds_summary['matched_flights']} "
                    f"failed={ds_summary['failed_flights']} elapsed={ds_elapsed:.2f}s"
                )
                summaries.append(
                    {
                        "batch": dataset.name,
                        "input": dataset.source,
                        **ds_summary,
                        "elapsed_seconds": ds_elapsed,
                        "average_seconds_per_flight": ds_elapsed / total if total else None,
                    }
                )
                stats.merge(batch_stats)

        report = {
            "started_at": run_started_at.isoformat(),
            "completed_at": datetime.now(LOCAL_TIMEZONE).isoformat(),
            "graph_id": graph_identity,
            "workers": self.workers,
            **stats.summary(),
            "unique_paths": len(seen_paths),
            "elapsed_seconds": time.perf_counter() - started,
            "batches": summaries,
        }
        (run_dir / "summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return report
