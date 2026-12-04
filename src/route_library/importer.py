"""Unified route library importer for both batch runs and workbench matches."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from airport_surface import AirportGraph, EdgeId, graph_id
from path_map import DirectedEdge
from path_map import Path as MatchedPath

from .models import (
    RouteEntry,
    RouteFlightMatch,
    deserialize_edges,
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


class StoredMatchRecord(Protocol):
    """Minimal structural contract for a persisted flight match row."""

    @property
    def flight_id(self) -> str: ...
    @property
    def movement(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def stand_ref(self) -> str | None: ...
    @property
    def runway_ref(self) -> str | None: ...
    @property
    def edges_json(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class ImportSummary:
    """Counts produced when importing persisted flight match results into route_library."""

    graph_id: str
    total_match_rows: int
    matched_rows: int
    skipped_missing_od: int
    unique_routes: int
    deleted_candidates: int
    inserted_routes: int
    existing_routes: int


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

    def _path_total_length(edges: tuple[DirectedEdge, ...]) -> float:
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
                    total_length_m=_path_total_length(edges),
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

    entries = list(unique_entries.values())
    if replace_candidates:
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


def import_match_results(
    airport_graph: AirportGraph,
    records: Iterable[StoredMatchRecord],
    repository: RouteLibraryRepository,
    *,
    graph_identity: str | None = None,
    replace_candidates: bool = True,
) -> ImportSummary:
    """Import deduplicated routes from persisted ``flight_match_results`` rows.

    By default replaces existing ``candidate`` routes for the same ``graph_id`` while
    preserving ``verified`` / ``rejected`` / ``manual`` entries. Pass
    ``replace_candidates=False`` to append incrementally without deleting candidates.
    """
    identity = graph_identity or graph_id(airport_graph)
    resolved_cache: dict[str, MatchedPath] = {}
    total_match_rows = 0
    matched_items: list[MatchedRouteItem] = []

    for record in records:
        total_match_rows += 1
        if record.status != "success" or not record.edges_json:
            continue
        matched_path = resolved_cache.get(record.edges_json)
        if matched_path is None:
            edges = deserialize_edges(record.edges_json)
            if not edges:
                continue
            matched_path = MatchedPath(airport_graph, edges, validate=False)
            resolved_cache[record.edges_json] = matched_path
        matched_items.append(
            MatchedRouteItem(
                flight_id=record.flight_id,
                movement=record.movement,
                stand_ref=record.stand_ref,
                runway_ref=record.runway_ref,
                path=matched_path,
            )
        )

    result = import_matched_paths(
        airport_graph,
        identity,
        matched_items,
        repository,
        replace_candidates=replace_candidates,
    )
    return ImportSummary(
        graph_id=result.graph_id,
        total_match_rows=total_match_rows,
        matched_rows=result.evaluated_flights,
        skipped_missing_od=result.skipped_missing_stand + result.skipped_missing_runway,
        unique_routes=result.unique_routes,
        deleted_candidates=result.deleted_candidates,
        inserted_routes=result.inserted_routes,
        existing_routes=result.existing_routes,
    )
