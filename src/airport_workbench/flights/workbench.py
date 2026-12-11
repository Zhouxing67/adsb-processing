"""SQL-backed flight catalogue, stand editing, and map geometry service."""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from functools import cached_property
from math import ceil
from typing import Any, Literal, Sequence
from zoneinfo import ZoneInfo

from airport_surface import AirportGraph
from flight import Flight
from flight.catalogue import (
    STAND_COLUMNS,
    FlightMatchStatusFilter,
)
from flight.database import (
    FlightDatabase,
    StandRepository,
    database_flight_key,
    flight_source_name,
    parse_flight_key,
)
from flight.match_results import FlightMatchResultRepository
from flight.models import FlightSummary
from flight.observations import FlightObservationRepository
from flight.od_review import ReviewAction, ReviewTarget
from path_map import MapMatchingFailure, MatchConfig
from utils.json_value import to_json_value

from ..routes.issues_service import MatchIssueService
from ..routes.service import RouteLibraryService
from ..shared.errors import ActiveMatchConflict, CataloguePageOutOfRange
from ..shared.serializers import flight_geojson, path_geojson
from .match_result_store import MatchResultItem
from .match_tasks import FlightMatchTasks
from .schemas import StandRecommendations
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
    inconsistent_fields: tuple[str, ...] = ()
    stand_position: str | None = None
    runway: str | None = None


@dataclass(frozen=True, slots=True)
class FlightFilter:
    query: str = ""
    route_id: str | None = None
    movement_type: str | None = None
    status: str | None = None
    failure_type: str | None = None
    od_field: str | None = None
    od_state: str | None = None
    conflict_type: str | None = None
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
        if self.failure_type and self.status not in (None, "failed"):
            raise ValueError("失败类型只能与匹配失败组合")
        if (self.rejected_routes_only or self.route_id) and (
            self.status not in (None, "success") or self.failure_type
        ):
            raise ValueError("关联路径筛选只能与匹配成功组合")
        if self.conflict_type and self.status == "unmatched":
            raise ValueError("标签冲突不能与未匹配组合")
        if self.od_state in ("ready", "pending", "recheck", "rejected") and (
            self.status not in (None, "success") or self.failure_type
        ):
            raise ValueError("待补全候选只能与匹配成功组合")
        if self.od_field and self.od_state == "accepted":
            raise ValueError("已采纳补全的字段不再缺失，请取消缺失字段筛选")
        if self.od_field == "stand" and self.stands and "" not in self.stands:
            raise ValueError("缺机位不能同时指定非空机位")
        if self.od_field == "runway" and self.runways and "" not in self.runways:
            raise ValueError("缺跑道不能同时指定非空跑道")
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
            max_points=maximum,
            stands=tuple(self.stands),
            runways=tuple(self.runways),
        )


class FlightWorkbench:
    """Expose SQL-backed flight catalogue and matching actions to the workbench API."""

    _DEFAULT_OBSERVATION_COLUMNS: tuple[str, ...] = (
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

        try:
            stats = flight_database.catalogue.dataset_stats(display_timezone=display_timezone)
        except flight_database.database_error as error:
            raise RuntimeError("航班数据集统计读取失败") from error
        self.dataset_total_flights: int = stats["total_flights"]
        self.dataset_max_points: int = stats["dataset_max_points"]
        self.dataset_min_date: str | None = stats["dataset_min_date"]
        self.dataset_max_date: str | None = stats["dataset_max_date"]
        self._graph_stand_options: list[str] = sorted(self.airport_graph.stand_to_edges)

        self.match_tasks = FlightMatchTasks(
            airport_graph=self.airport_graph,
            lock=self.lock,
            config=self.match_config,
            validate_keys=self._validate_keys,
            load_flights_batch=self._flights_batch,
            result_repository=self.flight_database.match_results,
            workers=match_workers,
        )
        self.routes_service = RouteLibraryService(
            self.airport_graph,
            self.flight_database,
            graph_id=self.match_tasks.graph_id,
            resolve_items=self._resolve_items_batch,
        )
        self.issues_service = MatchIssueService(
            self.flight_database,
            graph_id=self.match_tasks.graph_id,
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
        )

    def _resolve_item(self, flight_key: str) -> FlightCatalogItem | None:
        summary = self.flight_database.catalogue.get_by_keys([flight_key]).get(flight_key)
        return self._summary_to_item(flight_key, summary) if summary is not None else None

    def _resolve_items_batch(self, flight_keys: Sequence[str]) -> dict[str, FlightCatalogItem]:
        fetched = self.flight_database.catalogue.get_by_keys(list(dict.fromkeys(flight_keys)))
        return {key: self._summary_to_item(key, summary) for key, summary in fetched.items()}

    def _validate_keys(self, flight_keys: Sequence[str]) -> set[str]:
        return set(self.flight_database.catalogue.query_flight_keys(include_keys=flight_keys))

    def close(self) -> None:
        """Stop owned matching resources; the caller retains ownership of the database."""
        self.match_tasks.close()

    def submit(self, flight_keys: Sequence[str], *, force: bool = False) -> dict[str, Any]:
        return self.match_tasks.submit(flight_keys, force=force)

    def task_status(self) -> dict[str, Any]:
        return self.match_tasks.task_status()

    @cached_property
    def _stand_geometry(self) -> StandGeometryIndex:
        return StandGeometryIndex(self.airport_graph)

    def recommend_stands(self, key: str) -> StandRecommendations:
        flight = self._flight(key)
        movement = flight.movement
        if movement is None or movement not in STAND_COLUMNS:
            return StandRecommendations(high=[])
        return StandRecommendations(high=self._stand_geometry.candidates(flight))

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
            stats = self.flight_database.catalogue.dataset_stats(
                display_timezone=self.display_timezone
            )
            # Preserve the session filter ceiling when deleting from the largest flight.
            self.dataset_max_points = max(self.dataset_max_points, stats["dataset_max_points"])
            self.dataset_min_date = stats["dataset_min_date"]
            self.dataset_max_date = stats["dataset_max_date"]

    def update_stand(self, key: str, stand: str | None) -> None:
        item = self._resolve_item(key)
        if item is None:
            raise KeyError(f"未知 flight_key: {key}")
        movement_type = item.movement_type
        flight_id = item.flight_id
        graph_id = self.routes_service.graph_id
        with self.lock:
            if self.match_tasks.is_active(key):
                raise ActiveMatchConflict("该航班正在匹配中，请等待匹配完成后再修改机位")
            try:
                with self.flight_database.postgres.transaction() as tx:
                    StandRepository(tx).update(movement_type, flight_id, stand)
                    FlightMatchResultRepository(tx).delete_one(graph_id, movement_type, flight_id)
            except self.flight_database.database_error as error:
                raise RuntimeError("机位更新事务失败") from error

    def update_stands_batch(self, flight_keys: Sequence[str], stand: str | None) -> dict[str, int]:
        deduped = list(dict.fromkeys(flight_keys))
        if not deduped:
            raise ValueError("flight_keys 不能为空")
        resolved = self._resolve_items_batch(deduped)
        missing = [key for key in deduped if key not in resolved]
        if missing:
            raise KeyError(f"未知 flight_key: {missing[0]}")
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
                    updated = StandRepository(tx).update_batch(pairs, stand)
                    FlightMatchResultRepository(tx).delete_many(graph_id, pairs)
            except self.flight_database.database_error as error:
                raise RuntimeError("机位批量更新事务失败") from error
        return {"updated": updated}

    def _match_status_filter(self, filters: FlightFilter) -> FlightMatchStatusFilter | None:
        """Build the persisted match filter after compatibility validation."""
        status = filters.status
        if filters.rejected_routes_only or filters.route_id:
            effective_status = "success"
        elif filters.failure_type:
            effective_status = "failed"
        else:
            effective_status = status
        if not (effective_status or filters.conflict_type):
            return None
        effective_failure = filters.failure_type
        return FlightMatchStatusFilter(
            graph_id=self.match_tasks.graph_id,
            status=effective_status,
            failure_type=effective_failure,
            conflict_type=filters.conflict_type,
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
        status_filter = self._match_status_filter(filters)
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
            od_graph=self.match_tasks.graph_id,
            od_field=filters.od_field,
            od_state=filters.od_state,
            rejected_route_graph_id=(
                self.routes_service.graph_id if filters.rejected_routes_only else None
            ),
            match_status_filter=status_filter,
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

        reviews = self.flight_database.od_review.for_keys(
            self.match_tasks.graph_id, [entry.flight_key for entry in page_rows]
        )
        stored_options = self.flight_database.catalogue.filter_options()
        rows = []
        with self.lock:
            for entry in page_rows:
                key = entry.flight_key
                summary = entry.summary
                item = self._summary_to_item(key, summary)
                row = self._reviewed_summary(item, reviews.get(key, []))
                row["start_time"] = summary.start_time.astimezone(self._display_tz).isoformat()
                row["end_time"] = summary.end_time.astimezone(self._display_tz).isoformat()
                row["is_issue"] = entry.is_issue
                row["issue_reason"] = entry.issue_reason
                match_public = entry.match_public or MatchResultItem(key).public()
                rows.append({**row, "match": match_public})
            stand_options = stored_options["stand_options"]
            runway_options = stored_options["runway_options"]

        actual_page = page if total_pages else 0
        return {
            "items": rows,
            "stand_options": stand_options,
            "graph_stand_options": list(self._graph_stand_options),
            "runway_options": runway_options,
            "issue_count": issue_count,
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
        status_filter = self._match_status_filter(filters)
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
            od_graph=self.match_tasks.graph_id,
            od_field=filters.od_field,
            od_state=filters.od_state,
            rejected_route_graph_id=(
                self.routes_service.graph_id if filters.rejected_routes_only else None
            ),
            match_status_filter=status_filter,
            display_timezone=self.display_timezone,
        )
        return {"flight_keys": keys, "count": len(keys)}

    def review_candidates(self, keys: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        return self.flight_database.od_review.for_keys(self.match_tasks.graph_id, keys)

    def review_od(
        self, targets: Sequence[ReviewTarget], action: ReviewAction, *, bulk: bool
    ) -> int:
        with self.lock:
            available = [t for t in targets if not self.match_tasks.is_active(t["flight_key"])]
            return self.flight_database.od_review.decide(
                self.match_tasks.graph_id, available, action, bulk=bulk
            )

    @staticmethod
    def _reviewed_summary(
        item: FlightCatalogItem, candidates: list[dict[str, Any]]
    ) -> dict[str, Any]:
        return {
            **asdict(item),
            "od_candidates": candidates,
            "effective_stand": item.stand_position,
            "effective_runway": item.runway,
        }

    def detail(
        self,
        flight_key: str,
        *,
        all_fields: bool = False,
    ) -> dict[str, Any]:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError(f"未知 flight_key: {flight_key}")
        columns, fields, inconsistent, records, observation_total = (
            self.flight_database.observations.detail(
                item.movement_type,
                item.flight_id,
            )
        )
        fields = {name: to_json_value(value) for name, value in fields.items()}
        inconsistent = to_json_value(inconsistent)
        match_public = self.match_tasks.result_public(flight_key)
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
            "summary": {
                **self._reviewed_summary(
                    item,
                    self.flight_database.od_review.for_keys(
                        self.match_tasks.graph_id, [flight_key]
                    ).get(flight_key, []),
                ),
                "start_time": self._display_time(item.start_time),
                "end_time": self._display_time(item.end_time),
            },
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
        entry = self.routes_service.current_entry(route_id)
        matches = self.routes_service.repository.list_flight_matches(
            route_id, graph_id=self.routes_service.graph_id
        )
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

    def _flight(self, flight_key: str) -> Flight:
        item = self._resolve_item(flight_key)
        if item is None:
            raise KeyError("未知 flight_key")
        return self.flight_database.observations.flight(item.movement_type, item.flight_id)

    def _flights_batch(self, flight_keys: Sequence[str]) -> dict[str, Flight]:
        by_movement: dict[str, list[tuple[str, str]]] = {}
        for key in flight_keys:
            identity = parse_flight_key(key)
            if identity is not None:
                movement, flight_id = identity
                by_movement.setdefault(movement, []).append((key, flight_id))
        loaded: dict[str, Flight] = {}
        for movement, pairs in by_movement.items():
            flights_by_id = self.flight_database.observations.flights_batch(
                movement,
                [flight_id for _, flight_id in pairs],
            )
            for key, flight_id in pairs:
                flight = flights_by_id.get(flight_id)
                if flight is not None:
                    loaded[key] = flight
        return loaded

    def _display_time(self, value: str) -> str:
        return datetime.fromisoformat(value).astimezone(self._display_tz).isoformat()
