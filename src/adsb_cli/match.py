"""Offline batch path matching CLI (`adsb match`)."""

from __future__ import annotations

import faulthandler
from pathlib import Path
from typing import Annotated

import typer

from adsb_processing.flight import MovementType
from adsb_processing.flight.database import open_flight_database

from .batch_matching import BatchMatchingRunner, DatabaseDataset
from .commands import WORKFLOW_HELP
from .settings import load_settings

match_app = typer.Typer(help=WORKFLOW_HELP["match"])


@match_app.callback(invoke_without_command=True)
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
            help="Skip results with the same graph and matching configuration.",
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
