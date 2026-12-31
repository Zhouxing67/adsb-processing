"""Acceptance tests for `adsb surface` commands and real PostgreSQL side effects."""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import text
from typer.testing import CliRunner

from adsb_cli import app
from adsb_processing.airport_surface import graph_id
from adsb_processing.flight.recovery.store import Approval
from adsb_processing.flight.turnaround.stops import StopConfig
from adsb_processing.path_map import MatchConfig
from adsb_processing.path_map.decomposition import DecompositionConfig

runner = CliRunner()

LEAF_COMMANDS: tuple[list[str], ...] = (
    ["surface", "turnaround"],
    ["surface", "timing"],
    ["surface", "reference"],
    ["surface", "infer"],
    ["surface", "audit", "turnaround"],
    ["surface", "audit", "runway"],
    ["surface", "audit", "timing"],
    ["surface", "recover"],
    ["surface", "evaluate"],
    ["surface", "status"],
)


def _patch_runtime(
    monkeypatch: pytest.MonkeyPatch,
    *,
    graph: Any = None,
    graph_path: Path = Path("data/graphs/zbaa.json"),
    dsn: str = "postgresql://user:supersecret@localhost:5432/adsb",
    matching: MatchConfig | None = None,
) -> tuple[list[bool], list[str]]:
    closed: list[bool] = []
    dsns: list[str] = []

    class FakeConnection:
        def __init__(self, conn_dsn: str) -> None:
            dsns.append(conn_dsn)

        def close(self) -> None:
            closed.append(True)

    settings = SimpleNamespace(
        graph_path=graph_path,
        database=SimpleNamespace(dsn=dsn),
        matching=matching or MatchConfig(),
    )
    fake_graph = graph if graph is not None else SimpleNamespace(stand_apron_map=lambda: {})
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", lambda path: fake_graph)
    monkeypatch.setattr("adsb_processing.db.PostgresConnection", FakeConnection)
    return closed, dsns


def test_surface_help_tree_and_leaf_commands() -> None:
    root_res = runner.invoke(app, ["surface", "--help"])
    assert root_res.exit_code == 0, root_res.output
    expected_cmds = (
        "turnaround",
        "timing",
        "reference",
        "infer",
        "audit",
        "recover",
        "evaluate",
        "status",
    )
    for name in expected_cmds:
        assert name in root_res.output

    audit_res = runner.invoke(app, ["surface", "audit", "--help"])
    assert audit_res.exit_code == 0, audit_res.output
    for name in ("turnaround", "runway", "timing"):
        assert name in audit_res.output

    for cmd in LEAF_COMMANDS:
        res = runner.invoke(app, [*cmd, "--help"])
        assert res.exit_code == 0, (cmd, res.output)

    eval_help = runner.invoke(app, ["surface", "evaluate", "--help"]).output
    assert "phase-c3-holdout.json" in eval_help


@pytest.mark.parametrize(
    "cmd",
    [
        ["surface", "audit", "turnaround", "--airport", "北京首都", "--write"],
        ["surface", "audit", "runway", "--airport", "北京首都", "--write"],
        ["surface", "audit", "timing", "--write"],
        ["surface", "evaluate", "--write"],
        ["surface", "status", "--write"],
    ],
)
def test_readonly_commands_reject_write_flag(cmd: list[str]) -> None:
    res = runner.invoke(app, cmd)
    assert res.exit_code == 2
    assert "--write" in res.output


def test_turnaround_dispatch_preview_write_and_timings(monkeypatch: pytest.MonkeyPatch) -> None:
    closed, _ = _patch_runtime(monkeypatch)
    calls: dict[str, Any] = {}
    preview_obj = SimpleNamespace(
        events={1: "a", 2: "b"},
        screening=SimpleNamespace(pairs=["p1"]),
        shared={1: "s1"},
    )

    def fake_preview(db, graph, airport, *, stop_config):
        calls["preview"] = (airport, stop_config)
        logging.getLogger("adsb_processing.surface_enrichment.shared.performance").info(
            "turnaround.step 0.010s"
        )
        return preview_obj

    def fake_save(db, graph, preview):
        calls["saved"] = preview

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.turnaround.screening.preview_turnarounds", fake_preview
    )
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.turnaround.batch.save_screening", fake_save
    )

    res_preview = runner.invoke(app, ["surface", "turnaround", "--timings"])
    assert res_preview.exit_code == 0, res_preview.output
    assert json.loads(res_preview.stdout) == {"flights": 2, "pairs": 1, "shared": 1, "write": False}
    assert calls["preview"] == ("北京首都", StopConfig())
    assert "saved" not in calls

    res_write = runner.invoke(app, ["surface", "turnaround", "--airport", "上海虹桥", "--write"])
    assert res_write.exit_code == 0, res_write.output
    assert json.loads(res_write.stdout) == {"flights": 2, "pairs": 1, "shared": 1, "write": True}
    assert calls["preview"][0] == "上海虹桥"
    assert calls["saved"] is preview_obj
    assert closed == [True, True]


def test_timing_validation_dedup_and_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    # Parameter validation must fail before touching settings/DB
    monkeypatch.setattr(
        "adsb_cli.settings.load_settings",
        lambda: (_ for _ in ()).throw(AssertionError("should not load settings")),
    )
    assert runner.invoke(app, ["surface", "timing", "--screen-first"]).exit_code == 2
    assert (
        runner.invoke(
            app, ["surface", "timing", "--screen-first", "--write", "--flight-pk", "10"]
        ).exit_code
        == 2
    )
    assert runner.invoke(app, ["surface", "timing", "--trace"]).exit_code == 2

    closed, _ = _patch_runtime(monkeypatch)
    recorded: dict[str, Any] = {}

    def fake_batch(db, graph, airport, **kwargs):
        recorded["airport"] = airport
        recorded.update(kwargs)
        return {"written": 2}

    monkeypatch.setattr("adsb_processing.surface_enrichment.timing.batch.surface_batch", fake_batch)

    res = runner.invoke(
        app,
        [
            "surface",
            "timing",
            "--flight-pk",
            "7",
            "--flight-pk",
            "7",
            "--flight-pk",
            "9",
            "--models",
            "--include-fast",
            "--no-provider",
            "--trace",
        ],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["write"] is False
    assert payload["models"] is True
    assert payload["include_fast"] is True
    assert payload["provider"] is False
    assert payload["counts"] == {"written": 2}
    assert set(payload["traces"]) == {"7", "9"}
    assert recorded["airport"] == "北京首都"
    assert recorded["keys"] == {7, 9}
    assert recorded["screen_first"] is False
    assert recorded["half_widths"] == {
        "01": 30,
        "19": 30,
        "18L": 30,
        "36R": 30,
        "18R": 25,
        "36L": 25,
    }

    res_sf = runner.invoke(app, ["surface", "timing", "--screen-first", "--write"])
    assert res_sf.exit_code == 0, res_sf.output
    assert recorded["screen_first"] is True
    assert recorded["write"] is True
    assert recorded["keys"] is None
    assert recorded["provider"] is True
    assert closed == [True, True]


def test_reference_dispatch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    closed, _ = _patch_runtime(monkeypatch)
    csv_path = tmp_path / "aprons.csv"
    csv_path.write_text("stand_ref,apron_group\n101,A\n", encoding="utf-8")
    recorded: dict[str, Any] = {}

    def fake_build(db, graph, airport, *, config, write, stand_aprons):
        recorded.update(airport=airport, config=config, write=write, stand_aprons=stand_aprons)
        return {"airport": airport, "stems": 3}

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.reference.build.build_references", fake_build
    )

    res_default = runner.invoke(app, ["surface", "reference"])
    assert res_default.exit_code == 0, res_default.output
    assert json.loads(res_default.stdout) == {"airport": "北京首都", "stems": 3}
    assert recorded["config"] == DecompositionConfig(0.8, None)
    assert recorded["write"] is False
    assert recorded["stand_aprons"] is None

    res_custom = runner.invoke(
        app,
        [
            "surface",
            "reference",
            "--airport",
            "广州白云",
            "--stand-aprons",
            str(csv_path),
            "--ratio",
            "0.75",
            "--max-tail-edges",
            "4",
            "--write",
        ],
    )
    assert res_custom.exit_code == 0, res_custom.output
    assert recorded["airport"] == "广州白云"
    assert recorded["config"] == DecompositionConfig(0.75, 4)
    assert recorded["write"] is True
    assert recorded["stand_aprons"] == {"101": "A"}
    assert closed == [True, True]


def test_infer_apron_modes_and_mutual_exclusion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    csv_path = tmp_path / "aprons.csv"
    csv_path.write_text("stand_ref,apron_group\n101,A\n", encoding="utf-8")

    # Mutually exclusive options fail before loading settings
    monkeypatch.setattr(
        "adsb_cli.settings.load_settings",
        lambda: (_ for _ in ()).throw(AssertionError("should not load settings")),
    )
    conflict = runner.invoke(
        app, ["surface", "infer", "--stand-aprons", str(csv_path), "--no-stand-aprons"]
    )
    assert conflict.exit_code == 2

    recorded: list[tuple[dict[str, str] | None, bool, str]] = []

    def fake_infer(db, graph, airport, *, write, stand_aprons):
        recorded.append((stand_aprons, write, airport))
        return {
            "apron_mapping": {"stand_aprons": len(stand_aprons or {})},
            "totals": {"targets": 0},
        }

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.inference.batch.build_inferences", fake_infer
    )

    # 1) --no-stand-aprons -> {} and source None
    graph_with_aprons = SimpleNamespace(stand_apron_map=lambda: {"S1": "G1"})
    _patch_runtime(monkeypatch, graph=graph_with_aprons, graph_path=Path("g.json"))
    r1 = runner.invoke(app, ["surface", "infer", "--no-stand-aprons"])
    assert r1.exit_code == 0, r1.output
    assert recorded[-1] == ({}, False, "北京首都")
    assert json.loads(r1.stdout)["apron_mapping"]["source"] is None

    # 2) --stand-aprons PATH -> loaded dict and source str(path)
    r2 = runner.invoke(app, ["surface", "infer", "--stand-aprons", str(csv_path), "--write"])
    assert r2.exit_code == 0, r2.output
    assert recorded[-1] == ({"101": "A"}, True, "北京首都")
    assert json.loads(r2.stdout)["apron_mapping"]["source"] == str(csv_path)

    # 3) No flag + graph has stand_apron_map() -> None (distinct from {}) and source graph:...
    r3 = runner.invoke(app, ["surface", "infer"])
    assert r3.exit_code == 0, r3.output
    assert recorded[-1] == (None, False, "北京首都")
    assert json.loads(r3.stdout)["apron_mapping"]["source"] == "graph:g.json"

    # 4) No flag + empty graph map + PEK fallback CSV
    graph_empty = SimpleNamespace(stand_apron_map=lambda: {})
    _patch_runtime(monkeypatch, graph=graph_empty, graph_path=Path("g.json"))
    monkeypatch.setattr("adsb_processing.surface_enrichment.shared.aprons.ZBAA_MAPPING", csv_path)
    r4 = runner.invoke(app, ["surface", "infer"])
    assert r4.exit_code == 0, r4.output
    assert recorded[-1] == ({"101": "A"}, False, "北京首都")
    assert json.loads(r4.stdout)["apron_mapping"]["source"] == str(csv_path)

    # 5) No flag + empty graph map + non-PEK -> {} and source None
    r5 = runner.invoke(app, ["surface", "infer", "--airport", "其他机场"])
    assert r5.exit_code == 0, r5.output
    assert recorded[-1] == ({}, False, "其他机场")
    assert json.loads(r5.stdout)["apron_mapping"]["source"] is None


def test_audit_commands_dispatch_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    # Missing required --airport & invalid --review-list without --replay
    assert runner.invoke(app, ["surface", "audit", "turnaround"]).exit_code == 2
    assert (
        runner.invoke(
            app, ["surface", "audit", "turnaround", "--airport", "北京首都", "--review-list"]
        ).exit_code
        == 2
    )
    assert runner.invoke(app, ["surface", "audit", "runway"]).exit_code == 2

    closed, _ = _patch_runtime(monkeypatch)
    monkeypatch.setattr("adsb_processing.airport_surface.graph_id", lambda g: "gid-1")

    ta_calls: dict[str, Any] = {}

    def fake_audit_ta(db, graph, airport, match_config, *, clusters, replay, review_list):
        ta_calls.update(
            airport=airport, clusters=clusters, replay=replay, review_list=review_list
        )
        return {"graph_id": "gid-1", "pairs": 3}

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.turnaround.preview.audit_turnarounds", fake_audit_ta
    )
    res_ta = runner.invoke(
        app,
        [
            "surface",
            "audit",
            "turnaround",
            "--airport",
            "北京首都",
            "--clusters",
            "--replay",
            "--review-list",
        ],
    )
    assert res_ta.exit_code == 0, res_ta.output
    assert json.loads(res_ta.stdout) == {"graph_id": "gid-1", "pairs": 3}
    assert ta_calls == {
        "airport": "北京首都",
        "clusters": True,
        "replay": True,
        "review_list": True,
    }

    rw_calls: list[tuple[Any, int]] = []

    class FakeMatcher:
        def __init__(self, graph: Any, cfg: Any) -> None:
            self.graph = graph
            self.cfg = cfg

    monkeypatch.setattr("adsb_processing.path_map.Matcher", FakeMatcher)

    def fake_audit_rw(db, graph, airport, *, matcher, sample_size):
        rw_calls.append((matcher, sample_size))
        return {"arrival": {"ok": 1}}

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.recovery.runway.audit_runways", fake_audit_rw
    )
    res_rw0 = runner.invoke(app, ["surface", "audit", "runway", "--airport", "北京首都"])
    assert res_rw0.exit_code == 0, res_rw0.output
    assert json.loads(res_rw0.stdout) == {"graph": "gid-1", "counts": {"arrival": {"ok": 1}}}
    assert rw_calls[-1] == (None, 0)

    res_rw5 = runner.invoke(
        app, ["surface", "audit", "runway", "--airport", "北京首都", "--replay", "5"]
    )
    assert res_rw5.exit_code == 0, res_rw5.output
    assert isinstance(rw_calls[-1][0], FakeMatcher)
    assert rw_calls[-1][1] == 5

    tm_calls: dict[str, Any] = {}

    def fake_audit_tm(db, graph, airport, *, half_widths, stride):
        tm_calls.update(airport=airport, half_widths=half_widths, stride=stride)
        return {"checked": 10}

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.timing.audit.audit_times", fake_audit_tm
    )
    res_tm = runner.invoke(app, ["surface", "audit", "timing", "--stride", "4"])
    assert res_tm.exit_code == 0, res_tm.output
    assert json.loads(res_tm.stdout) == {
        "graph": "gid-1",
        "diagnostic_only": True,
        "stride": 4,
        "half_widths": {"01": 30, "19": 30, "18L": 30, "36R": 30, "18R": 25, "36L": 25},
        "counts": {"checked": 10},
    }
    assert tm_calls["airport"] == "北京首都"
    assert tm_calls["stride"] == 4
    assert closed == [True, True, True, True]


def test_recover_dispatch_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    # Invalid field / timestamp fail before settings
    monkeypatch.setattr(
        "adsb_cli.settings.load_settings",
        lambda: (_ for _ in ()).throw(AssertionError("should not load settings")),
    )
    base = [
        "surface",
        "recover",
        "--flight-pk",
        "42",
        "--graph-id",
        "g1",
        "--updated-at",
        "2024-07-01T12:00:00+08:00",
        "--value",
        "101",
    ]
    assert runner.invoke(app, [*base, "--field", "gate"]).exit_code == 2
    assert (
        runner.invoke(
            app,
            [
                "surface",
                "recover",
                "--flight-pk",
                "42",
                "--graph-id",
                "g1",
                "--updated-at",
                "not-a-timestamp",
                "--field",
                "stand",
                "--value",
                "101",
            ],
        ).exit_code
        == 2
    )

    closed, _ = _patch_runtime(monkeypatch)
    monkeypatch.setattr("adsb_processing.path_map.Matcher", lambda g, cfg: "fake-matcher")
    recorded: dict[str, Any] = {}

    def fake_apply(db, matcher, request, *, write):
        recorded.update(matcher=matcher, request=request, write=write)
        return "quality-obj"

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.recovery.apply.apply_review", fake_apply
    )
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.recovery.assessment.review_tier", lambda q: "no_flags"
    )

    res = runner.invoke(app, [*base, "--field", "stand", "--write"])
    assert res.exit_code == 0, res.output
    assert res.stdout.strip() == "no_flags"
    assert recorded["matcher"] == "fake-matcher"
    assert recorded["write"] is True
    assert recorded["request"] == Approval(
        42,
        "stand",
        "101",
        datetime(2024, 7, 1, 12, 0, tzinfo=timezone(timedelta(hours=8))),
        "g1",
        "北京首都",
    )
    assert closed == [True]


def test_evaluate_dispatch_writes_report_in_temp_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    closed: list[bool] = []
    session_calls: list[tuple[bool, dict[str, Any]]] = []
    run_aprons: list[dict[str, str]] = []

    class FakeSession:
        def __init__(self, write: bool) -> None:
            self._write = write

        def connection(self, *, execution_options: dict[str, Any]) -> None:
            session_calls.append((self._write, dict(execution_options)))

    class FakeConnection:
        def __init__(self, conn_dsn: str) -> None:
            self.dsn = conn_dsn

        @contextmanager
        def session(self, *, write: bool = False):
            yield FakeSession(write)

        def close(self) -> None:
            closed.append(True)

    settings = SimpleNamespace(
        graph_path=Path("data/graphs/zbaa.json"),
        database=SimpleNamespace(dsn="postgresql://user:secret@localhost:5432/adsb"),
        matching=MatchConfig(),
    )
    graph_state = {"aprons": {}}
    fake_graph = SimpleNamespace(stand_apron_map=lambda: dict(graph_state["aprons"]))
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", lambda path: fake_graph)
    monkeypatch.setattr("adsb_processing.db.PostgresConnection", FakeConnection)

    repo_fallback = tmp_path / "repo_fallback.csv"
    repo_fallback.write_text("stand_ref,apron_group\nR1,RepoApron\n", encoding="utf-8")
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.inference.evaluation.ZBAA_MAPPING", repo_fallback
    )

    def fake_run(session, graph, aprons):
        assert isinstance(session, FakeSession)
        assert graph is fake_graph
        run_aprons.append(dict(aprons))
        return {"graph": "g1", "aprons": len(aprons), "validation": {"flights": 1}}

    monkeypatch.setattr("adsb_processing.surface_enrichment.inference.evaluation.run", fake_run)

    # 1) Empty graph map + no CWD relative CSV -> falls back to repo-root ZBAA_MAPPING
    res1 = runner.invoke(app, ["surface", "evaluate"])
    assert res1.exit_code == 0, res1.output
    written = tmp_path / "docs/surface-enrichment/phase-c3-holdout.json"
    assert written.is_file()
    raw_text = written.read_text(encoding="utf-8")
    assert raw_text.endswith("\n")
    assert json.loads(raw_text) == {"graph": "g1", "aprons": 1, "validation": {"flights": 1}}
    assert run_aprons[-1] == {"R1": "RepoApron"}
    assert session_calls[-1] == (
        False,
        {"isolation_level": "REPEATABLE READ", "postgresql_readonly": True},
    )

    # 2) Empty graph map + CWD relative CSV present -> prefers CWD relative CSV
    rel_csv = tmp_path / "data/airports/ZBAA/aip_2026_12/stand_apron.csv"
    rel_csv.parent.mkdir(parents=True, exist_ok=True)
    rel_csv.write_text("stand_ref,apron_group\nC1,CwdApron\n", encoding="utf-8")
    res2 = runner.invoke(app, ["surface", "evaluate"])
    assert res2.exit_code == 0, res2.output
    assert run_aprons[-1] == {"C1": "CwdApron"}

    # 3) Graph has embedded apron map -> uses graph map directly
    graph_state["aprons"] = {"G1": "GraphApron"}
    res3 = runner.invoke(app, ["surface", "evaluate"])
    assert res3.exit_code == 0, res3.output
    assert run_aprons[-1] == {"G1": "GraphApron"}
    assert closed == [True, True, True]


def test_pydantic_validation_error_redacts_truncated_dsn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    secret = "very_long_secret_password_1234567890abcdef1234567890abcdef"
    long_dsn = f"postgresql://admin:{secret}@db.internal.example.com:5432/adsb"

    # Case 1: long DSN as invalid database value (Pydantic truncates input_value before '@')
    (tmp_path / "config.local.toml").write_text(
        f'graph_path = "airport.json"\ndatabase = "{long_dsn}"\n',
        encoding="utf-8",
    )
    res1 = runner.invoke(app, ["surface", "status"])
    assert res1.exit_code != 0
    assert secret not in res1.output
    assert "very_long_secret" not in res1.output
    assert "database:" in res1.output

    # Case 2: extra field inside [database] alongside a valid long DSN
    (tmp_path / "config.local.toml").write_text(
        f'graph_path = "airport.json"\n[database]\ndsn = "{long_dsn}"\nunknown_field = 1\n',
        encoding="utf-8",
    )
    res2 = runner.invoke(app, ["surface", "status"])
    assert res2.exit_code != 0
    assert secret not in res2.output
    assert "very_long_secret" not in res2.output
    assert "database.unknown_field" in res2.output


def test_errors_exit_nonzero_close_connection_and_redact_dsn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Config failure
    monkeypatch.setattr(
        "adsb_cli.settings.load_settings",
        lambda: (_ for _ in ()).throw(
            ValueError("Invalid config for postgresql://admin:topsecret@db.host:5432/prod")
        ),
    )
    res_cfg = runner.invoke(app, ["surface", "status"])
    assert res_cfg.exit_code != 0
    assert "topsecret" not in res_cfg.output

    # Execution failure still closes DB and redacts credentials
    closed, _ = _patch_runtime(monkeypatch)
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.turnaround.screening.preview_turnarounds",
        lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("failed on postgresql://admin:my_secret_pw@127.0.0.1:5432/adsb")
        ),
    )
    res_err = runner.invoke(app, ["surface", "turnaround"])
    assert res_err.exit_code != 0
    assert "my_secret_pw" not in res_err.output
    assert closed == [True]


# ---------------------------------------------------------------------------
# PostgreSQL isolated fixture acceptance tests
# ---------------------------------------------------------------------------


def test_status_against_postgres_fixture(
    flight_database_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from reference_builders import seeded_references

    graph, db = seeded_references(flight_database_factory, "ab")
    gid = graph_id(graph)

    settings = SimpleNamespace(
        graph_path=Path("unused.json"),
        database=SimpleNamespace(dsn=db.dsn),
        matching=MatchConfig(),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", lambda path: graph)

    # 1) Another graph exists, current graph has no row -> available: false, all other fields null
    with db.session(write=True) as s:
        s.execute(
            text("""
                INSERT INTO public.surface_builds (
                    graph_id, airport, reference_algorithm, reference_config, match_count,
                    reference_built_at, stale
                ) VALUES (
                    'other-graph', '北京首都', 'alg-x', '{"ratio": 0.8}'::jsonb, 12,
                    '2025-01-01T00:00:00+00:00', false
                )
            """)
        )
    res_missing = runner.invoke(app, ["surface", "status"])
    assert res_missing.exit_code == 0, res_missing.output
    data_missing = json.loads(res_missing.stdout)
    assert data_missing == {
        "graph_id": gid,
        "available": False,
        "airport": None,
        "match_count": None,
        "reference_algorithm": None,
        "reference_config": None,
        "reference_built_at": None,
        "inference_algorithm": None,
        "inference_built_at": None,
        "inference_released": None,
        "stale": None,
        "stale_reason": None,
        "stale_at": None,
    }

    # 2) Reference-only row (inference_* null, stale false, stale_at null)
    ref_time = datetime(2025, 2, 3, 4, 5, 6, tzinfo=UTC)
    with db.session(write=True) as s:
        s.execute(
            text("""
                INSERT INTO public.surface_builds (
                    graph_id, airport, reference_algorithm, reference_config, match_count,
                    reference_built_at, inference_released, stale
                ) VALUES (
                    :gid, '北京首都', 'pek-july-route15',
                    '{"ratio": 0.8, "max_tail_edges": null}'::jsonb,
                    99, :ref_time, false, false
                )
            """),
            {"gid": gid, "ref_time": ref_time},
        )
    res_ref = runner.invoke(app, ["surface", "status"])
    assert res_ref.exit_code == 0, res_ref.output
    data_ref = json.loads(res_ref.stdout)
    assert data_ref["available"] is True
    assert data_ref["graph_id"] == gid
    assert data_ref["airport"] == "北京首都"
    assert data_ref["match_count"] == 99
    assert data_ref["reference_algorithm"] == "pek-july-route15"
    assert data_ref["reference_config"] == {"ratio": 0.8, "max_tail_edges": None}
    assert datetime.fromisoformat(data_ref["reference_built_at"]) == ref_time
    assert data_ref["inference_algorithm"] is None
    assert data_ref["inference_built_at"] is None
    assert data_ref["inference_released"] is False
    assert data_ref["stale"] is False
    assert data_ref["stale_reason"] is None
    assert data_ref["stale_at"] is None

    # 3) Stale & unreleased row returned verbatim without mutating DB
    stale_time = datetime(2025, 2, 4, 5, 6, 7, tzinfo=UTC)
    inf_time = datetime(2025, 2, 3, 6, 7, 8, tzinfo=UTC)
    with db.session(write=True) as s:
        s.execute(
            text("""
                UPDATE public.surface_builds
                SET inference_algorithm = 'pek-july-route15',
                    inference_built_at = :inf_time,
                    inference_released = false,
                    stale = true,
                    stale_reason = 'od_updated',
                    stale_at = :stale_time
                WHERE graph_id = :gid
            """),
            {"gid": gid, "inf_time": inf_time, "stale_time": stale_time},
        )
    res_stale = runner.invoke(app, ["surface", "status"])
    assert res_stale.exit_code == 0, res_stale.output
    data_stale = json.loads(res_stale.stdout)
    assert data_stale["available"] is True
    assert data_stale["stale"] is True
    assert data_stale["stale_reason"] == "od_updated"
    assert datetime.fromisoformat(data_stale["stale_at"]) == stale_time
    assert datetime.fromisoformat(data_stale["inference_built_at"]) == inf_time
    assert data_stale["inference_released"] is False
    with db.session() as s:
        assert s.execute(
            text(
                "SELECT stale, inference_released FROM public.surface_builds "
                "WHERE graph_id = :gid"
            ),
            {"gid": gid},
        ).one() == (True, False)

    # 4) Missing table -> non-zero exit (must NOT pretend available: false)
    with db.session(write=True) as s:
        s.execute(text("DROP TABLE public.surface_builds CASCADE"))
    res_drop = runner.invoke(app, ["surface", "status"])
    assert res_drop.exit_code != 0
    assert '"available": false' not in res_drop.output


def test_infer_write_clears_release_flag_and_preview_is_readonly(
    flight_database_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_pek_c3 import seed

    graph, db, airport, aprons = seed(flight_database_factory, monkeypatch, "abcdefghi", peer=True)
    gid = graph_id(graph)
    with db.session(write=True) as s:
        s.execute(
            text(
                "UPDATE flight_match_results SET status='failed', route_id=NULL, "
                "failure_type='no_candidates' WHERE flight_id = 'e'"
            )
        )
    settings = SimpleNamespace(
        graph_path=Path("unused.json"),
        database=SimpleNamespace(dsn=db.dsn),
        matching=MatchConfig(),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", lambda path: graph)
    monkeypatch.setattr(graph, "stand_apron_map", lambda: aprons)

    # Build references via CLI
    ref_res = runner.invoke(app, ["surface", "reference", "--airport", airport, "--write"])
    assert ref_res.exit_code == 0, ref_res.output

    # Simulate previously released build
    with db.session(write=True) as s:
        s.execute(
            text(
                "UPDATE public.surface_builds SET inference_released = true WHERE graph_id = :gid"
            ),
            {"gid": gid},
        )

    # Preview infer must NOT modify DB or clear release flag
    prev_res = runner.invoke(app, ["surface", "infer", "--airport", airport])
    assert prev_res.exit_code == 0, prev_res.output
    with db.session() as s:
        assert s.scalar(
            text("SELECT inference_released FROM public.surface_builds WHERE graph_id = :gid"),
            {"gid": gid},
        ) is True
        assert s.scalar(
            text(
                "SELECT count(*) FROM public.flight_surface_routes "
                "WHERE inference_reason IS NOT NULL"
            )
        ) == 0

    # Write infer replaces offline rows and resets inference_released to false
    write_res = runner.invoke(app, ["surface", "infer", "--airport", airport, "--write"])
    assert write_res.exit_code == 0, write_res.output
    with db.session() as s:
        assert s.scalar(
            text("SELECT inference_released FROM public.surface_builds WHERE graph_id = :gid"),
            {"gid": gid},
        ) is False
        assert s.scalar(
            text(
                "SELECT count(*) FROM public.flight_surface_routes "
                "WHERE inference_reason IS NOT NULL"
            )
        ) > 0
        assert s.scalar(
            text("SELECT count(*) FROM public.flight_surface_routes WHERE is_released_candidate")
        ) == 0


def test_timing_screen_first_failure_rolls_back_atomically(
    flight_database_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from reference_builders import seeded_references

    graph, db = seeded_references(flight_database_factory, "ab")
    with db.session(write=True) as s:
        s.execute(text("DELETE FROM public.flight_turnarounds"))
        s.execute(text("DELETE FROM public.flight_surface_profiles"))
        s.execute(text("UPDATE public.flights SET dst_name = '北京首都'"))

    settings = SimpleNamespace(
        graph_path=Path("unused.json"),
        database=SimpleNamespace(dsn=db.dsn),
        matching=MatchConfig(),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", lambda path: graph)
    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.timing.batch.save_times",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom during save_times")),
    )

    res = runner.invoke(app, ["surface", "timing", "--screen-first", "--write"])
    assert res.exit_code != 0
    assert "boom during save_times" in res.output
    with db.session() as s:
        assert s.scalar(text("SELECT count(*) FROM public.flight_surface_profiles")) == 0
        assert s.scalar(text("SELECT count(*) FROM public.flight_turnarounds")) == 0


def test_recover_failed_review_leaves_no_partial_writes(
    flight_database_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from reference_builders import seeded_references

    graph, db = seeded_references(flight_database_factory, "a")
    gid = graph_id(graph)
    with db.session(write=True) as s:
        s.execute(text("UPDATE public.flights SET dst_name = '北京首都', stand = NULL"))
        s.execute(
            text(
                "UPDATE public.flight_match_results SET status = 'failed', route_id = NULL, "
                "failure_type = 'missing_od'"
            )
        )
        pk, updated_at = s.execute(
            text("SELECT flight_pk, updated_at FROM public.flights WHERE flight_id = 'a'")
        ).one()

    settings = SimpleNamespace(
        graph_path=Path("unused.json"),
        database=SimpleNamespace(dsn=db.dsn),
        matching=MatchConfig(),
    )
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", lambda path: graph)

    # Stale updated_at fails and leaves flight & match completely unchanged
    wrong_time = (updated_at - timedelta(hours=1)).isoformat()
    res = runner.invoke(
        app,
        [
            "surface",
            "recover",
            "--flight-pk",
            str(pk),
            "--graph-id",
            gid,
            "--updated-at",
            wrong_time,
            "--field",
            "stand",
            "--value",
            "S1",
            "--write",
        ],
    )
    assert res.exit_code != 0
    with db.session() as s:
        assert s.execute(
            text("SELECT stand, od_review FROM public.flights WHERE flight_pk = :pk"),
            {"pk": pk},
        ).one() == (None, None)
        assert s.scalar(
            text("SELECT status FROM public.flight_match_results WHERE flight_id = 'a'")
        ) == "failed"
