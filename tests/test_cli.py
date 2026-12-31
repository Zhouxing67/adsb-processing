"""Tests for the unified Typer `adsb` CLI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from adsb_cli import app
from adsb_cli import graph as graph_cli
from adsb_cli import match as match_cli
from adsb_cli import workbench as workbench_cli

runner = CliRunner()


def test_cli_settings_use_local_toml(tmp_path, monkeypatch):
    from adsb_cli.settings import load_settings

    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="Missing config.local.toml"):
        load_settings()
    (tmp_path / "config.local.toml").write_text(
        """graph_path = "airport.json"
[database]
dsn = " test "
[batch]
workers = 2
[workbench]
port = 8080""",
        encoding="utf-8",
    )
    settings = load_settings()
    assert settings.graph_path == Path("airport.json")
    assert settings.database.dsn == "test"
    assert settings.batch.workers == 2
    assert settings.workbench.port == 8080


def test_root_help_lists_all_subcommands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for name in ("workbench", "match", "graph", "surface", "doctor", "backup"):
        assert name in result.output
    assert "routes" not in result.output


def test_subcommand_help_pages():
    workbench_help = runner.invoke(app, ["workbench", "--help"]).output
    assert "edit" in workbench_help
    assert "--no-browser" in workbench_help
    graph_help = runner.invoke(app, ["graph", "--help"]).output
    assert "build" in graph_help
    assert "export-od" in graph_help
    assert "import-aprons" in graph_help
    assert "edit" not in graph_help
    match_help = runner.invoke(app, ["match", "--help"]).output
    assert "--limit" in match_help
    assert "--resume" in match_help


def test_workbench_edit_rejects_existing_output_without_force(tmp_path: Path):
    graph_file = tmp_path / "raw.json"
    out_file = tmp_path / "final.json"
    graph_file.write_text("{}", encoding="utf-8")
    out_file.write_text("{}", encoding="utf-8")

    result = runner.invoke(
        app,
        ["workbench", "edit", "--graph", str(graph_file), "--output", str(out_file)],
    )
    assert result.exit_code == 1
    assert "Output already exists" in result.output


def test_workbench_edit_dispatches_to_open_graph_workbench(tmp_path: Path, monkeypatch):
    graph_file = tmp_path / "zbaa_final.json"
    graph_file.write_text("{}", encoding="utf-8")
    recorded: dict[str, Any] = {}

    monkeypatch.setattr(workbench_cli, "load_graph", lambda path: ("graph", path))

    import airport_workbench.graph.server as graph_server

    def fake_open_graph_workbench(graph, **kwargs):
        recorded["graph"] = graph
        recorded.update(kwargs)

    monkeypatch.setattr(graph_server, "open_graph_workbench", fake_open_graph_workbench)

    result = runner.invoke(
        app,
        ["workbench", "edit", "--graph", str(graph_file), "--port", "9999", "--no-browser"],
    )
    assert result.exit_code == 0
    assert recorded["graph"] == ("graph", graph_file.resolve())
    assert recorded["save_path"] == graph_file.resolve()
    assert recorded["port"] == 9999
    assert recorded["open_browser"] is False


def test_graph_export_od_dispatches_to_repository(tmp_path: Path, monkeypatch):
    graph_file = tmp_path / "zbaa_final.json"
    graph_file.write_text("{}", encoding="utf-8")
    closed: list[bool] = []
    recorded: dict[str, Any] = {}

    class FakeConnection:
        database_error = RuntimeError

        def __init__(self, dsn: str) -> None:
            recorded["dsn"] = dsn

        def close(self) -> None:
            closed.append(True)

    class FakeRepo:
        def __init__(self, connection: Any) -> None:
            recorded["connection"] = connection

        def sync_graph(self, graph: Any, *, replace: bool) -> Any:
            recorded["graph"] = graph
            recorded["replace"] = replace
            return SimpleNamespace(
                stands=351,
                runways=6,
                total=357,
                inserted=357,
                existing=0,
                deleted=0,
            )

    settings = SimpleNamespace(
        graph_path=graph_file,
        database=SimpleNamespace(dsn="postgresql://test"),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr(graph_cli, "load_graph", lambda path: ("loaded", path))
    monkeypatch.setattr("adsb_processing.db.PostgresConnection", FakeConnection)
    monkeypatch.setattr("adsb_processing.route_library.AirportOdRepository", FakeRepo)

    result = runner.invoke(app, ["graph", "export-od", "--append"])
    assert result.exit_code == 0
    assert recorded["dsn"] == "postgresql://test"
    assert recorded["graph"] == ("loaded", graph_file.resolve())
    assert recorded["replace"] is False
    assert "stands=351 runways=6 total=357" in result.output
    assert closed == [True]


def test_match_batch_dispatches_with_overrides(tmp_path: Path, monkeypatch):
    closed = []
    recorded: dict[str, Any] = {}

    class FakeDatabase:
        database_error = RuntimeError

        def close(self) -> None:
            closed.append(True)

    class FakeRunner:
        def __init__(
            self,
            graph_path,
            datasets,
            output_dir,
            *,
            match_config,
            limit,
            workers=None,
            progress_interval=100,
            resume=False,
        ) -> None:
            recorded.update(
                graph_path=graph_path,
                datasets=datasets,
                output_dir=output_dir,
                match_config=match_config,
                limit=limit,
                workers=workers,
                progress_interval=progress_interval,
                resume=resume,
            )

        def run(self) -> None:
            recorded["ran"] = True

    settings = SimpleNamespace(
        graph_path=tmp_path / "graph.json",
        database=SimpleNamespace(dsn="postgresql://test"),
        batch=SimpleNamespace(
            output_dir=tmp_path / "default_out", limit=50, workers=None, progress_interval=100
        ),
        matching=SimpleNamespace(),
    )
    monkeypatch.setattr(match_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(match_cli, "open_flight_database", lambda db: FakeDatabase())
    monkeypatch.setattr(match_cli, "BatchMatchingRunner", FakeRunner)
    monkeypatch.setattr(match_cli.faulthandler, "enable", lambda: None)

    override_out = tmp_path / "custom_out"
    result = runner.invoke(
        app,
        ["match", "--limit", "5", "--output-dir", str(override_out), "--workers", "4"],
    )
    assert result.exit_code == 0
    assert recorded["ran"] is True
    assert recorded["limit"] == 5
    assert recorded["output_dir"] == override_out
    assert recorded["workers"] == 4
    assert closed == [True]


@pytest.mark.parametrize(
    "typo,expected",
    [("workbenc", "workbench"), ("grap", "graph"), ("matc", "match")],
)
def test_root_command_typos_keep_suggestions(typo: str, expected: str) -> None:
    result = runner.invoke(app, [typo])
    assert result.exit_code == 2
    assert f"Did you mean '{expected}'?" in result.output
