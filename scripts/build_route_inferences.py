"""Preview offline same-OD inference or replace this graph's derived results."""

import argparse
import json

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from surface_enrichment.inference.batch import build_inferences


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", default="北京首都")
    parser.add_argument("--write", action="store_true", help="Replace offline inference rows")
    args = parser.parse_args()
    settings = load_settings()
    db = PostgresConnection(settings.database.dsn)
    try:
        report = build_inferences(
            db, load_graph(settings.graph_path), args.airport, write=args.write
        )
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        db.close()


if __name__ == "__main__":
    main()
