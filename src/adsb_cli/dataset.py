"""Publish from PostgreSQL or verify a standalone research snapshot."""

from pathlib import Path
from typing import Annotated

import typer

from .commands import WORKFLOW_HELP

dataset_app = typer.Typer(help=WORKFLOW_HELP["dataset"], no_args_is_help=True)


@dataset_app.command("export")
def export_dataset(
    output: Annotated[Path, typer.Option(help="Parent of the airport directories.")] = Path(
        "outputs/research/datasets"
    ),
    airport: Annotated[str | None, typer.Option(help="Exact airport name in flights.")] = None,
    timezone: Annotated[str | None, typer.Option(help="IANA airport time zone.")] = None,
) -> None:
    """Publish all flights for the configured graph. ZBAA defaults to 北京首都, Asia/Shanghai."""
    from adsb_processing.research_export import publish_snapshot, read_flight_snapshot

    from .surface._common import (
        DEFAULT_AIRPORT,
        fail_command,
        load_cli_graph,
        load_cli_settings,
        open_postgres,
    )

    try:
        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        if graph.metadata.airport != "ZBAA" and (not airport or not timezone):
            raise ValueError("Specify --airport and --timezone for a non-ZBAA graph")
        with open_postgres(settings.database.dsn) as db:
            snapshot = read_flight_snapshot(
                db,
                graph,
                airport_name=airport if airport is not None else DEFAULT_AIRPORT,
                timezone=timezone if timezone is not None else "Asia/Shanghai",
            )
        path = publish_snapshot(snapshot, output)
    except Exception as exc:
        fail_command(exc)
    _report(path)


@dataset_app.command("verify")
def verify_dataset(path: Path) -> None:
    """Check a dataset directory without loading application settings or PostgreSQL."""
    _report(path, verify=True)


def _report(path: Path, *, verify: bool = False) -> None:
    from research_data import open_dataset

    try:
        dataset = open_dataset(path)
        if verify:
            dataset.validate()
    except (ValueError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    info = dataset.metadata
    typer.echo(f"Dataset: {info['dataset_id']}  Schema: {info['schema_version']}")
    typer.echo(f"Path: {path.resolve()}")
    for table in (info["tables"]["flights"], info["tables"]["timing_events"]):
        typer.echo(f"{table['file']}: {table['rows']:,}")
    for warning in info["warnings"]:
        typer.echo(f"Warning: {warning}")
    typer.echo("Validation passed")
