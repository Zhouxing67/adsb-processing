"""Application runner for ZBAA ADS-B map-matching experiments."""

from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from airport_surface import AirportGraph, EdgeId, graph_id, load_graph
from flight import Flight, MovementType
from flight.flight_repository import FlightDatabase, flight_source_name
from flight.match_result_repository import (
    BATCH_UPSERT_SIZE,
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from path_map import (
    BatchStats,
    DirectedEdge,
    MatchConfig,
    ParallelBatchMatcher,
    default_match_workers,
)
from route_library import serialize_edges

LOCAL_TIMEZONE = ZoneInfo("Asia/Shanghai")
PREFETCH_QUEUE_SIZE = 512
_END_OF_STREAM = object()


def _prefetch_flights(
    source: Iterator[Flight], *, maxsize: int = PREFETCH_QUEUE_SIZE
) -> Iterator[Flight]:
    """Read flights on a background thread so PostgreSQL I/O overlaps with matching."""
    buffer: queue.Queue[Flight | BaseException | object] = queue.Queue(maxsize=maxsize)
    stop_event = threading.Event()

    def _put(item: Flight | BaseException | object) -> bool:
        while not stop_event.is_set():
            try:
                buffer.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def _producer() -> None:
        try:
            for flight in source:
                if not _put(flight):
                    return
        except BaseException as error:
            _put(error)
        finally:
            _put(_END_OF_STREAM)

    worker = threading.Thread(target=_producer, name="batch-flight-prefetch", daemon=True)
    worker.start()
    try:
        while True:
            item = buffer.get()
            if item is _END_OF_STREAM:
                return
            if isinstance(item, BaseException):
                raise item
            assert isinstance(item, Flight)
            yield item
    finally:
        stop_event.set()
        worker.join(timeout=2.0)


@dataclass(frozen=True, slots=True)
class DatabaseDataset:
    name: str
    movement_type: MovementType
    database: FlightDatabase

    @property
    def source(self) -> str:
        return flight_source_name(self.movement_type.value)

    def iterate(self, limit: int | None = None) -> Iterator[Flight]:
        yield from self.database.observations.iterate(self.movement_type.value, limit)


def _cached_path_length(
    airport_graph: AirportGraph,
    edges: tuple[DirectedEdge, ...],
    edge_lengths: dict[EdgeId, float],
) -> float:
    total = 0.0
    for edge in edges:
        key = edge.id
        length = edge_lengths.get(key)
        if length is None:
            length = float(
                airport_graph.length(
                    airport_graph.graph.edges[edge.from_, edge.to_, edge.key_]["geometry"]
                )
            )
            edge_lengths[key] = length
            edge_lengths[(edge.to_, edge.from_, edge.key_)] = length
        total += length
    return total


class BatchMatchingRunner:
    """Match prepared datasets, persist results to PostgreSQL, and write summary.json."""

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

    def _resolve_repository(self) -> FlightMatchResultRepository:
        if self._result_repository is not None:
            return self._result_repository
        if not self.datasets:
            raise ValueError("At least one dataset or explicit result_repository is required")
        return self.datasets[0].database.match_results

    def _run_batch(
        self,
        dataset: DatabaseDataset,
        matcher: ParallelBatchMatcher,
        airport_graph: AirportGraph,
        graph_identity: str,
        repository: FlightMatchResultRepository,
        config_dict: dict[str, Any],
        edge_lengths: dict[EdgeId, float],
        seen_paths: set[tuple[EdgeId, ...]],
    ) -> tuple[dict[str, Any], BatchStats]:
        started = time.perf_counter()
        stats = BatchStats()
        pending: list[FlightMatchResultRecord] = []
        flight_stream = _prefetch_flights(dataset.iterate(limit=self.limit))
        inputs = ((flight.flight_id, flight) for flight in flight_stream)
        for number, outcome in enumerate(matcher.match_iter(inputs), start=1):
            stats.add(outcome.status, outcome.failure_type, outcome.elapsed_seconds)
            path = outcome.path
            if path is None:
                edges_json = None
                edge_count = None
                total_length_m = None
            else:
                seen_paths.add(path.edge_ids)
                edges_json = serialize_edges(path.edges)
                edge_count = len(path.edges)
                total_length_m = _cached_path_length(airport_graph, path.edges, edge_lengths)

            pending.append(
                FlightMatchResultRecord(
                    graph_id=graph_identity,
                    movement=dataset.movement_type.value,
                    flight_id=outcome.key,
                    status=outcome.status,
                    failure_type=outcome.failure_type,
                    error_kind=outcome.error_kind,
                    reason=outcome.reason,
                    stand_ref=outcome.stand_ref,
                    runway_ref=outcome.runway_ref,
                    edges_json=edges_json,
                    edge_count=edge_count,
                    total_length_m=total_length_m,
                    observation_count=outcome.observation_count,
                    elapsed_seconds=outcome.elapsed_seconds,
                    source="batch",
                    config=config_dict,
                )
            )
            if len(pending) >= BATCH_UPSERT_SIZE:
                repository.upsert_many(pending)
                pending.clear()

            if self.progress_interval > 0 and number % self.progress_interval == 0:
                if pending:
                    repository.upsert_many(pending)
                    pending.clear()
                print(
                    f"[{dataset.name}] processed={number} "
                    f"matched={stats.counts['success']} failed={stats.counts['failed']}"
                )

        if pending:
            repository.upsert_many(pending)
            pending.clear()

        elapsed = time.perf_counter() - started
        summary = stats.summary()
        total = summary["total_flights"]
        print(
            f"[{dataset.name}] total={total} matched={summary['matched_flights']} "
            f"failed={summary['failed_flights']} elapsed={elapsed:.2f}s"
        )
        return {
            "batch": dataset.name,
            "input": dataset.source,
            **summary,
            "elapsed_seconds": elapsed,
            "average_seconds_per_flight": elapsed / total if total else None,
        }, stats

    def run(self) -> dict[str, Any]:
        if not self.graph_path.exists():
            raise FileNotFoundError(f"Airport graph does not exist: {self.graph_path}")
        repository = self._resolve_repository()
        airport_graph = load_graph(self.graph_path)
        run_started_at = datetime.now(LOCAL_TIMEZONE)
        run_dir = self.output_dir / run_started_at.strftime("%Y%m%d_%H%M%S")
        run_dir.mkdir(parents=True, exist_ok=False)
        graph_identity = graph_id(airport_graph)
        config_dict = asdict(self.match_config)

        summaries: list[dict[str, Any]] = []
        stats = BatchStats()
        edge_lengths: dict[EdgeId, float] = {}
        seen_paths: set[tuple[EdgeId, ...]] = set()
        started = time.perf_counter()
        with ParallelBatchMatcher(
            airport_graph, self.match_config, workers=self.workers
        ) as matcher:
            for dataset in self.datasets:
                summary, batch_stats = self._run_batch(
                    dataset,
                    matcher,
                    airport_graph,
                    graph_identity,
                    repository,
                    config_dict,
                    edge_lengths,
                    seen_paths,
                )
                summaries.append(summary)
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
