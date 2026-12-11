"""Application assembly for graph editing only."""

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from airport_surface import DEFAULT_GRAPH_PATH

from ..frontend import mount_frontend
from ..shared.errors import ApiErrorCode, ErrorResponse, error_detail
from ..shared.http import create_http_app
from ..shared.workbench_schemas import WorkbenchStateResponse
from .editor import EditorSession, GraphObjectNotFound, RevisionConflict
from .router import build_graph_router
from .state import BrowserState


def create_graph_app(
    session: EditorSession,
    save_path: Path = DEFAULT_GRAPH_PATH,
    on_finish: Callable[[], None] | None = None,
) -> FastAPI:
    app = create_http_app()
    browser = BrowserState(session)

    @app.exception_handler(RevisionConflict)
    async def revision_conflict_handler(_request: Request, error: RevisionConflict) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content=ErrorResponse(
                detail=error_detail(
                    ApiErrorCode.REVISION_CONFLICT,
                    str(error),
                    {"current_revision": error.current_revision},
                )
            ).model_dump(mode="json"),
        )

    @app.exception_handler(GraphObjectNotFound)
    async def object_not_found_handler(
        _request: Request, error: GraphObjectNotFound
    ) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content=ErrorResponse(
                detail=error_detail(ApiErrorCode.OBJECT_NOT_FOUND, str(error))
            ).model_dump(mode="json"),
        )

    @app.get("/api/state")
    def state() -> WorkbenchStateResponse:
        value = browser.state(on_finish is not None, save_path)
        value["flight_mode"] = False
        value["capabilities"] = {"can_edit_graph": True, "has_flights": False, "can_match": False}
        return WorkbenchStateResponse.model_validate(value)

    app.include_router(build_graph_router(session, save_path, on_finish))
    mount_frontend(app)
    return app
