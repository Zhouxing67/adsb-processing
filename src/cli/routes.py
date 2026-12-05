"""Track 3 CLI: PostgreSQL route library import and management."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from airport_surface import graph_id, load_graph
from config import load_settings
from flight.flight_repository import open_flight_database
from route_library.importer import import_match_results
from route_library.repository import RouteLibraryRepository

routes_app = typer.Typer(
    help="Manage the PostgreSQL airport route library.",
    no_args_is_help=True,
)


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
    try:
        settings = load_settings()
        target_graph = graph if graph is not None else settings.graph_path
        airport_graph = load_graph(target_graph)
        identity = graph_id(airport_graph)
        database = open_flight_database(settings.database, read_only=False)
        try:
            repository = RouteLibraryRepository(database.postgres)
            try:
                records = database.match_results.list_for_graph(identity)
                if not records:
                    typer.secho(
                        f"No match results found in public.flight_match_results for graph "
                        f"{identity}. Run `adsb match batch` first.",
                        fg=typer.colors.RED,
                        err=True,
                    )
                    raise typer.Exit(code=2)
                summary = import_match_results(
                    airport_graph,
                    records,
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
                f"unique={summary.unique_routes} "
                f"deleted_candidates={summary.deleted_candidates} "
                f"inserted={summary.inserted_routes} existing={summary.existing_routes}"
            )
        finally:
            database.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
