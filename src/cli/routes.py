"""Track 3 CLI: PostgreSQL route library import and management."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from config import load_settings
from db import PostgresConnection
from route_library.importer import import_batch_run
from route_library.repository import RouteLibraryRepository

routes_app = typer.Typer(
    help="Manage the PostgreSQL airport route library.",
    no_args_is_help=True,
)


@routes_app.command("import")
def import_routes(
    run_dir: Annotated[
        Path,
        typer.Argument(
            help=(
                "Path to a BatchMatchingRunner output directory "
                "(containing graph.json, paths.jsonl, matches.jsonl)."
            ),
        ),
    ],
    append: Annotated[
        bool,
        typer.Option(
            "--append",
            help="Keep existing candidate routes for the same graph_id instead of replacing them.",
        ),
    ] = False,
) -> None:
    """Import deduplicated routes from a batch matching output directory into PostgreSQL."""
    try:
        settings = load_settings()
        connection = PostgresConnection(settings.database.dsn, read_only=False)
        try:
            repository = RouteLibraryRepository(connection)
            try:
                summary = import_batch_run(
                    run_dir,
                    repository,
                    replace_candidates=not append,
                )
            except connection.database_error as error:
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
            connection.close()
    except (OSError, TypeError, ValueError) as error:
        typer.secho(str(error), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from error
