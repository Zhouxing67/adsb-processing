"""SQL-backed flight catalogue, stand editing, and map geometry service."""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, replace
from datetime import date
from functools import cached_property
from math import ceil
from pathlib import Path
from typing import Any, Literal, Sequence, TypedDict
from zoneinfo import ZoneInfo

from adsb_processing.airport_surface import AirportGraph, extract_airport_od
from adsb_processing.flight import Flight, MatchTrack
from adsb_processing.flight.catalogue import (
    DECODED_OD_FILTER_TYPES,
    ROUTE_LIBRARY_FILTER_STATUSES,
    SURFACE_SAMPLE_TIER_FILTERS,
    SURFACE_TURNAROUND_FILTERS,
    CataloguePageRow,
    DecodedODFilterType,
    FlightMatchStatusFilter,
    FlightQuery,
    FlightRouteLibraryFilter,
    RouteLibraryFilterStatus,
    SurfaceSampleTierFilter,
    SurfaceTurnaroundFilter,
)
from adsb_processing.flight.database import (
    FlightDatabase,
    database_flight_key,
    flight_source_name,
    parse_flight_key,
    split_flight_keys,
)
from adsb_processing.flight.models import FlightSummary
from adsb_processing.flight.observations import FlightObservationRepository
from adsb_processing.flight.od_backfill import ODBackfill, ODBackfillOutcome, ODField
from adsb_processing.flight.surface_reader import (
    read_stand_candidate,
    read_surface,
    support_reasons,
)
from adsb_processing.path_map import MapMatchingFailure, MatchConfig
from adsb_processing.utils.json_value import to_json_value

from ..routes.issues_service import MatchIssueService
from ..routes.service import RouteLibraryService
from ..shared.errors import ActiveMatchConflict, CataloguePageOutOfRange
from ..shared.serializers import flight_geojson, path_geojson
from .match_result_store import public_match
from .match_tasks import FlightMatchTasks
from .schemas import StandRecommendations, TurnaroundStandCandidate
from .stand_recommendations import StandGeometryIndex

logger = logging.getLogger(__name__)

MATCH_STATUSES = {"unmatched", "success", "failed"}
MATCH_FAILURE_TYPES = {member.value for member in MapMatchingFailure} | {"system"}


@dataclass(frozen=True, slots=True)
class FlightCatalogItem:
    flight_key: str
    source: str
    flight_id: str
    flight_number: Any
    movement_type: str
    start_time: str
    end_time: str
    point_count: int
    effective_point_count: int = 0
    stand_position: str | None = None
    runway: str | None = None


@dataclass(frozen=True, slots=True)
class FlightFilter:
    query: str = ""
    route_id: str | None = None
    stem_id: str | None = None
    reference_only: bool = False
    movement_type: str | None = None
    status: str | None = None
    failure_type: str | None = None
    conflict_type: str | None = None
    decoded_od_type: DecodedODFilterType | None = None
    min_points: int = 0
    max_points: int | None = None
    stands: tuple[str, ...] = ()
    runways: tuple[str, ...] = ()
    start_date: date | None = None
    end_date: date | None = None
    issues_only: bool = False
    route_library_status: RouteLibraryFilterStatus | None = None
    invalid_stand_only: bool = False
    sample_tier: SurfaceSampleTierFilter | None = None
    turnaround_status: SurfaceTurnaroundFilter | None = None
    released_inference_only: bool = False
    stand_candidate_only: bool = False

    def validate(
        self,
        dataset_max_points: int,
    ) -> FlightFilter:
        if self.status and self.status not in MATCH_STATUSES:
            raise ValueError("unknown match status")
        if self.stem_id and self.route_id:
            raise ValueError("完整路径与主路径不能同时指定")
        if self.reference_only and not (self.route_id or self.stem_id):
            raise ValueError("筛选参考样本需要指定路径")
        if self.failure_type and self.failure_type not in MATCH_FAILURE_TYPES:
            raise ValueError("unknown match failure_type")
        if self.failure_type and self.status not in (None, "failed"):
            raise ValueError("失败类型只能与匹配失败组合")
        if (
            self.route_library_status
            and self.route_library_status not in ROUTE_LIBRARY_FILTER_STATUSES
        ):
            raise ValueError("unknown route_library_status")
        if (self.route_library_status or self.route_id or self.stem_id) and (
            self.status not in (None, "success") or self.failure_type
        ):
            raise ValueError("关联路径筛选只能与匹配成功组合")
        if self.conflict_type and self.status == "unmatched":
            raise ValueError("标签冲突不能与未匹配组合")
        if self.decoded_od_type and self.decoded_od_type not in DECODED_OD_FILTER_TYPES:
            raise ValueError("unknown decoded_od_type")
        if self.decoded_od_type and self.status == "unmatched":
            raise ValueError("轨迹解码不能与未匹配组合")
        if self.sample_tier and self.sample_tier not in SURFACE_SAMPLE_TIER_FILTERS:
            raise ValueError("unknown sample_tier")
        if self.turnaround_status and self.turnaround_status not in SURFACE_TURNAROUND_FILTERS:
            raise ValueError("unknown turnaround_status")
        if self.released_inference_only and (
            self.status not in (None, "success") or self.failure_type
        ):
            raise ValueError("已发布推断候选筛选只能与匹配成功组合")
        if self.min_points < 0:
            raise ValueError("min_points must be a non-negative integer")
        maximum = dataset_max_points if self.max_points is None else self.max_points
        if maximum < 0:
            raise ValueError("max_points must be a non-negative integer")
        if self.min_points > maximum:
            raise ValueError("min_points must not be greater than max_points")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("起始日期不得晚于终止日期")
        return replace(
            self,
            max_points=maximum,
            stands=tuple(self.stands),
            runways=tuple(self.runways),
        )


class ODUpdateResult(TypedDict):
    updated: int
    invalidated_keys: list[str]


def _od_update_result(changed_pairs: Sequence[tuple[str, str]]) -> ODUpdateResult:
    keys = [database_flight_key(movement, fid) for movement, fid in changed_pairs]
    return {"updated": len(keys), "invalidated_keys": keys}


class FlightWorkbench:
    """Expose SQL-backed flight catalogue and matching actions to the workbench API."""

    _DEFAULT_OBSERVATION_COLUMNS: tuple[str, ...] = (
        "record_count",
        "timestamp",
        "longitude",
        "latitude",
        "altitude",
        "groundspeed",
        "track",
        "vertical_rate",
    )

    def __init__(
        self,
        airport_graph: AirportGraph,
        flight_database: FlightDatabase,
        *,
        match_config: MatchConfig | None = None,
        display_timezone: str = "UTC",
        match_workers: int | None = None,
        match_output_dir: Path | None = None,
    ) -> None:
        self.airport_graph = airport_graph
        self.match_config = match_config or MatchConfig()
        self.display_timezone = display_timezone
        self._display_tz = ZoneInfo(display_timezone)
        self.lock = threading.RLock()
        self.flight_database = flight_database

        try:
            stats = flight_database.catalogue.dataset_stats(display_timezone=display_timezone)
        except flight_database.database_error as error:
            raise RuntimeError("航班数据集统计读取失败") from error
        self.dataset_total_flights: int = stats["total_flights"]
        self.dataset_max_points: int = stats["dataset_max_points"]
        self.dataset_min_date: str | None = stats["dataset_min_date"]
        self.dataset_max_date: str | None = stats["dataset_max_date"]
        self._graph_stand_options: list[str] = sorted(self.airport_graph.stand_to_edges)
        self._graph_runway_options: list[str] = [
            record.ref
            for record in extract_airport_od(self.airport_graph)
            if record.type == "runway"
        ]
        self._graph_runway_set: frozenset[str] = frozenset(self._graph_runway_options)

        self.match_tasks = FlightMatchTasks(
            airport_graph=self.airport_graph,
            lock=self.lock,
            config=self.match_config,
            validate_keys=self._validate_keys,
            load_flights_batch=self._flights_batch,
            result_repository=self.flight_database.match_results,
            workers=match_workers,
            output_dir=match_output_dir,
        )
        self.routes_service = RouteLibraryService(
            self.airport_graph,
            self.flight_database,
            graph_id=self.match_tasks.graph_id,
            resolve_items=self._validate_keys,
        )
        self.issues_service = MatchIssueService(
            self.flight_database,
            graph_id=self.match_tasks.graph_id,
            resolve_items=self._validate_keys,
        )

    def _summary_to_item(self, key: str, summary: FlightSummary) -> FlightCatalogItem:
        movement = summary.movement
        return FlightCatalogItem(
            flight_key=key,
            source=flight_source_name(movement),
            flight_id=summary.flight_id,
            flight_number=summary.flight_number,
            movement_type=movement,
            start_time=summary.start_time.isoformat(),
            end_time=summary.end_time.isoformat(),
            point_count=summary.point_count,
            effective_point_count=summary.effective_point_count,
            stand_position=summary.stand_position,
            runway=summary.runway,
        )

    def _resolve_item(self, flight_key: str) -> FlightCatalogItem | None:
        summary = self.flight_database.catalogue.get_by_keys([flight_key]).get(flight_key)
        return self._summary_to_item(flight_key, summary) if summary is not None else None

    def _resolve_items_batch(self, flight_keys: Sequence[str]) -> dict[str, FlightCatalogItem]:
        fetched = self.flight_database.catalogue.get_by_keys(list(dict.fromkeys(flight_keys)))
        return {key: self._summary_to_item(key, summary) for key, summary in fetched.items()}

    def _validate_keys(self, flight_keys: Sequence[str]) -> set[str]:
        query = FlightQuery(include_keys=tuple(flight_keys))
        return set(self.flight_database.catalogue.query_flight_keys(query))

    def close(self) -> None:
        """Stop owned matching resources; the caller retains ownership of the database."""
        self.match_tasks.close()

    def submit(
        self, flight_keys: Sequence[str], *, force: bool = False
    ) -> dict[str, Any]:
        return self.match_tasks.submit(flight_keys, force=force)

    def task_status(self) -> dict[str, Any]:
        return self.match_tasks.task_status()

    @cached_property
    def _stand_geometry(self) -> StandGeometryIndex:
        return StandGeometryIndex(self.airport_graph)

    def recommend_stands(self, key: str) -> StandRecommendations:
        flight = self._flight(key)
        movement = flight.movement
        if movement not in ("departure", "arrival"):
            return StandRecommendations(high=[])
        raw_turnaround = read_stand_candidate(
            self.flight_database.postgres,
            self.match_tasks.graph_id,
            movement,
            flight.flight_id,
            self._graph_stand_options,
        )
        turnaround = (
            TurnaroundStandCandidate.model_validate(raw_turnaround)
            if raw_turnaround is not None
            else None
        )
        return StandRecommendations(
            high=self._stand_geometry.candidates(flight),
            turnaround=turnaround,
        )

    def edit_observation(
        self,
        key: str,
        observation_id: int,
        *,
        anchor_id: int | None = None,
        placement: Literal["before", "after"] = "before",
    ) -> None:
        identity = parse_flight_key(key)
        if identity is None:
            raise KeyError("未知 flight_key")
        with self.lock:
            if self.match_tasks.is_active(key):
                raise ActiveMatchConflict("该航班正在匹配中，请等待匹配完成后再修改观测点")
            try:
                with self.flight_database.postgres.transaction() as tx:
                    FlightObservationRepository(tx).edit(
                        *identity,
                        observation_id,
                        anchor_id=anchor_id,
                        placement=placement,
                    )
            except self.flight_database.database_error as error:
                raise RuntimeError("观测点更新事务失败") from error
            # Relocation changes only rank, never the time bounds or point count.
            if anchor_id is not None:
                return
            stats = self.flight_database.catalogue.dataset_stats(
                display_timezone=self.display_timezone
            )
            # Preserve the session filter ceiling when deleting from the largest flight.
            self.dataset_max_points = max(self.dataset_max_points, stats["dataset_max_points"])
            self.dataset_min_date = stats["dataset_min_date"]
            self.dataset_max_date = stats["dataset_max_date"]

    def _resolve_od_update_targets(
        self, flight_keys: Sequence[str]
    ) -> tuple[list[str], list[tuple[str, str]]]:
        deduped = list(dict.fromkeys(flight_keys))
        if not deduped:
            raise ValueError("flight_keys 不能为空")
        resolved = self._validate_keys(deduped)
        missing = [key for key in deduped if key not in resolved]
        if missing:
            raise KeyError(f"未知 flight_key: {missing[0]}")
        pairs = list(zip(*split_flight_keys(deduped), strict=True))
        return deduped, pairs

    def _assert_not_actively_matching(self, keys: Sequence[str], field_label: str) -> None:
        for key in keys:
            if self.match_tasks.is_active(key):
                raise ActiveMatchConflict(
                    f"所选航班包含正在匹配中的记录，请等待匹配完成后再修改{field_label}"
                )

    def _validate_runway_value(self, runway: str | None) -> str | None:
        if runway is None:
            return None
        cleaned = runway.strip().upper()
        if not cleaned:
            return None
        if "/" in cleaned:
            raise ValueError(f"不能写入未确定方向的组合跑道编号: {cleaned}")
        if cleaned not in self._graph_runway_set:
            raise ValueError(f"当前机场图不存在跑道编号: {cleaned}")
        return cleaned

    def update_stand(self, key: str, stand: str | None) -> None:
        self.update_stands_batch([key], stand)

    def update_stands_batch(self, flight_keys: Sequence[str], stand: str | None) -> ODUpdateResult:
        deduped, pairs = self._resolve_od_update_targets(flight_keys)
        with self.lock:
            self._assert_not_actively_matching(deduped, "机位")
            changed_pairs = self.flight_database.stands.update_batch(pairs, stand)
        return _od_update_result(changed_pairs)

    def update_runway(self, key: str, runway: str | None) -> None:
        self.update_runways_batch([key], runway)

    def update_runways_batch(
        self, flight_keys: Sequence[str], runway: str | None
    ) -> ODUpdateResult:
        normalized = self._validate_runway_value(runway)
        deduped, pairs = self._resolve_od_update_targets(flight_keys)
        with self.lock:
            self._assert_not_actively_matching(deduped, "跑道")
            changed_pairs = self.flight_database.stands.update_runway_batch(pairs, normalized)
        return _od_update_result(changed_pairs)

    def _match_status_filter(self, filters: FlightFilter) -> FlightMatchStatusFilter | None:
        """Build the persisted match filter after compatibility validation."""
        status = filters.status
        if filters.route_library_status or filters.route_id:
            effective_status = "success"
        elif filters.failure_type:
            effective_status = "failed"
        else:
            effective_status = status
        if not (effective_status or filters.conflict_type or filters.decoded_od_type):
            return None
        effective_failure = filters.failure_type
        return FlightMatchStatusFilter(
            graph_id=self.match_tasks.graph_id,
            status=effective_status,
            failure_type=effective_failure,
            conflict_type=filters.conflict_type,
            decoded_od_type=filters.decoded_od_type,
        )

    def _flight_query(self, filters: FlightFilter) -> FlightQuery:
        filters = filters.validate(self.dataset_max_points)
        return FlightQuery(
            movement=filters.movement_type,
            query=filters.query,
            route_id=filters.route_id,
            stem_id=filters.stem_id,
            reference_only=filters.reference_only,
            min_points=filters.min_points,
            max_points=filters.max_points,
            stands=filters.stands,
            valid_stands=tuple(self._graph_stand_options) if filters.invalid_stand_only else None,
            runways=filters.runways,
            start_date=filters.start_date,
            end_date=filters.end_date,
            issues_only=filters.issues_only,
            sample_tier=filters.sample_tier,
            turnaround_status=filters.turnaround_status,
            released_inference_only=filters.released_inference_only,
            stand_candidate_only=filters.stand_candidate_only,
            route_graph_id=self.match_tasks.graph_id,
            route_library_filter=(
                FlightRouteLibraryFilter(
                    graph_id=self.routes_service.graph_id,
                    status=filters.route_library_status,
                )
                if filters.route_library_status
                else None
            ),
            match_status_filter=self._match_status_filter(filters),
            display_timezone=self.display_timezone,
        )

    def catalogue(
        self,
        filters: FlightFilter = FlightFilter(),
        *,
        page: int = 1,
        page_size: int = 20,
        sort_by: str | None = None,
        sort_dir: str | None = None,
    ) -> dict[str, Any]:
        if page < 1 or page_size < 1 or page_size > 100:
            raise ValueError("page must be >= 1 and page_size must be between 1 and 100")
        criteria = self._flight_query(filters)
        start = (page - 1) * page_size
        stored_options: dict[str, list[str]] = {}
        page_rows, total, issue_count = self.flight_database.catalogue.query_catalogue_page(
            criteria,
            result_graph_id=self.match_tasks.graph_id,
            sort_by=sort_by,
            sort_dir=sort_dir,
            offset=start,
            limit=page_size,
            options_out=stored_options,
        )
        total_pages = ceil(total / page_size) if total else 0
        if total_pages and page > total_pages:
            raise CataloguePageOutOfRange(page, total_pages)
        if not total_pages and page != 1:
            raise CataloguePageOutOfRange(page, 0)

        rows = self._catalogue_rows(page_rows)
        if filters.route_id and rows:
            reasons = support_reasons(
                self.flight_database.postgres,
                self.match_tasks.graph_id,
                filters.route_id,
                [r["flight_id"] for r in rows],
            )
            for row in rows:
                row["reference_reasons"]=reasons.get((row["movement_type"],row["flight_id"]))
        stand_options = stored_options["stand_options"]
        runway_options = stored_options["runway_options"]

        actual_page = page if total_pages else 0
        return {
            "items": rows,
            "stand_options": stand_options,
            "graph_stand_options": list(self._graph_stand_options),
            "runway_options": runway_options,
            "graph_runway_options": list(self._graph_runway_options),
            "issue_count": issue_count,
            "total": total,
            "total_pages": total_pages,
            "page": actual_page,
            "page_size": page_size,
            "dataset_max_points": self.dataset_max_points,
            "dataset_min_date": self.dataset_min_date,
            "dataset_max_date": self.dataset_max_date,
            "min_points": criteria.min_points,
            "max_points": criteria.max_points,
            "graph_id": self.match_tasks.graph_id,
        }

    def _catalogue_rows(self, page_rows: Sequence[CataloguePageRow]) -> list[dict[str, Any]]:
        """Assemble catalogue and supporting flights from the same page projection."""
        rows: list[dict[str, Any]] = []
        with self.lock:
            for entry in page_rows:
                key = entry.flight_key
                summary = entry.summary
                item = self._summary_to_item(key, summary)
                row = asdict(item)
                row["start_time"] = summary.start_time.astimezone(self._display_tz).isoformat()
                row["end_time"] = summary.end_time.astimezone(self._display_tz).isoformat()
                row["is_issue"] = entry.is_issue
                row["issue_reason"] = entry.issue_reason
                match_public = public_match(key, entry.match)
                rows.append({**row, "match": match_public})
        return rows

    def filtered_keys(
        self,
        filters: FlightFilter = FlightFilter(),
    ) -> dict[str, Any]:
        """Return the fixed key set matching the currently committed filters."""
        keys = self.flight_database.catalogue.query_flight_keys(self._flight_query(filters))
        return {"flight_keys": keys, "count": len(keys)}

    @cached_property
    def od(self) -> ODBackfill:
        return ODBackfill(
            self.flight_database.postgres, self.match_tasks.graph_id,
            frozenset(self._graph_stand_options), self._graph_runway_set,
        )

    def backfill(self, tokens: dict[str, str], field: ODField) -> ODBackfillOutcome:
        with self.lock:
            available = {k: t for k, t in tokens.items() if not self.match_tasks.is_active(k)}
            return self.od.apply(available, field)

    def surface(self, flight_key: str) -> dict[str, Any]:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError("未知 flight_key")
        return read_surface(
            self.flight_database.postgres, self.match_tasks.graph_id,
            item.movement_type, item.flight_id,
        )

    def detail(
        self,
        flight_key: str,
        *,
        all_fields: bool = False,
    ) -> dict[str, Any]:
        result = self.flight_database.detail(
            flight_key, result_graph_id=self.match_tasks.graph_id, raw=all_fields
        )
        if result is None:
            raise KeyError(f"未知 flight_key: {flight_key}")
        entry, detail = result
        summary = self._catalogue_rows([entry])[0]
        match_public = summary.pop("match")
        columns, fields, inconsistent, records, observation_total = detail
        fields = {name: to_json_value(value) for name, value in fields.items()}
        inconsistent = to_json_value(inconsistent)
        default_names = [col for col in self._DEFAULT_OBSERVATION_COLUMNS if col in columns]
        column_names = columns if all_fields else default_names
        observations = []
        for offset, row in enumerate(records):
            observations.append(
                {
                    "record_index": offset + 1,
                    "observation_id": row["observation_id"],
                    **{name: to_json_value(row.get(name)) for name in column_names},
                }
            )
        return {
            "summary": summary,
            "fields": fields,
            "inconsistent_fields": inconsistent,
            "observations": observations,
            "observation_columns": ["record_index", *column_names],
            "observation_total": observation_total,
            "all_fields": all_fields,
            "match": match_public,
        }

    def geometry(self, flight_key: str) -> dict[str, Any]:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError("未知 flight_key")
        flight = self.flight_database.observations.flight(item.movement_type, item.flight_id)
        result = self.match_tasks.get_result(flight_key)
        path = result.path if result else None
        match_public = (
            public_match(flight_key, result.summary) if result else public_match(flight_key)
        )
        return {
            "flight_key": flight_key,
            "flight_id": item.flight_id,
            "flight_number": item.flight_number,
            "flight": flight_geojson(flight, flight_key=flight_key),
            "path": path_geojson(path, flight_key=flight_key) if path else None,
            "match": match_public,
        }

    def geometries_batch(self, flight_keys: Sequence[str]) -> dict[str, Any]:
        """Return compact trajectory polylines and path edge-id sequences for multiple flights."""
        deduped = list(dict.fromkeys(flight_keys))
        resolved = self._resolve_items_batch(deduped)
        ids_by_movement: dict[str, list[str]] = {}
        for key in deduped:
            item = resolved.get(key)
            if item is not None:
                ids_by_movement.setdefault(item.movement_type, []).append(item.flight_id)
        trajectories_by_pair: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for movement, fids in ids_by_movement.items():
            loaded = self.flight_database.observations.trajectories_batch(movement, fids)
            for fid, coords in loaded.items():
                trajectories_by_pair[(movement, fid)] = coords

        resolved_keys = [key for key in deduped if key in resolved]
        compact_results = self.match_tasks.compact_results_batch(resolved_keys)

        items: list[dict[str, Any]] = []
        missing_keys: list[str] = []
        for key in deduped:
            item = resolved.get(key)
            if item is None:
                missing_keys.append(key)
                continue
            coords = trajectories_by_pair.get((item.movement_type, item.flight_id), [])
            match_entry = compact_results.get(key)
            if match_entry is not None:
                match_public, path_edges = match_entry
            else:
                match_public = public_match(key)
                path_edges = None
            items.append(
                {
                    "flight_key": key,
                    "flight_id": item.flight_id,
                    "flight_number": item.flight_number,
                    "trajectory": coords,
                    "origin": coords[0] if coords else None,
                    "path_edges": path_edges,
                    "match": match_public,
                }
            )
        return {"items": items, "missing_keys": missing_keys}

    def _flight(self, flight_key: str) -> Flight:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError("未知 flight_key")
        return self.flight_database.observations.flight(item.movement_type, item.flight_id)

    def _flights_batch(self, flight_keys: Sequence[str]) -> dict[str, MatchTrack]:
        by_movement: dict[str, list[tuple[str, str]]] = {}
        for key in flight_keys:
            identity = parse_flight_key(key)
            if identity is not None:
                movement, flight_id = identity
                by_movement.setdefault(movement, []).append((key, flight_id))
        loaded: dict[str, MatchTrack] = {}
        for movement, pairs in by_movement.items():
            tracks_by_id = self.flight_database.observations.match_tracks_batch(
                movement,
                [flight_id for _, flight_id in pairs],
            )
            for key, flight_id in pairs:
                track = tracks_by_id.get(flight_id)
                if track is not None:
                    loaded[key] = track
        return loaded
