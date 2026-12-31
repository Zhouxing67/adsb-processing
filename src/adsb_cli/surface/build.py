"""Build commands under `adsb surface`."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import typer

from ._common import (
    DEFAULT_AIRPORT,
    enable_surface_timings,
    fail_command,
    load_cli_graph,
    load_cli_settings,
    open_postgres,
)


def register(app: typer.Typer) -> None:
    app.command("turnaround")(turnaround_cmd)
    app.command("timing")(timing_cmd)
    app.command("reference")(reference_cmd)
    app.command("infer")(infer_cmd)


def turnaround_cmd(
    airport: Annotated[
        str,
        typer.Option("--airport", help="Exact local airport name in flights."),
    ] = DEFAULT_AIRPORT,
    write: Annotated[
        bool,
        typer.Option("--write", help="Persist derived turnaround screening rows."),
    ] = False,
    timings: Annotated[
        bool,
        typer.Option("--timings", help="Log elapsed times to stderr."),
    ] = False,
) -> None:
    """Refresh derived turnaround evidence without changing operational OD."""
    try:
        if timings:
            enable_surface_timings()
        from adsb_processing.flight.turnaround.stops import StopConfig
        from adsb_processing.surface_enrichment.turnaround.batch import save_screening
        from adsb_processing.surface_enrichment.turnaround.screening import preview_turnarounds

        settings = load_cli_settings()
        with open_postgres(settings.database.dsn) as db:
            graph = load_cli_graph(settings.graph_path)
            preview = preview_turnarounds(db, graph, airport, stop_config=StopConfig())
            if write:
                save_screening(db, graph, preview)
        typer.echo(
            json.dumps(
                dict(
                    flights=len(preview.events),
                    pairs=len(preview.screening.pairs),
                    shared=len(preview.shared),
                    write=write,
                )
            )
        )
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)


def timing_cmd(
    screen_first: Annotated[
        bool,
        typer.Option(
            "--screen-first",
            help="Build turnaround screening in the same full write transaction.",
        ),
    ] = False,
    models: Annotated[
        bool,
        typer.Option("--models", help="Fit PEK models using held-out dates."),
    ] = False,
    write: Annotated[
        bool,
        typer.Option("--write", help="Replace derived rows in one transaction."),
    ] = False,
    flight_pk: Annotated[
        list[int] | None,
        typer.Option("--flight-pk", help="Also refresh its paired flight."),
    ] = None,
    include_fast: Annotated[
        bool,
        typer.Option(
            "--include-fast",
            help="Include deleted observations above 30 kt for runway and field height only.",
        ),
    ] = False,
    provider: Annotated[
        bool,
        typer.Option(
            "--provider/--no-provider",
            help="Use reported arrival/departure as the PEK wheel fallback (default: enabled).",
        ),
    ] = True,
    trace: Annotated[
        bool,
        typer.Option("--trace", help="Include decisions for each explicit --flight-pk."),
    ] = False,
    timings: Annotated[
        bool,
        typer.Option("--timings", help="Log elapsed times to stderr."),
    ] = False,
) -> None:
    """Build retrospective PEK timings. Default to a read-only preview."""
    if screen_first and (not write or flight_pk):
        raise typer.BadParameter("--screen-first requires --write and no --flight-pk")
    if trace and not flight_pk:
        raise typer.BadParameter("--trace requires --flight-pk")
    try:
        if timings:
            enable_surface_timings()
        from adsb_processing.surface_enrichment.timing.batch import PEK_WIDTHS, surface_batch

        traces: dict[int, list[Any]] | None = (
            {pk: [] for pk in flight_pk} if trace and flight_pk else None
        )
        settings = load_cli_settings()
        with open_postgres(settings.database.dsn) as db:
            result = surface_batch(
                db,
                load_cli_graph(settings.graph_path),
                DEFAULT_AIRPORT,
                half_widths=PEK_WIDTHS,
                keys=set(flight_pk) if flight_pk else None,
                include_fast=include_fast,
                provider=provider,
                write=write,
                models=models,
                traces=traces,
                screen_first=screen_first,
            )
        typer.echo(
            json.dumps(
                dict(
                    write=write,
                    models=models,
                    include_fast=include_fast,
                    provider=provider,
                    counts=result,
                    **(
                        {"traces": {pk: [asdict(t) for t in rows] for pk, rows in traces.items()}}
                        if traces is not None
                        else {}
                    ),
                ),
                indent=2,
                sort_keys=True,
                default=lambda time: time.isoformat(),
            )
        )
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)


def reference_cmd(
    airport: Annotated[
        str,
        typer.Option("--airport", help="Exact local airport name in flights."),
    ] = DEFAULT_AIRPORT,
    stand_aprons: Annotated[
        Path | None,
        typer.Option("--stand-aprons", help="PEK CSV with stand_ref,apron_group."),
    ] = None,
    ratio: Annotated[
        float,
        typer.Option("--ratio", help="Minimum shared prefix ratio for stem decomposition."),
    ] = 0.8,
    max_tail_edges: Annotated[
        int | None,
        typer.Option("--max-tail-edges", help="Maximum tail edges allowed in decomposition."),
    ] = None,
    write: Annotated[
        bool,
        typer.Option("--write", help="Persist graph-scoped physical reference tables."),
    ] = False,
    timings: Annotated[
        bool,
        typer.Option("--timings", help="Log elapsed times to stderr."),
    ] = False,
) -> None:
    """Build graph-scoped physical references. Default to read-only evaluation."""
    try:
        if timings:
            enable_surface_timings()
        from adsb_processing.path_map.decomposition import DecompositionConfig
        from adsb_processing.surface_enrichment.reference.build import build_references
        from adsb_processing.surface_enrichment.shared.aprons import load_aprons

        settings = load_cli_settings()
        with open_postgres(settings.database.dsn) as db:
            report = build_references(
                db,
                load_cli_graph(settings.graph_path),
                airport,
                config=DecompositionConfig(ratio, max_tail_edges),
                write=write,
                stand_aprons=load_aprons(stand_aprons) if stand_aprons else None,
            )
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)


def infer_cmd(
    airport: Annotated[
        str,
        typer.Option("--airport", help="Exact local airport name in flights."),
    ] = DEFAULT_AIRPORT,
    stand_aprons: Annotated[
        Path | None,
        typer.Option("--stand-aprons", help="UTF-8 CSV with stand_ref,apron_group."),
    ] = None,
    no_stand_aprons: Annotated[
        bool,
        typer.Option("--no-stand-aprons", help="Disable adjacent stand inference."),
    ] = False,
    write: Annotated[
        bool,
        typer.Option("--write", help="Replace offline inference rows."),
    ] = False,
    timings: Annotated[
        bool,
        typer.Option("--timings", help="Log elapsed times to stderr."),
    ] = False,
) -> None:
    """Preview offline route inference or replace this graph's derived results."""
    if stand_aprons is not None and no_stand_aprons:
        raise typer.BadParameter("--stand-aprons and --no-stand-aprons are mutually exclusive")
    try:
        if timings:
            enable_surface_timings()
        from adsb_processing.surface_enrichment.inference.aprons import load_aprons
        from adsb_processing.surface_enrichment.inference.batch import build_inferences
        from adsb_processing.surface_enrichment.shared.aprons import ZBAA_MAPPING as DEFAULT_MAPPING

        settings = load_cli_settings()
        graph = load_cli_graph(settings.graph_path)
        source: str | None
        mapping: dict[str, str] | None
        if no_stand_aprons:
            mapping = {}
            source = None
        elif stand_aprons is not None:
            mapping = load_aprons(stand_aprons)
            source = str(stand_aprons)
        elif graph.stand_apron_map():
            mapping = None
            source = f"graph:{settings.graph_path}"
        elif airport == DEFAULT_AIRPORT and DEFAULT_MAPPING.is_file():
            mapping = load_aprons(DEFAULT_MAPPING)
            source = str(DEFAULT_MAPPING)
        else:
            mapping = {}
            source = None
        with open_postgres(settings.database.dsn) as db:
            report = build_inferences(db, graph, airport, write=write, stand_aprons=mapping)
            report["apron_mapping"]["source"] = source
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    except typer.Exit:
        raise
    except Exception as error:
        fail_command(error)
