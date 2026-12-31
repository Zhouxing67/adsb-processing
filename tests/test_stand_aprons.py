"""Tests for importing stand-to-apron CSV mappings into AirportGraph and CLI."""

from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest
from pyproj import Proj
from shapely.geometry import LineString
from typer.testing import CliRunner

from adsb_cli import app
from adsb_processing.airport_surface import (
    AirportGraph,
    GraphMetadata,
    StandCluster,
    apply_stand_aprons,
    graph_id,
    load_graph,
    load_stand_aprons_csv,
    save_graph,
)

runner = CliRunner()


def _sample_graph() -> AirportGraph:
    g = nx.MultiGraph()
    coords = {
        "1": (116.5800, 40.0700),
        "2": (116.5806, 40.0700),
        "3": (116.5812, 40.0700),
        "4": (116.5818, 40.0700),
        "5": (116.5824, 40.0700),
    }
    for node_id, pos in coords.items():
        g.add_node(node_id, pos=pos)

    edges = [
        ("1", "2", 0, "101"),
        ("2", "3", 0, "101"),  # multi-edge stand
        ("3", "4", 0, "201"),
        ("4", "5", 0, "N214"),
    ]
    for u, v, key, ref in edges:
        g.add_edge(
            u,
            v,
            key=key,
            aeroway="parking_position",
            ref=ref,
            geometry=LineString([coords[u], coords[v]]),
        )
    return AirportGraph(
        g,
        Proj("EPSG:32650"),
        metadata=GraphMetadata(airport="ZBAA"),
        stand_clusters=[StandCluster(c_id=1, stands=(("1", "2", 0),), name="Legacy")],
    )


def test_apply_stand_aprons_replaces_clusters_and_preserves_graph_id():
    graph = _sample_graph()
    original_id = graph_id(graph)

    summary = apply_stand_aprons(
        graph,
        {"101": "Apron Nr.1", "201": "Apron Nr.2", "N214": "Apron N2"},
        strict=True,
    )

    assert summary.aprons == 3
    assert summary.stands_matched == 3
    assert summary.edges_assigned == 4
    assert summary.previous_clusters == 1
    assert summary.unmapped_graph_stands == ()
    assert summary.unknown_csv_stands == ()
    assert graph_id(graph) == original_id
    assert graph.stand_apron_map() == {
        "101": "Apron Nr.1",
        "201": "Apron Nr.2",
        "N214": "Apron N2",
    }
    assert [c.name for _, c in sorted(graph.stand_clusters.items())] == [
        "Apron Nr.1",
        "Apron Nr.2",
        "Apron N2",
    ]


def test_apply_stand_aprons_strict_and_non_strict_mismatch():
    graph = _sample_graph()

    with pytest.raises(ValueError, match="strict stand-apron import failed"):
        apply_stand_aprons(graph, {"101": "Apron Nr.1", "999": "Apron Nr.9"}, strict=True)

    summary = apply_stand_aprons(graph, {"101": "Apron Nr.1", "999": "Apron Nr.9"}, strict=False)
    assert summary.aprons == 1
    assert summary.stands_matched == 1
    assert summary.edges_assigned == 2
    assert summary.unmapped_graph_stands == ("201", "N214")
    assert summary.unknown_csv_stands == ("999",)
    assert graph.stand_apron_map() == {"101": "Apron Nr.1"}


def test_apply_stand_aprons_rejects_zero_matches():
    graph = _sample_graph()
    with pytest.raises(ValueError, match="did not match any stand"):
        apply_stand_aprons(graph, {"999": "Apron Nr.9"})


def test_cli_graph_import_aprons_dry_run_and_write(tmp_path: Path):
    graph_path = save_graph(_sample_graph(), tmp_path / "airport.json")
    original_id = graph_id(load_graph(graph_path))
    mapping_path = tmp_path / "stand_apron.csv"
    mapping_path.write_text(
        "stand_ref,apron_group\n101,Apron Nr.1\n201,Apron Nr.2\nN214,Apron N2\n",
        encoding="utf-8-sig",
    )

    dry = runner.invoke(
        app,
        [
            "graph",
            "import-aprons",
            "--graph",
            str(graph_path),
            "--mapping",
            str(mapping_path),
            "--strict",
            "--dry-run",
        ],
    )
    assert dry.exit_code == 0, dry.output
    assert "Dry run validated against:" in dry.output
    assert "aprons=3 stands_matched=3 edges_assigned=4" in dry.output
    # Dry run must not overwrite existing clusters.
    assert load_graph(graph_path).stand_apron_map() == {"101": "Legacy"}

    out_path = tmp_path / "airport_with_aprons.json"
    written = runner.invoke(
        app,
        [
            "graph",
            "import-aprons",
            "--graph",
            str(graph_path),
            "--mapping",
            str(mapping_path),
            "--output",
            str(out_path),
            "--strict",
        ],
    )
    assert written.exit_code == 0, written.output
    assert "Imported stand-apron mapping into:" in written.output
    restored = load_graph(out_path, verify_hash=True)
    assert graph_id(restored) == original_id
    assert restored.stand_apron_map() == load_stand_aprons_csv(mapping_path)


def test_surface_state_emits_cluster_outlines_and_label_position():
    from airport_workbench.shared.surface_state import build_surface_state

    graph = _sample_graph()
    apply_stand_aprons(
        graph,
        {"101": "Apron Nr.1", "201": "Apron Nr.2", "N214": "Apron N2"},
        strict=True,
    )
    state = build_surface_state(graph, Path("airport.json"))
    clusters = state["stand_clusters"]
    assert len(clusters) == 3
    for cluster in clusters:
        assert len(cluster["outlines"]) >= 1
        assert len(cluster["outlines"][0]) >= 4
        assert cluster["label_position"] is not None
        assert len(cluster["label_position"]) == 2
