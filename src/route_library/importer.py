"""Unified route library importer for both batch runs and workbench matches."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from airport_surface import AirportGraph, EdgeId
from path_map import DirectedEdge, path_total_length
from path_map import Path as MatchedPath

from .anomalies import detect_route_anomalies
from .models import (
    RouteEntry,
    RouteFlightMatch,
    normalize_movement,
    normalize_runway_ref,
    normalize_stand_ref,
)
from .repository import RouteLibraryRepository


@dataclass(frozen=True, slots=True)
class MatchedRouteItem:
    """Normalized input record shared by batch and workbench route-library importers."""

    flight_id: str | None
    movement: str
    stand_ref: str | None
    runway_ref: str | None
    path: MatchedPath


@dataclass(frozen=True, slots=True)
class MatchedImportResult:
    """Counts produced by the unified ``import_matched_paths`` core."""

    graph_id: str
    evaluated_flights: int
    unique_routes: int
    deleted_candidates: int
    inserted_routes: int
    existing_routes: int
    skipped_missing_stand: int
    skipped_missing_runway: int
    skipped_invalid_path: int


def import_matched_paths(
    airport_graph: AirportGraph,
    graph_identity: str,
    items: Iterable[MatchedRouteItem],
    repository: RouteLibraryRepository,
    *,
    replace_candidates: bool = True,
) -> MatchedImportResult:
    """Single source of truth for deduplicating matched flights into ``route_library``."""
    evaluated_flights = 0
    skipped_missing_stand = 0
    skipped_missing_runway = 0
    skipped_invalid_path = 0
    unique_entries: dict[str, RouteEntry] = {}
    seen_route_ids: dict[tuple[str, str, str, tuple[DirectedEdge, ...]], str] = {}
    edge_lengths: dict[EdgeId, float] = {}
    flight_matches: list[RouteFlightMatch] = []

    for item in items:
        evaluated_flights += 1
        stand_ref = item.stand_ref.strip() if item.stand_ref else ""
        if not stand_ref:
            skipped_missing_stand += 1
            continue
        runway_ref = item.runway_ref.strip() if item.runway_ref else ""
        if not runway_ref:
            skipped_missing_runway += 1
            continue
        try:
            movement = normalize_movement(item.movement)
            normalized_stand = normalize_stand_ref(stand_ref)
            normalized_runway = normalize_runway_ref(runway_ref)
        except ValueError:
            skipped_invalid_path += 1
            continue

        edges = item.path.edges
        if not edges:
            skipped_invalid_path += 1
            continue

        dedup_key = (movement, normalized_stand, normalized_runway, edges)
        route_id = seen_route_ids.get(dedup_key)
        if route_id is None:
            try:
                entry = RouteEntry.from_path(
                    airport_graph,
                    item.path,
                    movement=movement,
                    stand_ref=normalized_stand,
                    runway_ref=normalized_runway,
                    graph_identity=graph_identity,
                    total_length_m=path_total_length(airport_graph, edges, edge_lengths),
                )
            except ValueError:
                skipped_invalid_path += 1
                continue
            route_id = entry.route_id
            seen_route_ids[dedup_key] = route_id
            unique_entries[route_id] = entry

        if item.flight_id is not None and item.flight_id.strip():
            flight_matches.append(
                RouteFlightMatch(
                    route_id=route_id,
                    movement=movement,
                    flight_id=item.flight_id.strip(),
                )
            )

    # Compute once per distinct path before opening the write transaction.
    reports = detect_route_anomalies(
        list(unique_entries.values()), airport_graph=airport_graph, graph_identity=graph_identity
    )
    entries = [
        replace(
            unique_entries[report.route_id],
            anomaly_status=report.status,
            anomaly_reasons=tuple(report.reason_records()),
        )
        for report in reports
    ]
    if not entries:
        # Failed matches and incomplete OD pairs cannot safely replace a library.
        deleted = inserted = existing = 0
    elif replace_candidates:
        deleted, inserted, existing = repository.replace_candidates(
            graph_identity, entries, flight_matches=flight_matches
        )
    else:
        deleted = 0
        inserted, existing = repository.upsert_routes(entries, flight_matches=flight_matches)

    return MatchedImportResult(
        graph_id=graph_identity,
        evaluated_flights=evaluated_flights,
        unique_routes=len(entries),
        deleted_candidates=deleted,
        inserted_routes=inserted,
        existing_routes=existing,
        skipped_missing_stand=skipped_missing_stand,
        skipped_missing_runway=skipped_missing_runway,
        skipped_invalid_path=skipped_invalid_path,
    )
