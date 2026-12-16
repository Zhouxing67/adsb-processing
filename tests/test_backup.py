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
            manifest["tables"]["issues"]["rows"] = 1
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

            # Force-cover failure during restore leaves existing target DB and graph intact.
            with pytest.raises(backup.SnapshotError, match="interrupted"):
                backup.restore_snapshot(dsn, bundle, target, tmp_path, force_cover=True)
            with connect(dsn, target) as conn:
                assert conn.execute("SELECT stand FROM flights").fetchone() == ("停机位\n01\t",)

            # Force-cover succeeds even with an active connection open and skips identical graph.
            monkeypatch.setattr(backup, "_restore_table", restore)
            with connect(dsn, target) as conn:
                conn.execute("UPDATE public.flights SET stand = 'DIRTY'")
                conn.commit()
            graph_mtime_before = restored.stat().st_mtime_ns
            active_conn = connect(dsn, target)
            try:
                active_conn.execute("SELECT 1")
                covered = backup.restore_snapshot(dsn, bundle, target, tmp_path, force_cover=True)
            finally:
                active_conn.close()
            assert covered == restored
            assert restored.stat().st_mtime_ns == graph_mtime_before
            with connect(dsn, target) as conn:
                assert conn.execute("SELECT stand FROM flights").fetchone() == ("停机位\n01\t",)
        finally:
            for name in (source, target, broken):
                if admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
                    admin.execute(drop.format(sql.Identifier(name)))


def test_force_cover_refuses_system_databases(tmp_path):
    for name in ("postgres", "template0", "template1"):
        with pytest.raises(backup.SnapshotError, match="系统库"):
            backup.restore_snapshot("", tmp_path / "unused.zip", name, tmp_path, force_cover=True)


def test_publish_graph_force_cover_skips_identical_and_replaces_changed(tmp_path):
    target = tmp_path / "adsb.json"
    staged_same = tmp_path / "staged_same.json"
    staged_new = tmp_path / "staged_new.json"
    original = b'{"version": 1}'
    updated = b'{"version": 2}'
    target.write_bytes(original)
    staged_same.write_bytes(original)
    staged_new.write_bytes(updated)

    before_mtime = target.stat().st_mtime_ns
    backup._publish_graph(
        staged_same,
        target,
        hashlib.sha256(original).hexdigest(),
        force_cover=True,
    )
    assert target.read_bytes() == original
    assert target.stat().st_mtime_ns == before_mtime
    assert staged_same.exists()

    backup._publish_graph(
        staged_new,
        target,
        hashlib.sha256(updated).hexdigest(),
        force_cover=True,
    )
    assert target.read_bytes() == updated
    assert not staged_new.exists()


def test_force_cover_rolls_back_rename_on_swap_failure(monkeypatch):
    events: list[tuple[str, ...]] = []

    class FakeAdmin:
        autocommit = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(backup, "_connect", lambda dsn, db=None: FakeAdmin())
    monkeypatch.setattr(backup, "_database_exists", lambda admin, db: True)
    monkeypatch.setattr(
        backup, "_terminate_connections", lambda admin, db: events.append(("term", db))
    )
    monkeypatch.setattr(
        backup, "_drop_database_force", lambda admin, db: events.append(("drop", db))
    )

    def fake_rename(admin, old_name, new_name):
        events.append(("rename", old_name, new_name))
        if old_name == "adsb_rst_1":
            raise RuntimeError("swap failed")

    monkeypatch.setattr(backup, "_rename_database", fake_rename)

    with pytest.raises(RuntimeError, match="swap failed"):
        backup._swap_in_restored_database("dsn", "adsb", "adsb_rst_1", "adsb_old_1")

    assert events == [
        ("term", "adsb"),
        ("rename", "adsb", "adsb_old_1"),
        ("term", "adsb_rst_1"),
        ("rename", "adsb_rst_1", "adsb"),
        ("rename", "adsb_old_1", "adsb"),
        ("drop", "adsb_rst_1"),
    ]


def test_cli_restore_passes_force_cover_flag(tmp_path, monkeypatch):
    captured: dict[str, object] = {}
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.local.toml").write_text(
        "graph_path = 'graph.json'\n[database]\ndsn = 'postgresql://u:p@localhost/adsb'\n",
        encoding="utf-8",
    )

    def fake_restore(dsn, bundle, database, directory, *, force_cover=False):
        captured.update(
            dsn=dsn, bundle=bundle, database=database, directory=directory, force_cover=force_cover
        )
        return directory / f"{database}.json"

    monkeypatch.setattr(backup, "restore_snapshot", fake_restore)
    result = runner.invoke(
        app,
        ["backup", "restore", "snap.zip", "--new-db", "adsb", "--force-cover"],
    )
    assert result.exit_code == 0
    assert captured["database"] == "adsb"
    assert captured["force_cover"] is True
