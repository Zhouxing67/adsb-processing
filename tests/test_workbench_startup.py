"""Tests for workbench startup error handling, browser timing, and clean exit/restart."""

from __future__ import annotations

import socket
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from typer.testing import CliRunner

from adsb_cli import app as cli_app
from adsb_cli import workbench as workbench_cli
from airport_workbench import frontend as frontend_mod
from airport_workbench import server as server_mod

runner = CliRunner()


def test_serve_app_opens_browser_only_after_started_and_allows_clean_restart(monkeypatch) -> None:
    opened_urls: list[str] = []
    started_at_open: list[bool] = []
    lifecycle_events: list[str] = []

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    def run_once(*, open_browser: bool) -> None:
        @asynccontextmanager
        async def lifespan(app: FastAPI):
            lifecycle_events.append("startup")
            try:
                yield
            finally:
                lifecycle_events.append("shutdown")

        app = FastAPI(lifespan=lifespan)

        def fake_open(url: str) -> bool:
            opened_urls.append(url)
            started_at_open.append(bool(app.state.server.started))
            app.state.server.should_exit = True
            return True

        monkeypatch.setattr(server_mod.webbrowser, "open", fake_open)
        if not open_browser:
            def stop_soon() -> None:
                while not getattr(app.state, "server", None) or not app.state.server.started:
                    pass
                app.state.server.should_exit = True

            threading.Thread(target=stop_soon, daemon=True).start()

        server_mod.serve_app(app, host="127.0.0.1", port=port, open_browser=open_browser)

    # First run: open_browser=True opens once AFTER server.started is True, then exits cleanly
    run_once(open_browser=True)
    assert len(opened_urls) == 1
    assert opened_urls[0].startswith(f"http://127.0.0.1:{port}/?session=")
    assert started_at_open == [True]
    assert lifecycle_events == ["startup", "shutdown"]

    # Second run on the exact same port: open_browser=False never opens browser and reuses port
    run_once(open_browser=False)
    assert len(opened_urls) == 1
    assert lifecycle_events == ["startup", "shutdown", "startup", "shutdown"]


def test_serve_app_never_opens_browser_when_port_is_occupied(monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(server_mod.webbrowser, "open", lambda url: opened.append(url) or True)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        port = occupied.getsockname()[1]

        app = FastAPI()
        with pytest.raises(OSError, match="无法监听"):
            server_mod.serve_app(app, host="127.0.0.1", port=port, open_browser=True)

    assert opened == []


def test_match_workbench_respects_no_browser_and_config_open_browser(
    tmp_path: Path, monkeypatch,
) -> None:
    graph_file = tmp_path / "zbaa.json"
    graph_file.write_text("{}", encoding="utf-8")
    recorded: list[bool] = []
    closed: list[bool] = []

    class FakeDb:
        database_error = RuntimeError

        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(frontend_mod, "validate_frontend_dist", lambda: (True, "web_dist"))
    monkeypatch.setattr(workbench_cli, "load_graph", lambda _path: "graph")
    monkeypatch.setattr(
        "adsb_processing.flight.database.open_flight_database", lambda _db: FakeDb()
    )

    import airport_workbench.flights.server as flights_server

    def fake_open_wb(_graph: Any, **kwargs: Any) -> None:
        assert kwargs["match_output_dir"] == tmp_path / "reports"
        assert kwargs["match_workers"] == (2 if recorded else 3)
        recorded.append(kwargs["open_browser"])

    monkeypatch.setattr(flights_server, "open_flight_workbench", fake_open_wb)

    # open_browser = True in config, overridden by --no-browser
    settings_true = SimpleNamespace(
        graph_path=graph_file,
        database=SimpleNamespace(dsn="postgresql+psycopg://u:p@127.0.0.1:5432/adsb"),
        matching=SimpleNamespace(),
        batch=SimpleNamespace(output_dir=tmp_path / "reports", workers=3),
        workbench=SimpleNamespace(
            host="127.0.0.1",
            port=8765,
            open_browser=True,
            display_timezone="Asia/Shanghai",
            match_workers=None,
        ),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings_true)
    res1 = runner.invoke(cli_app, ["workbench", "--no-browser"])
    assert res1.exit_code == 0, res1.output
    assert recorded == [False]
    assert len(closed) == 1

    # open_browser = False in config without --no-browser
    settings_true.workbench.open_browser = False
    settings_true.workbench.match_workers = 2
    res2 = runner.invoke(cli_app, ["workbench"])
    assert res2.exit_code == 0, res2.output
    assert recorded == [False, False]
    assert len(closed) == 2


def test_match_workbench_fails_cleanly_on_missing_frontend_and_redacts_db_secret(
    tmp_path: Path, monkeypatch,
) -> None:
    graph_file = tmp_path / "zbaa.json"
    graph_file.write_text("{}", encoding="utf-8")
    secret = "MY 'DB' \"SECRET\" @123"
    settings = SimpleNamespace(
        graph_path=graph_file,
        database=SimpleNamespace(dsn=f"postgresql+psycopg://u:{secret}@127.0.0.1:5432/adsb"),
        matching=SimpleNamespace(),
        batch=SimpleNamespace(output_dir=tmp_path / "reports", workers=3),
        workbench=SimpleNamespace(
            host="127.0.0.1",
            port=8765,
            open_browser=True,
            display_timezone="Asia/Shanghai",
            match_workers=None,
        ),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)

    # 1. Missing frontend build
    monkeypatch.setattr(
        frontend_mod,
        "validate_frontend_dist",
        lambda: (False, "缺少前端入口文件：web_dist/index.html"),
    )
    res_fe = runner.invoke(cli_app, ["workbench"])
    assert res_fe.exit_code == 2
    assert "pnpm --dir frontend/workbench build" in res_fe.output

    # 2. Database error never leaks secret
    monkeypatch.setattr(frontend_mod, "validate_frontend_dist", lambda: (True, "web_dist"))
    monkeypatch.setattr(workbench_cli, "load_graph", lambda _path: "graph")

    class FakeDb:
        database_error = RuntimeError

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "adsb_processing.flight.database.open_flight_database", lambda _db: FakeDb()
    )

    import airport_workbench.flights.server as flights_server

    def raise_db_err(_graph: Any, **_kwargs: Any) -> None:
        raise RuntimeError(f"relation public.flights does not exist for postgresql://u:{secret}@h/db")

    monkeypatch.setattr(flights_server, "open_flight_workbench", raise_db_err)
    res_db = runner.invoke(cli_app, ["workbench"])
    assert res_db.exit_code == 2
    assert "create_core_tables.sql" in res_db.output
    assert secret not in res_db.output
