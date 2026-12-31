"""Current-graph surface build status command under `adsb surface status`."""

from __future__ import annotations

import json

import typer

from ._common import (
    fail_command,
    load_cli_graph,
    load_cli_settings,
    open_postgres,
)


def register(app: typer.Typer) -> None:
    app.command("status")(status_cmd)


def status_cmd() -> None:
    """Show public.surface_builds metadata for the configured airport graph."""
    try:
        from adsb_processing.airport_surface import graph_id
        from adsb_processing.flight.surface_builds import read_surface_build_status

        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        identity = graph_id(graph)
        with open_postgres(settings.database.dsn) as db:
            with db.session() as session:
                status = read_surface_build_status(session, identity)
        typer.echo(json.dumps(status.to_dict(), ensure_ascii=False, indent=2, sort_keys=True))
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)
