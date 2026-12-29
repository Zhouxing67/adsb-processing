"""Refresh derived turnaround evidence without changing operational OD."""

import argparse
import json

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from flight.turnaround.stops import StopConfig
from surface_enrichment.shared.performance import enable_timings
from surface_enrichment.turnaround.batch import save_screening
from surface_enrichment.turnaround.screening import preview_turnarounds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", default="北京首都")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--timings", action="store_true", help="Log elapsed times to stderr")
    args = parser.parse_args()
    if args.timings:
        enable_timings()
    settings = load_settings()
    db = PostgresConnection(settings.database.dsn)
    try:
        graph = load_graph(settings.graph_path)
        preview = preview_turnarounds(db, graph, args.airport, stop_config=StopConfig())
        if args.write:
            save_screening(db, graph, preview)
        print(
            json.dumps(
                dict(
                    flights=len(preview.events),
                    pairs=len(preview.screening.pairs),
                    shared=len(preview.shared),
                    write=args.write,
                )
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
