"""HTTP routes for flight catalogue, stand editing, geometry, and matching."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from adsb_processing.flight.od_backfill import ODSnapshot

from ..shared.errors import ActiveMatchConflict, CataloguePageOutOfRange, ErrorResponse
from ..shared.schemas import normalize_optional_code
from .schemas import (
    BatchUpdateRunwayRequest,
    BatchUpdateRunwayResponse,
    BatchUpdateStandRequest,
    BatchUpdateStandResponse,
    FlightCatalogueRequest,
    FlightCatalogueResponse,
    FlightDetailResponse,
    FlightFilterRequest,
    FlightGeometryBatchRequest,
    FlightGeometryBatchResponse,
    FlightGeometryResponse,
    FlightSelectionResponse,
    FlightSurfaceResponse,
    MatchStatusResponse,
    MatchSubmissionResponse,
    MoveObservationRequest,
    ODBackfillRequest,
    ODBackfillResult,
    ODPreviewRequest,
    StandRecommendations,
)
from .workbench import FlightFilter, FlightWorkbench


class UpdateStandRequest(BaseModel):
    stand_position: str | None

    @field_validator("stand_position")
    @classmethod
    def _clean_stand(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class UpdateRunwayRequest(BaseModel):
    runway: str | None

    @field_validator("runway")
    @classmethod
    def _clean_runway(cls, value: str | None) -> str | None:
        return normalize_optional_code(value)


class MatchFlightsRequest(BaseModel, extra="forbid"):
    flight_keys: list[str] = Field(default_factory=list)
    force: bool = False


def _flight_filter(item: FlightFilterRequest) -> FlightFilter:
    return FlightFilter(
        query=item.q,
        route_id=item.route_id,
        stem_id=item.stem_id,
        reference_only=item.reference_only,
        movement_type=item.movement_type,
        status=item.match_status,
        failure_type=item.failure_type,
        conflict_type=item.conflict_type,
        decoded_od_type=item.decoded_od_type,
        min_points=item.min_points,
        max_points=item.max_points,
        stands=tuple(item.stands),
        runways=tuple(item.runways),
        start_date=item.start_date,
        end_date=item.end_date,
        issues_only=item.issues_only,
        route_library_status=item.route_library_status,
        invalid_stand_only=item.invalid_stand_only,
        sample_tier=item.sample_tier,
        turnaround_status=item.turnaround_status,
        released_inference_only=item.released_inference_only,
        stand_candidate_only=item.stand_candidate_only,
    )


def build_flights_router(flight_workbench: FlightWorkbench) -> APIRouter:
    router = APIRouter()

    @router.post("/api/od-backfill/preview")
    def preview(body: ODPreviewRequest) -> list[ODSnapshot]:
        if len(body.flight_keys) > 1000:
            raise HTTPException(422, "每次最多查询 1000 班")
        return flight_workbench.od.preview(body.flight_keys, field=body.field)

    @router.post("/api/od-backfill")
    def backfill(body: ODBackfillRequest) -> ODBackfillResult:
        tokens = {target.flight_key: target.token for target in body.targets}
        if len(tokens) != len(body.targets):
            raise HTTPException(422, "不能重复提交航班")
        outcome = flight_workbench.backfill(tokens, body.field)
        return ODBackfillResult(
            updated=outcome.updated,
            preserved=outcome.preserved,
            invalidated=outcome.invalidated,
            skipped=len(tokens) - outcome.updated,
            invalidated_keys=list(outcome.invalidated_keys),
        )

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
        except CataloguePageOutOfRange:
            raise  # handled by the app-level exception handler
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/flights/{flight_key}/stand-recommendations")
    def stand_recommendations(flight_key: str) -> StandRecommendations:
        try:
            return flight_workbench.recommend_stands(flight_key)
        except KeyError as error:
            raise HTTPException(404, "未知 flight_key") from error

    def _run_od_field_update[T](
        action: Callable[[], T], *, not_found_message: str | None = None
    ) -> T:
        try:
            return action()
        except KeyError as error:
            raise HTTPException(404, not_found_message or str(error)) from error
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
        "/api/flights/stands/batch",
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def update_stands_batch(item: BatchUpdateStandRequest) -> BatchUpdateStandResponse:
        return _run_od_field_update(
            lambda: BatchUpdateStandResponse.model_validate(
                flight_workbench.update_stands_batch(item.flight_keys, item.stand_position)
            )
        )

    @router.patch(
        "/api/flights/{flight_key}/stand",
        status_code=204,
        response_class=Response,
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def update_stand(flight_key: str, item: UpdateStandRequest) -> None:
        _run_od_field_update(
            lambda: flight_workbench.update_stand(flight_key, item.stand_position),
            not_found_message="未知 flight_key",
        )

    @router.patch(
        "/api/flights/runways/batch",
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def update_runways_batch(item: BatchUpdateRunwayRequest) -> BatchUpdateRunwayResponse:
        return _run_od_field_update(
            lambda: BatchUpdateRunwayResponse.model_validate(
                flight_workbench.update_runways_batch(item.flight_keys, item.runway)
            )
        )

    @router.patch(
        "/api/flights/{flight_key}/runway",
        status_code=204,
        response_class=Response,
        responses={409: {"model": ErrorResponse, "description": "Flight matching in progress"}},
    )
    def update_runway(flight_key: str, item: UpdateRunwayRequest) -> None:
        _run_od_field_update(
            lambda: flight_workbench.update_runway(flight_key, item.runway),
            not_found_message="未知 flight_key",
        )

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

    @router.get("/api/flights/{flight_key}/surface")
    def flight_surface(flight_key: str) -> FlightSurfaceResponse:
        try:
            return FlightSurfaceResponse.model_validate(flight_workbench.surface(flight_key))
        except KeyError as error:
            raise HTTPException(404, str(error)) from error

    @router.get("/api/flights/{flight_key}")
    def flight_detail(
        flight_key: str,
        all_fields: Annotated[bool, Query(
            description="Return all original rows including soft deletions in timestamp order. "
            "By default return one active row per coordinate in rk order with record_count."
        )] = False,
    ) -> FlightDetailResponse:
        try:
            value = flight_workbench.detail(
                flight_key,
                all_fields=all_fields,
            )
            return FlightDetailResponse.model_validate(value)
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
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
                flight_workbench.submit(
                    item.flight_keys, force=item.force
                )
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/matches")
    def match_status() -> MatchStatusResponse:
        return MatchStatusResponse.model_validate(flight_workbench.task_status())

    return router
