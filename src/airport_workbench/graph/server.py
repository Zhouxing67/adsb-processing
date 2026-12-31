"""Launch the graph-editing workflow without loading flight services."""

from __future__ import annotations

import threading
from pathlib import Path as FilePath

from adsb_processing.airport_surface import DEFAULT_GRAPH_PATH, AirportGraph

from ..server import serve_app
from .application import create_graph_app
from .editor import EditorSession


def open_graph_workbench(
    airport_graph: AirportGraph,
    *,
    save_path: str | FilePath = DEFAULT_GRAPH_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> AirportGraph:
    session = EditorSession(airport_graph)

    def finish() -> None:
        threading.Timer(0.2, setattr, args=(app.state.server, "should_exit", True)).start()

    app = create_graph_app(session, FilePath(save_path), on_finish=finish)
    serve_app(app, host=host, port=port, open_browser=open_browser)
    return session.airport_graph
