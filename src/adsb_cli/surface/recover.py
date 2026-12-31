"""Single-flight OD recovery command under `adsb surface recover`."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated

import typer

from ._common import (
    DEFAULT_AIRPORT,
    fail_command,
    load_cli_graph,
    load_cli_settings,
    open_postgres,
)


class RecoveryField(StrEnum):
    stand = "stand"
    runway = "runway"


def register(app: typer.Typer) -> None:
    app.command("recover")(recover_cmd)


def recover_cmd(
    flight_pk: Annotated[
        int,
        typer.Option("--flight-pk", help="Primary key of the single flight to recheck."),
    ],
    target_graph_id: Annotated[
        str,
        typer.Option("--graph-id", help="Expected airport graph ID."),
    ],
    updated_at: Annotated[
        str,
        typer.Option("--updated-at", help="Expected flight updated_at timestamp (ISO 8601)."),
    ],
    field: Annotated[
        RecoveryField,
        typer.Option("--field", help="OD field to recover (stand or runway)."),
    ],
    value: Annotated[
        str,
        typer.Option("--value", help="Approved stand or runway value."),
    ],
    airport: Annotated[
        str,
        typer.Option("--airport", help="Exact local airport name in flights."),
    ] = DEFAULT_AIRPORT,
    write: Annotated[
        bool,
        typer.Option("--write", help="Persist the approved OD and rematched result atomically."),
    ] = False,
) -> None:
    """Recheck one approved OD and replace its failed match atomically. Preview by default."""
    try:
        parsed_updated_at = datetime.fromisoformat(updated_at)
    except ValueError as error:
        raise typer.BadParameter(f"Invalid ISO 8601 timestamp for --updated-at: {error}") from None
    try:
        from adsb_processing.flight.recovery.store import Approval
        from adsb_processing.path_map import Matcher
        from adsb_processing.surface_enrichment.recovery.apply import apply_review
        from adsb_processing.surface_enrichment.recovery.assessment import review_tier

        settings = load_cli_settings()
        matcher = Matcher(load_cli_graph(settings.graph_path), settings.matching)
        request = Approval(
            flight_pk,
            field.value,
            value,
            parsed_updated_at,
            target_graph_id,
            airport,
        )
        with open_postgres(settings.database.dsn) as db:
            tier = review_tier(apply_review(db, matcher, request, write=write))
        typer.echo(tier)
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)
