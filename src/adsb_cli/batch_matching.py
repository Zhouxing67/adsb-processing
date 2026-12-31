"""Thin CLI runner delegating batch matching and persistence to ``match_pipeline``."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator

from adsb_processing.airport_surface import EdgeId, load_graph
from adsb_processing.flight import MatchTrack, MovementType
from adsb_processing.flight.database import FlightDatabase, flight_source_name
from adsb_processing.match_pipeline import MatchPipelineSession
from adsb_processing.match_pipeline.report import MatchReport, PipelineStats
from adsb_processing.path_map import BatchStats, MatchConfig, default_match_workers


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
        performance: PipelineStats,
    ) -> Iterator[MatchTrack]:
        batches = self.database.observations.iterate_batches(
            self.movement_type.value,
            limit,
            exclude_flight_ids=exclude_flight_ids,
        )
        yield from performance.read_inputs(batches)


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
        self.resume = resume

    def run(self) -> dict[str, Any]:
        if not self.graph_path.exists():
            raise FileNotFoundError(f"Airport graph does not exist: {self.graph_path}")
        if not self.datasets:
            raise ValueError("At least one dataset is required")
        repository = self.datasets[0].database.match_results
        airport_graph = load_graph(self.graph_path)
        report = MatchReport("cli", self.workers)
        summaries: list[dict[str, Any]] = []
        seen_paths: set[tuple[EdgeId, ...]] = set()

        pipeline = MatchPipelineSession(
            airport_graph,
            repository,
            match_config=self.match_config,
            workers=self.workers,
        )
        graph_identity = pipeline.graph_id
        with report.record(
            self.output_dir, graph_identity, batches=summaries, matching=asdict(self.match_config)
        ) as details, pipeline:
            for dataset in self.datasets:
                ds_started = time.perf_counter()

                def _log_progress(
                    number: int, ds_stats: BatchStats, name: str = dataset.name
                ) -> None:
                    print(
                        f"[{name}] processed={number} "
                        f"matched={ds_stats.counts['success']} failed={ds_stats.counts['failed']}"
                    )

                performance = PipelineStats()
                batch_stats = BatchStats()
                try:
                    skip_ids = None
                    if self.resume:
                        skip_ids = repository.existing_flight_ids(
                            graph_identity, dataset.movement_type.value, pipeline.writer.config
                        )
                        if skip_ids:
                            print(
                                f"[{dataset.name}] resume: skipping {len(skip_ids)} matched flights"
                            )

                    pipeline.run(
                        (
                            (flight.flight_id, flight)
                            for flight in dataset.iterate(
                                limit=self.limit,
                                exclude_flight_ids=skip_ids,
                                performance=performance,
                            )
                        ),
                        resolve_identity=lambda key: (dataset.movement_type.value, key),
                        total_hint=self.limit,
                        progress_interval=self.progress_interval,
                        performance=performance,
                        stats=batch_stats,
                        on_progress=_log_progress,
                        seen_paths=seen_paths,
                    )
                finally:
                    details["unique_paths"] = len(seen_paths)
                    ds_elapsed = time.perf_counter() - ds_started
                    ds_summary = batch_stats.summary()
                    total = ds_summary["total_flights"]
                    summaries.append(
                        {
                            "batch": dataset.name,
                            "input": dataset.source,
                            **ds_summary,
                            "performance": asdict(performance),
                            "elapsed_seconds": ds_elapsed,
                            "average_seconds_per_flight": ds_elapsed / total if total else None,
                        }
                    )
                    report.stats.merge(batch_stats)
                    report.performance.merge(performance)
                print(
                    f"[{dataset.name}] total={total} matched={ds_summary['matched_flights']} "
                    f"failed={ds_summary['failed_flights']} elapsed={ds_elapsed:.2f}s"
                )

        return report.summary
