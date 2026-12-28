"""Tests for the unified Typer `adsb` CLI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.exc import SQLAlchemyError
from typer.testing import CliRunner

from cli import app
from cli import graph as graph_cli
from cli import match as match_cli
from cli import routes as routes_cli
from cli import workbench as workbench_cli

runner = CliRunner()


def test_cli_settings_use_local_toml(tmp_path, monkeypatch):
    from cli.settings import load_settings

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
    for name in ("workbench", "match", "graph", "routes", "doctor", "backup"):
        assert name in result.output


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
    assert "import" in runner.invoke(app, ["routes", "--help"]).output
    assert "clear" in runner.invoke(app, ["routes", "--help"]).output


@pytest.mark.parametrize(
    ("flags", "answer", "count", "deleted", "exit_code"),
    [([], "y\n", 3, True, 0), ([], "n\n", 3, False, 1),
     ([], "\n", 3, False, 1), ([], "", 3, False, 1),
     (["--yes"], "", 3, True, 0), (["-y"], "", 3, True, 0),
     ([], "", 0, False, 0)],
)
def test_routes_clear_requires_confirmation_and_closes_database(
    tmp_path, monkeypatch, flags, answer, count, deleted, exit_code,
):
    graph_file = tmp_path / "graph.json"
    graph_file.write_text("{}", encoding="utf-8")
    calls = []

    class FakeDatabase:
        database_error = SQLAlchemyError
        postgres = "pg-conn"

        def close(self):
            calls.append("closed")

    class FakeRepository:
        def __init__(self, connection):
            assert connection == "pg-conn"

        def count_graph(self, identity):
            assert identity == "sha256:target"
            return count

        def clear_graph(self, identity):
            calls.append(("clear", identity))
            return 2  # Report actual deletion count, not the earlier preview.

    monkeypatch.setattr(routes_cli, "load_settings", lambda: SimpleNamespace(database="config"))
    monkeypatch.setattr(routes_cli, "load_graph", lambda path: ("graph", path))
    monkeypatch.setattr(routes_cli, "graph_id", lambda graph: "sha256:target")
    monkeypatch.setattr(routes_cli, "open_flight_database", lambda config: FakeDatabase())
    monkeypatch.setattr(routes_cli, "RouteLibraryRepository", FakeRepository)
    result = runner.invoke(
        app, ["routes", "clear", "--graph", str(graph_file), *flags], input=answer,
    )
    assert result.exit_code == exit_code, result.output
    assert f"Graph sha256:target: {count} routes." in result.output
    assert (("clear", "sha256:target") in calls) is deleted
    assert calls[-1] == "closed"
    if deleted:
        assert "deleted=2" in result.output


def test_routes_clear_requires_explicit_existing_graph(tmp_path):
    assert runner.invoke(app, ["routes", "clear", "--yes"]).exit_code == 2
    result = runner.invoke(
        app, ["routes", "clear", "--graph", str(tmp_path / "missing.json"), "--yes"],
    )
    assert result.exit_code == 2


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
    monkeypatch.setattr("cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr(graph_cli, "load_graph", lambda path: ("loaded", path))
    monkeypatch.setattr("db.PostgresConnection", FakeConnection)
    monkeypatch.setattr("route_library.AirportOdRepository", FakeRepo)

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


def test_routes_import_dispatches_append_flag(tmp_path: Path, monkeypatch):
    recorded: dict[str, Any] = {}
    graph_file = tmp_path / "graph.json"

    class FakeDatabase:
        database_error = RuntimeError
        postgres = "pg-conn"
        match_results = "match-results-repo"

        def close(self) -> None:
            recorded["closed"] = True

    settings = SimpleNamespace(
        graph_path=graph_file,
        database=SimpleNamespace(dsn="postgresql://test"),
    )
    monkeypatch.setattr(routes_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(routes_cli, "load_graph", lambda path: ("graph", path))
    monkeypatch.setattr(routes_cli, "graph_id", lambda _graph: "sha256:abc")
    monkeypatch.setattr(
        routes_cli,
        "open_flight_database",
        lambda db: recorded.update(dsn=db.dsn) or FakeDatabase(),
    )
    monkeypatch.setattr(routes_cli, "RouteLibraryRepository", lambda conn: ("repo", conn))

    def fake_import(airport_graph, match_results, repo, *, graph_identity, replace_candidates):
        recorded["graph"] = airport_graph
        recorded["match_results"] = match_results
        recorded["graph_identity"] = graph_identity
        recorded["replace_candidates"] = replace_candidates
        return SimpleNamespace(
            graph_id="sha256:abc",
            total_match_rows=10,
            matched_rows=8,
            skipped_missing_od=1,
            skipped_invalid_path=0,
            unique_routes=4,
            deleted_candidates=0,
            inserted_routes=4,
            existing_routes=0,
        )

    monkeypatch.setattr(routes_cli, "import_routes_from_match_results", fake_import)
    monkeypatch.setattr(
        routes_cli.faulthandler, "enable", lambda: recorded.update(faulthandler=True)
    )

    result = runner.invoke(app, ["routes", "import", "--graph", str(graph_file), "--append"])
    assert result.exit_code == 0
    assert recorded["graph"] == ("graph", graph_file)
    assert recorded["match_results"] == "match-results-repo"
    assert recorded["graph_identity"] == "sha256:abc"
    assert recorded["replace_candidates"] is False
    assert recorded["closed"] is True
    assert recorded["faulthandler"] is True
    assert "Loading graph:" in result.output
    assert "Importing persisted match results for graph sha256:abc" in result.output
    assert "skipped_invalid_path=0" in result.output
    assert "Imported route library for graph sha256:abc" in result.output


def test_routes_import_exits_without_wiping_candidates_when_no_match_results(
    tmp_path: Path, monkeypatch
):
    called: list[str] = []
    graph_file = tmp_path / "graph.json"

    class EmptyMatchResults:
        def iter_route_import(self, _gid: str, flight_keys):
            yield 0, None

    class FakeRouteRepo:
        def replace_candidates(self, *_args, **_kwargs):
            called.append("wiped")
            return 0, 0, 0

    class FakeDatabase:
        database_error = RuntimeError
        postgres = "pg-conn"
        match_results = EmptyMatchResults()

        def close(self) -> None:
            called.append("closed")

    settings = SimpleNamespace(
        graph_path=graph_file,
        database=SimpleNamespace(dsn="postgresql://test"),
    )
    monkeypatch.setattr(routes_cli, "load_settings", lambda: settings)
    monkeypatch.setattr(routes_cli, "load_graph", lambda _path: "graph")
    monkeypatch.setattr(routes_cli, "graph_id", lambda _graph: "sha256:empty")
    monkeypatch.setattr(routes_cli, "open_flight_database", lambda _db: FakeDatabase())
    monkeypatch.setattr(routes_cli, "RouteLibraryRepository", lambda _conn: FakeRouteRepo())
    monkeypatch.setattr(routes_cli.faulthandler, "enable", lambda: None)

    result = runner.invoke(app, ["routes", "import", "--graph", str(graph_file)])
    assert result.exit_code == 2
    assert "wiped" not in called
    assert "closed" in called


@pytest.mark.parametrize(
    "typo,expected",
    [("workbenc", "workbench"), ("grap", "graph"), ("matc", "match"), ("route", "routes")],
)
def test_root_command_typos_keep_suggestions(typo: str, expected: str) -> None:
    result = runner.invoke(app, [typo])
    assert result.exit_code == 2
    assert f"Did you mean '{expected}'?" in result.output
