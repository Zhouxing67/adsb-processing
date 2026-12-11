"""Airport workbench process and browser launcher."""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn
from fastapi import FastAPI


def serve_app(app: FastAPI, *, host: str, port: int, open_browser: bool) -> None:
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="info"))
    app.state.server = server
    if open_browser:
        url = f"http://{host}:{port}/?session={time.time_ns()}"
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    server.run()
