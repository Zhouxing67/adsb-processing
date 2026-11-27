"""Unified route library importer for both batch runs and workbench matches."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from airport_surface import AirportGraph, EdgeId, graph_id, load_graph
from path_map import DirectedEdge, PathRecord
from path_map import Path as MatchedPath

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


@dataclass(frozen=True, slots=True)
class ImportSummary:
    """Counts produced when importing one batch matching output directory."""

    run_dir: Path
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


def _require_file(path: Path) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"Required batch output file not found: {path}")
    return path


def import_batch_run(
    run_dir: str | Path,
    repository: RouteLibraryRepository,
    *,
    replace_candidates: bool = True,
) -> ImportSummary:
    """Read graph.json, paths.jsonl, and matches.jsonl and persist unique routes.

    By default replaces existing ``candidate`` routes for the same ``graph_id`` while
    preserving ``verified`` / ``rejected`` / ``manual`` entries. Pass
    ``replace_candidates=False`` to append incrementally without deleting candidates.
    """
    directory = Path(run_dir)
    graph_file = _require_file(directory / "graph.json")
    paths_file = _require_file(directory / "paths.jsonl")
    matches_file = _require_file(directory / "matches.jsonl")

    raw_graph_doc = json.loads(graph_file.read_text(encoding="utf-8"))
    airport_graph = load_graph(graph_file)
    declared_id = raw_graph_doc.get("graph_id")
    graph_identity = str(declared_id) if declared_id else graph_id(airport_graph)

    resolved_paths: dict[int, MatchedPath] = {}
    with paths_file.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            item = json.loads(text)
            path_id = int(item["path_id"])
            record = PathRecord.from_dict(item["path"])
            resolved_paths[path_id] = record.resolve(
                airport_graph, actual_graph_id=graph_identity
            )

    total_match_rows = 0
    matched_items: list[MatchedRouteItem] = []

    with matches_file.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            total_match_rows += 1
            item = json.loads(text)
            path_id = item.get("path_id")
            if path_id is None:
                continue
            matched_path = resolved_paths.get(int(path_id))
            if matched_path is None:
                raise ValueError(f"matches.jsonl references unknown path_id: {path_id!r}")
            raw_flight_id = item.get("flight_id")
            raw_stand = item.get("stand_ref")
            raw_runway = item.get("runway_ref")
            matched_items.append(
                MatchedRouteItem(
                    flight_id=str(raw_flight_id) if raw_flight_id is not None else None,
                    movement=str(item["movement_type"]),
                    stand_ref=str(raw_stand) if raw_stand is not None else None,
                    runway_ref=str(raw_runway) if raw_runway is not None else None,
                    path=matched_path,
                )
            )

    result = import_matched_paths(
        airport_graph,
        graph_identity,
        matched_items,
        repository,
        replace_candidates=replace_candidates,
    )
    return ImportSummary(
        run_dir=directory,
        graph_id=result.graph_id,
        total_match_rows=total_match_rows,
        matched_rows=result.evaluated_flights,
        skipped_missing_od=result.skipped_missing_stand + result.skipped_missing_runway,
        unique_routes=result.unique_routes,
        deleted_candidates=result.deleted_candidates,
        inserted_routes=result.inserted_routes,
        existing_routes=result.existing_routes,
    )
