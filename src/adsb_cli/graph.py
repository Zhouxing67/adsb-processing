"""Airport surface graph building and OD export CLI (`adsb graph`)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from adsb_processing.airport_surface import (
    apply_stand_aprons,
    graph_id,
    load_graph,
    load_stand_aprons_csv,
    save_graph,
)

from .commands import WORKFLOW_HELP

DEFAULT_OUTPUT_DIRECTORY = Path("data/graphs")

graph_app = typer.Typer(
    help=WORKFLOW_HELP["graph"],
    no_args_is_help=True,
)


@graph_app.command("build")
def build_graph_cmd(
    airport: Annotated[
        str,
        typer.Option("--airport", help="ICAO airport code, such as ZBAA or KJFK."),
    ],
    projection: Annotated[
        str,
        typer.Option("--projection", help="Metric projected CRS, e.g. EPSG:32650."),
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="Output graph JSON path (default: data/graphs/<icao>_raw.json).",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="Replace the output file if it already exists."),
    ] = False,
) -> None:
    """Build a raw AirportGraph JSON from OSM/traffic data."""
    icao = airport.upper()
    target = (
        output if output is not None else DEFAULT_OUTPUT_DIRECTORY / f"{icao.lower()}_raw.json"
    ).resolve()
    if target.exists() and not force:
        typer.secho(
            f"Output already exists: {target}\n"
            "Pass --force to replace it, or choose another --output path.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)

    try:
        from adsb_processing.airport_surface.traffic_builder import build_graph
    except ModuleNotFoundError as error:
        if error.name == "traffic" or (error.name or "").startswith("traffic."):
            typer.secho(
                "The optional graph-build dependencies are not installed.\n"
                "Run: uv sync --group graph-build",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=1) from error
        raise

    typer.echo(f"Building {icao} surface graph from OSM data with projection={projection!r}...")
    try:
        airport_graph = build_graph(icao, projection)
    except ValueError as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from error

    save_graph(airport_graph, target)
    restored = load_graph(target, verify_hash=True)
    expected_id = graph_id(airport_graph)
    restored_id = graph_id(restored)
    if restored_id != expected_id:
        typer.secho(
            f"Saved graph verification failed: expected {expected_id}, got {restored_id}",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)

    typer.echo(f"Saved and verified: {target}")
    typer.echo(
        f"airport={restored.metadata.airport} "
        f"projection={restored.metric.srs} "
        f"nodes={restored.graph.number_of_nodes()} "
        f"edges={restored.graph.number_of_edges()} "
        f"sources={len(restored.source_edges)}"
    )
    typer.echo(f"graph_id={restored_id}")
    if restored.metadata.build_issues:
        typer.echo(f"build_issues={len(restored.metadata.build_issues)}")
        for issue in restored.metadata.build_issues:
            typer.echo(f"- {issue}")
    else:
        typer.echo("build_issues=0")


@graph_app.command("export-od")
def export_graph_od(
    graph: Annotated[
        Path | None,
        typer.Option(
            "--graph",
            help="Input airport graph JSON path (defaults to graph_path in config).",
        ),
    ] = None,
    append: Annotated[
        bool,
        typer.Option(
            "--append",
            help="Keep existing rows in public.airports_od instead of removing stale entries.",
        ),
    ] = False,
) -> None:
    """Export stand and runway OD refs from an AirportGraph into PostgreSQL public.airports_od."""
    from adsb_processing.db import PostgresConnection
    from adsb_processing.route_library import AirportOdRepository

    from .settings import load_settings

    try:
        settings = load_settings()
        input_path = (graph if graph is not None else settings.graph_path).resolve()
        if not input_path.is_file():
            typer.secho(f"Input graph does not exist: {input_path}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1)

        airport_graph = load_graph(input_path)
        connection = PostgresConnection(settings.database.dsn)
        try:
            repository = AirportOdRepository(connection)
            try:
                summary = repository.sync_graph(airport_graph, replace=not append)
            except connection.database_error as error:
                typer.secho(f"PostgreSQL: {error}", fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error
            typer.echo(
                f"Exported public.airports_od from {input_path}: "
                f"stands={summary.stands} runways={summary.runways} total={summary.total} "
                f"inserted={summary.inserted} existing={summary.existing} deleted={summary.deleted}"
            )
        finally:
            connection.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


@graph_app.command("import-aprons")
def import_graph_aprons(
    mapping: Annotated[
        Path,
        typer.Option(
            "--mapping",
            help="UTF-8 CSV file with header stand_ref,apron_group.",
        ),
    ],
    graph: Annotated[
        Path | None,
        typer.Option(
            "--graph",
            help="Input airport graph JSON path (defaults to graph_path in config).",
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="Output graph JSON path (defaults to updating --graph in place).",
        ),
    ] = None,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Fail if any graph stand is unmapped or any CSV stand is missing from the graph.",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Validate and print import summary without modifying the graph file.",
        ),
    ] = False,
) -> None:
    """Import stand-to-apron mappings from CSV into an AirportGraph's stand_clusters."""
    from .settings import load_settings

    try:
        input_path = (graph if graph is not None else load_settings().graph_path).resolve()
        mapping_path = mapping.resolve()
        if not input_path.is_file():
            typer.secho(f"Input graph does not exist: {input_path}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1)
        if not mapping_path.is_file():
            typer.secho(
                f"Mapping CSV does not exist: {mapping_path}", fg=typer.colors.RED, err=True
            )
            raise typer.Exit(code=1)

        airport_graph = load_graph(input_path)
        original_id = graph_id(airport_graph)
        stand_aprons = load_stand_aprons_csv(mapping_path)
        summary = apply_stand_aprons(airport_graph, stand_aprons, strict=strict)
        updated_id = graph_id(airport_graph)
        if updated_id != original_id:
            typer.secho(
                f"Unexpected graph_id change after apron import: {original_id} -> {updated_id}",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)

        target_path = (output if output is not None else input_path).resolve()
        if not dry_run:
            save_graph(airport_graph, target_path)
            restored = load_graph(target_path, verify_hash=True)
            restored_id = graph_id(restored)
            if restored_id != original_id:
                typer.secho(
                    f"Saved graph verification failed: expected {original_id}, got {restored_id}",
                    fg=typer.colors.RED,
                    err=True,
                )
                raise typer.Exit(code=2)
            typer.echo(f"Imported stand-apron mapping into: {target_path}")
        else:
            typer.echo(f"Dry run validated against: {input_path}")

        typer.echo(
            f"graph_id={original_id} "
            f"aprons={summary.aprons} "
            f"stands_matched={summary.stands_matched} "
            f"edges_assigned={summary.edges_assigned} "
            f"previous_clusters={summary.previous_clusters} "
            f"unmapped_graph_stands={len(summary.unmapped_graph_stands)} "
            f"unknown_csv_stands={len(summary.unknown_csv_stands)}"
        )
        if summary.unmapped_graph_stands:
            typer.echo("unmapped_graph_stands: " + ", ".join(summary.unmapped_graph_stands))
        if summary.unknown_csv_stands:
            typer.echo("unknown_csv_stands: " + ", ".join(summary.unknown_csv_stands))
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
