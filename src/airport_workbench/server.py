"""Airport workbench process and browser launcher."""

from __future__ import annotations

import socket
import time
import webbrowser

import uvicorn
from fastapi import FastAPI


def _browser_host(host: str) -> str:
    if host in {"0.0.0.0", ""}:
        return "127.0.0.1"
    if host == "::":
        return "[::1]"
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


class _WorkbenchServer(uvicorn.Server):
    """Open the browser once, only after Uvicorn has bound the socket and started lifespan."""

    def __init__(self, config: uvicorn.Config, *, browser_url: str | None) -> None:
        super().__init__(config)
        self._browser_url = browser_url
        self._browser_opened = False

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and self._browser_url and not self._browser_opened:
            self._browser_opened = True
            webbrowser.open(self._browser_url)


def serve_app(app: FastAPI, *, host: str, port: int, open_browser: bool) -> None:
    browser_url = (
        f"http://{_browser_host(host)}:{port}/?session={time.time_ns()}" if open_browser else None
    )
    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = _WorkbenchServer(config, browser_url=browser_url)
    app.state.server = server
    try:
        server.run()
    except SystemExit as error:
        if error.code not in (None, 0):
            raise OSError(
                f"工作台服务启动失败：无法监听 {host}:{port}（端口可能已被占用或地址不可绑定）"
            ) from error
    if not server.started:
        raise OSError(
            f"工作台服务启动失败：无法监听 {host}:{port}（端口可能已被占用或地址不可绑定）"
        )
