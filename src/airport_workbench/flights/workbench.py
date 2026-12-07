"""SQL-backed flight catalogue, stand editing, and map geometry service."""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from functools import cached_property
from math import ceil
from typing import Any, Iterable, Sequence
from zoneinfo import ZoneInfo

from airport_surface import AirportGraph
from flight import Flight
from flight.flight_catalogue_repository import (
    STAND_COLUMNS,
    FlightMatchStatusFilter,
    FlightSuccessFilter,
)
from flight.flight_repository import (
    FlightDatabase,
    StandRepository,
    database_flight_key,
    flight_source_name,
)
from flight.match_result_repository import FlightMatchResultRepository
from flight.models import FlightSummary
from path_map import MapMatchingFailure, MatchConfig
from utils.json_value import to_json_value

from ..routes.issues_service import MatchIssueService
from ..routes.service import RouteLibraryService
from ..shared.errors import ActiveMatchConflict, CataloguePageOutOfRange
from ..shared.serializers import flight_geojson, path_geojson
from .match_tasks import FlightMatchTasks, MatchResultItem
from .schemas import StandRecommendations
from .stand_recommendations import StandGeometryIndex

logger = logging.getLogger(__name__)

MATCH_STATUSES = {"unmatched", "queued", "matching", "success", "failed"}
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
    inconsistent_fields: tuple[str, ...] = ()
    stand_position: str | None = None
    runway: str | None = None
    can_edit_stand: bool = False


@dataclass(frozen=True, slots=True)
class FlightFilter:
    query: str = ""
    route_id: str | None = None
    movement_type: str | None = None
    status: str | None = None
    failure_type: str | None = None
    min_points: int = 0
    max_points: int | None = None
    stands: tuple[str, ...] = ()
    runways: tuple[str, ...] = ()
    start_date: date | None = None
    end_date: date | None = None
    issues_only: bool = False
    rejected_routes_only: bool = False
    invalid_stand_only: bool = False

    def validate(
        self,
        dataset_max_points: int,
    ) -> FlightFilter:
        if self.status and self.status not in MATCH_STATUSES:
            raise ValueError("unknown match status")
        if self.failure_type and self.failure_type not in MATCH_FAILURE_TYPES:
            raise ValueError("unknown match failure_type")
        if self.min_points < 0:
            raise ValueError("min_points must be a non-negative integer")
        maximum = dataset_max_points if self.max_points is None else self.max_points
        if maximum < 0:
            raise ValueError("max_points must be a non-negative integer")
        if self.min_points > maximum:
            raise ValueError("min_points must not be greater than max_points")
        if maximum > dataset_max_points:
            raise ValueError(f"max_points must not exceed dataset maximum {dataset_max_points}")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("起始日期不得晚于终止日期")
        return replace(
            self,
            query=self.query.strip(),
            route_id=self.route_id.strip() if self.route_id and self.route_id.strip() else None,
            max_points=maximum,
            stands=tuple(self.stands),
            runways=tuple(self.runways),
        )


class _OnDemandItemsProxy:
    """Mapping-like view over public.flights for callers that resolve flights by key."""

    def __init__(self, owner: FlightWorkbench) -> None:
        self._owner = owner

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return self._owner._resolve_item(key) is not None

    def __getitem__(self, key: str) -> FlightCatalogItem:
        item = self._owner._resolve_item(key)
        if item is None:
            raise KeyError(f"未知 flight_key: {key}")
        return item

    def get(self, key: str, default: Any = None) -> Any:
        item = self._owner._resolve_item(key)
        return item if item is not None else default

    def __len__(self) -> int:
        return self._owner.dataset_total_flights

    def __bool__(self) -> bool:
        return self._owner.dataset_total_flights > 0

    def __iter__(self):
        return iter(self._owner._all_items_snapshot())

    def keys(self):
        return self._owner._all_items_snapshot().keys()

    def values(self):
        return self._owner._all_items_snapshot().values()

    def items(self):
        return self._owner._all_items_snapshot().items()


class FlightWorkbench:
    """Expose SQL-backed flight catalogue and matching actions to the workbench API."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        flight_database: FlightDatabase,
        *,
        match_config: MatchConfig | None = None,
        input_time_semantics: str = "UTC",
        display_timezone: str = "UTC",
        match_workers: int | None = None,
    ) -> None:
        self.airport_graph = airport_graph
        self.match_config = match_config or MatchConfig()
        self.input_time_semantics = input_time_semantics
        self.display_timezone = display_timezone
        self._display_tz = ZoneInfo(display_timezone)
        self.lock = threading.RLock()
        self.flight_database = flight_database
        self._item_cache: dict[str, FlightCatalogItem] = {}

        try:
            stats = flight_database.catalogue.dataset_stats(display_timezone=display_timezone)
        except flight_database.database_error as error:
            raise RuntimeError("航班数据集统计读取失败") from error
        self.dataset_total_flights: int = stats["total_flights"]
        self.dataset_max_points: int = stats["dataset_max_points"]
        self.dataset_min_date: str | None = stats["dataset_min_date"]
        self.dataset_max_date: str | None = stats["dataset_max_date"]
        self._stand_options: list[str] = list(stats["stand_options"])
        self._graph_stand_options: list[str] = sorted(self.airport_graph.stand_to_edges)
        self._runway_options: list[str] = list(stats.get("runway_options", ()))

        self.items: Any = _OnDemandItemsProxy(self)
        self.match_tasks = FlightMatchTasks(
            self._flight,
            airport_graph=self.airport_graph,
            lock=self.lock,
            config=self.match_config,
            validate_keys=self._validate_keys,
            load_flights_batch=self._flights_batch,
            result_repository=getattr(self.flight_database, "match_results", None),
            resolve_flight_identity=self._flight_identity,
            read_only=self.flight_database.read_only,
            workers=match_workers,
        )
        self.routes_service = RouteLibraryService(
            self.airport_graph,
            self.flight_database,
            graph_id=self.match_tasks.graph_id,
            lock=self.lock,
            items=self.items,
            results=self.match_tasks,
            page_out_of_range_cls=CataloguePageOutOfRange,
            resolve_items=self._resolve_items_batch,
        )
        self.issues_service = MatchIssueService(
            self.flight_database,
            graph_id=self.match_tasks.graph_id,
            lock=self.lock,
            items=self.items,
            results=self.match_tasks.results,
            resolve_items=self._resolve_items_batch,
        )

    def _summary_to_item(self, key: str, summary: FlightSummary) -> FlightCatalogItem:
        movement = summary.movement
        inconsistent = () if summary.number_count <= 1 else ("flight_number",)
        if summary.stand_count > 1:
            inconsistent += (STAND_COLUMNS[movement][1],)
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
            inconsistent_fields=inconsistent,
            stand_position=summary.stand_position,
            runway=summary.runway,
            can_edit_stand=not self.flight_database.read_only,
        )

    def _resolve_item(self, flight_key: str) -> FlightCatalogItem | None:
        with self.lock:
            cached = self._item_cache.get(flight_key)
        if cached is not None:
            return cached
        found = self.flight_database.catalogue.get_by_keys([flight_key])
        summary = found.get(flight_key)
        if summary is None:
            return None
        item = self._summary_to_item(flight_key, summary)
        with self.lock:
            return self._item_cache.setdefault(flight_key, item)

    def _resolve_items_batch(self, flight_keys: Sequence[str]) -> dict[str, FlightCatalogItem]:
        resolved: dict[str, FlightCatalogItem] = {}
        missing: list[str] = []
        with self.lock:
            for key in dict.fromkeys(flight_keys):
                cached = self._item_cache.get(key)
                if cached is not None:
                    resolved[key] = cached
                else:
                    missing.append(key)
        if missing:
            fetched = self.flight_database.catalogue.get_by_keys(missing)
            with self.lock:
                for key, summary in fetched.items():
                    item = self._summary_to_item(key, summary)
                    resolved[key] = self._item_cache.setdefault(key, item)
        return resolved

    def _validate_keys(self, flight_keys: Sequence[str]) -> set[str]:
        return set(self._resolve_items_batch(flight_keys))

    def _all_items_snapshot(self) -> dict[str, FlightCatalogItem]:
        snapshot: dict[str, FlightCatalogItem] = {}
        for summary in self.flight_database.catalogue.summaries():
            key = database_flight_key(summary.movement, summary.flight_id)
            item = self._summary_to_item(key, summary)
            snapshot[key] = item
        with self.lock:
            for key, item in snapshot.items():
                snapshot[key] = self._item_cache.setdefault(key, item)
        return snapshot

    @property
    def results(self) -> Mapping[str, MatchResultItem]:
        return self.match_tasks.results

    def _flight_identity(self, flight_key: str) -> tuple[str, str] | None:
        item = self._resolve_item(flight_key)
        if item is None:
            return None
        return (item.movement_type, item.flight_id)

    def close(self) -> None:
        self.match_tasks.close()
        self.flight_database.close()

    def submit(self, flight_keys: Sequence[str], *, force: bool = False) -> dict[str, Any]:
        return self.match_tasks.submit(flight_keys, force=force)

    def task_status(
        self,
        task_ids: Sequence[str] | None = None,
        *,
        include_items: bool = True,
        flight_keys: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        return self.match_tasks.task_status(
            task_ids,
            include_items=include_items,
            flight_keys=flight_keys,
        )

    @cached_property
    def _stand_geometry(self) -> StandGeometryIndex:
        return StandGeometryIndex(self.airport_graph)

    def recommend_stands(self, key: str) -> StandRecommendations:
        flight = self._flight(key)
        movement = flight.movement
        if movement is None or movement not in STAND_COLUMNS:
            return StandRecommendations(high=[])
        return StandRecommendations(high=self._stand_geometry.candidates(flight))

    def update_stand(self, key: str, stand: str | None) -> None:
        stand = (stand.strip() or None) if stand is not None else None
        item = self._resolve_item(key)
        if item is None:
            raise KeyError(f"未知 flight_key: {key}")
        if not item.can_edit_stand:
            raise ValueError("该航班没有可编辑的数据库机位记录")
        if self.flight_database.read_only:
            raise ValueError("当前数据库为只读模式，无法修改机位")
        movement_type = item.movement_type
        flight_id = item.flight_id
        _, column = STAND_COLUMNS[movement_type]
        graph_id = self.routes_service.graph_id
        with self.lock:
            if self.match_tasks.is_active(key):
                raise ActiveMatchConflict("该航班正在匹配中，请等待匹配完成后再修改机位")
            current = self._item_cache.get(key, item)
            try:
                with self.flight_database.postgres.transaction() as tx:
                    StandRepository(tx).update(movement_type, flight_id, stand)
                    FlightMatchResultRepository(tx).delete_one(graph_id, movement_type, flight_id)
            except self.flight_database.database_error as error:
                raise RuntimeError("机位更新事务失败") from error
            self._item_cache[key] = replace(
                current,
                stand_position=stand,
                inconsistent_fields=tuple(
                    name for name in current.inconsistent_fields if name != column
                ),
            )
            self.match_tasks.clear_ephemeral(key)
        try:
            stand_options = self.flight_database.catalogue.distinct_stands()
        except self.flight_database.database_error as error:
            logger.warning("机位已更新，刷新航班筛选选项失败", exc_info=error)
            return
        with self.lock:
            self._stand_options = list(stand_options)

    def update_stands_batch(
        self, flight_keys: Sequence[str], stand: str | None
    ) -> dict[str, int]:
        deduped = list(dict.fromkeys(flight_keys))
        if not deduped:
            raise ValueError("flight_keys 不能为空")
        if self.flight_database.read_only:
            raise ValueError("当前数据库为只读模式，无法修改机位")
        normalized = (stand.strip() or None) if stand is not None else None
        resolved = self._resolve_items_batch(deduped)
        missing = [key for key in deduped if key not in resolved]
        if missing:
            raise KeyError(f"未知 flight_key: {missing[0]}")
        for key in deduped:
            if not resolved[key].can_edit_stand:
                raise ValueError("所选航班包含不可编辑机位的记录")
        pairs = [(resolved[key].movement_type, resolved[key].flight_id) for key in deduped]
        graph_id = self.routes_service.graph_id
        with self.lock:
            for key in deduped:
                if self.match_tasks.is_active(key):
                    raise ActiveMatchConflict(
                        "所选航班包含正在匹配中的记录，请等待匹配完成后再修改机位"
                    )
            try:
                with self.flight_database.postgres.transaction() as tx:
                    updated = StandRepository(tx).update_batch(pairs, normalized)
                    FlightMatchResultRepository(tx).delete_many(graph_id, pairs)
            except self.flight_database.database_error as error:
                raise RuntimeError("机位批量更新事务失败") from error
            for key in deduped:
                current = self._item_cache.get(key, resolved[key])
                _, column = STAND_COLUMNS[current.movement_type]
                self._item_cache[key] = replace(
                    current,
                    stand_position=normalized,
                    inconsistent_fields=tuple(
                        name for name in current.inconsistent_fields if name != column
                    ),
                )
                self.match_tasks.clear_ephemeral(key)
        try:
            stand_options = self.flight_database.catalogue.distinct_stands()
        except self.flight_database.database_error as error:
            logger.warning("机位批量更新成功，刷新航班筛选选项失败", exc_info=error)
            return {"updated": updated}
        with self.lock:
            self._stand_options = list(stand_options)
        return {"updated": updated}

    def _status_key_constraints(
        self,
        status: str | None,
        failure_type: str | None = None,
        *,
        rejected_routes_only: bool = False,
    ) -> tuple[list[str] | None, list[str] | None]:
        if rejected_routes_only:
            if failure_type or status not in (None, "success"):
                return [], None
            return None, None
        if failure_type:
            if status and status != "failed":
                return [], None
            return self.match_tasks.keys_with_failure_type(failure_type), None
        if not status:
            return None, None
        if status == "unmatched":
            return None, self.match_tasks.non_unmatched_keys()
        return self.match_tasks.keys_with_status(status), None

    def _match_success_filter(self, filters: FlightFilter) -> FlightSuccessFilter | None:
        if not filters.rejected_routes_only:
            return None
        statuses = self.match_tasks.in_memory_statuses()
        return FlightSuccessFilter(
            graph_id=self.match_tasks.graph_id,
            successful_keys=tuple(key for key, status in statuses.items() if status == "success"),
            overridden_keys=tuple(statuses),
        )

    def _match_status_filter(
        self, filters: FlightFilter
    ) -> tuple[FlightMatchStatusFilter | None, bool]:
        """Build a SQL-pushed match status filter; second element True means guaranteed empty."""
        status = filters.status
        failure_type = filters.failure_type
        if filters.rejected_routes_only:
            if failure_type or status not in (None, "success"):
                return None, True
            effective_status: str | None = "success"
            effective_failure: str | None = None
        elif failure_type:
            if status and status != "failed":
                return None, True
            effective_status = "failed"
            effective_failure = failure_type
        elif status:
            effective_status = status
            effective_failure = None
        else:
            return None, False

        memory_snapshot = self.match_tasks.memory_results_snapshot()
        overridden_keys = tuple(memory_snapshot)
        if effective_failure is not None:
            matched_memory_keys = tuple(
                key
                for key, item in memory_snapshot.items()
                if item.status == "failed" and item.failure_type == effective_failure
            )
        else:
            matched_memory_keys = tuple(
                key
                for key, item in memory_snapshot.items()
                if item.status == effective_status
            )
        if effective_status in {"queued", "matching"} and not matched_memory_keys:
            return None, True
        return (
            FlightMatchStatusFilter(
                graph_id=self.match_tasks.graph_id,
                status=effective_status,
                failure_type=effective_failure,
                matched_memory_keys=matched_memory_keys,
                overridden_keys=overridden_keys,
            ),
            False,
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
        filters = filters.validate(self.dataset_max_points)
        status_filter, empty_result = self._match_status_filter(filters)
        start = (page - 1) * page_size
        page_rows, total, issue_count = self.flight_database.catalogue.query_catalogue_page(
            result_graph_id=self.match_tasks.graph_id,
            movement=filters.movement_type,
            query=filters.query,
            route_id=filters.route_id,
            min_points=filters.min_points,
            max_points=filters.max_points,
            stands=filters.stands,
            valid_stands=self._graph_stand_options if filters.invalid_stand_only else None,
            runways=filters.runways,
            start_date=filters.start_date,
            end_date=filters.end_date,
            issues_only=filters.issues_only,
            rejected_route_graph_id=(
                self.routes_service.graph_id if filters.rejected_routes_only else None
            ),
            match_status_filter=status_filter,
            include_keys=[] if empty_result else None,
            display_timezone=self.display_timezone,
            sort_by=sort_by,
            sort_dir=sort_dir,
            offset=start,
            limit=page_size,
        )
        total_pages = ceil(total / page_size) if total else 0
        if total_pages and page > total_pages:
            raise CataloguePageOutOfRange(page, total_pages)
        if not total_pages and page != 1:
            raise CataloguePageOutOfRange(page, 0)

        memory_matches = self.match_tasks.in_memory_public_batch(
            [entry.flight_key for entry in page_rows]
        )
        rows = []
        with self.lock:
            for entry in page_rows:
                key = entry.flight_key
                summary = entry.summary
                item = self._summary_to_item(key, summary)
                self._item_cache[key] = item
                row = asdict(item)
                row["start_time"] = summary.start_time.astimezone(self._display_tz).isoformat()
                row["end_time"] = summary.end_time.astimezone(self._display_tz).isoformat()
                row["is_issue"] = entry.is_issue
                row["issue_reason"] = entry.issue_reason
                match_public = (
                    memory_matches.get(key)
                    or entry.match_public
                    or MatchResultItem(key).public()
                )
                rows.append({**row, "match": match_public})
            stand_options = list(self._stand_options)
            runway_options = list(self._runway_options)

        actual_page = page if total_pages else 0
        return {
            "items": rows,
            "stand_options": stand_options,
            "graph_stand_options": list(self._graph_stand_options),
            "runway_options": runway_options,
            "issue_count": issue_count,
            "can_edit_issues": not self.flight_database.read_only,
            "total": total,
            "total_pages": total_pages,
            "page": actual_page,
            "page_size": page_size,
            "dataset_max_points": self.dataset_max_points,
            "dataset_min_date": self.dataset_min_date,
            "dataset_max_date": self.dataset_max_date,
            "min_points": filters.min_points,
            "max_points": filters.max_points,
            "graph_id": self.match_tasks.graph_id,
            "time": {
                "input_semantics": self.input_time_semantics,
                "display_timezone": self.display_timezone,
            },
        }

    def filtered_keys(
        self,
        filters: FlightFilter = FlightFilter(),
    ) -> dict[str, Any]:
        """Return the fixed key set matching the currently committed filters."""
        filters = filters.validate(self.dataset_max_points)
        status_filter, empty_result = self._match_status_filter(filters)
        if empty_result:
            return {"flight_keys": [], "count": 0}
        keys = self.flight_database.catalogue.query_flight_keys(
            movement=filters.movement_type,
            query=filters.query,
            route_id=filters.route_id,
            min_points=filters.min_points,
            max_points=filters.max_points,
            stands=filters.stands,
            valid_stands=self._graph_stand_options if filters.invalid_stand_only else None,
            runways=filters.runways,
            start_date=filters.start_date,
            end_date=filters.end_date,
            issues_only=filters.issues_only,
            rejected_route_graph_id=(
                self.routes_service.graph_id if filters.rejected_routes_only else None
            ),
            match_status_filter=status_filter,
            display_timezone=self.display_timezone,
        )
        return {"flight_keys": keys, "count": len(keys)}

    def existing_flight_keys(self, flight_keys: Sequence[str]) -> dict[str, Any]:
        keys = self.flight_database.catalogue.query_flight_keys(include_keys=flight_keys)
        return {"flight_keys": keys, "count": len(keys)}

    def detail(
        self,
        flight_key: str,
        *,
        observation_page: int = 1,
        observation_page_size: int = 100,
        all_fields: bool = False,
    ) -> dict[str, Any]:
        if observation_page < 1 or not 1 <= observation_page_size <= 500:
            raise ValueError("observation page must be >= 1 and page size between 1 and 500")
        start = (observation_page - 1) * observation_page_size
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError(f"未知 flight_key: {flight_key}")
        columns, fields, inconsistent, page_records, observation_total = (
            self.flight_database.observations.detail(
                item.movement_type,
                item.flight_id,
                start,
                observation_page_size,
            )
        )
        fields = {name: to_json_value(value) for name, value in fields.items()}
        inconsistent = to_json_value(inconsistent)
        match_public = self.match_tasks.result_public(flight_key)
        observation_pages = ceil(observation_total / observation_page_size)
        if observation_pages and observation_page > observation_pages:
            raise CataloguePageOutOfRange(observation_page, observation_pages)
        default_names = self._observation_columns(columns)
        column_names = columns if all_fields else default_names
        observations = []
        for offset, row in enumerate(page_records, start=start):
            observations.append(
                {
                    "record_index": offset + 1,
                    **{name: to_json_value(row.get(name)) for name in column_names},
                }
            )
        return {
            "summary": {
                **asdict(item),
                "start_time": self._display_time(item.start_time),
                "end_time": self._display_time(item.end_time),
            },
            "fields": fields,
            "inconsistent_fields": inconsistent,
            "observations": observations,
            "observation_columns": ["record_index", *column_names],
            "observation_page": observation_page if observation_pages else 0,
            "observation_pages": observation_pages,
            "observation_total": observation_total,
            "observation_page_size": observation_page_size,
            "all_fields": all_fields,
            "match": match_public,
        }

    def geometry(self, flight_key: str) -> dict[str, Any]:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError("未知 flight_key")
        flight = self.flight_database.observations.flight(item.movement_type, item.flight_id)
        result = self.match_tasks.get_result(flight_key)
        valid = (
            result is not None
            and result.status == "success"
            and result.graph_id == self.match_tasks.graph_id
        )
        path = result.path if valid and result is not None else None
        match_public = (
            result.public() if result is not None else MatchResultItem(flight_key).public()
        )
        return {
            "flight_key": flight_key,
            "flight_id": item.flight_id,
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
                match_public = MatchResultItem(key).public()
                path_edges = None
            items.append(
                {
                    "flight_key": key,
                    "flight_id": item.flight_id,
                    "trajectory": coords,
                    "origin": coords[0] if coords else None,
                    "path_edges": path_edges,
                    "match": match_public,
                }
            )
        return {"items": items, "missing_keys": missing_keys}

    def route_flights(self, route_id: str, *, limit: int = 50) -> dict[str, Any]:
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        entry = self.routes_service.repository.get(route_id)
        if entry is None:
            raise KeyError(f"Unknown route_id: {route_id!r}")
        matches = self.routes_service.repository.list_flight_matches(route_id)
        keys = [database_flight_key(movement, flight_id) for movement, flight_id in matches]
        summaries_by_key = self.flight_database.catalogue.get_by_keys(keys)
        ordered = sorted(
            summaries_by_key.items(),
            key=lambda pair: (pair[1].start_time, pair[1].flight_id),
            reverse=True,
        )
        issue_map = self._issue_map()
        page_entries = ordered[:limit]
        match_map = self.match_tasks.results_public_batch([key for key, _ in page_entries])
        rows = []
        with self.lock:
            for key, summary in page_entries:
                item = self._summary_to_item(key, summary)
                self._item_cache[key] = item
                row = asdict(item)
                row["start_time"] = summary.start_time.astimezone(self._display_tz).isoformat()
                row["end_time"] = summary.end_time.astimezone(self._display_tz).isoformat()
                row["is_issue"] = key in issue_map
                row["issue_reason"] = issue_map.get(key)
                rows.append({**row, "match": match_map[key]})
        return {
            "route": self.routes_service.serialize_entry(entry),
            "total": len(ordered),
            "items": rows,
        }

    def _issue_map(self) -> dict[str, str | None]:
        return self.issues_service.issue_map()

    @staticmethod
    def _observation_columns(columns: Iterable[Any]) -> list[Any]:
        available = list(columns)
        aliases = (
            ("timestamp", "time"),
            ("longitude", "lon"),
            ("latitude", "lat"),
            ("altitude", "altitude_ft", "height"),
            ("ground_speed", "groundspeed", "speed"),
            ("heading", "track", "course"),
            ("vertical_speed", "vertical_rate", "verticalspeed"),
        )
        selected = []
        lower = {str(name).casefold(): name for name in available}
        for group in aliases:
            match = next((lower[name] for name in group if name in lower), None)
            if match is not None and match not in selected:
                selected.append(match)
        return selected

    def _flight(self, flight_key: str) -> Flight:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError("未知 flight_key")
        return self.flight_database.observations.flight(item.movement_type, item.flight_id)

    def _flights_batch(self, flight_keys: Sequence[str]) -> dict[str, Flight]:
        items_by_key = self._resolve_items_batch(flight_keys)
        by_movement: dict[str, list[tuple[str, str]]] = {}
        for key in flight_keys:
            item = items_by_key.get(key)
            if item is not None:
                by_movement.setdefault(item.movement_type, []).append((key, item.flight_id))
        loaded: dict[str, Flight] = {}
        for movement, pairs in by_movement.items():
            flights_by_id = self.flight_database.observations.flights_batch(
                movement,
                [flight_id for _, flight_id in pairs],
                lightweight=True,
            )
            for key, flight_id in pairs:
                flight = flights_by_id.get(flight_id)
                if flight is not None:
                    loaded[key] = flight
        return loaded

    def _display_time(self, value: str) -> str:
        return datetime.fromisoformat(value).astimezone(self._display_tz).isoformat()
