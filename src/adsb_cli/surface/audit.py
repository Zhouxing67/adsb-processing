"""Read-only diagnostic commands under `adsb surface audit`."""

from __future__ import annotations

import json
from typing import Annotated

import typer

from ._common import (
    DEFAULT_AIRPORT,
    fail_command,
    load_cli_graph,
    load_cli_settings,
    open_postgres,
)

PEK_AUDIT_WIDTHS = {"01": 30, "19": 30, "18L": 30, "36R": 30, "18R": 25, "36L": 25}

audit_app = typer.Typer(
    help="Run read-only surface diagnostics for turnarounds, runways, and timings.",
    no_args_is_help=True,
)


@audit_app.command("turnaround")
def audit_turnaround_cmd(
    airport: Annotated[
        str,
        typer.Option("--airport", help="Exact local airport name in flights."),
    ],
    clusters: Annotated[
        bool,
        typer.Option("--clusters", help="Audit terminal stop clusters."),
    ] = False,
    replay: Annotated[
        bool,
        typer.Option("--replay", help="Re-match supported arrivals in memory."),
    ] = False,
    review_list: Annotated[
        bool,
        typer.Option(
            "--review-list",
            help="Include priority arrival IDs and proposed stands in replay output.",
        ),
    ] = False,
) -> None:
    """Print aggregate turnaround diagnostics without updating any flight or match."""
    if review_list and not replay:
        raise typer.BadParameter("--review-list requires --replay")
    try:
        from adsb_processing.surface_enrichment.turnaround.preview import audit_turnarounds

        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        with open_postgres(settings.database.dsn) as db:
            report = audit_turnarounds(
                db,
                graph,
                airport,
                settings.matching,
                clusters=clusters,
                replay=replay,
                review_list=review_list,
            )
        typer.echo(json.dumps(report, indent=2, sort_keys=True))
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)


@audit_app.command("runway")
def audit_runway_cmd(
    airport: Annotated[
        str,
        typer.Option("--airport", help="Exact local airport name in flights."),
    ],
    replay: Annotated[
        int,
        typer.Option("--replay", min=0, help="Sample size per movement for read-only replay."),
    ] = 0,
) -> None:
    """Diagnose deleted runway observations without changing any data."""
    try:
        from adsb_processing.airport_surface import graph_id
        from adsb_processing.path_map import Matcher
        from adsb_processing.surface_enrichment.recovery.runway import audit_runways

        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        with open_postgres(settings.database.dsn) as db:
            matcher = Matcher(graph, settings.matching) if replay else None
            counts = audit_runways(db, graph, airport, matcher=matcher, sample_size=replay)
        typer.echo(
            json.dumps({"graph": graph_id(graph), "counts": counts}, indent=2, sort_keys=True)
        )
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)


@audit_app.command("timing")
def audit_timing_cmd(
    stride: Annotated[
        int,
        typer.Option("--stride", min=1, help="Sample every N-th flight."),
    ] = 1,
) -> None:
    """PEK retrospective diagnostics only, including soft-deleted runway observations."""
    try:
        from adsb_processing.airport_surface import graph_id
        from adsb_processing.surface_enrichment.timing.audit import audit_times

        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        widths = dict(PEK_AUDIT_WIDTHS)
        with open_postgres(settings.database.dsn) as db:
            counts = audit_times(db, graph, DEFAULT_AIRPORT, half_widths=widths, stride=stride)
        typer.echo(
            json.dumps(
                dict(
                    graph=graph_id(graph),
                    diagnostic_only=True,
                    stride=stride,
                    half_widths=widths,
                    counts=counts,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)
