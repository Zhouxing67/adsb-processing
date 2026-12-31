"""Pydantic request/response schemas for flight catalogue, stands, and matching."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, JsonValue, field_validator

from adsb_processing.flight.catalogue import (
    DecodedODFilterType,
    RouteLibraryFilterStatus,
    SurfaceSampleTierFilter,
    SurfaceTurnaroundFilter,
)
from adsb_processing.path_map import MatchDiagnostics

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


class ODPreviewRequest(ApiModel):
    flight_keys: list[str]
    field: Literal["stand", "runway", "both"] = "both"


class ODTarget(ApiModel):
    flight_key: str
    token: str


class ODBackfillRequest(ApiModel):
    targets: list[ODTarget] = Field(min_length=1, max_length=1000)
    field: Literal["stand", "runway", "both"]


class ODBackfillResult(ApiModel):
    updated: int
    preserved: int
    invalidated: int
    skipped: int
    invalidated_keys: list[str]


class FlightFilterRequest(ApiModel):
    q: str = ""
    route_id: str | None = None
    stem_id: str | None = None
    reference_only: bool = False
    movement_type: str | None = None
    match_status: str | None = None
    conflict_type: Literal["none", "any", "stand", "runway", "both"] | None = None
    decoded_od_type: DecodedODFilterType | None = None
    failure_type: str | None = None
    min_points: int = Field(default=0, ge=0)
    max_points: int | None = Field(default=None, ge=0)
    stands: list[str] = Field(default_factory=list)
    runways: list[str] = Field(default_factory=list)
    start_date: date | None = None
    end_date: date | None = None
    issues_only: bool = False
    route_library_status: RouteLibraryFilterStatus | None = None
    invalid_stand_only: bool = False
    sample_tier: SurfaceSampleTierFilter | None = None
    turnaround_status: SurfaceTurnaroundFilter | None = None
    released_inference_only: bool = False
    stand_candidate_only: bool = False

    @field_validator("q")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        return value.strip()

    @field_validator("route_id", "stem_id")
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


FlightSortBy = Literal[
    "flight_number",
    "stand",
    "runway",
    "point_count",
    "effective_point_count",
    "start_time",
]


class FlightCatalogueRequest(FlightFilterRequest):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1)
    sort_by: FlightSortBy | None = None
    sort_dir: SortDir | None = None


class MatchResultResponse(ApiModel):
    diagnostics: MatchDiagnostics | None = None
    flight_key: str
    graph_id: str | None
    config: dict[str, JsonValue]
    status: str
    error: str | None
    error_kind: str | None
    failure_type: str | None
    elapsed_seconds: float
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
    stand_position: str | None
    runway: str | None = None
    is_issue: bool = False
    issue_reason: str | None = None


class FlightCatalogueItemResponse(FlightSummaryResponse):
    reference_reasons: list[str] | None = None
    match: MatchResultResponse


class FlightCatalogueResponse(ApiModel):
    items: list[FlightCatalogueItemResponse]
    stand_options: list[str]
    graph_stand_options: list[str] = Field(default_factory=list)
    runway_options: list[str] = Field(default_factory=list)
    graph_runway_options: list[str] = Field(default_factory=list)
    issue_count: int = 0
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


class FlightSelectionResponse(ApiModel):
    flight_keys: list[str]
    count: int


class SpatialStandCandidate(ApiModel):
    stand: str
    consecutive_points: int
    nearest_m: float


class TurnaroundStandCandidate(ApiModel):
    stand: str
    source: str
    paired_flight: str | None = None
    dwell_min: float | None = None
    event_gap_min: float | None = None


class StandRecommendations(ApiModel):
    high: list[SpatialStandCandidate]
    turnaround: TurnaroundStandCandidate | None = None


class BatchUpdateStandRequest(ApiModel):
    flight_keys: list[str] = Field(min_length=1, max_length=5000)
    stand_position: str | None

    @field_validator("stand_position")
    @classmethod
    def _clean_stand(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class BatchUpdateStandResponse(ApiModel):
    updated: int
    invalidated_keys: list[str]


class BatchUpdateRunwayRequest(ApiModel):
    flight_keys: list[str] = Field(min_length=1, max_length=5000)
    runway: str | None

    @field_validator("runway")
    @classmethod
    def _clean_runway(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class BatchUpdateRunwayResponse(ApiModel):
    updated: int
    invalidated_keys: list[str]


class SurfaceEvent(ApiModel):
    time: datetime | None
    source: str | None


class SurfaceTiming(ApiModel):
    events: list[SurfaceEvent]
    runway_seconds: float | None
    taxi_seconds: float | None
    tier: str


class SurfacePath(ApiModel):
    route_id: str | None
    stem_id: str | None
    link_id: str | None


class SurfaceCandidate(SurfacePath):
    inference_method: Literal["same_od_track"]
    confidence_grade: Literal["high"]


class SurfaceRelations(ApiModel):
    track_role: Literal["single", "primary", "secondary", "unresolved"]
    shared_flight: str | None
    shared_flight_key: str | None = None
    paired_flight: str | None
    paired_flight_key: str | None = None
    arrival_stand: str | None
    departure_stand: str | None
    dwell_min: float | None
    event_gap_min: float | None = None
    tow_status: (
        Literal["same_stand", "suspected_tow", "mismatch_unconfirmed", "insufficient"] | None
    )
    tow_confidence: Literal["high", "medium", "low"] | None
    turnaround_reason: str | None = None
    unpaired_reason: str | None = None
    stand_candidate: str | None = None
    stand_source: str | None = None


class FlightSurfaceResponse(ApiModel):
    relations: SurfaceRelations | None
    graph_id: str
    stale: bool = False
    timing: SurfaceTiming | None
    physical: SurfacePath | None
    candidate: SurfaceCandidate | None
    reference_reasons: list[str] | None = None
    inference_reason: str | None = None


class FlightDetailResponse(ApiModel):
    summary: FlightSummaryResponse
    fields: dict[str, JsonValue]
    inconsistent_fields: dict[str, list[JsonValue]]
    observations: list[dict[str, JsonValue]]
    observation_columns: list[str]
    observation_total: int
    all_fields: bool
    match: MatchResultResponse


class FlightGeometryResponse(ApiModel):
    flight_number: str | None = None
    flight_key: str
    flight_id: str
    flight: GeoJsonFeatureCollection
    path: GeoJsonFeatureCollection | None
    match: MatchResultResponse


class FlightGeometryBatchRequest(ApiModel):
    flight_keys: list[str] = Field(min_length=1, max_length=2000)


class CompactFlightGeometryItem(ApiModel):
    flight_number: str | None = None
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


class MatchProgressResponse(ApiModel):
    total: int
    waiting: int
    running: int
    success: int
    failed: int
    complete: bool
    error: str | None


class MatchStatusResponse(ApiModel):
    graph_id: str
    progress: MatchProgressResponse


class MoveObservationRequest(ApiModel):
    anchor_id: str = Field(pattern=r"^[0-9]+$")
    placement: Literal["before", "after"]
