"""Pydantic request/response schemas for flight catalogue, stands, and matching."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field, JsonValue, field_validator

from ..routes.schemas import RouteItemResponse
from ..shared.schemas import (
    ApiModel,
    GeoJsonFeatureCollection,
    SortDir,
    normalize_code_list,
    normalize_optional_code,
    normalize_optional_enum,
    normalize_optional_text,
)


class FlightKeysRequest(ApiModel):
    flight_keys: list[str]


class FlightFilterRequest(ApiModel):
    q: str = ""
    route_id: str | None = None
    movement_type: str | None = None
    match_status: str | None = None
    failure_type: str | None = None
    min_points: int = Field(default=0, ge=0)
    max_points: int | None = Field(default=None, ge=0)
    stands: list[str] = Field(default_factory=list)
    runways: list[str] = Field(default_factory=list)
    start_date: date | None = None
    end_date: date | None = None
    issues_only: bool = False
    rejected_routes_only: bool = False
    invalid_stand_only: bool = False

    @field_validator("q")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        return value.strip()

    @field_validator("route_id")
    @classmethod
    def _clean_route_id(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)

    @field_validator("movement_type", "match_status", "failure_type")
    @classmethod
    def _clean_enums(cls, value: str | None) -> str | None:
        return normalize_optional_enum(value)

    @field_validator("stands", "runways")
    @classmethod
    def _clean_codes(cls, values: list[str]) -> list[str]:
        return normalize_code_list(values)


FlightSortBy = Literal["point_count", "effective_point_count", "start_time"]

class FlightCatalogueRequest(FlightFilterRequest):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1)
    sort_by: FlightSortBy | None = None
    sort_dir: SortDir | None = None


class MatchResultResponse(ApiModel):
    flight_key: str
    graph_id: str | None
    config: dict[str, JsonValue]
    status: str
    error: str | None
    error_kind: str | None
    failure_type: str | None
    elapsed_seconds: float
    task_id: str | None
    updated_at: str | None
    has_path: bool


class FlightSummaryResponse(ApiModel):
    flight_key: str
    source: str
    flight_id: str
    flight_number: str | int | float | bool | None
    movement_type: str
    start_time: str
    end_time: str
    point_count: int
    effective_point_count: int = 0
    inconsistent_fields: list[str]
    stand_position: str | None
    runway: str | None = None
    can_edit_stand: bool
    is_issue: bool = False
    issue_reason: str | None = None


class FlightCatalogueItemResponse(FlightSummaryResponse):
    match: MatchResultResponse


class TimeDisplayResponse(ApiModel):
    input_semantics: str
    display_timezone: str


class FlightCatalogueResponse(ApiModel):
    items: list[FlightCatalogueItemResponse]
    stand_options: list[str]
    graph_stand_options: list[str] = Field(default_factory=list)
    runway_options: list[str] = Field(default_factory=list)
    issue_count: int = 0
    can_edit_issues: bool = True
    total: int
    total_pages: int
    page: int
    page_size: int
    dataset_max_points: int
    dataset_min_date: str | None = None
    dataset_max_date: str | None = None
    min_points: int
    max_points: int
    graph_id: str
    time: TimeDisplayResponse


class FlightSelectionResponse(ApiModel):
    flight_keys: list[str]
    count: int


class SpatialStandCandidate(ApiModel):
    stand: str
    consecutive_points: int
    nearest_m: float


class StandRecommendations(ApiModel):
    high: list[SpatialStandCandidate]


class BatchUpdateStandRequest(ApiModel):
    flight_keys: list[str] = Field(min_length=1, max_length=5000)
    stand_position: str | None = None

    @field_validator("stand_position")
    @classmethod
    def _clean_stand(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class BatchUpdateStandResponse(ApiModel):
    updated: int

class RouteFlightsResponse(ApiModel):
    route: RouteItemResponse
    total: int
    items: list[FlightCatalogueItemResponse]

class FlightDetailResponse(ApiModel):
    summary: FlightSummaryResponse
    fields: dict[str, JsonValue]
    inconsistent_fields: dict[str, list[JsonValue]]
    observations: list[dict[str, JsonValue]]
    observation_columns: list[str]
    observation_page: int
    observation_pages: int
    observation_total: int
    observation_page_size: int
    all_fields: bool
    match: MatchResultResponse


class FlightGeometryResponse(ApiModel):
    flight_key: str
    flight_id: str
    flight: GeoJsonFeatureCollection
    path: GeoJsonFeatureCollection | None
    match: MatchResultResponse

class FlightGeometryBatchRequest(ApiModel):
    flight_keys: list[str] = Field(min_length=1, max_length=2000)


class CompactFlightGeometryItem(ApiModel):
    flight_key: str
    flight_id: str
    trajectory: list[tuple[float, float]]
    origin: tuple[float, float] | None = None
    path_edges: list[tuple[str, str, int]] | None = None
    match: MatchResultResponse


class FlightGeometryBatchResponse(ApiModel):
    items: list[CompactFlightGeometryItem]
    missing_keys: list[str] = Field(default_factory=list)


class MatchSkippedResponse(ApiModel):
    flight_key: str
    reason: str


class MatchSubmissionResponse(ApiModel):
    task_id: str
    requested_count: int
    queued: list[str]
    queued_count: int
    skipped: list[MatchSkippedResponse]
    skipped_count: int


class MatchSummaryResponse(ApiModel):
    total_flights: int
    matched_flights: int
    failed_flights: int
    success_rate: float | None
    failure_counts: dict[str, int]
    matching_seconds: float


class MatchProgressResponse(ApiModel):
    total: int
    waiting: int
    running: int
    success: int
    failed: int
    complete: bool
    summary: MatchSummaryResponse


class MatchTaskResponse(MatchProgressResponse):
    task_id: str
    flight_keys: list[str]
    items: list[MatchResultResponse]


class MatchStatusResponse(ApiModel):
    graph_id: str
    tasks: list[MatchTaskResponse]
    progress: MatchProgressResponse
