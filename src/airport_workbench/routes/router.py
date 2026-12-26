"""HTTP routes for the PostgreSQL route library."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from ..shared.errors import CataloguePageOutOfRange
from .schemas import (
    BatchUpdateRouteReviewRequest,
    BatchUpdateRouteReviewResponse,
    ClearGraphRoutesRequest,
    ClearGraphRoutesResponse,
    CompactRouteBatchRequest,
    CompactRouteBatchResponse,
    DetectRouteAnomaliesRequest,
    DetectRouteAnomaliesResponse,
    ImportMatchesToRouteLibraryRequest,
    ImportRoutesSummaryResponse,
    PathPartsResponse,
    RouteCoverageResponse,
    RouteGeometryResponse,
    RouteItemResponse,
    RouteListRequest,
    RouteListResponse,
    RouteSelectionRequest,
    RouteSelectionResponse,
    StemCatalogue,
    UpdateRouteReviewRequest,
)
from .service import RouteLibraryService


def build_route_library_router(routes_service: RouteLibraryService) -> APIRouter:
    router = APIRouter()

    @router.post("/api/routes/clear")
    def clear_graph_routes(item: ClearGraphRoutesRequest) -> ClearGraphRoutesResponse:
        try:
            return ClearGraphRoutesResponse.model_validate(
                routes_service.clear_graph_routes(item.graph_id)
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    @router.get("/api/routes")
    def routes_list(
        filters: Annotated[RouteListRequest, Query()],
    ) -> RouteListResponse:
        try:
            value = routes_service.list_routes(
                query=filters.q,
                movement=filters.movement,
                stand_refs=filters.stand_refs or None,
                runway_refs=filters.runway_refs or None,
                runway_interface_nodes=filters.runway_interface_nodes,
                status=filters.status,
                anomaly_status=filters.anomaly_status,
                sort_by=filters.sort_by,
                sort_dir=filters.sort_dir,
                page=filters.page,
                page_size=filters.page_size,
            )
            return RouteListResponse.model_validate(value)
        except CataloguePageOutOfRange:
            raise  # handled by the app-level exception handler
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/route-selection")
    def route_selection(
        filters: Annotated[RouteSelectionRequest, Query()],
    ) -> RouteSelectionResponse:
        try:
            value = routes_service.filtered_route_ids(
                query=filters.q,
                movement=filters.movement,
                stand_refs=filters.stand_refs or None,
                runway_refs=filters.runway_refs or None,
                runway_interface_nodes=filters.runway_interface_nodes,
                status=filters.status,
                anomaly_status=filters.anomaly_status,
            )
            return RouteSelectionResponse.model_validate(value)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/api/routes/stems")
    def route_stems() -> StemCatalogue:
        return StemCatalogue.model_validate(routes_service.stems())

    @router.get("/api/routes/coverage")
    def route_coverage() -> RouteCoverageResponse:
        return RouteCoverageResponse.model_validate(routes_service.coverage())

    @router.post("/api/routes/compact-batch", response_model=CompactRouteBatchResponse)
    def route_geometries_compact_batch(
        item: CompactRouteBatchRequest,
    ) -> JSONResponse:
        return JSONResponse(content=routes_service.compact_geometries_batch(item.route_ids))

    @router.get("/api/path-parts")
    def path_parts(route_id: str | None = None, flight_key: str | None = None) -> PathPartsResponse:
        if bool(route_id)==bool(flight_key):
            raise HTTPException(400,"请选择一条路径或一个航班")
        try:
            return PathPartsResponse.model_validate(routes_service.path_parts(route_id,flight_key))
        except ValueError as error:
            raise HTTPException(400,str(error)) from error

    @router.get("/api/routes/{route_id}/geometry")
    def route_geometry(route_id: str) -> RouteGeometryResponse:
        try:
            return RouteGeometryResponse.model_validate(routes_service.geometry(route_id))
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
                routes_service.update_review(
                    route_id, item.status, note=item.note, clear_note=item.clear_note
                )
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
                routes_service.detect_anomalies(item.route_ids)
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.post("/api/routes/batch-review")
    def batch_update_route_review(
        item: BatchUpdateRouteReviewRequest,
    ) -> BatchUpdateRouteReviewResponse:
        try:
            return BatchUpdateRouteReviewResponse.model_validate(
                routes_service.batch_update_review(
                    item.route_ids,
                    item.status,
                    note=item.note,
                    clear_note=item.clear_note,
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
                routes_service.import_matched_routes(item.flight_keys)
            )
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, str(error)) from error

    return router
