"""Track 1 CLI: airport surface graph building and interactive editing."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from airport_surface import DEFAULT_GRAPH_PATH, graph_id, load_graph, save_graph

from .commands import WORKFLOW_HELP

DEFAULT_OUTPUT_DIRECTORY = Path("data/graphs")

surface_app = typer.Typer(
    help=WORKFLOW_HELP["surface"],
    no_args_is_help=True,
)


@surface_app.command("build")
def build_surface(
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
        from airport_surface.traffic_builder import build_graph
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
        f"projection={restored.projection.srs} "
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


@surface_app.command("edit")
def edit_surface(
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


@surface_app.command("export-od")
def export_surface_od(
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
    from db import PostgresConnection
    from route_library import AirportOdRepository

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
