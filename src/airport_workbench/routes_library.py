"""HTTP routes for the PostgreSQL route library."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from .api_models import (
    BatchUpdateRouteReviewRequest,
    BatchUpdateRouteReviewResponse,
    CompactRouteBatchRequest,
    CompactRouteBatchResponse,
    DetectRouteAnomaliesRequest,
    DetectRouteAnomaliesResponse,
    ImportMatchesToRouteLibraryRequest,
    ImportRoutesSummaryResponse,
    RouteCoverageResponse,
    RouteFlightsResponse,
    RouteGeometryResponse,
    RouteItemResponse,
    RouteListRequest,
    RouteListResponse,
    RouteSelectionRequest,
    RouteSelectionResponse,
    UpdateRouteReviewRequest,
)
from .flights import CataloguePageOutOfRange, FlightWorkbench


def build_route_library_router(flight_workbench: FlightWorkbench) -> APIRouter:
    router = APIRouter()

    @router.get("/api/routes")
    def routes_list(
        filters: Annotated[RouteListRequest, Query()],
    ) -> RouteListResponse:
        try:
            value = flight_workbench.routes_list(
                query=filters.q,
                movement=filters.movement,
                stand_ref=filters.stand_ref,
                stand_refs=filters.stand_refs or None,
                runway_ref=filters.runway_ref,
                runway_refs=filters.runway_refs or None,
                status=filters.status,
                all_graphs=filters.all_graphs,
                sort_by=filters.sort_by,
                sort_dir=filters.sort_dir,
                page=filters.page,
                page_size=filters.page_size,
            )
            return RouteListResponse.model_validate(value)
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

    @router.get("/api/route-selection")
    def route_selection(
        filters: Annotated[RouteSelectionRequest, Query()],
    ) -> RouteSelectionResponse:
        try:
            value = flight_workbench.filtered_route_ids(
                query=filters.q,
                movement=filters.movement,
                stand_ref=filters.stand_ref,
                stand_refs=filters.stand_refs or None,
                runway_ref=filters.runway_ref,
                runway_refs=filters.runway_refs or None,
                status=filters.status,
            )
            return RouteSelectionResponse.model_validate(value)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/routes/coverage")
    def route_coverage() -> RouteCoverageResponse:
        return RouteCoverageResponse.model_validate(flight_workbench.route_coverage())

    @router.post("/api/routes/compact-batch")
    def route_geometries_compact_batch(
        item: CompactRouteBatchRequest,
    ) -> CompactRouteBatchResponse:
        return CompactRouteBatchResponse.model_validate(
            flight_workbench.route_geometries_compact_batch(item.route_ids)
        )

    @router.get("/api/routes/{route_id}/geometry")
    def route_geometry(route_id: str) -> RouteGeometryResponse:
        try:
            return RouteGeometryResponse.model_validate(flight_workbench.route_geometry(route_id))
        except KeyError as error:
            raise HTTPException(404, "未知 route_id") from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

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

    @router.patch("/api/routes/{route_id}")
    def update_route_review(
        route_id: str,
        item: UpdateRouteReviewRequest,
    ) -> RouteItemResponse:
        try:
            return RouteItemResponse.model_validate(
                flight_workbench.update_route_review(route_id, item.status, note=item.note)
            )
        except KeyError as error:
            raise HTTPException(404, "未知 route_id") from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @router.post("/api/routes/detect-anomalies")
    def detect_route_anomalies(
        item: DetectRouteAnomaliesRequest,
    ) -> DetectRouteAnomaliesResponse:
        try:
            return DetectRouteAnomaliesResponse.model_validate(
                flight_workbench.detect_route_anomalies(
                    item.route_ids,
                    query=item.q,
                    movement=item.movement,
                    stand_ref=item.stand_ref,
                    runway_ref=item.runway_ref,
                    status=item.status,
                    all_graphs=item.all_graphs,
                )
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/api/routes/batch-review")
    def batch_update_route_review(
        item: BatchUpdateRouteReviewRequest,
    ) -> BatchUpdateRouteReviewResponse:
        try:
            return BatchUpdateRouteReviewResponse.model_validate(
                flight_workbench.batch_update_route_review(
                    item.route_ids,
                    item.status,
                    note=item.note,
                )
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @router.post("/api/routes/import-matches")
    def import_matched_routes(
        item: ImportMatchesToRouteLibraryRequest,
    ) -> ImportRoutesSummaryResponse:
        try:
            return ImportRoutesSummaryResponse.model_validate(
                flight_workbench.import_matched_routes(
                    item.flight_keys,
                    replace_candidates=item.replace_candidates,
                )
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    return router
