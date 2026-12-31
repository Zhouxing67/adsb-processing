"""Shared low-level primitives for derived edge metadata and StandCluster maintenance."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from adsb_processing.airport_surface import (
    AirportGraph,
    EdgeId,
    SourceSegment,
    StandCluster,
    canonical_edge_id,
)
from adsb_processing.airport_surface.geometry import cumulative_projected_distances
from adsb_processing.airport_surface.projected_geometry import ProjectedGeometry
from adsb_processing.airport_surface.source_chain import (
    apply_source_segments,
    source_segments_wgs84,
)

PROTECTED_EDGE_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "geometry",
        "first",
        "last",
        "source_id",
        "source_type",
        "source_start_m",
        "source_end_m",
        "source_segments",
        "osm_node_ids",
        "split_from",
        "length",
        "length_m",
    }
)


def source_nodes_in_interval(
    airport_graph: AirportGraph,
    source_id: str,
    start_m: float,
    end_m: float,
) -> tuple[Any, ...]:
    """Return the original OSM nodes covered by one interval of ``source_id``."""
    return _source_nodes_in_interval(ProjectedGeometry(airport_graph), source_id, start_m, end_m)


def _source_nodes_in_interval(
    projected: ProjectedGeometry, source_id: str, start_m: float, end_m: float
) -> tuple[Any, ...]:
    source = projected.airport_graph.get_source_edge(source_id)
    if not source.osm_node_ids:
        return ()
    stations = cumulative_projected_distances(projected.source(source_id))
    result = []
    for node_id, station in zip(source.osm_node_ids, stations):
        if start_m - 1e-3 <= station <= end_m + 1e-3:
            result.append(node_id)
    return tuple(result)


def finalize_derived_edge_data(
    airport_graph: AirportGraph,
    data: dict[str, Any],
    first: Any,
    last: Any,
    segments: Sequence[SourceSegment],
    *,
    preserve_length_fields: bool = True,
) -> dict[str, Any]:
    """Populate geometry, provenance, and length fields on a derived edge dict in-place."""
    normalized = tuple(segments)
    projected = ProjectedGeometry(airport_graph)
    geometry = source_segments_wgs84(projected, normalized, first, last)
    data["first"] = first
    data["last"] = last
    data["geometry"] = geometry
    apply_source_segments(data, normalized)

    if len(normalized) == 1:
        only = normalized[0]
        source = airport_graph.get_source_edge(only.source_id)
        data["source_type"] = source.source_type
        if source.source_type == "osm" and source.osm_node_ids:
            data["osm_node_ids"] = _source_nodes_in_interval(
                projected, only.source_id, only.source_start_m, only.source_end_m
            )
        else:
            data.pop("osm_node_ids", None)
    else:
        data.pop("osm_node_ids", None)

    length_m = float(airport_graph.length(geometry))
    if preserve_length_fields:
        if "length" in data:
            data["length"] = length_m
        if "length_m" in data:
            data["length_m"] = length_m
    return data


def remap_stand_clusters(
    airport_graph: AirportGraph,
    replacements: Mapping[EdgeId, Sequence[EdgeId]],
) -> None:
    """Remap StandCluster edges after splits (1->2), merges (2->1), rewires, or deletes."""
    if not airport_graph.stand_clusters or not replacements:
        return
    canon_map: dict[EdgeId, list[EdgeId]] = {}
    graph = airport_graph.graph
    for old_edge, new_edges in replacements.items():
        old_canon = canonical_edge_id(old_edge)
        valid_new = [
            edge
            for edge in new_edges
            if graph.has_edge(*edge) and graph.edges[edge].get("aeroway") == "parking_position"
        ]
        canon_map[old_canon] = valid_new

    updated: dict[int, StandCluster] = {}
    changed = False
    for c_id, cluster in airport_graph.stand_clusters.items():
        if not any(canonical_edge_id(edge) in canon_map for edge in cluster.stands):
            updated[c_id] = cluster
            continue
        changed = True
        next_stands: list[EdgeId] = []
        seen: set[EdgeId] = set()
        for edge in cluster.stands:
            canon = canonical_edge_id(edge)
            targets = canon_map.get(canon, [edge])
            for target in targets:
                target_canon = canonical_edge_id(target)
                if target_canon not in seen:
                    seen.add(target_canon)
                    next_stands.append(target)
        updated[c_id] = StandCluster(
            c_id=cluster.c_id,
            stands=tuple(next_stands),
            name=cluster.name,
        )
    if changed:
        airport_graph.stand_clusters = updated
