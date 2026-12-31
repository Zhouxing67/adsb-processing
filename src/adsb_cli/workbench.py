"""Interactive flight workbench and offline airport graph editor (`adsb workbench`)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from adsb_processing.airport_surface import DEFAULT_GRAPH_PATH, load_graph

from .commands import WORKFLOW_HELP

workbench_app = typer.Typer(help=WORKFLOW_HELP["workbench"])


@workbench_app.callback(invoke_without_command=True)
def run_workbench(
    ctx: typer.Context,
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
    if ctx.invoked_subcommand is not None:
        return

    import tomllib

    from pydantic import ValidationError

    from adsb_processing.flight.database import open_flight_database
    from airport_workbench.flights.server import open_flight_workbench
    from airport_workbench.frontend import FRONTEND_BUILD_HINT, validate_frontend_dist

    from .doctor import format_config_error, redact_secrets, summarize_db_error
    from .settings import load_settings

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
                display_timezone=wb.display_timezone,
                flight_database=database,
                match_workers=wb.match_workers or settings.batch.workers,
                match_output_dir=settings.batch.output_dir,
            )
        except database.database_error as error:
            summary = summarize_db_error(error)
            typer.secho(f"PostgreSQL: {summary}", fg=typer.colors.RED, err=True)
            if "数据表" in summary:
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


@workbench_app.command("edit")
def edit_graph(
    graph: Annotated[
        Path,
        typer.Option("--graph", help="Input airport graph JSON path."),
    ] = DEFAULT_GRAPH_PATH,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="Write revisions to a separate file instead of editing --graph in place.",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Overwrite --output if it already exists."),
    ] = False,
    host: Annotated[
        str,
        typer.Option("--host", help="Bind address for the editor web server."),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option("--port", help="Port for the editor web server."),
    ] = 8765,
    no_browser: Annotated[
        bool,
        typer.Option("--no-browser", help="Do not automatically open the browser."),
    ] = False,
) -> None:
    """Open an airport graph in the browser editor (in-place or saving to --output)."""
    from airport_workbench.graph.server import open_graph_workbench

    input_path = graph.resolve()
    if not input_path.is_file():
        typer.secho(f"Input graph does not exist: {input_path}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    save_path = output.resolve() if output is not None else input_path
    if output is not None and save_path.exists() and not force:
        typer.secho(
            f"Output already exists: {save_path}\n"
            "Pass --force to replace it, or choose another --output path.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)

    open_graph_workbench(
        load_graph(input_path),
        save_path=save_path,
        host=host,
        port=port,
        open_browser=not no_browser,
    )
