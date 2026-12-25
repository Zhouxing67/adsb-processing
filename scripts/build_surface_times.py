"""Build retrospective PEK timings. Default to a read-only preview."""

import argparse
import json

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from surface_enrichment.timing.batch import PEK_WIDTHS, surface_batch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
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
        action="store_true",
        help="Allow actual_arr/actual_dep as wheel fallback after confirming their semantics",
    )
    args = parser.parse_args()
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
        )
        print(
            json.dumps(
                dict(
                    write=args.write,
                    models=args.models,
                    include_fast=args.include_fast,
                    provider=args.provider,
                    counts=result,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
