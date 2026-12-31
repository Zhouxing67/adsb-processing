"""Portable workbench snapshots. Only trusted local SQL is executed during recovery."""

from __future__ import annotations

import hashlib
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import LiteralString, cast
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import psycopg
import typer
from psycopg import sql
from pydantic import BaseModel, NonNegativeInt

from adsb_processing.airport_surface import graph_id, load_graph
from adsb_processing.db import normalize_postgres_dsn

from .commands import WORKFLOW_HELP
from .settings import load_settings

backup_app = typer.Typer(help=WORKFLOW_HELP["backup"], no_args_is_help=True)
SCHEMA = Path(__file__).resolve().parents[2] / "sql/schema"
CORE_TABLES = (
    "flights",
    "adsb_observations",
    "ingest_batches",
    "issues",
    "route_library",
    "flight_match_results",
    "airports_od",
)
SURFACE_TABLES = (
    "surface_builds",
    "flight_surface_profiles",
    "flight_turnarounds",
    "route_stems",
    "route_links",
    "route_decompositions",
    "flight_surface_routes",
)
TABLES = (*CORE_TABLES, *SURFACE_TABLES)
MANIFEST_VERSION = 2
SNAPSHOT_TABLES_BY_VERSION: dict[int, tuple[str, ...]] = {
    1: CORE_TABLES,
    MANIFEST_VERSION: TABLES,
}
SERIAL = {"flights": "flight_pk", "adsb_observations": "observation_id", "airports_od": "odid"}
SYSTEM_DATABASES = frozenset({"postgres", "template0", "template1"})
BLOCK = 1024 * 1024


class SnapshotError(Exception):
    """Safe to display without exposing database credentials or row values."""


class TableInfo(BaseModel):
    columns: list[str]
    rows: NonNegativeInt
    sha256: str
    sequence: NonNegativeInt | None


class Manifest(BaseModel):
    version: int = MANIFEST_VERSION
    created_utc: datetime
    graph_id: str
    graph_sha256: str
    tables: dict[str, TableInfo]


def _connect(dsn: str, database: str | None = None) -> psycopg.Connection:
    uri = normalize_postgres_dsn(dsn).replace("postgresql+psycopg:", "postgresql:", 1)
    return psycopg.connect(uri, dbname=database, connect_timeout=8, client_encoding="UTF8")


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    result = conn.execute(sql.SQL("SELECT * FROM public.{} LIMIT 0").format(sql.Identifier(table)))
    return sorted(column.name for column in result.description or ())


def _copy(table: str, columns: list[str], *, importing: bool) -> sql.Composed:
    return sql.SQL("COPY public.{} ({}) {}").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL("FROM STDIN" if importing else "TO STDOUT"),
    )


def _export(conn: psycopg.Connection, archive: ZipFile, table: str) -> TableInfo:
    columns = _columns(conn, table)
    sequence = None
    if table in SERIAL:
        sequence = next(
            conn.execute(
                "SELECT coalesce(pg_sequence_last_value(pg_get_serial_sequence(%s, %s)"
                "::regclass), 0)",
                (f"public.{table}", SERIAL[table]),
            )
        )[0]
    digest = hashlib.sha256()
    buffer = bytearray()
    with archive.open(f"{table}.copy", "w", force_zip64=True) as output, conn.cursor() as cur:
        with cur.copy(_copy(table, columns, importing=False)) as stream:
            for row in stream:
                buffer.extend(row)
                if len(buffer) >= BLOCK:
                    digest.update(buffer)
                    output.write(buffer)
                    buffer.clear()
            digest.update(buffer)
            output.write(buffer)
        return TableInfo(
            columns=columns, rows=cur.rowcount, sha256=digest.hexdigest(), sequence=sequence
        )


def _graph_id(path: Path) -> str:
    return graph_id(load_graph(path, verify_hash=True))


def _snapshot_tables(version: int) -> tuple[str, ...]:
    tables = SNAPSHOT_TABLES_BY_VERSION.get(version)
    if tables is None:
        raise SnapshotError("不支持的备份版本或表清单。")
    return tables


def verify_snapshot(archive: ZipFile, graph: Path) -> Manifest:
    names = archive.namelist()
    if names.count("manifest.json") != 1:
        raise SnapshotError("备份文件缺失、重复或包含未知内容。")
    manifest = Manifest.model_validate_json(archive.read("manifest.json"), strict=True)
    tables = _snapshot_tables(manifest.version)
    expected = {"manifest.json", "graph.json", *(f"{t}.copy" for t in tables)}
    if sorted(names) != sorted(expected):
        raise SnapshotError("备份文件缺失、重复或包含未知内容。")
    if set(manifest.tables) != set(tables):
        raise SnapshotError("不支持的备份版本或表清单。")
    data = archive.read("graph.json")
    if hashlib.sha256(data).hexdigest() != manifest.graph_sha256:
        raise SnapshotError("机场图校验失败。")
    graph.write_bytes(data)
    if _graph_id(graph) != manifest.graph_id:
        raise SnapshotError("机场图标识不一致。")
    for table in tables:
        info = manifest.tables[table]
        digest = hashlib.sha256()
        rows = 0
        with archive.open(f"{table}.copy") as source:
            while chunk := source.read(BLOCK):
                digest.update(chunk)
                rows += chunk.count(b"\n")
        if (
            digest.hexdigest() != info.sha256
            or rows != info.rows
            or (table in SERIAL) != (info.sequence is not None)
        ):
            raise SnapshotError(f"{table} 数据校验失败。")
    return manifest


def _publish(staged: Path, target: Path) -> None:
    # Stage on the same volume. Never replace a file created concurrently.
    try:
        if os.name == "nt":
            staged.rename(target)
        else:
            target.hardlink_to(staged)
    except FileExistsError:
        raise SnapshotError("目标文件已存在，未覆盖。") from None


def create_snapshot(dsn: str, graph: Path, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    target = directory / f"adsb-{now:%Y%m%d-%H%M%S-%f}Z.zip"
    with TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / "graph.json"
        data = graph.read_bytes()
        staged.write_bytes(data)
        manifest = Manifest(
            created_utc=now,
            graph_id=_graph_id(staged),
            graph_sha256=hashlib.sha256(data).hexdigest(),
            tables={},
        )
        bundle = Path(tmp) / "snapshot.zip"
        with ZipFile(bundle, "x", ZIP_DEFLATED, compresslevel=1) as archive:
            archive.writestr("graph.json", data)
            with _connect(dsn) as conn:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                conn.execute("SET LOCAL DateStyle = 'ISO, YMD'")
                conn.execute("SET LOCAL extra_float_digits = 3")
                conn.execute("SET LOCAL row_security = off")
                for table in TABLES:
                    typer.echo(f"备份 {table}")
                    manifest.tables[table] = _export(conn, archive, table)
            if graph.read_bytes() != data:
                raise SnapshotError("备份期间机场图发生变化，请暂停编辑后重试。")
            archive.writestr("manifest.json", manifest.model_dump_json(indent=2))
        with ZipFile(bundle) as archive:
            verify_snapshot(archive, staged)
        _publish(bundle, target)
    return target


def _restore_table(conn: psycopg.Connection, archive: ZipFile, table: str, info: TableInfo) -> None:
    if _columns(conn, table) != info.columns:
        raise SnapshotError(f"{table} 列与当前版本不匹配，请使用备份时的代码版本。")
    with archive.open(f"{table}.copy") as source, conn.cursor() as cur:
        with cur.copy(_copy(table, info.columns, importing=True)) as stream:
            while chunk := source.read(BLOCK):
                stream.write(chunk)
        if cur.rowcount != info.rows:
            raise SnapshotError(f"{table} 恢复行数不匹配。")
    if table in SERIAL:
        column = SERIAL[table]
        maximum = next(
            conn.execute(
                sql.SQL("SELECT max({}) FROM public.{}").format(
                    sql.Identifier(column), sql.Identifier(table)
                )
            )
        )[0]
        high = max(maximum or 0, info.sequence or 0)
        if high:
            conn.execute(
                "SELECT setval(pg_get_serial_sequence(%s, %s), %s)",
                (f"public.{table}", column, high),
            )


def _schema_sql(name: LiteralString) -> LiteralString:
    # Only repository-owned DDL, never SQL from the archive.
    return cast(LiteralString, (SCHEMA / name).read_text(encoding="utf-8"))


def _temp_database_name(database: str, tag: str, token: str) -> str:
    return f"{database[:40]}_{tag}_{token}"


def _database_exists(admin: psycopg.Connection, database: str) -> bool:
    return (
        admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,)).fetchone()
        is not None
    )


def _terminate_connections(admin: psycopg.Connection, database: str) -> None:
    admin.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = %s AND pid <> pg_backend_pid()",
        (database,),
    )


def _rename_database(admin: psycopg.Connection, old_name: str, new_name: str) -> None:
    admin.execute(
        sql.SQL("ALTER DATABASE {} RENAME TO {}").format(
            sql.Identifier(old_name), sql.Identifier(new_name)
        )
    )


def _drop_database_force(admin: psycopg.Connection, database: str) -> None:
    admin.execute(
        sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database))
    )


def _populate_database(
    dsn: str,
    database: str,
    ddl: LiteralString,
    archive: ZipFile,
    manifest: Manifest,
) -> None:
    with _connect(dsn, database) as conn:
        if next(conn.execute("SELECT current_database()"))[0] != database:
            raise SnapshotError("恢复目标与指定库名不符，已停止。")
        conn.execute("SET LOCAL DateStyle = 'ISO, YMD'")
        conn.execute(ddl)
        for table in _snapshot_tables(manifest.version):
            typer.echo(f"恢复 {table}")
            _restore_table(conn, archive, table, manifest.tables[table])


def _publish_graph(
    staged: Path, target: Path, expected_sha256: str, *, force_cover: bool
) -> None:
    if force_cover and target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() == expected_sha256:
            return
        os.replace(staged, target)
        return
    _publish(staged, target)


def _swap_in_restored_database(
    dsn: str,
    target: str,
    staging: str,
    backup_old: str,
) -> None:
    moved_old = False
    swapped = False
    with _connect(dsn, "postgres") as admin:
        admin.autocommit = True
        try:
            if _database_exists(admin, target):
                _terminate_connections(admin, target)
                _rename_database(admin, target, backup_old)
                moved_old = True
            _terminate_connections(admin, staging)
            _rename_database(admin, staging, target)
            swapped = True
        except psycopg.errors.InsufficientPrivilege:
            if moved_old and not swapped:
                try:
                    _rename_database(admin, backup_old, target)
                except psycopg.Error:
                    pass
            if not swapped:
                try:
                    _drop_database_force(admin, staging)
                except psycopg.Error:
                    pass
            raise SnapshotError("覆盖恢复需要目标库的拥有者或超级用户权限。") from None
        except Exception:
            if moved_old and not swapped:
                try:
                    _rename_database(admin, backup_old, target)
                except psycopg.Error:
                    pass
            if not swapped:
                try:
                    _drop_database_force(admin, staging)
                except psycopg.Error:
                    pass
            raise
        if moved_old:
            _drop_database_force(admin, backup_old)


def restore_snapshot(
    dsn: str,
    bundle: Path,
    database: str,
    directory: Path,
    *,
    force_cover: bool = False,
) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", database):
        raise SnapshotError("新库名请用小写字母开头，仅用小写字母、数字及下划线，最多 63 位。")
    if database in SYSTEM_DATABASES:
        raise SnapshotError("禁止覆盖或使用 PostgreSQL 系统库。")
    graph = directory / f"{database}.json"
    directory.mkdir(parents=True, exist_ok=True)
    if not force_cover and graph.exists():
        raise SnapshotError("目标图文件已存在，请换用新库名。")
    with ZipFile(bundle) as archive, TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / "graph.json"
        manifest = verify_snapshot(archive, staged)
        ddl = _schema_sql("create_core_tables.sql")
        create = _schema_sql("create_recovery_database.sql")
        if not force_cover:
            with _connect(dsn, "postgres") as admin:
                admin.autocommit = True
                try:
                    admin.execute(sql.SQL(create).format(sql.Identifier(database)))
                except psycopg.errors.DuplicateDatabase:
                    raise SnapshotError("数据库已存在，请指定全新库名。") from None
                except psycopg.errors.InsufficientPrivilege:
                    raise SnapshotError("恢复需要 PostgreSQL 建库权限。") from None
            typer.echo(f"已新建 {database}，失败时请保留原配置并检查该新库。")
            _populate_database(dsn, database, ddl, archive, manifest)
            _publish(staged, graph)
            return graph

        token = uuid4().hex[:8]
        staging_db = _temp_database_name(database, "rst", token)
        backup_old_db = _temp_database_name(database, "old", token)
        with _connect(dsn, "postgres") as admin:
            admin.autocommit = True
            try:
                admin.execute(sql.SQL(create).format(sql.Identifier(staging_db)))
            except psycopg.errors.InsufficientPrivilege:
                raise SnapshotError("恢复需要 PostgreSQL 建库权限。") from None
        typer.echo(f"已新建临时恢复库 {staging_db}，校验通过后再切换至 {database}。")
        try:
            _populate_database(dsn, staging_db, ddl, archive, manifest)
        except Exception:
            try:
                with _connect(dsn, "postgres") as admin:
                    admin.autocommit = True
                    _drop_database_force(admin, staging_db)
            except psycopg.Error:
                pass
            raise
        _swap_in_restored_database(dsn, database, staging_db, backup_old_db)
        _publish_graph(staged, graph, manifest.graph_sha256, force_cover=True)
    return graph


def _fail(error: Exception) -> None:
    if isinstance(error, SnapshotError):
        message = str(error)
    elif isinstance(error, psycopg.Error):
        message = f"数据库操作失败，请检查连接、权限与表结构（{error.sqlstate or '连接异常'}）。"
    elif isinstance(error, OSError):
        message = "文件操作失败，请检查路径、权限及可用空间。"
    else:
        message = "请检查备份文件、配置及机场图是否完整且版本匹配。"
    typer.echo(message, err=True)
    raise typer.Exit(1) from None


@backup_app.command("create")
def create(directory: Path = typer.Option(Path("outputs/backups"), "--output")) -> None:
    """备份当前机场图与全部业务表，校验后保存。"""
    try:
        settings = load_settings()
        path = create_snapshot(settings.database.dsn, settings.graph_path, directory)
        typer.echo(f"备份已校验：{path}")
    except Exception as error:
        _fail(error)


@backup_app.command("verify")
def verify(bundle: Path) -> None:
    """离线核对备份内容，无需连接数据库。"""
    try:
        with ZipFile(bundle) as archive, TemporaryDirectory() as tmp:
            manifest = verify_snapshot(archive, Path(tmp) / "graph.json")
        typer.echo(f"校验通过：{manifest.created_utc} {manifest.graph_id}")
        for table in _snapshot_tables(manifest.version):
            typer.echo(f"{table}: {manifest.tables[table].rows}")
    except Exception as error:
        _fail(error)


@backup_app.command("restore")
def restore(
    bundle: Path,
    database: str = typer.Option(..., "--new-db"),
    force_cover: bool = typer.Option(
        False,
        "--force-cover",
        help="允许覆盖已存在的目标数据库（先在临时库恢复校验，通过后再原子切换并断开旧连接）。",
    ),
) -> None:
    """校验后恢复到目标数据库与独立机场图；默认要求全新库名，可加 --force-cover 覆盖已有库。"""
    try:
        graph = restore_snapshot(
            load_settings().database.dsn,
            bundle,
            database,
            Path("data/recovered"),
            force_cover=force_cover,
        )
        typer.echo(
            f"恢复完成，当前配置未变。切换时将数据库名改为 {database}，"
            f"并在配置文件顶部设置 graph_path = '{graph.as_posix()}'"
        )
    except Exception as error:
        _fail(error)
