"""PostgreSQL match result queries and serialization."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight.match_results import (
    FlightMatchResultRecord,
    FlightMatchResultRepository,
    FlightMatchSummary,
)
from adsb_processing.path_map import DirectedEdge, Path
from adsb_processing.route_library import deserialize_edges

type CompactResultEntry = tuple[dict[str, Any], list[tuple[str, str, int]] | None]


@dataclass(frozen=True, slots=True)
class MatchResultItem:
    summary: FlightMatchSummary
    path: Path | None


def public_match(
    flight_key: str, summary: FlightMatchSummary = FlightMatchSummary()
) -> dict[str, Any]:
    diagnostics = summary.diagnostics
    # Pre-upgrade endpoint candidates are display-only, never backfill evidence.
    if diagnostics and "decoded_od" not in diagnostics and "runways" in diagnostics:
        diagnostics = dict(diagnostics)
        diagnostics["decoded_od"] = {
            "stand": diagnostics.pop("stand", None),
            "runways": diagnostics.pop("runways"),
        }
    return {
        "flight_key": flight_key,
        "graph_id": summary.graph_id,
        "config": dict(summary.config),
        "status": summary.status,
        "error": summary.reason,
        "error_kind": summary.error_kind,
        "failure_type": summary.failure_type,
        "diagnostics": diagnostics,
        "elapsed_seconds": summary.elapsed_seconds,
        "updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
        "has_path": summary.status == "success" and summary.has_edges,
    }


def _record_edges(record: FlightMatchResultRecord) -> tuple[DirectedEdge, ...]:
    if record.status != "success" or not record.edges_json:
        return ()
    try:
        return deserialize_edges(record.edges_json)
    except (ValueError, TypeError, IndexError, KeyError):
        return ()


class MatchResultStore:
    """Read match results exclusively from PostgreSQL."""

    def __init__(
        self,
        *,
        graph_id: str,
        airport_graph: AirportGraph,
        repository: FlightMatchResultRepository,
    ) -> None:
        self.graph_id = graph_id
        self.airport_graph = airport_graph
        self.repository = repository

    def get_result(self, flight_key: str) -> MatchResultItem | None:
        record = self.repository.get_by_keys(self.graph_id, [flight_key]).get(flight_key)
        if not record or record.config.get("trajectory_only"):
            return None
        edges = _record_edges(record)
        return MatchResultItem(
            FlightMatchSummary.from_record(record, has_edges=bool(edges)),
            Path(self.airport_graph, edges, validate=False) if edges else None,
        )

    def compact_results_batch(self, flight_keys: Sequence[str]) -> dict[str, CompactResultEntry]:
        output: dict[str, CompactResultEntry] = {}
        for key, record in self.repository.get_by_keys(self.graph_id, flight_keys).items():
            if record.config.get("trajectory_only"):
                continue
            edges = _record_edges(record)
            summary = FlightMatchSummary.from_record(record, has_edges=bool(edges))
            public = public_match(key, summary)
            public["elapsed_seconds"] = round(summary.elapsed_seconds, 3)
            output[key] = (public, [edge.id for edge in edges] or None)
        return output
