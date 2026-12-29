"""Build retrospective PEK timings. Default to a read-only preview."""

import argparse
import json
from dataclasses import asdict

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from flight.timing.pipeline import RuleTrace
from surface_enrichment.shared.performance import enable_timings
from surface_enrichment.timing.batch import PEK_WIDTHS, surface_batch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--screen-first",
        action="store_true",
        help="Build turnaround screening in the same full write transaction",
    )
    parser.add_argument("--models", action="store_true", help="Fit PEK models using held-out dates")
    parser.add_argument(
        "--write", action="store_true", help="Replace derived rows in one transaction"
    )
    parser.add_argument(
        "--flight-pk", type=int, action="append", help="Also refresh its paired flight"
    )
    parser.add_argument(
        "--include-fast",
        action="store_true",
        help="Include deleted observations above 30 kt for runway and field height only",
    )
    parser.add_argument(
        "--provider",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Use reported arrival/departure as the PEK wheel fallback (default: enabled)",
    )
    parser.add_argument(
        "--trace", action="store_true", help="Include decisions for each explicit --flight-pk"
    )
    parser.add_argument("--timings", action="store_true", help="Log elapsed times to stderr")
    args = parser.parse_args()
    if args.timings:
        enable_timings()
    if args.screen_first and (not args.write or args.flight_pk):
        parser.error("--screen-first requires --write and no --flight-pk")
    if args.trace and not args.flight_pk:
        parser.error("--trace requires --flight-pk")
    traces: dict[int, list[RuleTrace]] | None = (
        {pk: [] for pk in args.flight_pk} if args.trace else None
    )
    settings = load_settings()
    db = PostgresConnection(settings.database.dsn)
    try:
        result = surface_batch(
            db,
            load_graph(settings.graph_path),
            "北京首都",
            half_widths=PEK_WIDTHS,
            keys=set(args.flight_pk) if args.flight_pk else None,
            include_fast=args.include_fast,
            provider=args.provider,
            write=args.write,
            models=args.models,
            traces=traces,
            screen_first=args.screen_first,
        )
        print(
            json.dumps(
                dict(
                    write=args.write,
                    models=args.models,
                    include_fast=args.include_fast,
                    provider=args.provider,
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
    finally:
        db.close()


if __name__ == "__main__":
    main()
