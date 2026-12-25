"""Recheck one approved OD and replace its failed match atomically. Preview by default."""

import argparse
from datetime import datetime

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from flight.recovery.store import Approval
from path_map import Matcher
from surface_enrichment.recovery.apply import apply_review
from surface_enrichment.recovery.assessment import review_tier


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", default="北京首都")
    parser.add_argument("--flight-pk", type=int, required=True)
    parser.add_argument("--graph-id", required=True)
    parser.add_argument("--updated-at", type=datetime.fromisoformat, required=True)
    parser.add_argument("--field", choices=["stand", "runway"], required=True)
    parser.add_argument("--value", required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    settings = load_settings()
    matcher = Matcher(load_graph(settings.graph_path), settings.matching)
    request = Approval(
        args.flight_pk, args.field, args.value, args.updated_at, args.graph_id, args.airport
    )
    db = PostgresConnection(settings.database.dsn)
    try:
        print(review_tier(apply_review(db, matcher, request, write=args.write)))
    finally:
        db.close()


if __name__ == "__main__":
    main()
