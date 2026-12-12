"""Track 3 CLI: PostgreSQL route library import and management."""

from __future__ import annotations

import faulthandler
from pathlib import Path
from typing import Annotated

import typer

from airport_surface import graph_id, load_graph
from flight.database import open_flight_database
from match_pipeline import import_routes_from_match_results
from route_library.repository import RouteLibraryRepository

from .commands import WORKFLOW_HELP
from .settings import load_settings

routes_app = typer.Typer(
    help=WORKFLOW_HELP["routes"],
    no_args_is_help=True,
)


@routes_app.command("clear")
def clear_routes(
    graph: Annotated[
        Path,
        typer.Option(
            "--graph", exists=True, file_okay=True, dir_okay=False, readable=True,
            help="Graph file identifying the routes to delete. Required.",
        ),
    ],
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip confirmation."),
    ] = False,
) -> None:
    """Delete all routes for the specified graph, preserving flight match results."""
    try:
        settings = load_settings()
        identity = graph_id(load_graph(graph))
        database = open_flight_database(settings.database)
        try:
            repository = RouteLibraryRepository(database.postgres)
            try:
                count = repository.count_graph(identity)
                typer.echo(f"Graph {identity}: {count} routes.")
                if not count:
                    return
                if not yes:
                    typer.confirm(
                        "Delete all routes for this graph? This cannot be undone. "
                        "Flight match results will be preserved",
                        default=False, abort=True,
                    )
                deleted = repository.clear_graph(identity)
            except database.database_error as error:
                typer.secho(f"PostgreSQL: {error}", fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error
            typer.echo(f"Cleared route library for graph {identity}: deleted={deleted}")
        finally:
            database.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error


@routes_app.command("import")
def import_routes(
    graph: Annotated[
        Path | None,
        typer.Option(
            "--graph",
            help="Override graph_path in config.local.toml.",
        ),
    ] = None,
    append: Annotated[
        bool,
        typer.Option(
            "--append",
            help="Keep existing candidate routes for the same graph_id instead of replacing them.",
        ),
    ] = False,
) -> None:
    """Import deduplicated routes from persisted flight_match_results into route_library."""
    faulthandler.enable()
    try:
        settings = load_settings()
        target_graph = graph if graph is not None else settings.graph_path
        typer.echo(f"Loading graph: {target_graph}", err=True)
        airport_graph = load_graph(target_graph)
        identity = graph_id(airport_graph)
        typer.echo(f"Importing persisted match results for graph {identity}...", err=True)
        database = open_flight_database(settings.database)
        try:
            repository = RouteLibraryRepository(database.postgres)
            try:
                summary = import_routes_from_match_results(
                    airport_graph,
                    database.match_results,
                    repository,
                    graph_identity=identity,
                    replace_candidates=not append,
                )
            except database.database_error as error:
                typer.secho(f"PostgreSQL: {error}", fg=typer.colors.RED, err=True)
                raise typer.Exit(code=2) from error
            typer.echo(
                f"Imported route library for graph {summary.graph_id}: "
                f"rows={summary.total_match_rows} matched={summary.matched_rows} "
                f"skipped_missing_od={summary.skipped_missing_od} "
                f"skipped_invalid_path={summary.skipped_invalid_path} "
                f"unique={summary.unique_routes} "
                f"deleted_candidates={summary.deleted_candidates} "
                f"inserted={summary.inserted_routes} existing={summary.existing_routes}"
            )
        finally:
            database.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
