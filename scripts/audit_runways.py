"""Diagnose deleted runway observations without changing any data."""

import argparse
import json

from airport_surface import graph_id, load_graph
from cli.settings import load_settings
from db import PostgresConnection
from path_map import Matcher
from surface_enrichment.recovery.runway import audit_runways


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", required=True)
    parser.add_argument(
        "--replay", type=int, default=0, help="Sample size per movement for read-only replay"
    )
    args = parser.parse_args()
    settings = load_settings()
    graph = load_graph(settings.graph_path)
    db = PostgresConnection(settings.database.dsn)
    try:
        matcher = Matcher(graph, settings.matching) if args.replay else None
        counts = audit_runways(db, graph, args.airport, matcher=matcher, sample_size=args.replay)
        print(json.dumps({"graph": graph_id(graph), "counts": counts}, indent=2, sort_keys=True))
    finally:
        db.close()


if __name__ == "__main__":
    main()
