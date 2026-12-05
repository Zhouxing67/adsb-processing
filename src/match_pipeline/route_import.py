"""Unified route-library import use case shared by CLI and Workbench."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from airport_surface import AirportGraph, graph_id
from flight.match_result_repository import (
    FlightMatchResultRecord,
    FlightMatchResultRepository,
)
from path_map import Path as MatchedPath
from route_library import (
    MatchedRouteItem,
    RouteLibraryRepository,
    deserialize_edges,
    import_matched_paths,
)


class EmptyMatchResultsError(ValueError):
    """Raised when a replace-mode import finds zero persisted match results for the graph."""


@dataclass(frozen=True, slots=True)
class RouteImportOutcome:
    """Unified summary returned to both CLI and Workbench route-import callers."""

    graph_id: str
    total_match_rows: int
    evaluated_flights: int
    unique_routes: int
    deleted_candidates: int
    inserted_routes: int
    existing_routes: int
    skipped_missing_stand: int
    skipped_missing_runway: int
    skipped_invalid_path: int

    @property
    def matched_rows(self) -> int:
        return self.evaluated_flights

    @property
    def skipped_missing_od(self) -> int:
        return self.skipped_missing_stand + self.skipped_missing_runway


def import_routes_from_match_results(
    airport_graph: AirportGraph,
    match_results: FlightMatchResultRepository,
    route_repository: RouteLibraryRepository,
    *,
    graph_identity: str | None = None,
    flight_keys: Sequence[str] | None = None,
    extra_items: Sequence[MatchedRouteItem] = (),
    replace_candidates: bool = True,
    guard_empty_replace: bool = True,
) -> RouteImportOutcome:
    """Import deduplicated routes from ``public.flight_match_results`` into ``route_library``.

    Shared by both ``adsb routes import`` (CLI) and ``RouteLibraryService.import_matched_routes``
    (Workbench) so path deserialization caching, empty-replace protection, and deduplication
    behave identically across both entry points.
    """
    identity = graph_identity or graph_id(airport_graph)
    if flight_keys is None:
        records: list[FlightMatchResultRecord] = match_results.list_for_graph(identity)
    else:
        unique_keys = list(dict.fromkeys(flight_keys))
        records = (
            list(match_results.get_by_keys(identity, unique_keys).values())
            if unique_keys
            else []
        )

    if guard_empty_replace and replace_candidates and not records and not extra_items:
        raise EmptyMatchResultsError(
            f"No match results found in public.flight_match_results for graph "
            f"{identity}. Run `adsb match batch` first."
        )

    resolved_cache: dict[str, MatchedPath] = {}
    matched_items: list[MatchedRouteItem] = []
    seen_identities: set[tuple[str, str]] = set()

    for item in extra_items:
        matched_items.append(item)
        if item.flight_id:
            seen_identities.add((item.movement, item.flight_id))

    for record in records:
        if (record.movement, record.flight_id) in seen_identities:
            continue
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
        route_repository,
        replace_candidates=replace_candidates,
    )
    return RouteImportOutcome(
        graph_id=result.graph_id,
        total_match_rows=len(records) + len(extra_items),
        evaluated_flights=result.evaluated_flights,
        unique_routes=result.unique_routes,
        deleted_candidates=result.deleted_candidates,
        inserted_routes=result.inserted_routes,
        existing_routes=result.existing_routes,
        skipped_missing_stand=result.skipped_missing_stand,
        skipped_missing_runway=result.skipped_missing_runway,
        skipped_invalid_path=result.skipped_invalid_path,
    )
