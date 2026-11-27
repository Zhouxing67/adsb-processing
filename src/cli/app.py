"""Root Typer application for the unified `adsb` CLI."""

from __future__ import annotations

import typer

from .match import match_app
from .routes import routes_app
from .surface import surface_app

app = typer.Typer(
    name="adsb",
    help=(
        "ADS-B airport surface graph, path matching, and route library CLI. "
        "(For remote CSV ingestion, use standalone scripts/ingest_csv_to_postgres.py.)"
    ),
    no_args_is_help=True,
)
app.add_typer(surface_app, name="surface")
app.add_typer(match_app, name="match")
app.add_typer(routes_app, name="routes")


def main() -> None:
    app()
