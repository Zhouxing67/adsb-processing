"""Track 3 CLI: batch path matching and interactive flight workbench."""

from __future__ import annotations

import faulthandler
from pathlib import Path
from typing import Annotated

import typer

from airport_surface import load_graph
from flight import MovementType
from flight.catalogue import BEIJING
from flight.database import open_flight_database

from .batch_matching import BatchMatchingRunner, DatabaseDataset
from .commands import WORKFLOW_HELP
from .settings import load_settings

match_app = typer.Typer(
    help=WORKFLOW_HELP["match"],
    no_args_is_help=True,
)


@match_app.command("batch")
def run_batch(
    limit: Annotated[
        int | None,
        typer.Option(
            "--limit",
            help="Override [batch].limit in config.local.toml (max flights per direction).",
        ),
    ] = None,
    output_dir: Annotated[
        Path | None,
        typer.Option(
            "--output-dir",
            help="Override [batch].output_dir in config.local.toml.",
        ),
    ] = None,
    workers: Annotated[
        int | None,
        typer.Option(
            "--workers",
            min=1,
            help="Override [batch].workers in config.local.toml (1 for serial).",
        ),
    ] = None,
    progress_interval: Annotated[
        int | None,
        typer.Option(
            "--progress-interval",
            min=0,
            help=(
                "Override [batch].progress_interval in config.local.toml "
                "(0 disables progress output)."
            ),
        ),
    ] = None,
    resume: Annotated[
        bool,
        typer.Option(
            "--resume",
            help="Skip flights that already have a persisted match result for the current graph.",
        ),
    ] = False,
) -> None:
    """Run offline batch path matching, persist results to PostgreSQL, and write summary.json."""
    faulthandler.enable()
    try:
        settings = load_settings()
        database = open_flight_database(settings.database)
        try:
            datasets = tuple(
                DatabaseDataset(movement.value, movement, database)
                for movement in (MovementType.ARRIVAL, MovementType.DEPARTURE)
            )
            try:
                BatchMatchingRunner(
                    settings.graph_path,
                    datasets,
                    output_dir if output_dir is not None else settings.batch.output_dir,
                    match_config=settings.matching,
                    limit=limit if limit is not None else settings.batch.limit,
                    workers=workers if workers is not None else settings.batch.workers,
                    progress_interval=(
                        progress_interval
                        if progress_interval is not None
                        else settings.batch.progress_interval
                    ),
                    resume=resume,
                ).run()
            except database.database_error as error:
                typer.secho(f"PostgreSQL: {error}", fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error
        finally:
            database.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


@match_app.command("workbench")
def run_workbench(
    host: Annotated[
        str | None,
        typer.Option("--host", help="Override [workbench].host in config.local.toml."),
    ] = None,
    port: Annotated[
        int | None,
        typer.Option("--port", help="Override [workbench].port in config.local.toml."),
    ] = None,
    no_browser: Annotated[
        bool,
        typer.Option("--no-browser", help="Do not automatically open the browser."),
    ] = False,
) -> None:
    """Start the interactive flight matching and route library workbench."""
    import tomllib

    from pydantic import ValidationError

    from airport_workbench.flights.server import open_flight_workbench
    from airport_workbench.frontend import FRONTEND_BUILD_HINT, validate_frontend_dist

    from .doctor import format_config_error, redact_secrets

    try:
        settings = load_settings()
    except (OSError, TypeError, ValueError, ValidationError, tomllib.TOMLDecodeError) as error:
        detail, hint = format_config_error(error)
        typer.secho(f"配置错误：{detail}", fg=typer.colors.RED, err=True)
        if hint:
            typer.echo(hint, err=True)
        raise typer.Exit(code=2) from error

    frontend_ok, frontend_detail = validate_frontend_dist()
    if not frontend_ok:
        typer.secho(f"前端资源异常：{frontend_detail}", fg=typer.colors.RED, err=True)
        typer.echo(f"请在项目根目录执行：{FRONTEND_BUILD_HINT}", err=True)
        raise typer.Exit(code=2)

    if not settings.graph_path.is_file():
        typer.secho(f"未找到机场图文件：{settings.graph_path}", fg=typer.colors.RED, err=True)
        typer.echo("请检查 config.local.toml 中的 graph_path 配置。", err=True)
        raise typer.Exit(code=2)

    try:
        airport_graph = load_graph(settings.graph_path)
    except (OSError, TypeError, ValueError, KeyError) as error:
        typer.secho(f"机场图加载失败：{error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    try:
        database = open_flight_database(settings.database)
    except (OSError, TypeError, ValueError) as error:
        typer.secho(redact_secrets(str(error)), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error

    try:
        wb = settings.workbench
        try:
            open_flight_workbench(
                airport_graph,
                save_path=settings.graph_path,
                host=host if host is not None else wb.host,
                port=port if port is not None else wb.port,
                open_browser=False if no_browser else wb.open_browser,
                match_config=settings.matching,
                input_time_semantics=BEIJING,
                display_timezone=wb.display_timezone,
                flight_database=database,
                match_workers=wb.match_workers,
            )
        except database.database_error as error:
            safe_msg = redact_secrets(str(error).splitlines()[0])
            typer.secho(f"PostgreSQL: {safe_msg}", fg=typer.colors.RED, err=True)
            lowered = safe_msg.lower()
            if "does not exist" in lowered or "undefinedtable" in lowered or "不存在" in lowered:
                typer.echo(
                    "请确认已在目标数据库执行 sql/schema/create_core_tables.sql 初始化核心表。",
                    err=True,
                )
            else:
                typer.echo("请运行 adsb doctor 检查 PostgreSQL 连接与表结构。", err=True)
            raise typer.Exit(code=2) from error
        except (OSError, TypeError, ValueError) as error:
            typer.secho(redact_secrets(str(error)), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from error
    finally:
        database.close()
