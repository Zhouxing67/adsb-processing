from dataclasses import replace
from pathlib import Path

import networkx as nx
import pandas as pd
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from airport_surface import (
    AirportGraph,
    SourceEdge,
    SourceNode,
    SourceSegment,
    edge_source_segments,
    load_graph,
    save_graph,
    validate_edge_endpoints,
    validate_edge_sources,
)
from airport_workbench import EditorSession
from airport_workbench.editor import GraphObjectNotFound
from flight import Flight
from path_map import MatchConfig, Matcher

PROJECTION = Proj("EPSG:3857")
TO_WGS84 = Transformer.from_proj(PROJECTION, Proj("EPSG:4326"), always_xy=True)


def position(x: float, y: float) -> tuple[float, float]:
    return TO_WGS84.transform(x, y)


def source_edge(source_id: str, node_ids: tuple[str, ...], points: tuple[tuple, ...]) -> SourceEdge:
    return SourceEdge(
        source_id,
        LineString(tuple(position(*point) for point in points)),
        "osm",
        osm_node_ids=node_ids,
        attributes={"aeroway": "taxiway"},
    )


def add_derived_edge(
    graph: nx.MultiGraph,
    source: SourceEdge,
    u: str,
    v: str,
    start_m: float,
    end_m: float,
    geometry: LineString,
) -> None:
    graph.add_edge(
        u,
        v,
        geometry=geometry,
        first=u,
        last=v,
        source_type="osm",
        source_segments=(SourceSegment(source.source_id, start_m, end_m),),
        aeroway="taxiway",
    )


def crossing_graph() -> AirportGraph:
    positions = {
        "1": position(0, 0),
        "2": position(10, 0),
        "3": position(20, 0),
        "4": position(10, -10),
        "5": position(10, 10),
    }
    sources = {
        "left": source_edge("left", ("1", "2"), ((0, 0), (10, 0))),
        "right": source_edge("right", ("2", "3"), ((10, 0), (20, 0))),
        "vertical": source_edge("vertical", ("4", "2", "5"), ((10, -10), (10, 0), (10, 10))),
    }
    graph = nx.MultiGraph()
    for node, pos in positions.items():
        graph.add_node(node, pos=pos, source_type="osm")
    add_derived_edge(graph, sources["left"], "1", "2", 0, 10, sources["left"].geometry)
    add_derived_edge(graph, sources["right"], "2", "3", 0, 10, sources["right"].geometry)
    vertical_coords = list(sources["vertical"].geometry.coords)
    add_derived_edge(graph, sources["vertical"], "4", "2", 0, 10, LineString(vertical_coords[:2]))
    add_derived_edge(graph, sources["vertical"], "2", "5", 10, 20, LineString(vertical_coords[1:]))
    source_nodes = {node: SourceNode(node, pos, (node,)) for node, pos in positions.items()}
    return AirportGraph(
        graph,
        PROJECTION,
        source_nodes=source_nodes,
        source_edges=sources,
    )


def near_duplicate_crossing_graph() -> AirportGraph:
    graph = crossing_graph()
    duplicate = "6"
    duplicate_position = position(10, 0.04)
    vertical = source_edge(
        "vertical",
        ("4", duplicate, "5"),
        ((10, -10), (10, 0.04), (10, 10)),
    )
    graph.source_edges["vertical"] = vertical
    graph.source_nodes[duplicate] = SourceNode(duplicate, duplicate_position, (duplicate,))
    graph.graph.add_node(duplicate, pos=duplicate_position, source_type="osm")
    graph.graph.remove_edge("4", "2", 0)
    graph.graph.remove_edge("2", "5", 0)
    coordinates = list(vertical.geometry.coords)
    add_derived_edge(graph.graph, vertical, "4", duplicate, 0, 10.04, LineString(coordinates[:2]))
    add_derived_edge(graph.graph, vertical, duplicate, "5", 10.04, 20, LineString(coordinates[1:]))
    return graph


def pair_id(plan: dict, endpoints: set[str]) -> str:
    return next(
        candidate["pair_id"]
        for candidate in plan["pair_candidates"]
        if set(candidate["endpoints"]) == endpoints
    )


def test_current_single_source_edges_are_normalized_and_round_trip(tmp_path: Path):
    graph = crossing_graph()
    segments = edge_source_segments(graph.graph.edges["1", "2", 0])

    assert segments == (SourceSegment("left", 0, 10),)

    path = tmp_path / "graph.json"
    save_graph(graph, path)
    loaded = load_graph(path)

    assert edge_source_segments(loaded.graph.edges["1", "2", 0]) == segments
    validate_edge_sources(loaded)


def test_business_boundary_blocks_node_simplification_and_mixed_source_restore():
    airport = crossing_graph()
    airport.source_edges["right"] = replace(
        airport.source_edges["right"], attributes={"aeroway": "runway"}
    )
    airport.graph.edges["2", "3", 0]["aeroway"] = "runway"
    session = EditorSession(airport)

    with pytest.raises(ValueError, match="必须保留.*runway.*taxiway"):
        session.node_deletion_plan("2", expected_revision=0)
    with pytest.raises(ValueError, match="必须保留.*runway.*taxiway"):
        session.remove_node_with_pairs("2", [], discard_unpaired=True, expected_revision=0)

    assert session.revision == 0
    assert session.graph.degree("2") == 4
    assert set(session.airport_graph.runway_interfaces) == {"2"}

    # Updating the derived edge's aeroway to match incident edges allows simplification
    # even though the immutable SourceEdge still keeps its original aeroway.
    session.update_edge_attributes(
        "2", "3", 0, {"aeroway": "taxiway"}, expected_revision=session.revision
    )
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value
    assert plan["pair_candidates"]

    # Empty/whitespace aeroway normalizes to None ("未分类") instead of producing blank labels.
    session.update_edge_attributes(
        "2", "3", 0, {"aeroway": "   "}, expected_revision=session.revision
    )
    with pytest.raises(ValueError, match="必须保留.*taxiway、未分类"):
        session.node_deletion_plan("2", expected_revision=session.revision)


def test_degree_four_node_can_be_removed_with_independent_manual_pairings():
    session = EditorSession(crossing_graph())
    original_sources = {
        source_id: source.geometry.wkb
        for source_id, source in session.airport_graph.source_edges.items()
    }
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value
    horizontal = pair_id(plan, {"1", "3"})
    vertical = pair_id(plan, {"4", "5"})

    session.remove_node_with_pairs("2", [horizontal, vertical], expected_revision=session.revision)

    assert "2" not in session.graph
    assert session.graph.has_edge("1", "3")
    assert session.graph.has_edge("4", "5")
    horizontal_data = next(iter(session.graph.get_edge_data("1", "3").values()))
    vertical_data = next(iter(session.graph.get_edge_data("4", "5").values()))
    assert [segment.source_id for segment in edge_source_segments(horizontal_data)] == [
        "left",
        "right",
    ]
    assert edge_source_segments(vertical_data) == (SourceSegment("vertical", 0, 20),)
    assert horizontal_data["source_type"] == "composite"
    assert {
        source_id: source.geometry.wkb
        for source_id, source in session.airport_graph.source_edges.items()
    } == original_sources
    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)

    session.undo(expected_revision=session.revision)
    assert "2" in session.graph
    assert session.graph.number_of_edges() == 4


def test_one_half_edge_can_be_reused_by_multiple_manual_pairings():
    graph = crossing_graph()
    graph.graph.remove_edge("2", "5", 0)
    session = EditorSession(graph)
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value

    session.remove_node_with_pairs(
        "2",
        [
            pair_id(plan, {"1", "3"}),
            pair_id(plan, {"1", "4"}),
            pair_id(plan, {"3", "4"}),
        ],
        expected_revision=session.revision,
    )

    assert "2" not in session.graph
    assert session.graph.has_edge("1", "3")
    assert session.graph.has_edge("1", "4")
    assert session.graph.has_edge("3", "4")
    assert [
        segment.source_id
        for segment in edge_source_segments(next(iter(session.graph["1"]["4"].values())))
    ] == ["left", "vertical"]
    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)


def test_composite_source_chain_survives_save_and_load(tmp_path: Path):
    session = EditorSession(crossing_graph())
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value
    session.remove_node_with_pairs(
        "2",
        [pair_id(plan, {"1", "3"}), pair_id(plan, {"4", "5"})],
        expected_revision=session.revision,
    )
    path = tmp_path / "simplified.json"

    save_graph(session.airport_graph, path)
    loaded = load_graph(path)

    data = next(iter(loaded.graph.get_edge_data("1", "3").values()))
    assert edge_source_segments(data) == (
        SourceSegment("left", 0, 10),
        SourceSegment("right", 0, 10),
    )
    validate_edge_sources(loaded)


def test_derive_source_scenario1_deleted_node_and_edge_with_atomic_undo():
    """Scenario 1: A-B-C source where only B-C remains and A was deleted."""
    source = source_edge(
        "way_abc",
        ("101", "102", "103"),
        ((0, 0), (100, 0), (200, 0)),
    )
    graph = nx.MultiGraph()
    graph.add_node("102", pos=position(100, 0), source_type="osm")
    graph.add_node("103", pos=position(200, 0), source_type="osm")
    add_derived_edge(
        graph,
        source,
        "102",
        "103",
        100.0,
        200.0,
        LineString([position(100, 0), position(200, 0)]),
    )
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            "101": SourceNode("101", position(0, 0), ("101",)),
            "102": SourceNode("102", position(100, 0), ("102",)),
            "103": SourceNode("103", position(200, 0), ("103",)),
        },
        source_edges={"way_abc": source},
    )
    session = EditorSession(airport)

    collection = session.source_edges_feature_collection()
    assert [f["properties"]["source_id"] for f in collection["features"]] == ["way_abc"]

    preview = session.derive_source_preview(
        "way_abc",
        {"station_m": 0.0},
        {"station_m": 100.0},
        expected_revision=session.revision,
    ).value
    assert preview["can_submit"] is True
    assert preview["start"]["action"] == "create_node"
    assert preview["start"]["planned_node_id"] == "101"
    assert preview["end"]["action"] == "reuse_node"
    assert preview["end"]["selected_reuse_node_id"] == "102"

    created = session.derive_source_edge(
        "way_abc",
        {"station_m": 0.0},
        {"station_m": 100.0},
        expected_revision=session.revision,
    ).value
    assert "101" in session.graph
    assert session.graph.has_edge("101", "102")
    assert session.graph.has_edge("102", "103")
    assert edge_source_segments(session.graph.edges[created]) == (
        SourceSegment("way_abc", 0.0, 100.0),
    )
    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)

    session.undo(expected_revision=session.revision)
    assert "101" not in session.graph
    assert not session.graph.has_edge("101", "102")
    assert session.graph.has_edge("102", "103")


def test_derive_source_scenario2_exact_position_vs_explicit_osm_snap_and_split():
    """Scenario 2: Exact 100m position with nearby OSM node at 104m (derive & split)."""
    source = source_edge(
        "way_snap",
        ("1", "2", "3"),
        ((0, 0), (104, 0), (200, 0)),
    )
    graph = nx.MultiGraph()
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            "1": SourceNode("1", position(0, 0), ("1",)),
            "2": SourceNode("2", position(104, 0), ("2",)),
            "3": SourceNode("3", position(200, 0), ("3",)),
        },
        source_edges={"way_snap": source},
    )
    session = EditorSession(airport)
    p100 = position(100, 0)

    # Exact position without snap stays at 100m even though OSM node "2" is at 104m.
    exact_preview = session.derive_source_preview(
        "way_snap",
        {"station_m": 0.0},
        {"longitude": p100[0], "latitude": p100[1]},
        expected_revision=session.revision,
    ).value
    assert exact_preview["end"]["active_station_m"] == pytest.approx(100.0, abs=1e-2)
    assert exact_preview["end"]["selected_snap_osm_node_id"] is None
    assert any(
        c["id"] == "2" and c["offset_m"] == pytest.approx(4.0, abs=1e-2)
        for c in exact_preview["end"]["snap_candidates"]
    )

    # Explicit snap moves endpoint to 104m and reports offset distance.
    snapped_preview = session.derive_source_preview(
        "way_snap",
        {"station_m": 0.0},
        {"longitude": p100[0], "latitude": p100[1], "snap_osm_node_id": "2"},
        expected_revision=session.revision,
    ).value
    assert snapped_preview["end"]["active_station_m"] == pytest.approx(104.0, abs=1e-2)
    assert snapped_preview["end"]["selected_snap_osm_node_id"] == "2"
    assert snapped_preview["end"]["snap_offset_m"] == pytest.approx(4.0, abs=1e-2)

    # Create full [0, 200] edge, then split at exact 100m without snapping to OSM node "2".
    full_edge = session.derive_source_edge(
        "way_snap",
        expected_revision=session.revision,
    ).value
    split_preview = session.source_split_preview(
        *full_edge, p100[0], p100[1], expected_revision=session.revision
    ).value
    assert split_preview["manual_station_m"] == pytest.approx(100.0, abs=1e-2)
    assert any(
        c["canonical_node_id"] == "2" and c["offset_m"] == pytest.approx(4.0, abs=1e-2)
        for c in split_preview["candidates"]
    )

    split_node = session.split_source_edge(
        *full_edge,
        p100[0],
        p100[1],
        osm_node_id=None,
        expected_revision=session.revision,
    ).value
    assert split_node != "2"
    segments = [
        edge_source_segments(data)[0]
        for _u, _v, _k, data in session.graph.edges(split_node, keys=True, data=True)
    ]
    stations = sorted((round(s.source_start_m, 1), round(s.source_end_m, 1)) for s in segments)
    assert stations == [(0.0, 100.0), (100.0, 200.0)]


def test_derive_source_scenario3_coverage_partial_and_reversed_blocking():
    """Scenario 3: [80, 200] exists -> [0, 200] partial, [0, 80] allowed, [80, 0] blocked."""
    source = source_edge("way_cov", ("1", "2"), ((0, 0), (200, 0)))
    graph = nx.MultiGraph()
    graph.add_node("-1", pos=position(80, 0), source_type="manual")
    graph.add_node("2", pos=position(200, 0), source_type="osm")
    add_derived_edge(
        graph,
        source,
        "-1",
        "2",
        80.0,
        200.0,
        LineString([position(80, 0), position(200, 0)]),
    )
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            "1": SourceNode("1", position(0, 0), ("1",)),
            "2": SourceNode("2", position(200, 0), ("2",)),
        },
        source_edges={"way_cov": source},
    )
    session = EditorSession(airport)

    partial = session.derive_source_preview(
        "way_cov",
        {"station_m": 0.0},
        {"station_m": 200.0},
        expected_revision=session.revision,
    ).value
    assert partial["coverage"]["status"] == "partial"
    assert partial["can_submit"] is False
    assert partial["coverage"]["covered_intervals"][0] == pytest.approx([80.0, 200.0], abs=1e-2)
    assert partial["coverage"]["missing_intervals"][0] == pytest.approx([0.0, 80.0], abs=1e-2)

    session.derive_source_edge(
        "way_cov",
        {"station_m": 0.0},
        {"station_m": 80.0},
        expected_revision=session.revision,
    )

    reversed_preview = session.derive_source_preview(
        "way_cov",
        {"station_m": 80.0},
        {"station_m": 0.0},
        expected_revision=session.revision,
    ).value
    assert reversed_preview["coverage"]["status"] == "covered"
    assert reversed_preview["can_submit"] is False
    with pytest.raises(ValueError, match="完全覆盖"):
        session.derive_source_edge(
            "way_cov",
            {"station_m": 80.0},
            {"station_m": 0.0},
            expected_revision=session.revision,
        )


def test_derive_source_scenario4_crossing_no_implicit_connect_and_explicit_attach():
    """Scenario 4: Geometric crossing does not auto-connect; explicit attach splits target edge."""
    horizontal = source_edge("horiz", ("1", "2"), ((0, 0), (100, 0)))
    vertical = source_edge("vert", ("3", "4"), ((50, -50), (50, 50)))
    graph = nx.MultiGraph()
    graph.add_node("3", pos=position(50, -50), source_type="osm")
    graph.add_node("4", pos=position(50, 50), source_type="osm")
    add_derived_edge(
        graph,
        vertical,
        "3",
        "4",
        0.0,
        100.0,
        LineString([position(50, -50), position(50, 50)]),
    )
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            "1": SourceNode("1", position(0, 0), ("1",)),
            "2": SourceNode("2", position(100, 0), ("2",)),
            "3": SourceNode("3", position(50, -50), ("3",)),
            "4": SourceNode("4", position(50, 50), ("4",)),
        },
        source_edges={"horiz": horizontal, "vert": vertical},
    )
    session = EditorSession(airport)

    # Full horizontal line crosses vertical line at (50, 0) without connecting.
    session.derive_source_edge("horiz", expected_revision=session.revision)
    assert not nx.has_path(session.graph, "1", "3")
    assert session.graph.number_of_edges() == 2

    # Undo and instead derive [0, 50] ending right on the interior of vertical edge (3, 4, 0).
    session.undo(expected_revision=session.revision)
    preview_independent = session.derive_source_preview(
        "horiz",
        {"station_m": 0.0},
        {"station_m": 50.0},
        expected_revision=session.revision,
    ).value
    assert preview_independent["end"]["action"] == "create_node"
    assert len(preview_independent["end"]["attachable_edges"]) == 1
    target_edge = preview_independent["end"]["attachable_edges"][0]["edge"]

    # Explicit attach splits target edge and shares endpoint.
    preview_attach = session.derive_source_preview(
        "horiz",
        {"station_m": 0.0},
        {"station_m": 50.0, "attach_edge": target_edge},
        expected_revision=session.revision,
    ).value
    assert preview_attach["end"]["action"] == "split_edge"

    session.derive_source_edge(
        "horiz",
        {"station_m": 0.0},
        {"station_m": 50.0, "attach_edge": target_edge},
        expected_revision=session.revision,
    )
    assert nx.has_path(session.graph, "1", "3")
    assert nx.has_path(session.graph, "1", "4")
    assert session.graph.number_of_edges() == 3

    # Single undo restores the pre-operation state.
    session.undo(expected_revision=session.revision)
    assert session.graph.number_of_edges() == 1
    assert "1" not in session.graph


def test_nearby_source_nodes_are_candidates_and_manual_merge_rewires_edges(tmp_path: Path):
    session = EditorSession(near_duplicate_crossing_graph())
    candidate = next(
        item for item in session.merge_candidates() if set(item["node_ids"]) == {"2", "6"}
    )
    assert candidate["max_distance_m"] == pytest.approx(0.04, abs=1e-3)

    session.merge_nodes(["2", "6"], canonical_node="2", expected_revision=session.revision)

    assert "6" not in session.graph
    assert session.graph.degree("2") == 4
    assert session.airport_graph.node_aliases["6"] == "2"
    assert session.airport_graph.source_edges["vertical"].geometry.wkb == (
        near_duplicate_crossing_graph().source_edges["vertical"].geometry.wkb
    )
    validate_edge_endpoints(session.airport_graph, 2)
    validate_edge_sources(session.airport_graph, 2)

    path = tmp_path / "merged.json"
    save_graph(session.airport_graph, path)
    loaded = load_graph(path)
    assert loaded.node_aliases["6"] == "2"
    assert "6" not in loaded.graph
    assert loaded.graph.degree("2") == 4

    session.undo(expected_revision=session.revision)
    assert "6" in session.graph
    assert "6" not in session.airport_graph.node_aliases


def test_internal_osm_node_is_excluded_from_merge_candidates_and_rejected():
    graph = crossing_graph()
    positions = {"6": position(10.04, 0), "7": position(10.04, -5), "8": position(10.04, 5)}
    source = source_edge("nearby", ("7", "6", "8"), ((10.04, -5), (10.04, 0), (10.04, 5)))
    graph.source_edges[source.source_id] = source
    graph.source_nodes.update(
        {
            node: SourceNode(node, node_position, (node,))
            for node, node_position in positions.items()
        }
    )
    graph.graph.add_node("7", pos=positions["7"], source_type="osm")
    graph.graph.add_node("8", pos=positions["8"], source_type="osm")
    add_derived_edge(
        graph.graph,
        source,
        "7",
        "8",
        0,
        graph.length(source.geometry),
        source.geometry,
    )
    session = EditorSession(graph)

    assert all("6" not in candidate["node_ids"] for candidate in session.merge_candidates())
    with pytest.raises(GraphObjectNotFound, match="节点不存在"):
        session.merge_nodes(["2", "6"], canonical_node="2", expected_revision=session.revision)


def test_manual_graph_node_can_be_a_merge_candidate_and_rewires_edges():
    graph = crossing_graph()
    manual = "-1"
    manual_position = position(10, 0.04)
    graph.graph.add_node(manual, pos=manual_position, source="manual")
    graph.graph.add_edge(
        manual,
        "5",
        geometry=LineString((manual_position, graph.graph.nodes["5"]["pos"])),
        first=manual,
        last="5",
        source_type="manual",
        source_segments=(SourceSegment("manual-spur", 0, 9.96),),
    )
    graph.source_edges["manual-spur"] = SourceEdge(
        "manual-spur",
        LineString((manual_position, graph.graph.nodes["5"]["pos"])),
        "manual",
    )
    session = EditorSession(graph)

    candidate = next(
        item for item in session.merge_candidates() if set(item["node_ids"]) == {"2", manual}
    )
    assert any(node["manual"] for node in candidate["nodes"])

    session.merge_nodes(["2", manual], canonical_node="2", expected_revision=session.revision)

    assert manual not in session.graph
    assert session.graph.has_edge("2", "5")
    assert session.airport_graph.node_aliases[manual] == "2"
    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)


def test_manual_snap_moves_graph_node_splits_target_and_preserves_sources(tmp_path: Path):
    graph = crossing_graph()
    positions = {"6": position(10.2, -5), "7": position(20, -5)}
    spur = source_edge("spur", ("7", "6"), ((20, -5), (10.2, -5)))
    graph.source_edges[spur.source_id] = spur
    graph.source_nodes.update(
        {
            node: SourceNode(node, node_position, (node,))
            for node, node_position in positions.items()
        }
    )
    for node, node_position in positions.items():
        graph.graph.add_node(node, pos=node_position, source_type="osm")
    add_derived_edge(graph.graph, spur, "7", "6", 0, graph.length(spur.geometry), spur.geometry)
    session = EditorSession(graph)
    original_sources = {
        source_id: source.geometry.wkb
        for source_id, source in session.airport_graph.source_edges.items()
    }

    preview = session.manual_snap_preview(
        "6", "4", "2", 0, expected_revision=session.revision
    ).value
    session.manual_snap_node_to_edge("6", "4", "2", 0, expected_revision=session.revision)

    assert preview["distance_m"] == pytest.approx(0.2, abs=1e-3)
    assert session.graph.degree("6") == 3
    assert session.graph.has_edge("4", "6")
    assert session.graph.has_edge("6", "2")
    assert {
        source_id: source.geometry.wkb
        for source_id, source in session.airport_graph.source_edges.items()
    } == original_sources
    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)

    path = tmp_path / "snapped.json"
    save_graph(session.airport_graph, path)
    loaded = load_graph(path)
    assert loaded.graph.nodes["6"]["pos"] == pytest.approx(preview["snapped_position"])
    assert loaded.graph.has_edge("4", "6")
    assert loaded.graph.has_edge("6", "2")

    session.undo(expected_revision=session.revision)
    assert session.graph.nodes["6"]["pos"] == pytest.approx(positions["6"])


def test_unpaired_half_edges_require_explicit_discard_confirmation():
    graph = crossing_graph()
    graph.graph.remove_edge("2", "5", 0)
    session = EditorSession(graph)
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value
    selected = next(candidate["pair_id"] for candidate in plan["pair_candidates"])

    with pytest.raises(ValueError, match="未配对半边"):
        session.remove_node_with_pairs("2", [selected], expected_revision=session.revision)


def test_cross_source_pair_preserves_each_sources_traversal_direction():
    graph = crossing_graph()
    graph.source_edges["right"] = source_edge("right", ("3", "2"), ((20, 0), (10, 0)))
    right = graph.graph.edges["2", "3", 0]
    right.update(
        geometry=graph.source_edges["right"].geometry,
        first="3",
        last="2",
        source_segments=(SourceSegment("right", 0, 10),),
    )
    graph.graph.remove_edge("4", "2", 0)
    graph.graph.remove_edge("2", "5", 0)
    session = EditorSession(graph)
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value

    session.remove_node_with_pairs(
        "2", [pair_id(plan, {"1", "3"})], expected_revision=session.revision
    )

    merged = next(iter(session.graph.get_edge_data("1", "3").values()))
    assert edge_source_segments(merged) == (
        SourceSegment("left", 0, 10),
        SourceSegment("right", 0, 10, reversed=True),
    )
    validate_edge_sources(session.airport_graph)


def test_composite_edge_can_be_split_again_at_an_original_osm_node():
    session = EditorSession(crossing_graph())
    session.graph.remove_edge("4", "2", 0)
    session.graph.remove_edge("2", "5", 0)
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value
    session.remove_node_with_pairs(
        "2", [pair_id(plan, {"1", "3"})], expected_revision=session.revision
    )
    key = next(iter(session.graph.get_edge_data("1", "3")))
    split_position = session.airport_graph.get_source_node("2").position

    session.split_source_edge(
        "1",
        "3",
        key,
        *split_position,
        osm_node_id="2",
        expected_revision=session.revision,
    )

    assert "2" in session.graph
    assert session.graph.has_edge("1", "2")
    assert session.graph.has_edge("2", "3")
    assert edge_source_segments(session.graph.edges["1", "2", 0]) == (SourceSegment("left", 0, 10),)
    assert edge_source_segments(session.graph.edges["2", "3", 0]) == (
        SourceSegment("right", 0, 10),
    )
    validate_edge_sources(session.airport_graph)


def test_retraced_source_uses_ordered_vertex_stations_and_selected_piece():
    source = source_edge("retraced", ("1", "2", "3"), ((0, 0), (10, 0), (0, 0)))
    graph = nx.MultiGraph()
    graph.add_node("2", pos=position(10, 0), source_type="osm")
    graph.add_node("3", pos=position(0, 0), source_type="osm")
    add_derived_edge(
        graph,
        source,
        "2",
        "3",
        10,
        20,
        LineString(source.geometry.coords[1:]),
    )
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            node: SourceNode(node, coordinate, (node,))
            for node, coordinate in (
                ("1", position(0, 0)),
                ("2", position(10, 0)),
                ("3", position(0, 0)),
            )
        },
        source_edges={source.source_id: source},
    )
    session = EditorSession(airport)

    preview = session.source_split_preview(
        "2", "3", 0, *position(5, 0), expected_revision=0
    ).value

    assert preview["manual_station_m"] == pytest.approx(15)
    assert {item["osm_node_id"]: item["source_station_m"] for item in preview["candidates"]} == {
        "2": pytest.approx(10),
        "3": pytest.approx(20),
    }
    assert session._source_nodes_in_interval("retraced", 19, 21) == ("3",)


def test_hmm_geometry_and_length_remain_stable_after_safe_manual_simplification():
    graph = crossing_graph()
    graph.graph.remove_edge("4", "2", 0)
    graph.graph.remove_edge("2", "5", 0)
    flight = Flight(
        pd.DataFrame(
            {
                "flight_id": ["test"] * 6,
                "dep_stand_position": "009",
                "org_runway": "01",
                "timestamp": pd.date_range("2026-01-01", periods=6, freq="1s"),
                "longitude": [position(x, 0)[0] for x in (1, 5, 9, 11, 15, 19)],
                "latitude": [position(x, 0)[1] for x in (1, 5, 9, 11, 15, 19)],
            }
        ),
        movement="departure",
    )
    config = MatchConfig(candidate_radius=5, max_candidates=4, gps_sigma=2)

    def match_with_od(airport_graph):
        airport_graph = airport_graph.copy()
        network = airport_graph.graph
        for u, v, x, kind, ref in (
            ("6", "1", -10, "parking_position", "009"),
            ("7", "3", 30, "runway", "01/19"),
        ):
            network.add_node(u, pos=position(x, 0))
            network.add_edge(
                u,
                v,
                aeroway=kind,
                ref=ref,
                geometry=LineString(
                    [
                        network.nodes[u]["pos"],
                        network.nodes[v]["pos"],
                    ]
                ),
            )
        airport_graph.rebuild_stand_index()
        airport_graph.rebuild_runway_interfaces()
        return Matcher(airport_graph, config).map_flight(flight)

    before = match_with_od(graph)

    session = EditorSession(graph)
    plan = session.node_deletion_plan("2", expected_revision=session.revision).value
    session.remove_node_with_pairs(
        "2", [pair_id(plan, {"1", "3"})], expected_revision=session.revision
    )
    after = match_with_od(session.airport_graph)

    assert after.total_length == pytest.approx(before.total_length, abs=1e-6)
    assert (
        session.airport_graph.project_shape(after.geometry).hausdorff_distance(
            graph.project_shape(before.geometry)
        )
        < 1e-6
    )
    assert len(after) < len(before)


def test_split_source_edge_recalculates_length_attributes():
    source = source_edge("way_len", ("1", "2"), ((0, 0), (171, 0)))
    graph = nx.MultiGraph()
    graph.add_node("1", pos=position(0, 0), source_type="osm")
    graph.add_node("2", pos=position(171, 0), source_type="osm")
    add_derived_edge(graph, source, "1", "2", 0.0, 171.0, source.geometry)
    graph.edges["1", "2", 0]["length"] = 171.0
    graph.edges["1", "2", 0]["length_m"] = 171.0
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            "1": SourceNode("1", position(0, 0), ("1",)),
            "2": SourceNode("2", position(171, 0), ("2",)),
        },
        source_edges={"way_len": source},
    )
    session = EditorSession(airport)
    mid = position(85.5, 0)

    split_node = session.split_source_edge(
        "1", "2", 0, mid[0], mid[1], osm_node_id=None, expected_revision=session.revision
    ).value

    edges = list(session.graph.edges(split_node, keys=True, data=True))
    assert len(edges) == 2
    lengths = [data["length_m"] for _u, _v, _k, data in edges]
    for _u, _v, _k, data in edges:
        geom_len = session.airport_graph.length(data["geometry"])
        assert data["length_m"] == pytest.approx(geom_len, abs=1e-3)
        assert data["length"] == pytest.approx(geom_len, abs=1e-3)
    assert sum(lengths) == pytest.approx(171.0, abs=1e-2)


def test_split_clustered_parking_edge_preserves_stand_cluster_and_undo(tmp_path: Path):
    source = SourceEdge(
        "stand_way",
        LineString([position(0, 0), position(60, 0)]),
        source_type="osm",
        osm_way_id="9001",
        osm_node_ids=("1", "2"),
        attributes={"aeroway": "parking_position", "ref": "P1"},
    )
    graph = nx.MultiGraph()
    graph.add_node("1", pos=position(0, 0), source_type="osm")
    graph.add_node("2", pos=position(60, 0), source_type="osm")
    add_derived_edge(graph, source, "1", "2", 0.0, 60.0, source.geometry)
    graph.edges["1", "2", 0]["aeroway"] = "parking_position"
    graph.edges["1", "2", 0]["ref"] = "P1"
    airport = AirportGraph(
        graph,
        PROJECTION,
        source_nodes={
            "1": SourceNode("1", position(0, 0), ("1",)),
            "2": SourceNode("2", position(60, 0), ("2",)),
        },
        source_edges={"stand_way": source},
    )
    session = EditorSession(airport)
    cluster = session.create_stand_cluster(
        [("1", "2", 0)], name="East", expected_revision=session.revision
    ).value
    mid = position(30, 0)

    split_node = session.split_source_edge(
        "1", "2", 0, mid[0], mid[1], osm_node_id=None, expected_revision=session.revision
    ).value

    updated_cluster = session.airport_graph.stand_clusters[cluster.c_id]
    assert len(updated_cluster.stands) == 2
    assert all(split_node in (u, v) for u, v, _k in updated_cluster.stands)

    saved_path = tmp_path / "clustered_split.json"
    session.save(saved_path, expected_revision=session.revision)
    reloaded = load_graph(saved_path)
    assert cluster.c_id in reloaded.stand_clusters
    assert len(reloaded.stand_clusters[cluster.c_id].stands) == 2

    session.undo(expected_revision=session.revision)
    restored_cluster = session.airport_graph.stand_clusters[cluster.c_id]
    assert restored_cluster.stands == (("1", "2", 0),)
