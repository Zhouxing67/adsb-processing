"""Read-only holdout evaluation command under `adsb surface evaluate`."""

from __future__ import annotations

import typer

from ._common import (
    fail_command,
    load_cli_graph,
    load_cli_settings,
    open_postgres,
)


def register(app: typer.Typer) -> None:
    app.command("evaluate")(evaluate_cmd)


def evaluate_cmd() -> None:
    """Run PEK holdout evaluation and write docs/surface-enrichment/phase-c3-holdout.json."""
    try:
        from adsb_processing.surface_enrichment.inference.evaluation import evaluate_holdout

        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        with open_postgres(settings.database.dsn) as db:
            evaluate_holdout(db, graph)
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)
