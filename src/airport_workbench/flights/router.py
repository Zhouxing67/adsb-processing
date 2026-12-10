"""HTTP routes for flight catalogue, stand editing, geometry, and matching."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from ..shared.errors import ActiveMatchConflict, CataloguePageOutOfRange, ErrorResponse
from ..shared.schemas import normalize_optional_code
from .schemas import (
    BatchUpdateStandRequest,
    BatchUpdateStandResponse,
    FlightCatalogueRequest,
    FlightCatalogueResponse,
    FlightDetailResponse,
    FlightFilterRequest,
    FlightGeometryBatchRequest,
    FlightGeometryBatchResponse,
    FlightGeometryResponse,
    FlightKeysRequest,
    FlightSelectionResponse,
    MatchStatusResponse,
    MatchSubmissionResponse,
    MoveObservationRequest,
    ODCandidate,
    ODReviewRequest,
    ODReviewResult,
    RouteFlightsResponse,
    StandRecommendations,
)
from .workbench import FlightFilter, FlightWorkbench


class UpdateStandRequest(BaseModel):
    stand_position: str | None

    @field_validator("stand_position")
    @classmethod
    def _clean_stand(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class MatchFlightsRequest(BaseModel):
    flight_keys: list[str] = Field(default_factory=list)
    force: bool = False


def _flight_filter(item: FlightFilterRequest) -> FlightFilter:
    return FlightFilter(
        query=item.q,
        route_id=item.route_id,
        movement_type=item.movement_type,
        status=item.match_status,
        failure_type=item.failure_type,
        conflict_type=item.conflict_type,
        od_state=item.od_state,
        od_field=item.od_field,
        min_points=item.min_points,
        max_points=item.max_points,
        stands=tuple(item.stands),
        runways=tuple(item.runways),
        start_date=item.start_date,
        end_date=item.end_date,
        issues_only=item.issues_only,
        rejected_routes_only=item.rejected_routes_only,
        invalid_stand_only=item.invalid_stand_only,
    )


def build_flights_router(flight_workbench: FlightWorkbench) -> APIRouter:
    router = APIRouter()

    @router.post("/api/od-review/preview")
    def review_preview(body: FlightKeysRequest) -> dict[str, list[ODCandidate]]:
        if len(body.flight_keys) > 1000:
            raise HTTPException(422, "每次最多查询 1000 班")
        rows = flight_workbench.review_candidates(body.flight_keys)
        return {
            key: [ODCandidate.model_validate(row) for row in items] for key, items in rows.items()
        }

    @router.post("/api/od-review")
    def review_endpoints(body: ODReviewRequest) -> ODReviewResult:
        if len({item.flight_key for item in body.targets}) != len(body.targets):
            raise HTTPException(422, "每班每次只能审核一个字段")
        updated = flight_workbench.review_od(
            [
                {"flight_key": t.flight_key, "field": t.field, "token": t.token}
                for t in body.targets
            ],
            body.action,
            bulk=body.bulk or len(body.targets) > 1,
        )
        return ODReviewResult(updated=updated, skipped=len(body.targets) - updated)

    @router.get("/api/flights")
    def flights_catalogue(
        filters: Annotated[FlightCatalogueRequest, Query()],
    ) -> FlightCatalogueResponse:
        try:
            value = flight_workbench.catalogue(
                _flight_filter(filters),
                page=filters.page,
                page_size=filters.page_size,
                sort_by=filters.sort_by,
                sort_dir=filters.sort_dir,
            )
            return FlightCatalogueResponse.model_validate(value)
        except CataloguePageOutOfRange as error:
            raise HTTPException(
                400,
                {
                    "code": "page_out_of_range",
                    "message": str(error),
                    "total_pages": error.total_pages,
                },
            ) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/flights/{flight_key}/stand-recommendations")
    def stand_recommendations(flight_key: str) -> StandRecommendations:
        try:
            return flight_workbench.recommend_stands(flight_key)
        except KeyError as error:
            raise HTTPException(404, "未知 flight_key") from error

    @router.patch(
        "/api/flights/stands/batch",
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def update_stands_batch(item: BatchUpdateStandRequest) -> BatchUpdateStandResponse:
        try:
            return BatchUpdateStandResponse.model_validate(
                flight_workbench.update_stands_batch(item.flight_keys, item.stand_position)
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except ActiveMatchConflict as error:
            raise HTTPException(
                409,
                {"code": "active_match_conflict", "message": str(error)},
            ) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @router.patch(
        "/api/flights/{flight_key}/stand",
        status_code=204,
        response_class=Response,
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def update_stand(flight_key: str, item: UpdateStandRequest) -> None:
        try:
            flight_workbench.update_stand(flight_key, item.stand_position)
        except KeyError as error:
            raise HTTPException(404, "未知 flight_key") from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except ActiveMatchConflict as error:
            raise HTTPException(
                409,
                {"code": "active_match_conflict", "message": str(error)},
            ) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    def edit_observation(
        flight_key: str,
        observation_id: int,
        *,
        move: MoveObservationRequest | None = None,
    ) -> None:
        try:
            flight_workbench.edit_observation(
                flight_key,
                observation_id,
                anchor_id=int(move.anchor_id) if move else None,
                placement=move.placement if move else "before",
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ActiveMatchConflict as error:
            raise HTTPException(
                409, {"code": "active_match_conflict", "message": str(error)}
            ) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @router.delete(
        "/api/flights/{flight_key}/observations/{observation_id}",
        status_code=204,
        response_class=Response,
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def delete_observation(
        flight_key: str,
        observation_id: int,
    ) -> None:
        edit_observation(flight_key, observation_id)

    @router.post(
        "/api/flights/{flight_key}/observations/{observation_id}/move",
        status_code=204,
        response_class=Response,
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def move_observation(
        flight_key: str, observation_id: int, item: MoveObservationRequest
    ) -> None:
        edit_observation(flight_key, observation_id, move=item)

    @router.get("/api/flights/{flight_key}")
    def flight_detail(
        flight_key: str,
        all_fields: bool = False,
    ) -> FlightDetailResponse:
        try:
            value = flight_workbench.detail(
                flight_key,
                all_fields=all_fields,
            )
            return FlightDetailResponse.model_validate(value)
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except (ValueError, CataloguePageOutOfRange) as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/flight-selection")
    def flight_selection(
        filters: Annotated[FlightFilterRequest, Query()],
    ) -> FlightSelectionResponse:
        try:
            value = flight_workbench.filtered_keys(_flight_filter(filters))
            return FlightSelectionResponse.model_validate(value)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/flights/{flight_key}/geometry")
    def flight_geometry(flight_key: str) -> FlightGeometryResponse:
        try:
            return FlightGeometryResponse.model_validate(flight_workbench.geometry(flight_key))
        except KeyError as error:
            raise HTTPException(404, str(error)) from error

    @router.post("/api/flights/geometry-batch", response_model=FlightGeometryBatchResponse)
    def flight_geometries_batch(
        item: FlightGeometryBatchRequest,
    ) -> JSONResponse:
        return JSONResponse(content=flight_workbench.geometries_batch(item.flight_keys))

    @router.post("/api/matches")
    def match_flights(item: MatchFlightsRequest) -> MatchSubmissionResponse:
        try:
            return MatchSubmissionResponse.model_validate(
                flight_workbench.submit(item.flight_keys, force=item.force)
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/matches")
    def match_status() -> MatchStatusResponse:
        return MatchStatusResponse.model_validate(flight_workbench.task_status())

    @router.get("/api/routes/{route_id}/flights")
    def route_flights(
        route_id: str,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> RouteFlightsResponse:
        try:
            return RouteFlightsResponse.model_validate(
                flight_workbench.route_flights(route_id, limit=limit)
            )
        except KeyError as error:
            raise HTTPException(404, "未知 route_id") from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    return router
