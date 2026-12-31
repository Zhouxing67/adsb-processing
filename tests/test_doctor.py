"""Isolated tests for `adsb doctor` environment diagnostics."""

from __future__ import annotations

import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

from adsb_cli import app
from adsb_cli import doctor as doctor_mod
from airport_workbench import frontend as frontend_mod

runner = CliRunner()


def test_invalid_dsn_scheme_never_echoes_credentials(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.local.toml").write_text(
        "[database]\ndsn='postgre://user:SECRET@localhost/live'\n"
    )
    result, settings = doctor_mod.check_config()
    assert settings is None and result.status == "fail"
    assert "SECRET" not in result.detail


def _write_minimal_graph(path: Path) -> None:
    import networkx as nx
    from pyproj import Proj

    from adsb_processing.airport_surface import AirportGraph, GraphMetadata, save_graph

    save_graph(
        AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"), metadata=GraphMetadata(airport="ZBAA")),
        path,
    )


def _write_valid_frontend(dist_dir: Path) -> None:
    assets = dist_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "index.js").write_text("console.log('ok');", encoding="utf-8")
    (assets / "index.css").write_text("body {}", encoding="utf-8")
    (dist_dir / "index.html").write_text(
        '<!doctype html><html><head>'
        '<link rel="stylesheet" href="/assets/index.css">'
        '<script type="module" src="/assets/index.js"></script>'
        "</head><body></body></html>",
        encoding="utf-8",
    )


def _fake_db_with_columns(rows: list[tuple[str, str]]):
    class FakeResult:
        def fetchall(self):
            return rows

    class FakeSession:
        def execute(self, _stmt, _params=None):
            return FakeResult()

    class FakeConnection:
        def __init__(self, _dsn: str, *, connect_timeout: int | None = None) -> None:
            self.connect_timeout = connect_timeout
            self.closed = False

        @contextmanager
        def session(self, *, write: bool = False):
            assert write is False
            yield FakeSession()

        def close(self) -> None:
            self.closed = True

    return FakeConnection


def _all_required_column_rows() -> list[tuple[str, str]]:
    return [
        (table, col)
        for table, cols in doctor_mod._REQUIRED_TABLES.items()
        for col in cols
    ]


def test_doctor_passes_in_isolated_healthy_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    graph_file = tmp_path / "zbaa.json"
    _write_minimal_graph(graph_file)
    dist_dir = tmp_path / "web_dist"
    _write_valid_frontend(dist_dir)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    (tmp_path / "config.local.toml").write_text(
        f'graph_path = "{graph_file.as_posix()}"\n'
        '[database]\ndsn = "postgresql+psycopg://u:TOPSECRET@127.0.0.1:5432/adsb"\n'
        f'[workbench]\nhost = "127.0.0.1"\nport = {free_port}\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(
        doctor_mod,
        "_open_postgres_connection",
        lambda dsn, *, connect_timeout: _fake_db_with_columns(_all_required_column_rows())(
            dsn, connect_timeout=connect_timeout,
        ),
    )
    monkeypatch.setattr(frontend_mod, "__file__", str(tmp_path / "frontend.py"))

    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "[通过] Python" in result.output
    assert "[通过] 配置" in result.output
    assert "[通过] 机场图" in result.output
    assert "ZBAA" in result.output
    assert "[通过] PostgreSQL" in result.output
    assert "127.0.0.1:5432/adsb" in result.output
    assert "[通过] 数据表" in result.output
    assert "[通过] 前端" in result.output
    assert "[通过] 端口" in result.output
    assert "环境正常，可启动工作台。" in result.output
    assert "TOPSECRET" not in result.output


def test_doctor_reports_missing_config_and_skips_dependent_checks(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    dist_dir = tmp_path / "web_dist"
    _write_valid_frontend(dist_dir)
    monkeypatch.setattr(frontend_mod, "__file__", str(tmp_path / "frontend.py"))

    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "[失败] 配置" in result.output
    assert "缺少 config.local.toml" in result.output
    assert "[跳过] 机场图" in result.output
    assert "[跳过] PostgreSQL" in result.output
    assert "[跳过] 数据表" in result.output
    assert "[跳过] 端口" in result.output
    assert "[通过] 前端" in result.output


def test_doctor_reports_toml_syntax_and_field_errors_without_leaking_secret(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.local.toml").write_text("[database\ndsn = 'x'", encoding="utf-8")
    res_bad_toml = doctor_mod.check_config()[0]
    assert res_bad_toml.status == "fail"
    assert "语法错误" in res_bad_toml.detail

    (tmp_path / "config.local.toml").write_text(
        '[database]\ndsn = "postgresql://user:MY_SECRET_PASS@127.0.0.1:5432/adsb"\n'
        '[workbench]\nport = 99999\ndisplay_timezone = "Invalid/Zone"\n',
        encoding="utf-8",
    )
    res_bad_field = doctor_mod.check_config()[0]
    assert res_bad_field.status == "fail"
    assert "workbench.port" in res_bad_field.detail
    assert "MY_SECRET_PASS" not in res_bad_field.detail


def test_doctor_reports_missing_and_corrupted_graph(tmp_path: Path) -> None:
    missing = SimpleNamespace(graph_path=tmp_path / "nope.json")
    r1 = doctor_mod.check_graph(missing)  # type: ignore[arg-type]
    assert r1.status == "fail"
    assert "未找到文件" in r1.detail

    bad = tmp_path / "broken.json"
    bad.write_text("{not valid json", encoding="utf-8")
    r2 = doctor_mod.check_graph(SimpleNamespace(graph_path=bad))  # type: ignore[arg-type]
    assert r2.status == "fail"
    assert "无法加载" in r2.detail


def test_doctor_reports_db_connection_failure_without_leaking_credentials(monkeypatch) -> None:
    secret = "p@ss 'w\"o rd' #999"

    def failing_open(dsn: str, *, connect_timeout: int):
        raise RuntimeError(
            f"connection failed for postgresql+psycopg://admin:{secret}@127.0.0.1:5432/adsb "
            f"password='{secret}' password=\"{secret}\" password=raw_secret_token"
        )

    monkeypatch.setattr(doctor_mod, "_open_postgres_connection", failing_open)
    settings = SimpleNamespace(
        database=SimpleNamespace(dsn=f"postgresql+psycopg://admin:{secret}@127.0.0.1:5432/adsb"),
    )
    db_res, tbl_res = doctor_mod.check_database(settings)  # type: ignore[arg-type]
    assert db_res.status == "fail"
    assert tbl_res.status == "skip"
    assert secret not in db_res.detail
    assert "raw_secret_token" not in db_res.detail
    assert "admin" not in db_res.detail
    assert secret not in db_res.hint
    assert "数据库连接或查询失败（RuntimeError）" in db_res.detail


def test_redact_secrets_and_summarize_db_error_cover_quoted_and_special_passwords() -> None:
    raw = (
        "postgresql+psycopg://u:p@ss 'w\"d'!@127.0.0.1:5432/adsb "
        "host=127.0.0.1 password='a b\\'c ''d''!@#' "
        'password="x y\\"z" password=plain!@#123'
    )
    cleaned = doctor_mod.redact_secrets(raw)
    for leaked in ("p@ss", "w\"d", "a b", "x y", "plain!@#123"):
        assert leaked not in cleaned, cleaned

    auth_err = RuntimeError(
        "FATAL: password authentication failed for user 'u' password='s p\"a\\'c'"
    )
    summary = doctor_mod.summarize_db_error(auth_err)
    assert summary == "数据库认证失败（用户名或密码错误）"
    assert "s p" not in summary


def test_doctor_reports_missing_tables_and_columns(monkeypatch) -> None:
    partial_rows = [
        ("flights", "flight_pk"),
        ("flights", "movement"),
        ("flights", "flight_id"),
        # missing stand, od_review, and other tables
    ]
    monkeypatch.setattr(
        doctor_mod,
        "_open_postgres_connection",
        lambda dsn, *, connect_timeout: _fake_db_with_columns(partial_rows)(
            dsn, connect_timeout=connect_timeout,
        ),
    )
    settings = SimpleNamespace(
        database=SimpleNamespace(dsn="postgresql+psycopg://u:p@127.0.0.1:5432/adsb"),
    )
    db_res, tbl_res = doctor_mod.check_database(settings)  # type: ignore[arg-type]
    assert db_res.status == "pass"
    assert tbl_res.status == "fail"
    assert "route_library" in tbl_res.detail
    assert "flights(stand, runway, od_review)" in tbl_res.detail


def test_doctor_reports_missing_frontend_index_and_referenced_assets(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.setattr(frontend_mod, "__file__", str(tmp_path / "frontend.py"))
    assert doctor_mod.check_frontend().status == "fail"

    dist_dir = tmp_path / "web_dist"
    dist_dir.mkdir()
    assert "index.html" in doctor_mod.check_frontend().detail

    (dist_dir / "index.html").write_text(
        '<script type="module" src="/assets/missing.js"></script>',
        encoding="utf-8",
    )
    res = doctor_mod.check_frontend()
    assert res.status == "fail"
    assert "assets/missing.js" in res.detail
    assert "pnpm --dir frontend/workbench build" in res.hint

    # Empty / whitespace-only index.html
    (dist_dir / "index.html").write_text("   \n\t  ", encoding="utf-8")
    res_empty = doctor_mod.check_frontend()
    assert res_empty.status == "fail"
    assert "为空" in res_empty.detail
    assert "pnpm --dir frontend/workbench build" in res_empty.hint

    # Corrupted UTF-8 bytes in index.html
    (dist_dir / "index.html").write_bytes(b"\xff\xfe\x80\x81")
    res_corrupt = doctor_mod.check_frontend()
    assert res_corrupt.status == "fail"
    assert "编码损坏" in res_corrupt.detail
    assert "pnpm --dir frontend/workbench build" in res_corrupt.hint

    # Valid HTML but missing any local entry script reference
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div>no scripts</div>"
        '<script src="https://cdn.example.com/app.js"></script></body></html>',
        encoding="utf-8",
    )
    res_no_script = doctor_mod.check_frontend()
    assert res_no_script.status == "fail"
    assert "缺少必要脚本引用" in res_no_script.detail
    assert "pnpm --dir frontend/workbench build" in res_no_script.hint


def test_doctor_runs_when_runtime_dependencies_are_missing(tmp_path: Path) -> None:
    graph_file = tmp_path / "zbaa.json"
    graph_file.write_text("{}", encoding="utf-8")
    (tmp_path / "config.local.toml").write_text(
        f'graph_path = "{graph_file.as_posix()}"\n'
        '[database]\ndsn = "postgresql+psycopg://u:p@127.0.0.1:5432/adsb"\n',
        encoding="utf-8",
    )
    script = (
        "import importlib.abc, importlib.util, sys\n"
        "BLOCKED = {'sqlalchemy', 'fastapi', 'scipy'}\n"
        "class Blocker(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        root = fullname.split('.')[0]\n"
        "        if root in BLOCKED:\n"
        "            raise ModuleNotFoundError(f'No module named {fullname!r}', name=fullname)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Blocker())\n"
        "_orig_find_spec = importlib.util.find_spec\n"
        "def _patched_find_spec(name, package=None):\n"
        "    if name.split('.')[0] in BLOCKED:\n"
        "        return None\n"
        "    return _orig_find_spec(name, package)\n"
        "importlib.util.find_spec = _patched_find_spec\n"
        "from typer.testing import CliRunner\n"
        "from adsb_cli import app\n"
        "res = CliRunner().invoke(app, ['doctor'])\n"
        "print(res.output)\n"
        "assert res.exit_code == 1, res.exit_code\n"
        "assert '[失败] Python' in res.output\n"
        "assert 'fastapi' in res.output and 'scipy' in res.output and 'sqlalchemy' in res.output\n"
        "assert '[跳过] PostgreSQL' in res.output\n"
        "assert '[跳过] 数据表' in res.output\n"
        "assert '前端' in res.output\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_doctor_detects_occupied_port() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        port = occupied.getsockname()[1]
        settings = SimpleNamespace(workbench=SimpleNamespace(host="127.0.0.1", port=port))
        res = doctor_mod.check_port(settings)  # type: ignore[arg-type]
        assert res.status == "fail"
        assert "已被占用" in res.detail


def test_cli_help_keeps_doctor_and_workflows_lazy() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; from typer.testing import CliRunner; from adsb_cli import app; "
                "res = CliRunner().invoke(app, ['--help']); "
                "assert res.exit_code == 0 and 'doctor' in res.output; "
                "loaded = [m for m in ('adsb_cli.doctor', 'adsb_cli.workbench', 'adsb_cli.graph', "
                "'adsb_cli.match') "
                "if m in sys.modules]; "
                "assert not loaded, f'Unexpectedly imported: {loaded}'"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
