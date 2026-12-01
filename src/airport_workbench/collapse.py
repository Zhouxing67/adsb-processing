"""Node-set collapse (junction simplification) preserving immutable OSM sources."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from copy import deepcopy
from itertools import combinations
from math import isfinite
from typing import Any

from shapely.geometry import LineString, Point, mapping

from airport_surface import (
    DEFAULT_TANGENT_SAMPLE_M,
    AirportGraph,
    EdgeId,
    SourceEdge,
    SourceSegment,
    canonical_edge_id,
    edge_source_segments,
    geometry_from_source_segments,
    turn_angle_between_geometries,
    validate_edge_endpoints,
    validate_edge_sources,
)
from airport_surface.source_chain import (
    ENDPOINT_TOLERANCE_M,
    compact_source_segments,
    reverse_source_segments,
)

from .edge_ops import finalize_derived_edge_data, remap_stand_clusters
from .topology_diagnostics import (
    ANGLE_COMPARISON_TOLERANCE_DEG,
    DEFAULT_MAX_TURN_ANGLE_DEG,
)


def _validate_lon_lat(position: Sequence[float]) -> tuple[float, float]:
    if len(position) != 2:
        raise ValueError("汇聚中心坐标必须包含经度和纬度")
    lon, lat = float(position[0]), float(position[1])
    if not (isfinite(lon) and isfinite(lat) and -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        raise ValueError("汇聚中心坐标必须是有效经纬度")
    return (lon, lat)


def _select_default_hub(
    airport_graph: AirportGraph,
    members: tuple[Any, ...],
) -> Any:
    graph = airport_graph.graph
    runway_interfaces = getattr(airport_graph, "runway_interfaces", {})
    for node in members:
        if node in runway_interfaces:
            return node

    parking_incident: list[Any] = []
    for node in members:
        if any(
            data.get("aeroway") == "parking_position"
            for _, _, data in graph.edges(node, data=True)
        ):
            parking_incident.append(node)
    if parking_incident:
        return min(parking_incident, key=str)

    points = {
        node: Point(airport_graph.project.transform(*graph.nodes[node]["pos"][:2]))
        for node in members
    }
    return min(
        members,
        key=lambda node: (
            sum(points[node].distance(points[other]) for other in members),
            str(node),
        ),
    )


def _try_source_extension(
    airport_graph: AirportGraph,
    oriented_segments: tuple[SourceSegment, ...],
    v_pos: tuple[float, float],
    hub_pos: tuple[float, float],
    tolerance_m: float = 0.05,
) -> tuple[SourceSegment, ...] | None:
    """If ``hub_pos`` lies monotonically beyond ``v_pos`` on the same SourceEdge, extend cleanly."""
    if not oriented_segments:
        return None
    last_seg = oriented_segments[-1]
    source = airport_graph.source_edges.get(last_seg.source_id)
    if source is None:
        return None
    projected_source = airport_graph.project_shape(source.geometry)
    hub_pt = Point(airport_graph.project.transform(*hub_pos[:2]))
    if projected_source.distance(hub_pt) > tolerance_m:
        return None
    hub_station = float(projected_source.project(hub_pt))
    v_pt = Point(airport_graph.project.transform(*v_pos[:2]))
    if projected_source.distance(v_pt) > tolerance_m:
        return None

    if not last_seg.reversed:
        # Segment traverses start -> end; v is at source_end_m.
        if hub_station <= last_seg.source_end_m + ENDPOINT_TOLERANCE_M:
            return None
        extended = SourceSegment(last_seg.source_id, last_seg.source_start_m, hub_station, False)
    else:
        # Segment traverses end -> start; v is at source_start_m.
        if hub_station >= last_seg.source_start_m - ENDPOINT_TOLERANCE_M:
            return None
        extended = SourceSegment(last_seg.source_id, hub_station, last_seg.source_end_m, True)

    return compact_source_segments((*oriented_segments[:-1], extended))


def _edge_segments_oriented_to_inner(
    u_outer: Any,
    edge_u: Any,
    data: dict[str, Any],
) -> tuple[SourceSegment, ...]:
    segments = edge_source_segments(data)
    if not segments:
        raise ValueError("外部边缺少 source_segments")
    first = data.get("first", edge_u)
    return segments if first == u_outer else reverse_source_segments(segments)


def _build_reconnected_geometry(
    airport_graph: AirportGraph,
    oriented_segments: tuple[SourceSegment, ...],
    u_outer: Any,
    v_inner: Any,
    hub_node_id: Any | None,
    hub_pos: tuple[float, float],
    *,
    temp_bridge_id: str | None = None,
) -> tuple[str, tuple[SourceSegment, ...], LineString, SourceEdge | None]:
    """Compute reconnection strategy, segments, geometry, and optional manual bridge SourceEdge.

    Returns ``(strategy, new_segments, new_geometry, bridge_source_edge)``.
    """
    graph = airport_graph.graph
    u_pos = tuple(graph.nodes[u_outer]["pos"][:2])
    v_pos = tuple(graph.nodes[v_inner]["pos"][:2])

    if hub_node_id is not None and v_inner == hub_node_id:
        # Edge already terminates at the preserved hub node.
        geom = geometry_from_source_segments(airport_graph, oriented_segments, u_outer, hub_node_id)
        return "unchanged", oriented_segments, geom, None

    v_pt = Point(airport_graph.project.transform(*v_pos[:2]))
    h_pt = Point(airport_graph.project.transform(*hub_pos[:2]))
    dist_m = float(v_pt.distance(h_pt))

    if dist_m <= ENDPOINT_TOLERANCE_M:
        # Coincident within 1 mm: reuse existing source segments, snap endpoint to hub_pos.
        geom = geometry_from_source_segments(airport_graph, oriented_segments, u_outer, None)
        coords = list(geom.coords)
        coords[-1] = hub_pos
        return "coincident", oriented_segments, LineString(coords), None

    extended = _try_source_extension(airport_graph, oriented_segments, v_pos, hub_pos)
    if extended is not None:
        geom = geometry_from_source_segments(airport_graph, extended, u_outer, None)
        coords = list(geom.coords)
        coords[0] = u_pos
        coords[-1] = hub_pos
        return "source_extend", extended, LineString(coords), None

    # Cross-offset smooth reconnection: drop the removed inner endpoint (and any trailing
    # shape vertices inside the collapse radius around v_inner) so the edge flows cleanly
    # into hub_pos without a 90° ghost kink or 180° overlapping tail.
    base_geom = geometry_from_source_segments(airport_graph, oriented_segments, u_outer, v_inner)
    raw_coords = [tuple(pt[:2]) for pt in base_geom.coords]
    raw_coords[0] = u_pos
    raw_coords[-1] = v_pos

    # Keep u_pos and interior shape vertices that lie farther than dist_m from v_inner.
    kept_coords: list[tuple[float, float]] = [raw_coords[0]]
    for coord in raw_coords[1:-1]:
        pt = Point(airport_graph.project.transform(*coord[:2]))
        if float(pt.distance(v_pt)) > dist_m:
            kept_coords.append(coord)
    if kept_coords[-1] != hub_pos:
        kept_coords.append(hub_pos)
    if len(kept_coords) < 2:
        kept_coords = [u_pos, hub_pos]

    reconnected_geom = LineString(kept_coords)
    reconnected_len = float(airport_graph.length(reconnected_geom))
    if reconnected_len <= ENDPOINT_TOLERANCE_M:
        raise ValueError(f"外部节点 {u_outer!r} 与汇聚中心重合，无法构造有效连接边")

    bridge_id = temp_bridge_id or "__preview_bridge__"
    bridge_source = SourceEdge(
        bridge_id,
        reconnected_geom,
        "manual",
        attributes={"aeroway": "taxiway"},
    )
    new_segments = (SourceSegment(bridge_id, 0.0, reconnected_len, False),)
    return "manual_bridge", new_segments, reconnected_geom, bridge_source


def plan_collapse_nodes(
    airport_graph: AirportGraph,
    node_ids: Sequence[Any],
    hub_node_id: Any | None = None,
    hub_position: Sequence[float] | None = None,
    *,
    max_turn_angle_deg: float = DEFAULT_MAX_TURN_ANGLE_DEG,
) -> dict[str, Any]:
    """Compute a non-mutating preview plan for collapsing ``node_ids`` into one hub."""
    graph = airport_graph.graph
    members = tuple(dict.fromkeys(node_ids))
    if len(members) < 2:
        raise ValueError("至少需要选择 2 个图节点进行塌缩简化")
    missing = [node for node in members if node not in graph]
    if missing:
        raise KeyError(f"节点不存在: {missing!r}")

    if hub_node_id is not None and hub_position is not None:
        raise ValueError("hub_node_id 与 hub_position 不能同时指定")

    if hub_position is not None:
        resolved_hub_id: Any | None = None
        resolved_hub_pos = _validate_lon_lat(hub_position)
        is_new_hub = True
    else:
        if hub_node_id is None:
            resolved_hub_id = _select_default_hub(airport_graph, members)
        else:
            if hub_node_id not in members:
                raise ValueError("指定汇聚中心节点必须属于当前选区")
            resolved_hub_id = hub_node_id
        resolved_hub_pos = tuple(graph.nodes[resolved_hub_id]["pos"][:2])
        is_new_hub = False

    member_set = set(members)
    internal_edges: list[tuple[Any, Any, Any, dict[str, Any]]] = []
    external_edges: list[tuple[Any, Any, Any, Any, Any, dict[str, Any]]] = []
    for u, v, key, data in graph.edges(keys=True, data=True):
        u_in = u in member_set
        v_in = v in member_set
        if u_in and v_in:
            internal_edges.append((u, v, key, data))
        elif u_in or v_in:
            inner = u if u_in else v
            outer = v if u_in else u
            external_edges.append((outer, inner, u, v, key, data))

    warnings: list[str] = []
    parking_internal = [
        (u, v, key)
        for u, v, key, data in internal_edges
        if data.get("aeroway") == "parking_position"
    ]
    if parking_internal:
        warnings.append(
            f"选区内部包含 {len(parking_internal)} 条停机位边（parking_position），"
            "塌缩后这些机位边将被删除，请确认是否误框选"
        )

    runway_interfaces = getattr(airport_graph, "runway_interfaces", {})
    removed_runway_ifaces = [
        node for node in members if node in runway_interfaces and node != resolved_hub_id
    ]
    if removed_runway_ifaces:
        warnings.append(
            f"选区中将移除跑道接口节点 {removed_runway_ifaces!r}，建议将其设为汇聚中心或移出选区"
        )

    outer_counts: dict[Any, int] = defaultdict(int)
    for outer, *_ in external_edges:
        outer_counts[outer] += 1
    duplicate_outers = sorted(
        (outer for outer, count in outer_counts.items() if count > 1),
        key=str,
    )
    if duplicate_outers:
        labels = ", ".join(str(n) for n in duplicate_outers)
        warnings.append(
            f"外部节点 {labels} 有多条边连入选区，塌缩后将产生平行边；"
            "建议将对应分叉点一并加入选区"
        )

    reconnected: list[dict[str, Any]] = []
    for index, (outer, inner, edge_u, edge_v, key, data) in enumerate(external_edges):
        oriented = _edge_segments_oriented_to_inner(outer, edge_u, data)
        strategy, new_segments, new_geom, bridge_source = _build_reconnected_geometry(
            airport_graph,
            oriented,
            outer,
            inner,
            resolved_hub_id,
            resolved_hub_pos,
            temp_bridge_id=f"__bridge_{index}__",
        )
        reconnected.append(
            {
                "original_edge": {"u": edge_u, "v": edge_v, "key": key},
                "outer_node": outer,
                "inner_node": inner,
                "aeroway": data.get("aeroway"),
                "strategy": strategy,
                "geometry": mapping(new_geom),
                "_geometry_obj": new_geom,
                "_segments": new_segments,
                "_bridge_source": bridge_source,
                "_data": data,
            }
        )

    # Evaluate pairwise turn angles at the new hub using the exact path_map tangent rule.
    turn_checks: list[dict[str, Any]] = []
    threshold = max_turn_angle_deg + ANGLE_COMPARISON_TOLERANCE_DEG
    for left, right in combinations(reconnected, 2):
        left_outer_pos = tuple(graph.nodes[left["outer_node"]]["pos"][:2])
        right_outer_pos = tuple(graph.nodes[right["outer_node"]]["pos"][:2])
        angle = turn_angle_between_geometries(
            airport_graph,
            resolved_hub_pos,
            left["_geometry_obj"],
            left_outer_pos,
            right["_geometry_obj"],
            right_outer_pos,
            sample_m=DEFAULT_TANGENT_SAMPLE_M,
        )
        turn_checks.append(
            {
                "edge_a": left["original_edge"],
                "edge_b": right["original_edge"],
                "outer_a": left["outer_node"],
                "outer_b": right["outer_node"],
                "turn_angle_deg": round(angle, 1),
                "passable": angle <= threshold,
            }
        )
    turn_checks.sort(key=lambda item: (item["passable"], -item["turn_angle_deg"]))
    blocked_turn_count = sum(1 for item in turn_checks if not item["passable"])

    removed_nodes = [node for node in members if node != resolved_hub_id]
    internal_edge_previews = [
        {
            "edge": {"u": u, "v": v, "key": key},
            "aeroway": data.get("aeroway"),
            "geometry": mapping(data["geometry"]),
        }
        for u, v, key, data in internal_edges
        if isinstance(data.get("geometry"), LineString)
    ]

    return {
        "node_ids": list(members),
        "hub_node_id": resolved_hub_id,
        "hub_position": list(resolved_hub_pos),
        "is_new_hub": is_new_hub,
        "nodes": [
            {
                "node_id": node,
                "position": list(graph.nodes[node]["pos"][:2]),
                "degree": graph.degree(node),
                "manual": node not in airport_graph.source_nodes,
                "is_runway_interface": node in runway_interfaces,
                "has_parking_edge": any(
                    d.get("aeroway") == "parking_position"
                    for _, _, d in graph.edges(node, data=True)
                ),
            }
            for node in members
        ],
        "removed_node_ids": removed_nodes,
        "removed_internal_edges": internal_edge_previews,
        "reconnected_edges": [
            {k: v for k, v in item.items() if not k.startswith("_")}
            for item in reconnected
        ],
        "turn_checks": turn_checks,
        "blocked_turn_count": blocked_turn_count,
        "max_turn_angle_deg": max_turn_angle_deg,
        "warnings": warnings,
        "source_records_unchanged": True,
        "_plan_reconnected": reconnected,
        "_plan_internal_edges": [(u, v, key) for u, v, key, _ in internal_edges],
    }


def apply_collapse_nodes(
    airport_graph: AirportGraph,
    plan: dict[str, Any],
    *,
    revision: int,
    new_node_id: Any | None = None,
) -> tuple[Any, list[EdgeId]]:
    """Apply a validated collapse plan in-place without mutating SourceNode or OSM SourceEdge."""
    graph = airport_graph.graph
    hub_pos = tuple(plan["hub_position"][:2])
    if plan["is_new_hub"]:
        if new_node_id is None:
            raise ValueError("新建汇聚中心缺少节点 ID")
        hub_id = new_node_id
        graph.add_node(hub_id, pos=hub_pos, source="manual", source_type="manual")
    else:
        hub_id = plan["hub_node_id"]

    # Map old canonical EdgeId -> replacement EdgeIds for stand cluster preservation.
    cluster_replacements: dict[EdgeId, list[EdgeId]] = {
        canonical_edge_id((u, v, key)): [] for u, v, key in plan["_plan_internal_edges"]
    }

    # Remove all internal and external edges touching removed nodes (keep unchanged hub edges).
    for u, v, key in plan["_plan_internal_edges"]:
        if graph.has_edge(u, v, key):
            graph.remove_edge(u, v, key)

    reconnected_items: list[dict[str, Any]] = plan["_plan_reconnected"]
    for item in reconnected_items:
        if item["strategy"] == "unchanged":
            continue
        orig = item["original_edge"]
        if graph.has_edge(orig["u"], orig["v"], orig["key"]):
            graph.remove_edge(orig["u"], orig["v"], orig["key"])

    # Remove collapsed graph nodes (never touch airport_graph.source_nodes or node_aliases!).
    for node in plan["removed_node_ids"]:
        if node in graph:
            graph.remove_node(node)

    # Re-add reconnected external edges using the shared edge finalizer.
    added_edges: list[EdgeId] = []
    for index, item in enumerate(reconnected_items):
        if item["strategy"] == "unchanged":
            continue
        outer = item["outer_node"]
        orig = item["original_edge"]
        old_canonical = canonical_edge_id((orig["u"], orig["v"], orig["key"]))
        data = deepcopy(item["_data"])
        strategy = item["strategy"]

        if strategy == "manual_bridge":
            bridge_source: SourceEdge = item["_bridge_source"]
            source_id = f"manual-collapse-{revision}-{index}"
            while source_id in airport_graph.source_edges:
                source_id += "-new"
            bridge_aeroway = data.get("aeroway") or "taxiway"
            persisted_bridge = SourceEdge(
                source_id,
                bridge_source.geometry,
                "manual",
                attributes={"aeroway": bridge_aeroway},
            )
            airport_graph.source_edges[source_id] = persisted_bridge
            final_segments = tuple(
                SourceSegment(
                    source_id if seg.source_id == bridge_source.source_id else seg.source_id,
                    seg.source_start_m,
                    seg.source_end_m,
                    seg.reversed,
                )
                for seg in item["_segments"]
            )
        else:
            final_segments = item["_segments"]

        finalize_derived_edge_data(airport_graph, data, outer, hub_id, final_segments)
        key = graph.add_edge(outer, hub_id, **data)
        new_edge = (outer, hub_id, key)
        added_edges.append(new_edge)
        cluster_replacements[old_canonical] = [new_edge]

    remap_stand_clusters(airport_graph, cluster_replacements)
    validate_edge_endpoints(airport_graph, edge_ids=added_edges)
    validate_edge_sources(airport_graph, edge_ids=added_edges)
    return hub_id, added_edges
