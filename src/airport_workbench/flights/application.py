"""Application assembly for a fixed-graph flight workbench."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool

from airport_surface import DEFAULT_GRAPH_PATH, AirportGraph
from flight.database import FlightDatabase
from path_map import MatchConfig

from ..frontend import mount_frontend
from ..routes.issues_router import build_match_issues_router
from ..routes.router import build_route_library_router
from ..shared.http import create_http_app
from ..shared.workbench_schemas import WorkbenchStateResponse
from .router import build_flights_router
from .state import flight_state
from .workbench import FlightWorkbench


def create_flight_app(
    airport_graph: AirportGraph,
    save_path: Path = DEFAULT_GRAPH_PATH,
    *,
    flight_database: FlightDatabase,
    match_config: MatchConfig | None = None,
    input_time_semantics: str = "UTC",
    display_timezone: str = "UTC",
    match_workers: int | None = None,
    match_output_dir: Path | None = None,
) -> FastAPI:
    # The caller owns the database; this application owns its workbench and matching tasks.
    workbench = FlightWorkbench(
        airport_graph.copy(),
        flight_database,
        match_config=match_config,
        input_time_semantics=input_time_semantics,
        display_timezone=display_timezone,
        match_workers=match_workers,
        match_output_dir=match_output_dir,
    )
    if workbench.dataset_total_flights == 0:
        workbench.close()
        raise ValueError("数据库中没有可用的航班")
    snapshot = flight_state(
        workbench.airport_graph,
        save_path,
        graph_id=workbench.match_tasks.graph_id,
        flight_count=workbench.dataset_total_flights,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            await run_in_threadpool(workbench.close)

    app = create_http_app(lifespan=lifespan)

    @app.get("/api/state")
    def state() -> WorkbenchStateResponse:
        return snapshot

    app.include_router(build_flights_router(workbench))
    app.include_router(build_route_library_router(workbench.routes_service))
    app.include_router(build_match_issues_router(workbench.issues_service))
    mount_frontend(app)
    return app
