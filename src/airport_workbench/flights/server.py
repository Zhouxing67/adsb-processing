"""Launch the fixed-graph flight workflow without loading the editor."""

from __future__ import annotations

from pathlib import Path as FilePath

from airport_surface import DEFAULT_GRAPH_PATH, AirportGraph
from flight.database import FlightDatabase
from path_map import MatchConfig

from ..server import serve_app
from .application import create_flight_app


def open_flight_workbench(
    airport_graph: AirportGraph,
    *,
    flight_database: FlightDatabase,
    save_path: str | FilePath = DEFAULT_GRAPH_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    match_config: MatchConfig | None = None,
    input_time_semantics: str = "UTC",
    display_timezone: str = "UTC",
    match_workers: int | None = None,
    match_output_dir: FilePath | None = None,
) -> None:
    app = create_flight_app(
        airport_graph,
        FilePath(save_path),
        flight_database=flight_database,
        match_config=match_config,
        input_time_semantics=input_time_semantics,
        display_timezone=display_timezone,
        match_workers=match_workers,
        match_output_dir=match_output_dir,
    )
    serve_app(app, host=host, port=port, open_browser=open_browser)
