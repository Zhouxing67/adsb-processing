"""Pydantic request/response schemas for route library and match issues."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from ..shared.schemas import (
    ApiModel,
    GeoJsonFeatureCollection,
    SortDir,
    normalize_code_list,
    normalize_optional_code,
    normalize_optional_enum,
    normalize_optional_text,
)

RouteSortBy = Literal["flight_count", "total_length_m", "edge_count"]

class RouteSelectionRequest(ApiModel):
    q: str = ""
    movement: str | None = None
    stand_ref: str | None = None
    stand_refs: list[str] = Field(default_factory=list)
    runway_ref: str | None = None
    runway_refs: list[str] = Field(default_factory=list)
    runway_interface_node: str | None = None
    runway_interface_nodes: list[str] = Field(default_factory=list)
    status: str | None = None
    all_graphs: bool = False

    @field_validator("q")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        return value.strip()

    @field_validator("movement", "status")
    @classmethod
    def _clean_enums(cls, value: str | None) -> str | None:
        return normalize_optional_enum(value)

    @field_validator("stand_ref", "runway_ref")
    @classmethod
    def _clean_codes(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)

    @field_validator("stand_refs", "runway_refs")
    @classmethod
    def _clean_code_lists(cls, values: list[str]) -> list[str]:
        return normalize_code_list(values)

    @field_validator("runway_interface_node")
    @classmethod
    def _clean_interface_node(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)

    @field_validator("runway_interface_nodes")
    @classmethod
    def _clean_interface_nodes(cls, values: list[str]) -> list[str]:
        return [v.strip() for v in values if v.strip()]


class RouteSelectionResponse(ApiModel):
    route_ids: list[str]
    count: int


class RouteListRequest(RouteSelectionRequest):
    sort_by: RouteSortBy | None = None
    sort_dir: SortDir | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=200)


class RouteItemResponse(ApiModel):
    route_id: str
    graph_id: str
    matches_current_graph: bool
    movement: str
    stand_ref: str
    runway_ref: str
    runway_interface_node: str
    edge_count: int
    total_length_m: float
    flight_count: int = 0
    status: str
    source: str
    note: str | None
    created_at: str | None
    updated_at: str | None


class RouteListResponse(ApiModel):
    items: list[RouteItemResponse]
    has_route_library: bool
    current_graph_id: str
    can_edit: bool
    stand_options: list[str]
    runway_options: list[str]
    runway_interface_options: list[str]
    status_counts: dict[str, int]
    total: int
    total_pages: int
    page: int
    page_size: int


class MovementCoverageSummary(ApiModel):
    movement: str
    total_ods: int
    fine_covered_ods: int
    effective_covered_ods: int
    fine_od_rate: float
    effective_od_rate: float


class UncoveredClusterSummary(ApiModel):
    c_id: int = Field(ge=1)
    name: str | None = None
    stand_refs: list[str]


class RouteCoverageResponse(ApiModel):
    graph_id: str
    total_stands: int
    clustered_stands: int
    cluster_count: int
    fine_covered_stands: int
    effective_covered_stands: int
    total_runways: int
    covered_runways: int
    total_ods: int
    fine_covered_ods: int
    effective_covered_ods: int
    fine_od_rate: float
    effective_od_rate: float
    by_movement: list[MovementCoverageSummary]
    uncovered_clusters: list[UncoveredClusterSummary] = Field(default_factory=list)
    uncovered_unclustered_stands: list[str] = Field(default_factory=list)
    uncovered_stands: list[str]
    unclustered_stands: list[str]
    uncovered_runways: list[str]


class RouteGeometryResponse(ApiModel):
    route: RouteItemResponse
    path: GeoJsonFeatureCollection

class UpdateRouteReviewRequest(ApiModel):
    status: str
    note: str | None = None
    clear_note: bool = Field(False, description="Remove the existing note, overriding note.")

    @field_validator("status")
    @classmethod
    def _clean_status(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)


class BatchUpdateRouteReviewRequest(ApiModel):
    route_ids: list[str] = Field(min_length=1)
    status: str
    note: str | None = None
    clear_note: bool = Field(False, description="Remove the existing note, overriding note.")

    @field_validator("status")
    @classmethod
    def _clean_status(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)


class BatchUpdateRouteReviewResponse(ApiModel):
    updated_count: int
    route_ids: list[str]
    status: str


class DetectRouteAnomaliesRequest(ApiModel):
    route_ids: list[str] | None = None
    q: str = ""
    movement: str | None = None
    stand_ref: str | None = None
    runway_ref: str | None = None
    status: str | None = None
    all_graphs: bool = False

    @field_validator("q")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        return value.strip()

    @field_validator("movement", "status")
    @classmethod
    def _clean_enums(cls, value: str | None) -> str | None:
        return normalize_optional_enum(value)

    @field_validator("stand_ref", "runway_ref")
    @classmethod
    def _clean_codes(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class RouteAnomalyReasonResponse(ApiModel):
    code: str
    message: str


class RouteAnomalyItemResponse(ApiModel):
    route_id: str
    movement: str
    stand_ref: str
    runway_ref: str
    total_length_m: float
    flight_count: int
    status: str
    reasons: list[RouteAnomalyReasonResponse]


class DetectRouteAnomaliesResponse(ApiModel):
    checked_count: int
    anomalous_count: int
    items: list[RouteAnomalyItemResponse]


class ImportMatchesToRouteLibraryRequest(ApiModel):
    flight_keys: list[str] | None = None


class ImportRoutesSummaryResponse(ApiModel):
    graph_id: str
    evaluated_flights: int
    unique_routes: int
    inserted_routes: int
    existing_routes: int
    skipped_missing_stand: int
    skipped_invalid_path: int


class MatchIssueKeysRequest(ApiModel):
    flight_keys: list[str] = Field(default_factory=list)
    reason: str | None = None

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str | None) -> str | None:
        return normalize_optional_text(value)


class MatchIssueListResponse(ApiModel):
    flight_keys: list[str]
    count: int


class MatchIssueMutationResponse(ApiModel):
    inserted: int = 0
    existing: int = 0
    deleted: int = 0
    issue_flight_keys: list[str]

class CompactRouteBatchRequest(ApiModel):
    route_ids: list[str] = Field(min_length=1, max_length=5000)


class CompactRouteItem(ApiModel):
    route: RouteItemResponse
    edges: list[tuple[str, str, int]]


class CompactRouteBatchResponse(ApiModel):
    items: list[CompactRouteItem]
    missing_ids: list[str] = Field(default_factory=list)
