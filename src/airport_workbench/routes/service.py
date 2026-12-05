"""Route library listing, geometry resolution, review, and match import service."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from math import ceil
from typing import Any

from airport_surface import AirportGraph
from db import DatabaseSession
from flight.flight_repository import FlightDatabase
from match_pipeline import import_routes_from_match_results
from path_map import PathGraphMismatch
from route_library.anomalies import detect_route_anomalies
from route_library.importer import MatchedRouteItem
from route_library.models import (
    RouteEntry,
    RouteStatus,
    normalize_movement,
    normalize_runway_ref,
)
from route_library.repository import RouteLibraryRepository

from ..shared.serializers import path_geojson

logger = logging.getLogger(__name__)


class RouteLibraryService:
    """Coordinate route_library queries, review updates, and matched-flight imports."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        flight_database: FlightDatabase,
        *,
        graph_id: str,
        lock: Any,
        items: Mapping[str, Any],
        results: Mapping[str, Any],
        page_out_of_range_cls: Callable[[int, int], ValueError],
        resolve_items: Callable[[Sequence[str]], dict[str, Any]] | None = None,
    ) -> None:
        self.airport_graph = airport_graph
        self.flight_database = flight_database
        self.repository = RouteLibraryRepository(flight_database.postgres)
        self.graph_id = graph_id
        self.lock = lock
        self.items = items
        self.results = results
        self._page_out_of_range = page_out_of_range_cls
        self._resolve_items_batch = resolve_items

    def _resolve_items(self, keys: Sequence[str]) -> dict[str, Any]:
        if self._resolve_items_batch is not None:
            return self._resolve_items_batch(keys)
        return {key: self.items[key] for key in dict.fromkeys(keys) if key in self.items}

    def serialize_entry(self, entry: RouteEntry) -> dict[str, Any]:
        return {
            "route_id": entry.route_id,
            "graph_id": entry.graph_id,
            "matches_current_graph": entry.graph_id == self.graph_id,
            "movement": entry.movement,
            "stand_ref": entry.stand_ref,
            "runway_ref": entry.runway_ref,
            "runway_interface_node": entry.runway_interface_node,
            "edge_count": entry.edge_count,
            "total_length_m": entry.total_length_m,
            "flight_count": entry.flight_count,
            "status": entry.status.value,
            "source": entry.source.value,
            "note": entry.note,
            "created_at": entry.created_at.isoformat() if entry.created_at else None,
            "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
        }

    def _serialize_metadata(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        created_at = entry["created_at"]
        updated_at = entry["updated_at"]
        return {
            "route_id": entry["route_id"],
            "graph_id": entry["graph_id"],
            "matches_current_graph": entry["graph_id"] == self.graph_id,
            "movement": entry["movement"],
            "stand_ref": entry["stand_ref"],
            "runway_ref": entry["runway_ref"],
            "runway_interface_node": entry["runway_interface_node"],
            "edge_count": entry["edge_count"],
            "total_length_m": entry["total_length_m"],
            "flight_count": entry["flight_count"],
            "status": entry["status"],
            "source": entry["source"],
            "note": entry["note"],
            "created_at": created_at.isoformat() if created_at else None,
            "updated_at": updated_at.isoformat() if updated_at else None,
        }

    def list_routes(
        self,
        *,
        query: str = "",
        movement: str | None = None,
        stand_ref: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_ref: str | None = None,
        runway_refs: Sequence[str] | None = None,
        runway_interface_node: str | None = None,
        status: str | None = None,
        all_graphs: bool = False,
        sort_by: str | None = None,
        sort_dir: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        if page < 1 or not 1 <= page_size <= 200:
            raise ValueError("page must be >= 1 and page_size must be between 1 and 200")
        normalized_movement = normalize_movement(movement) if movement else None
        normalized_stand = stand_ref.strip() if stand_ref and stand_ref.strip() else None
        normalized_stands = (
            None
            if stand_refs is None
            else [item.strip() for item in stand_refs if item and item.strip()]
        )
        normalized_runway = (
            normalize_runway_ref(runway_ref) if runway_ref and runway_ref.strip() else None
        )
        normalized_runways = (
            None
            if runway_refs is None
            else [normalize_runway_ref(item) for item in runway_refs if item and item.strip()]
        )
        normalized_status = RouteStatus(status).value if status else None
        start = (page - 1) * page_size

        result = self.repository.query_metadata_page(
            graph_id=None if all_graphs else self.graph_id,
            movement=normalized_movement,
            stand_ref=normalized_stand,
            stand_refs=normalized_stands,
            runway_ref=normalized_runway,
            runway_refs=normalized_runways,
            runway_interface_node=(runway_interface_node or "").strip() or None,
            status=normalized_status,
            query=query,
            sort_by=sort_by,
            sort_dir=sort_dir,
            offset=start,
            limit=page_size,
        )
        total = result["total"]
        total_pages = ceil(total / page_size) if total else 0
        if total_pages and page > total_pages:
            raise self._page_out_of_range(page, total_pages)
        if not total_pages and page != 1:
            raise self._page_out_of_range(page, 0)
        page_items = [self._serialize_metadata(entry) for entry in result["items"]]
        return {
            "items": page_items,
            "has_route_library": True,
            "current_graph_id": self.graph_id,
            "can_edit": not self.flight_database.read_only,
            "stand_options": result["stand_options"],
            "runway_options": result["runway_options"],
            "status_counts": result["status_counts"],
            "total": total,
            "total_pages": total_pages,
            "page": page if total_pages else 0,
            "page_size": page_size,
        }

    def filtered_route_ids(
        self,
        *,
        query: str = "",
        movement: str | None = None,
        stand_ref: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_ref: str | None = None,
        runway_refs: Sequence[str] | None = None,
        runway_interface_node: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Return selectable (current-graph) route_ids matching active filters."""
        normalized_movement = normalize_movement(movement) if movement else None
        normalized_stand = stand_ref.strip() if stand_ref and stand_ref.strip() else None
        normalized_stands = (
            None
            if stand_refs is None
            else [item.strip() for item in stand_refs if item and item.strip()]
        )
        normalized_runway = (
            normalize_runway_ref(runway_ref) if runway_ref and runway_ref.strip() else None
        )
        normalized_runways = (
            None
            if runway_refs is None
            else [normalize_runway_ref(item) for item in runway_refs if item and item.strip()]
        )
        normalized_status = RouteStatus(status).value if status else None
        route_ids = self.repository.query_route_ids(
            graph_id=self.graph_id,
            movement=normalized_movement,
            stand_ref=normalized_stand,
            stand_refs=normalized_stands,
            runway_ref=normalized_runway,
            runway_refs=normalized_runways,
            runway_interface_node=(runway_interface_node or "").strip() or None,
            status=normalized_status,
            query=query,
        )
        return {"route_ids": route_ids, "count": len(route_ids)}

    def coverage(self) -> dict[str, Any]:
        """Compute fine-grained (stand) and coarse-grained (cluster) OD coverage."""
        all_stands = sorted(self.airport_graph.stand_to_edges.keys())
        stand_set = set(all_stands)
        all_runways = sorted(self.airport_graph.runway_to_edges.keys())
        runway_set = set(all_runways)

        clustered_stands = [
            stand for stand in all_stands if self.airport_graph.cluster_for_stand(stand) is not None
        ]
        unclustered_stands = [
            stand for stand in all_stands if self.airport_graph.cluster_for_stand(stand) is None
        ]

        active_keys = self.repository.list_active_od_keys(self.graph_id)
        fine_ods: set[tuple[str, str, str]] = set()
        effective_ods: set[tuple[str, str, str]] = set()
        fine_stands: set[str] = set()
        effective_stands: set[str] = set()
        covered_runways: set[str] = set()

        for movement, stand_ref, raw_runway in active_keys:
            if stand_ref not in stand_set:
                continue
            fine_stands.add(stand_ref)
            cluster = self.airport_graph.cluster_for_stand(stand_ref)
            peer_stands = (
                [
                    peer
                    for peer in self.airport_graph.stand_refs_in_cluster(cluster.c_id)
                    if peer in stand_set
                ]
                if cluster is not None
                else [stand_ref]
            )
            effective_stands.update(peer_stands)

            if not raw_runway:
                continue
            matched_runways = [
                part.strip().upper()
                for part in raw_runway.split("/")
                if part.strip().upper() in runway_set
            ]
            if raw_runway.upper() in runway_set and raw_runway.upper() not in matched_runways:
                matched_runways.append(raw_runway.upper())
            for runway_ref in matched_runways:
                covered_runways.add(runway_ref)
                fine_ods.add((movement, stand_ref, runway_ref))
                for peer in peer_stands:
                    effective_ods.add((movement, peer, runway_ref))

        per_movement_total = len(all_stands) * len(all_runways)
        total_ods = per_movement_total * 2
        by_movement = []
        for movement in ("departure", "arrival"):
            fine_count = sum(1 for item in fine_ods if item[0] == movement)
            effective_count = sum(1 for item in effective_ods if item[0] == movement)
            by_movement.append(
                {
                    "movement": movement,
                    "total_ods": per_movement_total,
                    "fine_covered_ods": fine_count,
                    "effective_covered_ods": effective_count,
                    "fine_od_rate": (
                        round(fine_count / per_movement_total, 4) if per_movement_total else 0.0
                    ),
                    "effective_od_rate": (
                        round(effective_count / per_movement_total, 4)
                        if per_movement_total
                        else 0.0
                    ),
                }
            )

        uncovered_clusters = []
        for cluster in sorted(
            self.airport_graph.stand_clusters.values(), key=lambda item: item.c_id
        ):
            refs = [
                ref
                for ref in self.airport_graph.stand_refs_in_cluster(cluster.c_id)
                if ref in stand_set
            ]
            if not refs:
                continue
            if all(ref not in effective_stands for ref in refs):
                uncovered_clusters.append(
                    {
                        "c_id": cluster.c_id,
                        "name": cluster.name,
                        "stand_refs": refs,
                    }
                )
        uncovered_unclustered_stands = [
            stand for stand in unclustered_stands if stand not in effective_stands
        ]

        return {
            "graph_id": self.graph_id,
            "total_stands": len(all_stands),
            "clustered_stands": len(clustered_stands),
            "cluster_count": len(self.airport_graph.stand_clusters),
            "fine_covered_stands": len(fine_stands),
            "effective_covered_stands": len(effective_stands),
            "total_runways": len(all_runways),
            "covered_runways": len(covered_runways),
            "total_ods": total_ods,
            "fine_covered_ods": len(fine_ods),
            "effective_covered_ods": len(effective_ods),
            "fine_od_rate": round(len(fine_ods) / total_ods, 4) if total_ods else 0.0,
            "effective_od_rate": round(len(effective_ods) / total_ods, 4) if total_ods else 0.0,
            "by_movement": by_movement,
            "uncovered_clusters": uncovered_clusters,
            "uncovered_unclustered_stands": uncovered_unclustered_stands,
            "uncovered_stands": [stand for stand in all_stands if stand not in effective_stands],
            "unclustered_stands": unclustered_stands,
            "uncovered_runways": [rwy for rwy in all_runways if rwy not in covered_runways],
        }

    def geometry(self, route_id: str) -> dict[str, Any]:
        entry = self.repository.get(route_id)
        if entry is None:
            raise KeyError(f"Unknown route_id: {route_id!r}")
        try:
            path = entry.resolve(self.airport_graph, actual_graph_id=self.graph_id)
        except (PathGraphMismatch, ValueError, KeyError) as error:
            raise ValueError(f"路径无法在当前机场图上解析：{error}") from error
        return {
            "route": self.serialize_entry(entry),
            "path": path_geojson(path),
        }

    def compact_geometries_batch(self, route_ids: Sequence[str]) -> dict[str, Any]:
        """Return compact edge-id sequences for multiple current-graph routes in one query."""
        deduped = list(dict.fromkeys(route_ids))
        entries = self.repository.get_many(deduped, graph_id=self.graph_id)
        by_id = {entry.route_id: entry for entry in entries}
        items: list[dict[str, Any]] = []
        missing_ids: list[str] = []
        for route_id in deduped:
            entry = by_id.get(route_id)
            if entry is None:
                missing_ids.append(route_id)
                continue
            items.append(
                {
                    "route": self.serialize_entry(entry),
                    "edges": [(edge.from_, edge.to_, edge.key_) for edge in entry.edges],
                }
            )
        return {"items": items, "missing_ids": missing_ids}

    def _sync_rejected_route_issues(
        self,
        updated_ids: Sequence[str],
        *,
        target_status: RouteStatus,
        previous_entries: Mapping[str, RouteEntry],
        note: str | None,
        use_note_override: bool,
        connection: DatabaseSession,
    ) -> None:
        if not updated_ids:
            return
        if target_status == RouteStatus.REJECTED:
            newly_rejected_ids = [
                route_id
                for route_id in updated_ids
                if (prev := previous_entries.get(route_id)) is None
                or prev.status != RouteStatus.REJECTED
            ]
            if not newly_rejected_ids:
                return
            matches = self.repository.list_flight_matches_for_routes(
                newly_rejected_ids,
                connection=connection,
            )
            if not matches:
                return
            records: list[tuple[str, str, str | None, str | None]] = []
            for route_id, movement, flight_id in matches:
                prev = previous_entries.get(route_id)
                effective_note = (
                    note
                    if use_note_override
                    else (note if note is not None else (prev.note if prev is not None else None))
                )
                reason = effective_note or "路径已驳回"
                graph_id = prev.graph_id if prev is not None else self.graph_id
                records.append((movement, flight_id, reason, graph_id))
            self.flight_database.issues.add(records, connection=connection)
            return

        unrejected_ids = [
            route_id
            for route_id in updated_ids
            if (prev := previous_entries.get(route_id)) is not None
            and prev.status == RouteStatus.REJECTED
        ]
        if not unrejected_ids:
            return
        matches = self.repository.list_flight_matches_for_routes(
            unrejected_ids,
            connection=connection,
        )
        candidate_pairs = list(
            dict.fromkeys((movement, flight_id) for _, movement, flight_id in matches)
        )
        if not candidate_pairs:
            return
        still_rejected = self.repository.filter_flights_with_rejected_routes(
            candidate_pairs,
            graph_id=self.graph_id,
            connection=connection,
        )
        to_remove = [pair for pair in candidate_pairs if pair not in still_rejected]
        if to_remove:
            self.flight_database.issues.remove(to_remove, connection=connection)

    def update_review(
        self,
        route_id: str,
        status: str,
        *,
        note: str | None = None,
    ) -> dict[str, Any]:
        if self.flight_database.read_only:
            raise ValueError("当前数据库为只读模式，无法更新路径审校状态")
        target_status = RouteStatus(status)
        cleaned_note = (note.strip() or None) if note is not None else None
        try:
            with self.flight_database.postgres.connection(write=True) as connection:
                previous = self.repository.get(route_id, connection=connection)
                if previous is None:
                    raise KeyError(f"Unknown route_id: {route_id!r}")
                updated = self.repository.update_status(
                    route_id,
                    target_status,
                    note=cleaned_note,
                    connection=connection,
                )
                self._sync_rejected_route_issues(
                    [updated.route_id],
                    target_status=updated.status,
                    previous_entries={previous.route_id: previous},
                    note=cleaned_note,
                    use_note_override=True,
                    connection=connection,
                )
        except KeyError:
            raise
        except self.flight_database.database_error as error:
            raise RuntimeError("路径审校更新失败") from error
        return self.serialize_entry(updated)

    def batch_update_review(
        self,
        route_ids: Sequence[str],
        status: str,
        *,
        note: str | None = None,
    ) -> dict[str, Any]:
        if self.flight_database.read_only:
            raise ValueError("当前数据库为只读模式，无法更新路径审校状态")
        target_status = RouteStatus(status)
        normalized_status = target_status.value
        cleaned_note = (note.strip() or None) if note is not None else None
        try:
            with self.flight_database.postgres.connection(write=True) as connection:
                previous_entries = {
                    entry.route_id: entry
                    for entry in self.repository.get_many(route_ids, connection=connection)
                }
                updated_ids = self.repository.batch_update_status(
                    route_ids,
                    normalized_status,
                    note=cleaned_note,
                    connection=connection,
                )
                self._sync_rejected_route_issues(
                    updated_ids,
                    target_status=target_status,
                    previous_entries=previous_entries,
                    note=cleaned_note,
                    use_note_override=False,
                    connection=connection,
                )
        except self.flight_database.database_error as error:
            raise RuntimeError("批量路径审校更新失败") from error
        return {
            "updated_count": len(updated_ids),
            "route_ids": updated_ids,
            "status": normalized_status,
        }

    def detect_anomalies(
        self,
        route_ids: Sequence[str] | None = None,
        *,
        query: str = "",
        movement: str | None = None,
        stand_ref: str | None = None,
        stand_refs: Sequence[str] | None = None,
        runway_ref: str | None = None,
        runway_refs: Sequence[str] | None = None,
        status: str | None = None,
        all_graphs: bool = False,
    ) -> dict[str, Any]:
        if route_ids is not None:
            entries = self.repository.get_many(route_ids)
        else:
            normalized_movement = normalize_movement(movement) if movement else None
            normalized_stand = stand_ref.strip() if stand_ref and stand_ref.strip() else None
            normalized_stands = (
                None
                if stand_refs is None
                else [item.strip() for item in stand_refs if item and item.strip()]
            )
            normalized_runway = (
                normalize_runway_ref(runway_ref) if runway_ref and runway_ref.strip() else None
            )
            normalized_runways = (
                None
                if runway_refs is None
                else [normalize_runway_ref(item) for item in runway_refs if item and item.strip()]
            )
            normalized_status = RouteStatus(status).value if status else None
            entries = self.repository.find_by_od(
                graph_id=None if all_graphs else self.graph_id,
                movement=normalized_movement,
                stand_ref=normalized_stand,
                stand_refs=normalized_stands,
                runway_ref=normalized_runway,
                runway_refs=normalized_runways,
                status=normalized_status,
                query=query,
            )
        if not entries:
            return {"checked_count": 0, "anomalous_count": 0, "items": []}
        reports = detect_route_anomalies(entries, airport_graph=self.airport_graph)
        by_id = {entry.route_id: entry for entry in entries}
        anomalous_items = []
        for report in reports:
            if not report.is_anomalous:
                continue
            entry = by_id[report.route_id]
            anomalous_items.append(
                {
                    "route_id": entry.route_id,
                    "movement": entry.movement,
                    "stand_ref": entry.stand_ref,
                    "runway_ref": entry.runway_ref,
                    "total_length_m": entry.total_length_m,
                    "flight_count": entry.flight_count,
                    "status": entry.status.value,
                    "reasons": [
                        {"code": reason.code, "message": reason.message}
                        for reason in report.reasons
                    ],
                }
            )
        return {
            "checked_count": len(entries),
            "anomalous_count": len(anomalous_items),
            "items": anomalous_items,
        }

    def _collect_memory_route_items(
        self,
        candidate_keys: Sequence[str] | None,
        resolved: Mapping[str, Any],
    ) -> list[MatchedRouteItem]:
        """Collect only in-memory active/ephemeral overrides without scanning PostgreSQL."""
        snapshot_fn = getattr(self.results, "memory_results_snapshot", None)
        if callable(snapshot_fn):
            mem_results = snapshot_fn()
        else:
            with self.lock:
                mem_results = dict(self.results)
        if not mem_results:
            return []
        target_keys = candidate_keys if candidate_keys is not None else list(mem_results)
        selected: list[tuple[str, Any]] = []
        for key in target_keys:
            res = mem_results.get(key)
            if (
                res is None
                or res.status != "success"
                or res.graph_id != self.graph_id
                or res.path is None
            ):
                continue
            selected.append((key, res))
        if not selected:
            return []
        item_map = resolved if resolved else self._resolve_items([key for key, _ in selected])
        items: list[MatchedRouteItem] = []
        for key, res in selected:
            item = item_map.get(key)
            if item is None:
                continue
            items.append(
                MatchedRouteItem(
                    flight_id=str(item.flight_id),
                    movement=item.movement_type,
                    stand_ref=res.stand_ref or item.stand_position,
                    runway_ref=res.runway_ref,
                    path=res.path,
                )
            )
        return items

    def import_matched_routes(
        self,
        flight_keys: Sequence[str] | None = None,
        *,
        replace_candidates: bool = False,
    ) -> dict[str, Any]:
        """Import matched flights via the shared ``import_routes_from_match_results`` use case.

        Defaults to ``replace_candidates=False`` (incremental append), unlike the CLI batch
        importer (``adsb routes import``, which defaults to ``replace_candidates=True``), so
        partial interactive workbench runs do not wipe existing candidate routes.
        """
        if self.flight_database.read_only:
            raise ValueError("当前数据库为只读模式，无法写入路径库")
        candidate_keys: list[str] | None = None
        resolved: dict[str, Any] = {}
        if flight_keys is not None:
            candidate_keys = list(dict.fromkeys(flight_keys))
            resolved = self._resolve_items(candidate_keys)
            unknown = [key for key in candidate_keys if key not in resolved]
            if unknown:
                raise KeyError(f"未知 flight_key: {unknown[0]}")

        extra_items = self._collect_memory_route_items(candidate_keys, resolved)
        try:
            outcome = import_routes_from_match_results(
                self.airport_graph,
                self.flight_database.match_results,
                self.repository,
                graph_identity=self.graph_id,
                flight_keys=candidate_keys,
                extra_items=extra_items,
                replace_candidates=replace_candidates,
            )
        except self.flight_database.database_error as error:
            logger.exception("Failed to write matched routes to route_library")
            raise RuntimeError(f"路径库写入失败：{error}") from error

        return {
            "graph_id": outcome.graph_id,
            "evaluated_flights": outcome.evaluated_flights,
            "unique_routes": outcome.unique_routes,
            "deleted_candidates": outcome.deleted_candidates,
            "inserted_routes": outcome.inserted_routes,
            "existing_routes": outcome.existing_routes,
            "skipped_missing_stand": outcome.skipped_missing_stand,
            "skipped_invalid_path": outcome.skipped_missing_runway + outcome.skipped_invalid_path,
        }
