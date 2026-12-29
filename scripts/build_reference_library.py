"""Build graph-scoped physical references. Default to read-only evaluation."""

import argparse
import json
from pathlib import Path

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from path_map.decomposition import DecompositionConfig
from surface_enrichment.reference.build import build_references
from surface_enrichment.shared.aprons import load_aprons
from surface_enrichment.shared.performance import enable_timings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", default="北京首都")
    parser.add_argument("--stand-aprons", type=Path, help="PEK CSV with stand_ref,apron_group")
    parser.add_argument("--ratio", type=float, default=0.8)
    parser.add_argument("--max-tail-edges", type=int)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--timings", action="store_true", help="Log elapsed times to stderr")
    args = parser.parse_args()
    if args.timings:
        enable_timings()
    settings = load_settings()
    db = PostgresConnection(settings.database.dsn)
    try:
        report = build_references(
            db,
            load_graph(settings.graph_path),
            args.airport,
            config=DecompositionConfig(args.ratio, args.max_tail_edges),
            write=args.write,
            stand_aprons=load_aprons(args.stand_aprons) if args.stand_aprons else None,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        db.close()


if __name__ == "__main__":
    main()
