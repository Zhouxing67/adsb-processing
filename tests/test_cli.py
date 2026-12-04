"""Tests for the unified Typer `adsb` CLI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from typer.testing import CliRunner

from cli import app
from cli import match as match_cli
from cli import routes as routes_cli
from cli import surface as surface_cli

runner = CliRunner()


def test_root_help_lists_all_subcommands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for name in ("surface", "match", "routes"):
        assert name in result.output


def test_subcommand_help_pages():
    assert "build" in runner.invoke(app, ["surface", "--help"]).output
    assert "edit" in runner.invoke(app, ["surface", "--help"]).output
    assert "export-od" in runner.invoke(app, ["surface", "--help"]).output
    assert "batch" in runner.invoke(app, ["match", "--help"]).output
    assert "workbench" in runner.invoke(app, ["match", "--help"]).output
    assert "import" in runner.invoke(app, ["routes", "--help"]).output


def test_surface_edit_rejects_existing_output_without_force(tmp_path: Path):
    graph_file = tmp_path / "raw.json"
    out_file = tmp_path / "final.json"
    graph_file.write_text("{}", encoding="utf-8")
    out_file.write_text("{}", encoding="utf-8")

    result = runner.invoke(
        app,
        ["surface", "edit", "--graph", str(graph_file), "--output", str(out_file)],
    )
    assert result.exit_code == 1
    assert "Output already exists" in result.output


def test_surface_edit_dispatches_to_open_workbench(tmp_path: Path, monkeypatch):
    graph_file = tmp_path / "zbaa_final.json"
    graph_file.write_text("{}", encoding="utf-8")
    recorded: dict[str, Any] = {}

    monkeypatch.setattr(surface_cli, "load_graph", lambda path: ("graph", path))

    import airport_workbench

    def fake_open_workbench(graph, **kwargs):
        recorded["graph"] = graph
        recorded.update(kwargs)

    monkeypatch.setattr(airport_workbench, "open_workbench", fake_open_workbench)

    result = runner.invoke(
        app,
        ["surface", "edit", "--graph", str(graph_file), "--port", "9999", "--no-browser"],
    )
    assert result.exit_code == 0
    assert recorded["graph"] == ("graph", graph_file.resolve())
    assert recorded["save_path"] == graph_file.resolve()
    assert recorded["port"] == 9999
    assert recorded["open_browser"] is False


def test_surface_export_od_dispatches_to_repository(tmp_path: Path, monkeypatch):
    graph_file = tmp_path / "zbaa_final.json"
    graph_file.write_text("{}", encoding="utf-8")
    closed: list[bool] = []
    recorded: dict[str, Any] = {}

    class FakeConnection:
        database_error = RuntimeError

        def __init__(self, dsn: str, *, read_only: bool) -> None:
            recorded["dsn"] = dsn
            recorded["read_only"] = read_only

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
    monkeypatch.setattr(surface_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(surface_cli, "load_graph", lambda path: ("loaded", path))
    monkeypatch.setattr(surface_cli, "PostgresConnection", FakeConnection)
    monkeypatch.setattr(surface_cli, "AirportOdRepository", FakeRepo)

    result = runner.invoke(app, ["surface", "export-od", "--append"])
    assert result.exit_code == 0
    assert recorded["dsn"] == "postgresql://test"
    assert recorded["read_only"] is False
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
            self, graph_path, datasets, output_dir, *, match_config, limit, workers=None
        ) -> None:
            recorded.update(
                graph_path=graph_path,
                datasets=datasets,
                output_dir=output_dir,
                match_config=match_config,
                limit=limit,
                workers=workers,
            )

        def run(self) -> None:
            recorded["ran"] = True

    settings = SimpleNamespace(
        graph_path=tmp_path / "graph.json",
        database=SimpleNamespace(dsn="postgresql://test"),
        batch=SimpleNamespace(output_dir=tmp_path / "default_out", limit=50, workers=None),
        matching=SimpleNamespace(),
    )
    monkeypatch.setattr(match_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(match_cli, "open_flight_database", lambda db, read_only: FakeDatabase())
    monkeypatch.setattr(match_cli, "BatchMatchingRunner", FakeRunner)

    override_out = tmp_path / "custom_out"
    result = runner.invoke(
        app,
        ["match", "batch", "--limit", "5", "--output-dir", str(override_out), "--workers", "4"],
    )
    assert result.exit_code == 0
    assert recorded["ran"] is True
    assert recorded["limit"] == 5
    assert recorded["output_dir"] == override_out
    assert recorded["workers"] == 4
    assert closed == [True]


def test_routes_import_dispatches_append_flag(tmp_path: Path, monkeypatch):
    recorded: dict[str, Any] = {}

    class FakeConnection:
        database_error = RuntimeError

        def __init__(self, dsn: str, *, read_only: bool = False) -> None:
            recorded["dsn"] = dsn
            recorded["read_only"] = read_only

        def close(self) -> None:
            recorded["closed"] = True

    settings = SimpleNamespace(database=SimpleNamespace(dsn="postgresql://test"))
    monkeypatch.setattr(routes_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(routes_cli, "PostgresConnection", FakeConnection)
    monkeypatch.setattr(routes_cli, "RouteLibraryRepository", lambda conn: ("repo", conn))

    def fake_import(run_dir, repo, *, replace_candidates):
        recorded["run_dir"] = run_dir
        recorded["replace_candidates"] = replace_candidates
        return SimpleNamespace(
            graph_id="sha256:abc",
            total_match_rows=10,
            matched_rows=8,
            skipped_missing_od=1,
            unique_routes=4,
            deleted_candidates=0,
            inserted_routes=4,
            existing_routes=0,
        )

    monkeypatch.setattr(routes_cli, "import_batch_run", fake_import)

    result = runner.invoke(app, ["routes", "import", str(tmp_path), "--append"])
    assert result.exit_code == 0
    assert recorded["run_dir"] == tmp_path
    assert recorded["replace_candidates"] is False
    assert recorded["closed"] is True
    assert "Imported route library for graph sha256:abc" in result.output
