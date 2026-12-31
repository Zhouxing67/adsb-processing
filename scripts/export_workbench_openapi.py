"""Export deterministic OpenAPI contract combining both workbench modes."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import networkx as nx
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight.database import FlightDatabase
from airport_workbench.flights.application import create_flight_app
from airport_workbench.graph.application import create_graph_app
from airport_workbench.graph.editor import EditorSession

ROOT = Path(__file__).resolve().parents[1]
OPENAPI_DIRECTORY = ROOT / "frontend" / "workbench" / "openapi"


def _session() -> EditorSession:
    graph = nx.MultiGraph()
    graph.add_node("1", pos=(116.59, 40.07))
    graph.add_node("2", pos=(116.595, 40.07))
    graph.add_edge(
        "1",
        "2",
        geometry=LineString([(116.59, 40.07), (116.595, 40.07)]),
        aeroway="parking_position",
        ref="A01",
    )
    return EditorSession(AirportGraph(graph, Proj("EPSG:32650")))


class _StubCatalogue:
    def dataset_stats(self, *, display_timezone: str = "UTC") -> dict[str, Any]:
        del display_timezone
        return {
            "total_flights": 1,
            "dataset_max_points": 2,
            "dataset_min_date": "2024-01-01",
            "dataset_max_date": "2024-01-01",
            "stand_options": ["A01"],
        }


class _StubFlightDatabase:
    """Minimal in-memory stand-in so OpenAPI export requires no live database."""

    database_error = RuntimeError
    postgres = None
    catalogue = _StubCatalogue()
    match_results = None

    def close(self) -> None:
        return None


def _merge_entries(a: dict[str, Any], b: dict[str, Any], *, location: str) -> dict[str, Any]:
    merged = deepcopy(a)
    for name, value in b.items():
        if name in merged and merged[name] != value:
            raise ValueError(f"Conflicting OpenAPI {location}: {name}")
        merged[name] = deepcopy(value)
    return merged


def merge_openapi_documents(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Combine mode contracts without mutating inputs or overwriting conflicting entries."""
    merged = deepcopy(a)
    paths = merged.setdefault("paths", {})
    for path, methods in b.get("paths", {}).items():
        paths[path] = _merge_entries(paths.get(path, {}), methods, location=f"path {path}")
    components = merged.setdefault("components", {})
    for section, entries in b.get("components", {}).items():
        components[section] = _merge_entries(
            components.get(section, {}), entries, location=f"components.{section}"
        )
    return merged


def workbench_openapi_documents() -> dict[str, dict[str, Any]]:
    """Build contracts from the same application factory used in production."""
    graph_app = create_graph_app(_session(), ROOT / "outputs" / "openapi-unused.json")
    flight_app = create_flight_app(
        _session().airport_graph,
        ROOT / "outputs" / "openapi-unused.json",
        flight_database=cast(FlightDatabase, _StubFlightDatabase()),
    )
    return {"workbench.json": merge_openapi_documents(graph_app.openapi(), flight_app.openapi())}


def _serialized(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def export_openapi(*, check: bool = False) -> list[Path]:
    """Write contracts, or return mismatched paths without modifying them."""
    mismatches: list[Path] = []
    if not check:
        OPENAPI_DIRECTORY.mkdir(parents=True, exist_ok=True)
    for filename, document in workbench_openapi_documents().items():
        path = OPENAPI_DIRECTORY / filename
        expected = _serialized(document)
        if check:
            if not path.is_file() or path.read_text(encoding="utf-8") != expected:
                mismatches.append(path)
        else:
            path.write_text(expected, encoding="utf-8", newline="\n")
    for filename in ("graph.json", "flight.json"):
        path = OPENAPI_DIRECTORY / filename
        if check:
            if path.exists():
                mismatches.append(path)
        else:
            path.unlink(missing_ok=True)
    return mismatches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail when committed OpenAPI files differ from the application schema",
    )
    args = parser.parse_args()
    mismatches = export_openapi(check=args.check)
    if mismatches:
        paths = "\n".join(str(path.relative_to(ROOT)) for path in mismatches)
        raise SystemExit(f"OpenAPI contracts are out of date:\n{paths}")


if __name__ == "__main__":
    main()
