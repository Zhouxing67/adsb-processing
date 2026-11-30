"""Topology diagnostics aligned with path_map turn-angle and junction complexity rules."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from math import acos, degrees, hypot
from typing import Any

import networkx as nx
from shapely.geometry import LineString, Point

from airport_surface import AirportGraph, EdgeId, NodeId, canonical_edge_id

DEFAULT_MAX_TURN_ANGLE_DEG = 130.0
DEFAULT_TANGENT_SAMPLE_M = 2.0
DEFAULT_SHORT_EDGE_M = 60.0
DEFAULT_SHARP_TURN_SHORT_EDGE_M = 35.0
DEFAULT_MAX_JUNCTION_DIAMETER_M = 120.0
ANGLE_COMPARISON_TOLERANCE_DEG = 1e-9

type Tangent = tuple[float, float]


def edge_end_tangents(
    projected_line: LineString,
    sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
) -> tuple[Tangent, Tangent]:
    """Return ``(start_tangent, end_tangent)`` along ``projected_line`` coordinate order.

    Matches ``path_map.router._edge_tangents`` so workbench diagnostics and path matching
    evaluate identical local turn angles.
    """
    if projected_line.length <= 0:
        return (0.0, 0.0), (0.0, 0.0)
    distance = min(sample_m, projected_line.length)
    start = Point(projected_line.coords[0])
    end = Point(projected_line.coords[-1])
    start_sample = projected_line.interpolate(distance)
    end_sample = projected_line.interpolate(projected_line.length - distance)
    start_tangent = (start_sample.x - start.x, start_sample.y - start.y)
    end_tangent = (end.x - end_sample.x, end.y - end_sample.y)
    return start_tangent, end_tangent


def oriented_projected_line(
    airport_graph: AirportGraph,
    geometry: LineString,
    start_pos: tuple[float, float],
    end_pos: tuple[float, float],
) -> LineString:
    """Return ``geometry`` in projected meters oriented from ``start_pos`` to ``end_pos``."""
    projected = airport_graph.project_shape(geometry)
    start_pt = Point(airport_graph.project.transform(*start_pos[:2]))
    end_pt = Point(airport_graph.project.transform(*end_pos[:2]))
    first_pt = Point(projected.coords[0])
    last_pt = Point(projected.coords[-1])
    forward = first_pt.distance(start_pt) + last_pt.distance(end_pt)
    reverse = first_pt.distance(end_pt) + last_pt.distance(start_pt)
    if reverse < forward:
        return LineString(list(projected.coords)[::-1])
    return projected


def turn_angle_between_vectors(incoming: Tangent, outgoing: Tangent) -> float:
    """Return turn angle in degrees (0 = straight ahead, 180 = U-turn)."""
    norm_in = hypot(*incoming)
    norm_out = hypot(*outgoing)
    if norm_in == 0.0 or norm_out == 0.0:
        return 0.0
    cosine = (incoming[0] * outgoing[0] + incoming[1] * outgoing[1]) / (norm_in * norm_out)
    return degrees(acos(max(-1.0, min(1.0, cosine))))


def turn_angle_at_node(
    airport_graph: AirportGraph,
    node_pos: tuple[float, float],
    geom_a: LineString,
    outer_a_pos: tuple[float, float],
    geom_b: LineString,
    outer_b_pos: tuple[float, float],
    *,
    sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
) -> float:
    """Compute local turn angle (deg) traversing ``outer_a -> node -> outer_b``."""
    line_a = oriented_projected_line(airport_graph, geom_a, outer_a_pos, node_pos)
    line_b = oriented_projected_line(airport_graph, geom_b, node_pos, outer_b_pos)
    _, incoming = edge_end_tangents(line_a, sample_m)
    outgoing, _ = edge_end_tangents(line_b, sample_m)
    return turn_angle_between_vectors(incoming, outgoing)


def compute_topology_diagnostics(
    airport_graph: AirportGraph,
    *,
    max_turn_angle_deg: float = DEFAULT_MAX_TURN_ANGLE_DEG,
    tangent_sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
    short_edge_m: float = DEFAULT_SHORT_EDGE_M,
    sharp_turn_short_edge_m: float = DEFAULT_SHARP_TURN_SHORT_EDGE_M,
    max_junction_diameter_m: float = DEFAULT_MAX_JUNCTION_DIAMETER_M,
) -> dict[str, Any]:
    """Scan the full graph for turn-angle bottlenecks and micro-cycle complex junctions."""
    graph = airport_graph.graph
    projected_positions: dict[NodeId, Point] = {
        node: Point(airport_graph.project.transform(*data["pos"][:2]))
        for node, data in graph.nodes(data=True)
    }

    # Precompute projected edge lengths and outward tangents from each endpoint.
    # For an edge incident to node `n` with opposite endpoint `outer`:
    #   outward_tangent(n, edge) = start_tangent of line oriented (n -> outer)
    #   incoming_tangent(edge, n) = -outward_tangent(n, edge)
    edge_lengths: dict[EdgeId, float] = {}
    edge_aeroways: dict[EdgeId, str | None] = {}
    outward_tangents: dict[tuple[NodeId, EdgeId], Tangent] = {}

    for u, v, key, data in graph.edges(keys=True, data=True):
        edge_id = canonical_edge_id((u, v, key))
        geometry = data.get("geometry")
        if not isinstance(geometry, LineString) or geometry.is_empty:
            continue
        u_pos = tuple(graph.nodes[u]["pos"][:2])
        v_pos = tuple(graph.nodes[v]["pos"][:2])
        projected = oriented_projected_line(airport_graph, geometry, u_pos, v_pos)
        edge_lengths[edge_id] = float(projected.length)
        raw_aeroway = data.get("aeroway")
        edge_aeroways[edge_id] = (
            raw_aeroway.strip()
            if isinstance(raw_aeroway, str) and raw_aeroway.strip()
            else None
        )
        start_tan, end_tan = edge_end_tangents(projected, tangent_sample_m)
        outward_tangents[(u, edge_id)] = start_tan
        outward_tangents[(v, edge_id)] = (-end_tan[0], -end_tan[1])

    # 1. Full sharp-turn scan (no hiding; caller / UI filters as needed).
    sharp_turns: list[dict[str, Any]] = []
    sharp_turns_by_node: dict[NodeId, int] = defaultdict(int)
    threshold = max_turn_angle_deg + ANGLE_COMPARISON_TOLERANCE_DEG

    for node in sorted(graph.nodes, key=str):
        incident = [
            canonical_edge_id((u, v, key))
            for u, v, key in graph.edges(node, keys=True)
            if canonical_edge_id((u, v, key)) in edge_lengths
        ]
        if len(incident) < 2:
            continue
        node_pos = list(graph.nodes[node]["pos"][:2])
        for edge_a, edge_b in combinations(incident, 2):
            out_a = outward_tangents[(node, edge_a)]
            out_b = outward_tangents[(node, edge_b)]
            # Traversing outer_a -> node -> outer_b: incoming = -out_a, outgoing = out_b.
            angle = turn_angle_between_vectors((-out_a[0], -out_a[1]), out_b)
            if angle <= threshold:
                continue
            len_a = edge_lengths[edge_a]
            len_b = edge_lengths[edge_b]
            min_len = min(len_a, len_b)
            outer_a = edge_a[1] if edge_a[0] == node else edge_a[0]
            outer_b = edge_b[1] if edge_b[0] == node else edge_b[0]
            involves_parking = (
                edge_aeroways[edge_a] == "parking_position"
                or edge_aeroways[edge_b] == "parking_position"
            )
            involves_short_edge = min_len <= sharp_turn_short_edge_m
            suggested = [node]
            if len_a <= sharp_turn_short_edge_m and edge_aeroways[edge_a] != "parking_position":
                suggested.append(outer_a)
            if len_b <= sharp_turn_short_edge_m and edge_aeroways[edge_b] != "parking_position":
                suggested.append(outer_b)
            suggested_nodes = list(dict.fromkeys(suggested))
            sharp_turns_by_node[node] += 1
            issue_id = (
                f"st:{node}:{edge_a[0]}-{edge_a[1]}-{edge_a[2]}"
                f":{edge_b[0]}-{edge_b[1]}-{edge_b[2]}"
            )
            sharp_turns.append(
                {
                    "issue_id": issue_id,
                    "node_id": node,
                    "position": node_pos,
                    "edge_a": {"u": edge_a[0], "v": edge_a[1], "key": edge_a[2]},
                    "edge_b": {"u": edge_b[0], "v": edge_b[1], "key": edge_b[2]},
                    "turn_angle_deg": round(angle, 1),
                    "min_edge_length_m": round(min_len, 2),
                    "involves_parking": involves_parking,
                    "involves_short_edge": involves_short_edge,
                    "suggested_nodes": suggested_nodes,
                }
            )

    sharp_turns.sort(
        key=lambda item: (-item["turn_angle_deg"], item["min_edge_length_m"], str(item["node_id"]))
    )

    # 2. Complex junctions: 2-edge-connected components (cycles) in the short-edge subgraph.
    short_graph = nx.Graph()
    short_multiedge_counts: dict[tuple[NodeId, NodeId], int] = defaultdict(int)
    for (u, v, _key), length in edge_lengths.items():
        if u == v or length > short_edge_m:
            continue
        if edge_aeroways[(u, v, _key)] == "parking_position":
            continue
        short_graph.add_edge(u, v)
        pair = (u, v) if str(u) <= str(v) else (v, u)
        short_multiedge_counts[pair] += 1

    # Remove bridges so only edges participating in at least one short cycle remain.
    bridges = set(nx.bridges(short_graph))
    cycle_graph = short_graph.copy()
    for u, v in bridges:
        pair = (u, v) if str(u) <= str(v) else (v, u)
        # Keep parallel short edges as a cycle even if simple graph views them as a single bridge.
        if short_multiedge_counts[pair] < 2:
            cycle_graph.remove_edge(u, v)

    complex_junctions: list[dict[str, Any]] = []
    for component in nx.connected_components(cycle_graph):
        if len(component) < 2:
            continue
        members = sorted(component, key=str)
        # Compute diameter in projected meters.
        diameter = max(
            (
                projected_positions[left].distance(projected_positions[right])
                for left, right in combinations(members, 2)
            ),
            default=0.0,
        )
        if diameter > max_junction_diameter_m:
            continue
        member_set = set(members)
        internal_edges = [
            (u, v, key)
            for u, v, key in graph.edges(keys=True)
            if u in member_set and v in member_set
        ]
        if len(internal_edges) < len(members):
            continue
        cycle_count = len(internal_edges) - len(members) + 1
        lons = [graph.nodes[n]["pos"][0] for n in members]
        lats = [graph.nodes[n]["pos"][1] for n in members]
        center = [sum(lons) / len(lons), sum(lats) / len(lats)]
        internal_sharp = sum(sharp_turns_by_node.get(n, 0) for n in members)
        complex_junctions.append(
            {
                "cluster_id": f"cj:{members[0]}:{len(members)}",
                "node_ids": members,
                "edge_count": len(internal_edges),
                "cycle_count": cycle_count,
                "diameter_m": round(diameter, 1),
                "center": center,
                "internal_sharp_turn_count": internal_sharp,
            }
        )

    complex_junctions.sort(
        key=lambda item: (
            -item["cycle_count"],
            -len(item["node_ids"]),
            item["diameter_m"],
            item["cluster_id"],
        )
    )

    return {
        "max_turn_angle_deg": max_turn_angle_deg,
        "short_edge_m": short_edge_m,
        "sharp_turns": sharp_turns,
        "complex_junctions": complex_junctions,
    }
