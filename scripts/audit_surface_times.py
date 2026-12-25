"""PEK retrospective diagnostics only, including soft-deleted runway observations."""

import argparse
import json

from airport_surface import graph_id, load_graph
from cli.settings import load_settings
from db import PostgresConnection
from surface_enrichment.timing.audit import audit_times


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stride", type=int, default=1)
    args = parser.parse_args()
    settings = load_settings()
    graph = load_graph(settings.graph_path)
    db = PostgresConnection(settings.database.dsn)
    widths = {"01": 30, "19": 30, "18L": 30, "36R": 30, "18R": 25, "36L": 25}
    try:
        counts = audit_times(db, graph, "北京首都", half_widths=widths, stride=args.stride)
        print(
            json.dumps(
                dict(
                    graph=graph_id(graph),
                    diagnostic_only=True,
                    stride=args.stride,
                    half_widths=widths,
                    counts=counts,
                ),
                indent=2,
                sort_keys=True,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
