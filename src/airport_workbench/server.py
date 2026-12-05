"""Airport workbench process and browser launcher."""

from __future__ import annotations

import threading
import time
import webbrowser
from pathlib import Path as FilePath
from typing import Any

import uvicorn

from airport_surface import DEFAULT_GRAPH_PATH, AirportGraph
from flight.flight_repository import FlightDatabase

from .app import create_app
from .graph.editor import EditorSession


def open_workbench(
    airport_graph: AirportGraph,
    *,
    save_path: str | FilePath = DEFAULT_GRAPH_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    match_config: Any | None = None,
    input_time_semantics: str = "UTC",
    display_timezone: str = "UTC",
    flight_database: FlightDatabase | None = None,
    match_workers: int | None = None,
) -> AirportGraph:
    """Serve the workbench and block until it is stopped or finished."""
    session = EditorSession(airport_graph)
    server: uvicorn.Server

    def finish() -> None:
        threading.Timer(0.2, setattr, args=(server, "should_exit", True)).start()

    app = create_app(
        session,
        FilePath(save_path),
        on_finish=finish,
        match_config=match_config,
        input_time_semantics=input_time_semantics,
        display_timezone=display_timezone,
        flight_database=flight_database,
        match_workers=match_workers,
    )
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="info"))
    if open_browser:
        url = f"http://{host}:{port}/?session={time.time_ns()}"
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    server.run()
    return session.airport_graph
