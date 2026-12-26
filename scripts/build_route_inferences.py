"""Preview offline route inference or replace this graph's derived results."""

import argparse
import json
from pathlib import Path

from airport_surface import graph_id, load_graph
from cli.settings import load_settings
from db import PostgresConnection
from surface_enrichment.inference.aprons import load_aprons
from surface_enrichment.inference.batch import build_inferences

ZBAA_GRAPHS = {
    "sha256:6b917e29ca423b61bc8cd6420b69a03cfb8489e59949e3a49cc3c472bd91988b",
    "sha256:29b8af051995943c7048925adcbbb0159cb494dea9c4220fe967a445ad9889e2",
}
DEFAULT_MAPPING = (
    Path(__file__).resolve().parents[1] / "data/airports/ZBAA/aip_2026_12/stand_apron.csv"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airport", default="北京首都")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stand-aprons", type=Path, help="UTF-8 CSV with stand_ref,apron_group")
    group.add_argument(
        "--no-stand-aprons", action="store_true", help="Disable adjacent stand inference"
    )
    parser.add_argument("--write", action="store_true", help="Replace offline inference rows")
    args = parser.parse_args()
    settings = load_settings()
    graph = load_graph(settings.graph_path)
    path = args.stand_aprons
    if (
        not path
        and not args.no_stand_aprons
        and args.airport == "北京首都"
        and graph_id(graph) in ZBAA_GRAPHS
        and DEFAULT_MAPPING.is_file()
    ):
        path = DEFAULT_MAPPING
    mapping = load_aprons(path) if path else {}
    db = PostgresConnection(settings.database.dsn)
    try:
        report = build_inferences(db, graph, args.airport, write=args.write, stand_aprons=mapping)
        report["apron_mapping"]["source"] = str(path) if path else None
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        db.close()


if __name__ == "__main__":
    main()
