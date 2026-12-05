"""Track 3 CLI: batch path matching and interactive flight workbench."""

from __future__ import annotations

import faulthandler
from pathlib import Path
from typing import Annotated

import typer

from airport_surface import load_graph
from config import load_settings
from flight import MovementType
from flight.flight_catalogue_repository import BEIJING
from flight.flight_repository import open_flight_database

from .batch_matching import BatchMatchingRunner, DatabaseDataset

match_app = typer.Typer(
    help="Run offline batch path matching or open the interactive flight workbench.",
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
        database = open_flight_database(settings.database, read_only=False)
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
    from airport_workbench import open_workbench

    try:
        settings = load_settings()
        database = open_flight_database(settings.database, read_only=False)
        try:
            wb = settings.workbench
            try:
                open_workbench(
                    load_graph(settings.graph_path),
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
                typer.secho(f"PostgreSQL: {error}", fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error
        finally:
            database.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
