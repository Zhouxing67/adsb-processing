"""HTTP setup shared by the two mutually exclusive applications."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .errors import (
    ERROR_RESPONSES,
    ApiErrorCode,
    CataloguePageOutOfRange,
    ErrorResponse,
    error_detail,
    normalize_error_detail,
)

type Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_http_app(*, lifespan: Lifespan | None = None) -> FastAPI:
    app = FastAPI(title="Airport Workbench", lifespan=lifespan, responses=ERROR_RESPONSES)

    @app.exception_handler(CataloguePageOutOfRange)
    async def page_out_of_range_handler(
        _request: Request, error: CataloguePageOutOfRange
    ) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=ErrorResponse(
                detail=error_detail(
                    ApiErrorCode.PAGE_OUT_OF_RANGE,
                    str(error),
                    {"total_pages": error.total_pages},
                )
            ).model_dump(mode="json"),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, error: StarletteHTTPException) -> JSONResponse:
        detail = error.detail
        return JSONResponse(
            status_code=error.status_code,
            content=ErrorResponse(
                detail=normalize_error_detail(error.status_code, detail)
            ).model_dump(mode="json"),
            headers=error.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=ErrorResponse(
                detail=error_detail(
                    ApiErrorCode.VALIDATION_ERROR,
                    "请求参数验证失败",
                    {
                        "errors": [
                            {
                                str(key): list(value) if key == "loc" else value
                                for key, value in item.items()
                                if key not in {"ctx", "input", "url"}
                            }
                            for item in error.errors()
                        ]
                    },
                )
            ).model_dump(mode="json"),
        )

    return app
