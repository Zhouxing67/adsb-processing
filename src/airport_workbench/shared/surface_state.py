"""Cached GeoJSON and topology state builder for the airport graph workbench."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path as FilePath
from typing import Any

import networkx as nx
from shapely.geometry import LineString, MultiPolygon, Polygon, mapping
from shapely.ops import unary_union

from adsb_processing.airport_surface import AirportGraph, StandCluster
from adsb_processing.utils.json_value import to_json_value

VALIDATION_EDGE_COLORS = (
    "#406c80",
    "#9a684d",
    "#5f7660",
    "#765f7f",
    "#9a7b3f",
    "#4f6287",
    "#8a5968",
    "#4f7b78",
)


def _edge_colors(graph: Any) -> dict[tuple[Any, Any, Any], str]:
    """Greedily give incident edges strongly contrasting validation colors."""
    used_at_node: dict[Any, set[int]] = defaultdict(set)
    result: dict[tuple[Any, Any, Any], str] = {}
    for u, v, key in graph.edges(keys=True):
        unavailable = used_at_node[u] | used_at_node[v]
        color_index = 0
        while color_index in unavailable:
            color_index += 1
        used_at_node[u].add(color_index)
        used_at_node[v].add(color_index)
        result[(u, v, key)] = (
            VALIDATION_EDGE_COLORS[color_index]
            if color_index < len(VALIDATION_EDGE_COLORS)
            else f"hsl({(18 + color_index * 47) % 360} 38% 42%)"
        )
    return result


def _cluster_outline(
    airport_graph: AirportGraph,
    cluster: StandCluster,
) -> tuple[list[list[list[float]]], list[float] | None]:
    """Build compact chart-style outline rings (WGS84) and label anchor for one cluster."""
    graph = airport_graph.graph
    projected_lines = []
    for u, v, key in cluster.stands:
        if not graph.has_edge(u, v, key):
            continue
        geom = airport_graph.oriented_edge_geometry(u, v, key)
        if geom.is_empty:
            continue
        projected_lines.append(airport_graph.project_shape(geom))
    if not projected_lines:
        return [], None

    merged = unary_union(projected_lines)
    closed = merged.buffer(58.0, quad_segs=4).buffer(-38.0, quad_segs=4)
    if closed.is_empty:
        closed = merged.buffer(20.0, quad_segs=4)
    simplified = closed.simplify(6.0, preserve_topology=True)

    polygons: list[Polygon] = []
    if isinstance(simplified, Polygon) and not simplified.is_empty:
        polygons = [simplified]
    elif isinstance(simplified, MultiPolygon):
        polygons = [poly for poly in simplified.geoms if not poly.is_empty]
    if not polygons:
        return [], None

    polygons.sort(key=lambda poly: poly.area, reverse=True)
    outlines: list[list[list[float]]] = []
    for poly in polygons:
        wgs_poly = airport_graph.metric.unproject_shape(poly)
        ring = [[round(float(x), 7), round(float(y), 7)] for x, y in wgs_poly.exterior.coords]
        if len(ring) >= 4:
            outlines.append(ring)

    anchor = airport_graph.metric.unproject_shape(polygons[0].representative_point())
    label_position = [round(float(anchor.x), 7), round(float(anchor.y), 7)]
    return outlines, label_position


def build_surface_state(
    airport_graph: AirportGraph,
    save_path: FilePath,
    *,
    can_undo: bool = False,
    can_finish: bool = False,
    revision: int = 0,
) -> dict[str, Any]:
    """Serialize a surface snapshot without owning an editing or flight session."""
    graph = airport_graph.graph
    components: list[set[Any]] = sorted(nx.connected_components(graph), key=len, reverse=True)
    component_by_node = {
        node: index + 1 for index, members in enumerate(components) for node in members
    }
    dangling_count = sum(1 for _, degree in graph.degree if degree == 1)
    node_features = []
    for node, data in graph.nodes(data=True):
        longitude, latitude = data["pos"][:2]
        degree = graph.degree(node)
        color = (
            "#a34f6a"
            if degree == 0
            else "#808080"
            if data.get("source") == "manual"
            else "#b56f38"
            if degree == 1
            else "#416878"
        )
        node_features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
                "properties": {
                    "id": node,
                    "node_type": (
                        "runway_interface"
                        if airport_graph.runway_interface_at(node)
                        else "unclassified"
                    ),
                    "longitude": longitude,
                    "latitude": latitude,
                    "degree": degree,
                    "component": component_by_node[node],
                    "topology_role": (
                        "isolated" if degree == 0 else "dangling" if degree == 1 else "connected"
                    ),
                    "neighbours": ", ".join(graph.neighbors(node)),
                    "editable_attributes": to_json_value(
                        {key: value for key, value in data.items() if key != "pos"}
                    ),
                    "manual": data.get("source") == "manual",
                    "color": color,
                    "radius": 5 if degree == 0 else 4 if degree == 1 else 2.75,
                },
            }
        )

    edge_features = []
    edge_colors = _edge_colors(graph)
    for u, v, key, data in graph.edges(keys=True, data=True):
        geometry = data.get("geometry")
        if geometry is None or geometry.is_empty:
            geometry = LineString([graph.nodes[u]["pos"][:2], graph.nodes[v]["pos"][:2]])
        else:
            geometry = airport_graph.oriented_edge_geometry(u, v, key)
        cluster = airport_graph.cluster_for_edge((u, v, key))
        edge_features.append(
            {
                "type": "Feature",
                "geometry": mapping(geometry),
                "properties": {
                    "id": {"u": u, "v": v, "key": key},
                    "u": u,
                    "v": v,
                    "key": key,
                    "validation_color": edge_colors[(u, v, key)],
                    "geometry_length_m": round(airport_graph.length(geometry), 2),
                    "source_type": data.get("source_type"),
                    "aeroway": data.get("aeroway"),
                    "name": data.get("name"),
                    "ref": data.get("ref"),
                    "cluster_id": cluster.c_id if cluster is not None else None,
                    "editable_attributes": to_json_value(
                        {
                            name: value
                            for name, value in data.items()
                            if name not in {"geometry", "first", "last"}
                        }
                    ),
                },
            }
        )
    stand_clusters = []
    for cluster in sorted(
        airport_graph.stand_clusters.values(),
        key=lambda item: item.c_id,
    ):
        outlines, label_position = _cluster_outline(airport_graph, cluster)
        stand_clusters.append(
            {
                "c_id": cluster.c_id,
                "name": cluster.name,
                "stands": [{"u": u, "v": v, "key": edge_key} for u, v, edge_key in cluster.stands],
                "stand_refs": list(airport_graph.stand_refs_in_cluster(cluster.c_id)),
                "outlines": outlines,
                "label_position": label_position,
            }
        )
    return {
        "nodes": {"type": "FeatureCollection", "features": node_features},
        "edges": {"type": "FeatureCollection", "features": edge_features},
        "stand_clusters": stand_clusters,
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "flight_count": 0,
        "topology": {
            "component_count": len(components),
            "largest_component": max((len(item) for item in components), default=0),
            "dangling_count": dangling_count,
            "components": [
                {
                    "index": index,
                    "size": len(members),
                    "node_ids": list(members),
                }
                for index, members in enumerate(components, start=1)
            ],
        },
        "can_undo": can_undo,
        "can_finish": can_finish,
        "revision": revision,
        "save_path": str(save_path),
    }
