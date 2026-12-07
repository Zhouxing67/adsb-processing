"""Tests for topology diagnostics (sharp turns & complex junctions) and node-set collapse."""

from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from airport_surface import (
    AirportGraph,
    GraphMetadata,
    SourceEdge,
    SourceNode,
    SourceSegment,
    StandCluster,
    load_graph,
    save_graph,
    validate_edge_endpoints,
    validate_edge_sources,
)
from airport_workbench import EditorSession
from airport_workbench.graph.editor import GraphObjectNotFound

PROJECTION = Proj(proj="tmerc", lat_0=40.0, lon_0=116.0, units="m")
TO_WGS84 = Transformer.from_proj(PROJECTION, AirportGraph.wgs84, always_xy=True)


def _pos(x: float, y: float) -> tuple[float, float]:
    lon, lat = TO_WGS84.transform(x, y)
    return (float(lon), float(lat))


def _make_source_edge(
    source_id: str,
    node_ids: tuple[str, ...],
    xy_coords: tuple[tuple[float, float], ...],
    *,
    aeroway: str = "taxiway",
) -> SourceEdge:
    wgs84_coords = [_pos(x, y) for x, y in xy_coords]
    return SourceEdge(
        source_id=source_id,
        geometry=LineString(wgs84_coords),
        source_type="osm",
        osm_node_ids=node_ids,
        attributes={"aeroway": aeroway},
    )


def _add_segment_edge(
    ag: AirportGraph,
    source: SourceEdge,
    u: str,
    v: str,
    start_m: float,
    end_m: float,
    coords: list[tuple[float, float]],
) -> tuple[str, str, int]:
    key = ag.graph.add_edge(
        u,
        v,
        geometry=LineString(coords),
        first=u,
        last=v,
        aeroway=source.attributes.get("aeroway", "taxiway"),
        source_type=source.source_type,
        source_segments=(SourceSegment(source.source_id, start_m, end_m, False),),
    )
    return (u, v, key)


def _build_deadend_pair_graph() -> AirportGraph:
    """Two dead-end edges 1--2 and 3--4 with nodes 2 and 3 0.4 m apart."""
    coords = {
        "1": _pos(0.0, 0.0),
        "2": _pos(20.0, 0.0),
        "3": _pos(20.4, 0.0),
        "4": _pos(40.4, 0.0),
    }
    s_12 = _make_source_edge("way-12", ("1", "2"), ((0.0, 0.0), (20.0, 0.0)))
    s_34 = _make_source_edge("way-34", ("3", "4"), ((20.4, 0.0), (40.4, 0.0)))
    g = nx.MultiGraph()
    source_nodes = {}
    for nid, pos in coords.items():
        g.add_node(nid, pos=pos, source_type="osm", osm_node_ids=(nid,))
        source_nodes[nid] = SourceNode(nid, pos, (nid,), {"osm_tag": f"orig-{nid}"})
    ag = AirportGraph(
        g,
        PROJECTION,
        source_nodes=source_nodes,
        source_edges={"way-12": s_12, "way-34": s_34},
        metadata=GraphMetadata(airport="TEST"),
    )
    _add_segment_edge(ag, s_12, "1", "2", 0.0, ag.length(s_12.geometry), [coords["1"], coords["2"]])
    _add_segment_edge(ag, s_34, "3", "4", 0.0, ag.length(s_34.geometry), [coords["3"], coords["4"]])
    return ag


# Node IDs for symmetric flare junction test:
# 10=N_out, 11=N, 12=H(stand junction), 13=S, 14=S_out, 20=W_out, 21=W, 30=Stand
N_OUT, N_NODE, H_NODE, S_NODE, S_OUT = "10", "11", "12", "13", "14"
W_OUT, W_NODE, STAND_NODE = "20", "21", "30"


def _build_flare_junction_graph() -> AirportGraph:
    """Symmetric Y-flare on a N-S taxiway with an east parking_position attached at H."""
    xy = {
        N_OUT: (0.0, 60.0),
        N_NODE: (0.0, 15.0),
        H_NODE: (0.0, 0.0),
        S_NODE: (0.0, -15.0),
        S_OUT: (0.0, -60.0),
        W_OUT: (-60.0, 0.0),
        W_NODE: (-20.0, 0.0),
        STAND_NODE: (40.0, 0.0),
    }
    coords = {k: _pos(*v) for k, v in xy.items()}

    s_ns = _make_source_edge(
        "way-ns",
        (N_OUT, N_NODE, H_NODE, S_NODE, S_OUT),
        (xy[N_OUT], xy[N_NODE], xy[H_NODE], xy[S_NODE], xy[S_OUT]),
    )
    s_west = _make_source_edge("way-west", (W_OUT, W_NODE), (xy[W_OUT], xy[W_NODE]))
    s_flare_n = _make_source_edge(
        "way-flare-n", (W_NODE, N_NODE), (xy[W_NODE], (-8.0, 4.0), xy[N_NODE])
    )
    s_flare_s = _make_source_edge(
        "way-flare-s", (W_NODE, S_NODE), (xy[W_NODE], (-8.0, -4.0), xy[S_NODE])
    )
    s_stand = _make_source_edge(
        "way-stand",
        (H_NODE, STAND_NODE),
        (xy[H_NODE], xy[STAND_NODE]),
        aeroway="parking_position",
    )

    g = nx.MultiGraph()
    source_nodes = {}
    for nid, pos in coords.items():
        g.add_node(nid, pos=pos, source_type="osm", osm_node_ids=(nid,))
        source_nodes[nid] = SourceNode(nid, pos, (nid,))

    ag = AirportGraph(
        g,
        PROJECTION,
        source_nodes=source_nodes,
        source_edges={
            "way-ns": s_ns,
            "way-west": s_west,
            "way-flare-n": s_flare_n,
            "way-flare-s": s_flare_s,
            "way-stand": s_stand,
        },
        metadata=GraphMetadata(airport="TEST"),
    )

    _add_segment_edge(ag, s_ns, N_OUT, N_NODE, 0.0, 45.0, [coords[N_OUT], coords[N_NODE]])
    _add_segment_edge(ag, s_ns, N_NODE, H_NODE, 45.0, 60.0, [coords[N_NODE], coords[H_NODE]])
    _add_segment_edge(ag, s_ns, H_NODE, S_NODE, 60.0, 75.0, [coords[H_NODE], coords[S_NODE]])
    _add_segment_edge(ag, s_ns, S_NODE, S_OUT, 75.0, 120.0, [coords[S_NODE], coords[S_OUT]])
    _add_segment_edge(
        ag,
        s_west,
        W_OUT,
        W_NODE,
        0.0,
        ag.length(s_west.geometry),
        [coords[W_OUT], coords[W_NODE]],
    )
    _add_segment_edge(
        ag,
        s_flare_n,
        W_NODE,
        N_NODE,
        0.0,
        ag.length(s_flare_n.geometry),
        list(s_flare_n.geometry.coords),
    )
    _add_segment_edge(
        ag,
        s_flare_s,
        W_NODE,
        S_NODE,
        0.0,
        ag.length(s_flare_s.geometry),
        list(s_flare_s.geometry.coords),
    )
    stand_edge = _add_segment_edge(
        ag,
        s_stand,
        H_NODE,
        STAND_NODE,
        0.0,
        ag.length(s_stand.geometry),
        [coords[H_NODE], coords[STAND_NODE]],
    )
    ag.stand_clusters[1] = StandCluster(c_id=1, stands=(stand_edge,), name="Gate 1")
    return ag


def test_collapse_deadend_pair_preserves_immutable_source_nodes(tmp_path: Path) -> None:
    ag = _build_deadend_pair_graph()
    orig_source_node_2 = ag.source_nodes["2"]
    orig_source_node_3 = ag.source_nodes["3"]
    orig_way_34_wkb = ag.source_edges["way-34"].geometry.wkb

    session = EditorSession(ag)
    preview = session.collapse_nodes_preview(
        ["2", "3"], hub_node_id="2", expected_revision=session.revision
    ).value
    assert preview["hub_node_id"] == "2"
    assert preview["removed_node_ids"] == ["3"]
    assert preview["blocked_turn_count"] == 0
    assert preview["source_records_unchanged"] is True

    result = session.collapse_nodes(["2", "3"], hub_node_id="2", expected_revision=session.revision)
    assert result.value == "2"
    assert "3" not in session.graph
    assert session.graph.has_edge("1", "2")
    assert session.graph.has_edge("2", "4")
    assert session.graph.degree("2") == 2

    # Immutable source records must remain completely untouched.
    assert session.airport_graph.source_nodes["2"] == orig_source_node_2
    assert session.airport_graph.source_nodes["3"] == orig_source_node_3
    assert "3" not in session.airport_graph.node_aliases
    assert session.airport_graph.source_edges["way-34"].geometry.wkb == orig_way_34_wkb

    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)

    out = tmp_path / "collapsed.json"
    save_graph(session.airport_graph, out)
    loaded = load_graph(out)
    assert loaded.graph.has_edge("2", "4")
    assert "3" in loaded.source_nodes

    session.undo(expected_revision=session.revision)
    assert "3" in session.graph
    assert session.graph.has_edge("3", "4")


def test_diagnostics_and_collapse_resolve_symmetric_flare_junction() -> None:
    session = EditorSession(_build_flare_junction_graph())

    # Before collapse: sharp turns and one complex junction cluster {W, N, H, S}.
    diag_before = session.topology_diagnostics(max_turn_angle_deg=130.0, short_edge_m=60.0)
    assert len(diag_before["sharp_turns"]) >= 2
    assert len(diag_before["complex_junctions"]) == 1
    cluster = diag_before["complex_junctions"][0]
    assert set(cluster["node_ids"]) == {W_NODE, N_NODE, H_NODE, S_NODE}

    # Preview auto-selects parking-incident node H, extends N/S along way-ns, bridges W->H.
    preview = session.collapse_nodes_preview(
        cluster["node_ids"], expected_revision=session.revision
    ).value
    assert preview["hub_node_id"] == H_NODE
    assert preview["blocked_turn_count"] == 0
    strategies = {item["outer_node"]: item["strategy"] for item in preview["reconnected_edges"]}
    assert strategies == {
        N_OUT: "source_extend",
        S_OUT: "source_extend",
        W_OUT: "manual_bridge",
        STAND_NODE: "unchanged",
    }

    # Confirm collapse.
    session.collapse_nodes(cluster["node_ids"], expected_revision=session.revision)
    assert set(session.graph.nodes) == {N_OUT, S_OUT, W_OUT, STAND_NODE, H_NODE}
    assert session.graph.degree(H_NODE) == 4
    assert 1 in session.airport_graph.stand_clusters

    # SourceNodes for removed graph nodes remain immutable.
    for nid in (W_NODE, N_NODE, H_NODE, S_NODE):
        assert nid in session.airport_graph.source_nodes

    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)

    # After collapse: zero sharp turns, zero complex junctions!
    diag_after = session.topology_diagnostics(max_turn_angle_deg=130.0, short_edge_m=60.0)
    assert diag_after["sharp_turns"] == []
    assert diag_after["complex_junctions"] == []


def test_collapse_with_custom_hub_position_and_validation_guards() -> None:
    session = EditorSession(_build_flare_junction_graph())
    custom_pos = _pos(-5.0, 0.0)

    preview = session.collapse_nodes_preview(
        [W_NODE, N_NODE, H_NODE, S_NODE],
        hub_position=custom_pos,
        expected_revision=session.revision,
    ).value
    assert preview["is_new_hub"] is True
    assert preview["hub_node_id"] is None
    assert preview["blocked_turn_count"] == 0

    result = session.collapse_nodes(
        [W_NODE, N_NODE, H_NODE, S_NODE],
        hub_position=custom_pos,
        expected_revision=session.revision,
    )
    new_hub = result.value
    assert new_hub in session.graph
    assert session.graph.degree(new_hub) == 4
    validate_edge_endpoints(session.airport_graph)
    validate_edge_sources(session.airport_graph)

    with pytest.raises(ValueError, match="至少需要选择 2 个图节点"):
        session.collapse_nodes_preview([new_hub], expected_revision=session.revision)
    with pytest.raises(GraphObjectNotFound, match="节点不存在"):
        session.collapse_nodes_preview([new_hub, "9999"], expected_revision=session.revision)
    with pytest.raises(ValueError, match="不能同时指定"):
        session.collapse_nodes_preview(
            [new_hub, N_OUT],
            hub_node_id=new_hub,
            hub_position=custom_pos,
            expected_revision=session.revision,
        )


def test_manual_bridge_reconnects_smoothly_without_ghost_kink() -> None:
    """Reconnecting a straight side branch to an offset hub must not leave a 90-deg kink."""
    session = EditorSession(_build_flare_junction_graph())
    # Collapse {N, H} into N (15 m north of H); east stand edge (Stand -> H) must connect
    # directly Stand -> N rather than turning 90 deg at the removed H node and overlapping N-H.
    preview = session.collapse_nodes_preview(
        [N_NODE, H_NODE], hub_node_id=N_NODE, expected_revision=session.revision
    ).value
    stand_reconnected = next(
        item for item in preview["reconnected_edges"] if item["outer_node"] == STAND_NODE
    )
    assert stand_reconnected["strategy"] == "manual_bridge"
    assert len(stand_reconnected["geometry"]["coordinates"]) == 2
    # Must not produce a 180-deg overlapping tail against the N-S main line.
    stand_turns = [
        check
        for check in preview["turn_checks"]
        if STAND_NODE in {check["outer_a"], check["outer_b"]}
    ]
    assert all(check["turn_angle_deg"] < 150.0 for check in stand_turns)


def test_shared_edge_primitives_preserve_metadata_and_stand_clusters() -> None:
    session = EditorSession(_build_flare_junction_graph())

    # 1. Collapse manual_bridge updates source_type/source_id and clears stale osm_node_ids.
    session.collapse_nodes([W_NODE, N_NODE, H_NODE, S_NODE], expected_revision=session.revision)
    west_data = session.graph.edges[W_OUT, H_NODE, 0]
    assert west_data["source_type"] == "manual"
    assert "osm_node_ids" not in west_data
    assert "source_id" not in west_data
    assert west_data["source_segments"][0].source_id.startswith("manual-collapse-")

    # 2. Split parking_position edge then merge it back via remove_node_with_pairs:
    #    StandCluster membership must survive both split and merge.
    mid_lon, mid_lat = _pos(20.0, 0.0)
    split_node = session.split_source_edge(
        H_NODE, STAND_NODE, 0, mid_lon, mid_lat, expected_revision=session.revision
    ).value
    assert len(session.airport_graph.stand_clusters[1].stands) == 2

    plan = session.node_deletion_plan(split_node, expected_revision=session.revision).value
    pair_ids = [item["pair_id"] for item in plan["pair_candidates"] if item["recommended"]]
    session.remove_node_with_pairs(split_node, pair_ids, expected_revision=session.revision)
    assert len(session.airport_graph.stand_clusters[1].stands) == 1

    # 3. Changing aeroway away from parking_position prunes it from StandCluster,
    #    bumps topology_revision, and preserves length fields.
    stand_edge = session.airport_graph.stand_clusters[1].stands[0]
    session.graph.edges[stand_edge]["length"] = 40.0
    topo_rev_before = session.topology_revision
    session.update_edge_attributes(
        *stand_edge,
        {"aeroway": "taxiway", "ref": "A"},
        expected_revision=session.revision,
    )
    assert session.topology_revision == topo_rev_before + 1
    assert session.graph.edges[stand_edge]["length"] == 40.0
    assert session.airport_graph.stand_clusters[1].stands == ()


def test_airport_graph_turn_angle_matches_router() -> None:
    from path_map.engine.candidates import CandidateIndex
    from path_map.engine.router import DirectedNetworkRouter

    ag = _build_flare_junction_graph()
    router = DirectedNetworkRouter(CandidateIndex(ag))

    # Compare straight (N -> H -> S), right-angle (N -> H -> Stand), and sharp flare (H -> N -> W).
    cases = [
        ((N_NODE, H_NODE, 0), (H_NODE, S_NODE, 0), H_NODE, 0.0),
        ((N_NODE, H_NODE, 0), (H_NODE, STAND_NODE, 0), H_NODE, 90.0),
        ((H_NODE, N_NODE, 0), (N_NODE, W_NODE, 0), N_NODE, None),
    ]
    for edge_a, edge_b, via, expected in cases:
        ag_angle = ag.turn_angle(edge_a, edge_b, via)
        router_angle = router.turn_angle(edge_a, edge_b)
        assert ag_angle == pytest.approx(router_angle, abs=1e-6)
        if expected is not None:
            assert ag_angle == pytest.approx(expected, abs=0.5)


def test_collapse_cuts_only_the_traversal_tail_of_a_returning_branch() -> None:
    ag = _build_deadend_pair_graph()
    # Node 3 is the removed endpoint. The earlier bend is inside the
    # displacement radius but separated from the cut by a long detour.
    source = _make_source_edge("way-34", (), ((20.4, 0), (25, 2), (20.5, 0), (40.4, 0)))
    ag.source_edges[source.source_id] = source
    data = ag.graph.edges["3", "4", 0]
    data.update(
        geometry=source.geometry,
        source_segments=(SourceSegment(source.source_id, 0, ag.length(source.geometry)),),
    )
    session = EditorSession(ag)
    preview = session.collapse_nodes_preview(["2", "3"], hub_node_id="2", expected_revision=0).value
    branch = next(edge for edge in preview["reconnected_edges"] if edge["outer_node"] == "4")
    session.collapse_nodes(["2", "3"], hub_node_id="2", expected_revision=0)
    result = session.graph.edges["4", "2", 0]
    prefix, tail = result["source_segments"]
    assert prefix.source_id == "way-34" and prefix.reversed
    assert prefix.source_start_m == pytest.approx(0.4)
    assert session.airport_graph.source_edges[tail.source_id].source_type == "manual"
    assert result["source_type"] == "composite"
    assert result["geometry"].equals_exact(LineString(branch["geometry"]["coordinates"]), 1e-10)
    assert result["geometry"].coords[1] == pytest.approx(_pos(20.5, 0), abs=1e-10)
    validate_edge_sources(session.airport_graph)
