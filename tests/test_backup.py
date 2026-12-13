"""Snapshot failure paths plus an opt-in rehearsal in disposable databases."""

import hashlib
import json
import os
from datetime import UTC, datetime
from uuid import uuid4
from zipfile import ZipFile

import networkx as nx
import psycopg
import pytest
from psycopg import sql
from pyproj import Proj
from typer.testing import CliRunner

from airport_surface import AirportGraph, GraphMetadata, save_graph
from cli import app, backup

runner = CliRunner()


@pytest.fixture
def graph(tmp_path):
    return save_graph(
        AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"), metadata=GraphMetadata(airport="ZBAA")),
        tmp_path / "graph.json",
    )


@pytest.fixture
def contents(graph):
    files = {"graph.json": graph.read_bytes()}
    tables = {}
    for table in backup.TABLES:
        files[f"{table}.copy"] = b""
        tables[table] = backup.TableInfo(
            columns=["id"],
            rows=0,
            sha256=hashlib.sha256(b"").hexdigest(),
            sequence=0 if table in backup.SERIAL else None,
        )
    manifest = backup.Manifest(
        created_utc=datetime.now(UTC),
        graph_id=backup._graph_id(graph),
        graph_sha256=hashlib.sha256(files["graph.json"]).hexdigest(),
        tables=tables,
    )
    files["manifest.json"] = manifest.model_dump_json().encode()
    return files


def _bundle(tmp_path, contents):
    bundle = tmp_path / "test.zip"
    with ZipFile(bundle, "w") as archive:
        for name, data in contents.items():
            archive.writestr(name, data)
    return bundle


def test_verify_offline_without_config(tmp_path, contents, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["backup", "verify", str(_bundle(tmp_path, contents))])
    assert result.exit_code == 0
    assert "校验通过" in result.output
    assert all(f"{table}: 0" in result.output for table in backup.TABLES)


@pytest.mark.parametrize("fault", ["graph", "data", "missing", "extra", "rows", "version"])
def test_invalid_archive_refused_before_connection(tmp_path, contents, monkeypatch, fault):
    def unexpected(*args):
        pytest.fail("invalid archive must not access PostgreSQL")

    monkeypatch.setattr(backup, "_connect", unexpected)
    if fault == "graph":
        contents["graph.json"] += b" "
    elif fault == "data":
        contents["flights.copy"] = b"bad"
    elif fault == "missing":
        del contents["route_library.copy"]
    elif fault == "extra":
        contents["../outside"] = b"bad"
    else:
        manifest = json.loads(contents["manifest.json"])
        if fault == "rows":
            manifest["tables"]["match_issues"]["rows"] = 1
        else:
            manifest["version"] = 99
        contents["manifest.json"] = json.dumps(manifest).encode()
    with pytest.raises(backup.SnapshotError):
        backup.restore_snapshot("", _bundle(tmp_path, contents), "fresh", tmp_path)
    assert not (tmp_path / "fresh.json").exists()


def test_refuse_existing_graph_and_invalid_name(tmp_path, graph):
    original = graph.read_bytes()
    for name in ("graph", "../graph", "x" * 64):
        with pytest.raises(backup.SnapshotError):
            backup.restore_snapshot("", tmp_path / "unused", name, tmp_path)
    assert graph.read_bytes() == original


def test_failure_no_partial_zip_or_secret(tmp_path, graph, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.local.toml").write_text(
        """graph_path = 'graph.json'
[database]
dsn = 'postgresql://user:SECRET@localhost/adsb'
""",
        encoding="utf8",
    )

    def fail(dsn):
        raise psycopg.OperationalError(dsn)

    monkeypatch.setattr(backup, "_connect", fail)
    result = runner.invoke(app, ["backup", "create", "--output", "backups"])
    assert result.exit_code == 1
    assert "SECRET" not in result.output
    assert not list((tmp_path / "backups").iterdir())


@pytest.mark.skipif(not os.getenv("ADSB_BACKUP_TEST_DSN"), reason="needs CREATEDB on test server")
def test_postgres_roundtrip_and_rollback(tmp_path, graph, monkeypatch):
    dsn = os.environ["ADSB_BACKUP_TEST_DSN"]
    source, target, broken = ["adsb_rehearsal_" + uuid4().hex for _ in range(3)]
    with backup._connect(dsn, "postgres") as admin:
        admin.autocommit = True
        create = sql.SQL(backup._schema_sql("create_recovery_database.sql"))
        drop = sql.SQL(backup._schema_sql("test_fixtures/drop_rehearsal_database.sql"))
        admin.execute(create.format(sql.Identifier(source)))
        try:
            with backup._connect(dsn, source) as conn:
                conn.execute(backup._schema_sql("create_core_tables.sql"))
                conn.execute(
                    "INSERT INTO public.flights (movement,flight_id,stand,od_review)"
                    " VALUES ('arrival','A',%s,'{}')",
                    ("停机位\n01\t",),
                )
                conn.execute("SELECT setval('public.flights_flight_pk_seq',90)")
            connect = backup._connect
            with monkeypatch.context() as patch:
                patch.setattr(backup, "_connect", lambda _: connect(dsn, source))
                bundle = backup.create_snapshot(dsn, graph, tmp_path)
            with pytest.raises(backup.SnapshotError, match="已存在"):
                backup.restore_snapshot(dsn, bundle, source, tmp_path)
            restored = backup.restore_snapshot(dsn, bundle, target, tmp_path)
            assert restored.read_bytes() == graph.read_bytes()
            with connect(dsn, target) as conn:
                assert conn.execute("SELECT stand,od_review FROM flights").fetchone() == (
                    "停机位\n01\t",
                    {},
                )
                assert conn.execute("SELECT nextval('flights_flight_pk_seq')").fetchone() == (91,)
                assert conn.execute("SELECT nextval('airports_od_odid_seq')").fetchone() == (1,)
            restore = backup._restore_table

            def interrupt(conn, archive, table, info):
                restore(conn, archive, table, info)
                raise backup.SnapshotError("interrupted")

            monkeypatch.setattr(backup, "_restore_table", interrupt)
            with pytest.raises(backup.SnapshotError, match="interrupted"):
                backup.restore_snapshot(dsn, bundle, broken, tmp_path)
            assert not (tmp_path / f"{broken}.json").exists()
            with connect(dsn, broken) as conn:
                assert conn.execute("SELECT to_regclass('public.flights')").fetchone() == (None,)
        finally:
            for name in (source, target, broken):
                if admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
                    admin.execute(drop.format(sql.Identifier(name)))
