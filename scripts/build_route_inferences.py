"""Preview offline route inference or replace this graph's derived results."""

import argparse
import json
from pathlib import Path

from airport_surface import load_graph
from cli.settings import load_settings
from db import PostgresConnection
from surface_enrichment.inference.aprons import load_aprons
from surface_enrichment.inference.batch import build_inferences
from surface_enrichment.shared.aprons import ZBAA_MAPPING as DEFAULT_MAPPING
from surface_enrichment.shared.performance import enable_timings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", default="北京首都")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stand-aprons", type=Path, help="UTF-8 CSV with stand_ref,apron_group")
    group.add_argument(
        "--no-stand-aprons", action="store_true", help="Disable adjacent stand inference"
    )
    parser.add_argument("--write", action="store_true", help="Replace offline inference rows")
    parser.add_argument("--timings", action="store_true", help="Log elapsed times to stderr")
    args = parser.parse_args()
    if args.timings:
        enable_timings()
    settings = load_settings()
    graph = load_graph(settings.graph_path)
    path = args.stand_aprons
    source: str | None
    mapping: dict[str, str] | None
    if args.no_stand_aprons:
        mapping = {}
        source = None
    elif path is not None:
        mapping = load_aprons(path)
        source = str(path)
    elif graph.stand_apron_map():
        mapping = None
        source = f"graph:{settings.graph_path}"
    elif args.airport == "北京首都" and DEFAULT_MAPPING.is_file():
        mapping = load_aprons(DEFAULT_MAPPING)
        source = str(DEFAULT_MAPPING)
    else:
        mapping = {}
        source = None
    db = PostgresConnection(settings.database.dsn)
    try:
        report = build_inferences(db, graph, args.airport, write=args.write, stand_aprons=mapping)
        report["apron_mapping"]["source"] = source
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        db.close()


if __name__ == "__main__":
    main()
