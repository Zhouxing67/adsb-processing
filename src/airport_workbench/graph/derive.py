"""Source-edge coverage, endpoint resolution, and derivation helpers for EditorSession."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from math import isfinite
from typing import Any

from shapely.geometry import LineString, Point, mapping

from airport_surface import (
    AirportGraph,
    EdgeId,
    SourceEdge,
    SourceSegment,
    canonical_edge_id,
    cumulative_distances,
    edge_source_segments,
)
from airport_surface.source_chain import geometry_from_source_interval, split_source_chain

DERIVE_ENDPOINT_CANDIDATE_TOLERANCE_M = 0.5
DERIVE_EXACT_MATCH_TOLERANCE_M = 1e-3

type RequireEdgeFn = Callable[[Any, Any, Any], tuple[Any, Any, Any]]
type NewNodeIdFn = Callable[[], str]
type SplitWithNodeFn = Callable[[Any, Any, Any, Any, int, float], list[tuple[Any, Any, Any]]]


def build_source_edges_feature_collection(airport_graph: AirportGraph) -> dict[str, Any]:
    """Return all immutable SourceEdges as a read-only GeoJSON FeatureCollection."""
    derived_counts: dict[str, int] = {source_id: 0 for source_id in airport_graph.source_edges}
    for _u, _v, _key, data in airport_graph.graph.edges(keys=True, data=True):
        for source_id in {segment.source_id for segment in edge_source_segments(data)}:
            if source_id in derived_counts:
                derived_counts[source_id] += 1

    features: list[dict[str, Any]] = []
    for source_id in sorted(airport_graph.source_edges):
        source = airport_graph.source_edges[source_id]
        length_m = float(airport_graph.project_shape(source.geometry).length)
        aeroway = source.attributes.get("aeroway")
        ref = source.attributes.get("ref")
        name = source.attributes.get("name")
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(source.geometry),
                "properties": {
                    "source_id": source.source_id,
                    "source_type": source.source_type,
                    "osm_way_id": source.osm_way_id,
                    "aeroway": str(aeroway) if aeroway is not None else None,
                    "ref": str(ref) if ref is not None else None,
                    "name": str(name) if name is not None else None,
                    "length_m": length_m,
                    "derived_edge_count": derived_counts[source_id],
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def merge_intervals(
    intervals: Sequence[tuple[float, float]], *, eps: float = 1e-3
) -> list[tuple[float, float]]:
    valid = sorted(
        (float(lo), float(hi))
        for lo, hi in intervals
        if isfinite(lo) and isfinite(hi) and hi - lo > eps
    )
    if not valid:
        return []
    merged: list[tuple[float, float]] = [valid[0]]
    for lo, hi in valid[1:]:
        prev_lo, prev_hi = merged[-1]
        if lo <= prev_hi + eps:
            merged[-1] = (prev_lo, max(prev_hi, hi))
        else:
            merged.append((lo, hi))
    return merged


def compute_source_coverage(
    airport_graph: AirportGraph, source_id: str, start_m: float, end_m: float
) -> dict[str, Any]:
    eps = 1e-3
    lo, hi = (start_m, end_m) if start_m <= end_m else (end_m, start_m)
    raw_intervals: list[tuple[float, float]] = []
    for _u, _v, _key, data in airport_graph.graph.edges(keys=True, data=True):
        for segment in edge_source_segments(data):
            if segment.source_id == source_id:
                raw_intervals.append((segment.source_start_m, segment.source_end_m))
    all_covered = merge_intervals(raw_intervals, eps=eps)

    selected_covered: list[tuple[float, float]] = []
    selected_missing: list[tuple[float, float]] = []
    if hi - lo > eps:
        cursor = lo
        for cov_lo, cov_hi in all_covered:
            if cov_hi <= lo + eps:
                continue
            if cov_lo >= hi - eps:
                break
            clip_lo = max(lo, cov_lo)
            clip_hi = min(hi, cov_hi)
            if clip_lo > cursor + eps:
                selected_missing.append((cursor, clip_lo))
            if clip_hi > clip_lo + eps:
                selected_covered.append((clip_lo, clip_hi))
            cursor = max(cursor, clip_hi)
        if hi > cursor + eps:
            selected_missing.append((cursor, hi))

    if hi - lo <= eps:
        status = "uncovered"
    elif not selected_covered:
        status = "uncovered"
    elif not selected_missing:
        status = "covered"
    else:
        status = "partial"

    def _geoms(intervals: Sequence[tuple[float, float]]) -> list[dict[str, Any]]:
        return [
            mapping(geometry_from_source_interval(airport_graph, source_id, seg_lo, seg_hi))
            for seg_lo, seg_hi in intervals
        ]

    return {
        "status": status,
        "all_covered_intervals": [[a, b] for a, b in all_covered],
        "covered_intervals": [[a, b] for a, b in selected_covered],
        "missing_intervals": [[a, b] for a, b in selected_missing],
        "all_covered_geometries": _geoms(all_covered),
        "covered_geometries": _geoms(selected_covered),
        "missing_geometries": _geoms(selected_missing),
    }


def locate_split_on_edge(
    airport_graph: AirportGraph, u: Any, v: Any, key: Any, point_proj: Point
) -> tuple[int, float] | None:
    data = airport_graph.graph.edges[u, v, key]
    segments = edge_source_segments(data)
    if not segments:
        return None
    candidates: list[tuple[float, int, SourceSegment, LineString]] = []
    for segment_index, segment in enumerate(segments):
        piece = airport_graph.project_shape(
            geometry_from_source_interval(
                airport_graph,
                segment.source_id,
                segment.source_start_m,
                segment.source_end_m,
            )
        )
        candidates.append((piece.distance(point_proj), segment_index, segment, piece))
    _dist, segment_index, segment, piece = min(candidates)
    station = max(
        segment.source_start_m,
        min(segment.source_end_m, segment.source_start_m + piece.project(point_proj)),
    )
    left_segments, right_segments = split_source_chain(segments, segment_index, station)
    if not left_segments or not right_segments:
        return None
    return segment_index, station


def resolve_derive_endpoint(
    airport_graph: AirportGraph,
    source: SourceEdge,
    projected_source: LineString,
    source_stations: list[float],
    spec: Mapping[str, Any] | None,
    default_station_m: float,
    *,
    tolerance_m: float,
    require_edge: RequireEdgeFn,
) -> dict[str, Any]:
    graph = airport_graph.graph
    total_length = float(projected_source.length)
    spec_dict = dict(spec or {})

    if spec_dict.get("station_m") is not None:
        exact_station_m = max(0.0, min(total_length, float(spec_dict["station_m"])))
    elif spec_dict.get("longitude") is not None and spec_dict.get("latitude") is not None:
        click = Point(
            airport_graph.project.transform(
                float(spec_dict["longitude"]), float(spec_dict["latitude"])
            )
        )
        exact_station_m = max(0.0, min(total_length, float(projected_source.project(click))))
    else:
        exact_station_m = max(0.0, min(total_length, float(default_station_m)))

    exact_point_proj = projected_source.interpolate(exact_station_m)
    exact_position = tuple(airport_graph.to_wgs84.transform(*exact_point_proj.coords[0]))

    all_source_osm_nodes: list[dict[str, Any]] = []
    snap_candidates: list[dict[str, Any]] = []
    for index, (osm_node_id, coordinate, node_station) in enumerate(
        zip(source.osm_node_ids, projected_source.coords, source_stations)
    ):
        canonical_id = airport_graph.canonical_node_id(osm_node_id)
        offset_m = abs(float(node_station) - exact_station_m)
        euclidean_m = Point(coordinate).distance(exact_point_proj)
        item = {
            "osm_node_id": osm_node_id,
            "id": canonical_id,
            "source_index": index,
            "source_station_m": float(node_station),
            "offset_m": offset_m,
            "position": tuple(source.geometry.coords[index][:2]),
        }
        all_source_osm_nodes.append(item)
        if euclidean_m <= tolerance_m:
            snap_candidates.append(item)
    snap_candidates.sort(key=lambda item: (item["offset_m"], item["source_index"]))

    requested_snap = spec_dict.get("snap_osm_node_id")
    selected_snap: dict[str, Any] | None = None
    if requested_snap is not None:
        canonical_req = airport_graph.canonical_node_id(requested_snap)
        matched = [
            item
            for item in all_source_osm_nodes
            if item["id"] == canonical_req or item["osm_node_id"] == requested_snap
        ]
        if not matched:
            raise ValueError(f"所选 OSM 节点 {requested_snap!r} 不属于当前 SourceEdge")
        selected_snap = min(matched, key=lambda item: item["offset_m"])
        active_station_m = float(selected_snap["source_station_m"])
        active_position = tuple(selected_snap["position"][:2])
        snap_offset_m: float | None = float(selected_snap["offset_m"])
    else:
        active_station_m = exact_station_m
        active_position = exact_position
        snap_offset_m = None

    active_point_proj = Point(airport_graph.project.transform(*active_position[:2]))

    exact_osm_node: dict[str, Any] | None = selected_snap
    if exact_osm_node is None and all_source_osm_nodes:
        nearest_osm = min(
            all_source_osm_nodes,
            key=lambda item: abs(item["source_station_m"] - active_station_m),
        )
        if (
            abs(nearest_osm["source_station_m"] - active_station_m)
            <= DERIVE_EXACT_MATCH_TOLERANCE_M
        ):
            exact_osm_node = nearest_osm

    reusable_nodes: list[dict[str, Any]] = []
    for node_id, node_data in graph.nodes(data=True):
        pos = node_data["pos"]
        node_proj = Point(airport_graph.project.transform(*pos[:2]))
        dist_m = float(node_proj.distance(active_point_proj))
        if dist_m <= DERIVE_ENDPOINT_CANDIDATE_TOLERANCE_M:
            reusable_nodes.append(
                {
                    "node_id": node_id,
                    "position": tuple(pos[:2]),
                    "distance_m": dist_m,
                    "degree": int(graph.degree(node_id)),
                    "exact_match": dist_m <= DERIVE_EXACT_MATCH_TOLERANCE_M
                    or (exact_osm_node is not None and node_id == exact_osm_node["id"]),
                }
            )
    reusable_nodes.sort(key=lambda item: (item["distance_m"], repr(item["node_id"])))

    requested_reuse = spec_dict.get("reuse_node_id")
    requested_attach = spec_dict.get("attach_edge")
    create_new_node = bool(spec_dict.get("create_new_node", False))

    if requested_reuse is not None and requested_attach is not None:
        raise ValueError("端点不能同时复用既有节点和接入现有边")
    if create_new_node and (requested_reuse is not None or requested_attach is not None):
        raise ValueError("独立建点模式不能同时指定复用节点或接入现有边")

    selected_reuse_node_id: Any | None = None
    needs_disambiguation = False
    if requested_reuse is not None:
        matched_reuse = next(
            (item for item in reusable_nodes if item["node_id"] == requested_reuse), None
        )
        if matched_reuse is None:
            raise ValueError(f"节点 {requested_reuse!r} 不在当前端点可复用候选范围内")
        selected_reuse_node_id = matched_reuse["node_id"]
    elif not create_new_node and requested_attach is None:
        exact_matches = [item for item in reusable_nodes if item["exact_match"]]
        if len(reusable_nodes) > 1 and len(exact_matches) != 1:
            needs_disambiguation = True
        elif len(exact_matches) == 1 and len(reusable_nodes) == 1:
            selected_reuse_node_id = exact_matches[0]["node_id"]
        elif len(exact_matches) > 1:
            needs_disambiguation = True
        elif len(exact_matches) == 1 and len(reusable_nodes) > 1:
            needs_disambiguation = True

    attachable_edges: list[dict[str, Any]] = []
    for eu, ev, ekey, edata in graph.edges(keys=True, data=True):
        if selected_reuse_node_id is not None and selected_reuse_node_id in (eu, ev):
            continue
        projected_edge = airport_graph.project_shape(edata["geometry"])
        dist_m = float(projected_edge.distance(active_point_proj))
        if dist_m > DERIVE_ENDPOINT_CANDIDATE_TOLERANCE_M:
            continue
        edge_station = float(projected_edge.project(active_point_proj))
        if not 0.05 < edge_station < projected_edge.length - 0.05:
            continue
        located = locate_split_on_edge(airport_graph, eu, ev, ekey, active_point_proj)
        if located is None:
            continue
        seg_idx, split_station = located
        aeroway = edata.get("aeroway")
        ref = edata.get("ref")
        attachable_edges.append(
            {
                "edge": (eu, ev, ekey),
                "aeroway": str(aeroway) if aeroway is not None else None,
                "ref": str(ref) if ref is not None else None,
                "distance_m": dist_m,
                "segment_index": seg_idx,
                "split_station_m": split_station,
            }
        )
    attachable_edges.sort(key=lambda item: (item["distance_m"], repr(item["edge"])))

    selected_attach_edge: tuple[Any, Any, Any] | None = None
    selected_attach_info: dict[str, Any] | None = None
    if requested_attach is not None:
        req_edge = require_edge(*requested_attach)
        req_canon = canonical_edge_id(req_edge)
        matched_attach = next(
            (item for item in attachable_edges if canonical_edge_id(item["edge"]) == req_canon),
            None,
        )
        if matched_attach is None:
            raise ValueError(f"所选边 {req_edge!r} 不在当前端点可接入切分范围内")
        selected_attach_edge = matched_attach["edge"]
        selected_attach_info = matched_attach

    if selected_reuse_node_id is not None:
        action = "reuse_node"
        planned_node_id: Any | None = selected_reuse_node_id
        planned_node_source = "existing"
    elif selected_attach_edge is not None:
        action = "split_edge"
        if exact_osm_node is not None and exact_osm_node["id"] not in graph:
            planned_node_id = exact_osm_node["id"]
            planned_node_source = "osm"
        else:
            planned_node_id = None
            planned_node_source = "manual"
    else:
        action = "create_node"
        if exact_osm_node is not None and exact_osm_node["id"] not in graph:
            planned_node_id = exact_osm_node["id"]
            planned_node_source = "osm"
        else:
            planned_node_id = None
            planned_node_source = "manual"

    return {
        "exact_station_m": exact_station_m,
        "exact_position": exact_position,
        "active_station_m": active_station_m,
        "active_position": active_position,
        "snap_candidates": snap_candidates,
        "selected_snap_osm_node_id": selected_snap["id"] if selected_snap is not None else None,
        "snap_offset_m": snap_offset_m,
        "reusable_nodes": reusable_nodes,
        "selected_reuse_node_id": selected_reuse_node_id,
        "attachable_edges": attachable_edges,
        "selected_attach_edge": selected_attach_edge,
        "_selected_attach_info": selected_attach_info,
        "_exact_osm_node": exact_osm_node,
        "action": action,
        "planned_node_id": planned_node_id,
        "planned_node_source": planned_node_source,
        "needs_disambiguation": needs_disambiguation,
    }


def build_derive_source_preview(
    airport_graph: AirportGraph,
    source_id: str,
    start: Mapping[str, Any] | None = None,
    end: Mapping[str, Any] | None = None,
    *,
    tolerance_m: float,
    require_edge: RequireEdgeFn,
    not_found_cls: type[Exception],
) -> dict[str, Any]:
    if source_id not in airport_graph.source_edges:
        raise not_found_cls(f"SourceEdge 不存在: {source_id!r}")
    source = airport_graph.source_edges[source_id]
    projected_source = airport_graph.project_shape(source.geometry)
    total_length = float(projected_source.length)
    source_stations = cumulative_distances(airport_graph, source.geometry)

    resolved_start = resolve_derive_endpoint(
        airport_graph,
        source,
        projected_source,
        source_stations,
        start,
        0.0,
        tolerance_m=tolerance_m,
        require_edge=require_edge,
    )
    resolved_end = resolve_derive_endpoint(
        airport_graph,
        source,
        projected_source,
        source_stations,
        end,
        total_length,
        tolerance_m=tolerance_m,
        require_edge=require_edge,
    )

    start_m = float(resolved_start["active_station_m"])
    end_m = float(resolved_end["active_station_m"])
    lo, hi = (start_m, end_m) if start_m <= end_m else (end_m, start_m)
    reversed_flag = start_m > end_m

    coverage = compute_source_coverage(airport_graph, source_id, start_m, end_m)

    preview_geometry: dict[str, Any] | None = None
    if hi - lo > 1e-3:
        sliced = geometry_from_source_interval(airport_graph, source_id, lo, hi)
        if reversed_flag:
            sliced = LineString(list(sliced.coords)[::-1])
        preview_geometry = mapping(sliced)

    block_reason: str | None = None
    if hi - lo <= 1e-3:
        block_reason = "起点和终点位置必须不同"
    elif resolved_start["needs_disambiguation"] or resolved_end["needs_disambiguation"]:
        block_reason = "端点位置存在多个可复用节点，请明确选择其一或选择独立建点"
    elif (
        resolved_start["selected_reuse_node_id"] is not None
        and resolved_start["selected_reuse_node_id"] == resolved_end["selected_reuse_node_id"]
    ):
        block_reason = "起点和终点不能复用同一个节点"
    elif coverage["status"] == "covered":
        block_reason = "该来源区间已被当前图中的派生边完全覆盖"
    elif coverage["status"] == "partial":
        block_reason = "所选区间部分已被覆盖，请调整端点至未覆盖区间后再提交"

    aeroway = source.attributes.get("aeroway")
    ref = source.attributes.get("ref")
    name = source.attributes.get("name")

    return {
        "source": {
            "source_id": source.source_id,
            "source_type": source.source_type,
            "osm_way_id": source.osm_way_id,
            "aeroway": str(aeroway) if aeroway is not None else None,
            "ref": str(ref) if ref is not None else None,
            "name": str(name) if name is not None else None,
            "length_m": total_length,
        },
        "start": resolved_start,
        "end": resolved_end,
        "source_start_m": lo,
        "source_end_m": hi,
        "length_m": max(0.0, hi - lo),
        "reversed": reversed_flag,
        "coverage": coverage,
        "preview_geometry": preview_geometry,
        "can_submit": block_reason is None,
        "block_reason": block_reason,
    }


type SplitEdgeTuple = tuple[Any, Any, Any]


def materialize_derive_endpoint(
    airport_graph: AirportGraph,
    endpoint: Mapping[str, Any],
    split_replacements: dict[EdgeId, list[SplitEdgeTuple]],
    *,
    new_node_id: NewNodeIdFn,
    split_with_existing_node: SplitWithNodeFn,
) -> tuple[Any, list[SplitEdgeTuple]]:
    graph = airport_graph.graph
    action = endpoint["action"]
    if action == "reuse_node":
        return endpoint["selected_reuse_node_id"], []

    position = tuple(endpoint["active_position"][:2])
    exact_osm = endpoint["_exact_osm_node"]
    if exact_osm is not None and exact_osm["id"] not in graph:
        node_id = exact_osm["id"]
        if node_id in airport_graph.source_nodes:
            osm_ids = airport_graph.get_source_node(node_id).osm_node_ids
        else:
            osm_ids = (exact_osm["osm_node_id"],)
        graph.add_node(
            node_id,
            pos=position,
            source_type="osm",
            osm_node_ids=osm_ids,
        )
    else:
        node_id = new_node_id()
        graph.add_node(
            node_id,
            pos=position,
            source_type="manual",
            source="manual",
        )

    changed_edges: list[tuple[Any, Any, Any]] = []
    if action == "split_edge":
        target_edge = endpoint["selected_attach_edge"]
        assert target_edge is not None
        target_canon = canonical_edge_id(target_edge)
        if graph.has_edge(*target_edge):
            info = endpoint["_selected_attach_info"]
            assert info is not None
            split_edges = split_with_existing_node(
                target_edge[0],
                target_edge[1],
                target_edge[2],
                node_id,
                int(info["segment_index"]),
                float(info["split_station_m"]),
            )
            split_replacements[target_canon] = split_edges
            changed_edges.extend(split_edges)
        elif target_canon in split_replacements:
            active_proj = Point(airport_graph.project.transform(*position))
            chosen_sub: tuple[Any, Any, Any] | None = None
            chosen_loc: tuple[int, float] | None = None
            best_dist = float("inf")
            for sub_edge in split_replacements[target_canon]:
                if not graph.has_edge(*sub_edge):
                    continue
                sub_geom = airport_graph.project_shape(graph.edges[sub_edge]["geometry"])
                dist = float(sub_geom.distance(active_proj))
                loc = locate_split_on_edge(airport_graph, *sub_edge, active_proj)
                if loc is not None and dist < best_dist:
                    best_dist = dist
                    chosen_sub = sub_edge
                    chosen_loc = loc
            if chosen_sub is None or chosen_loc is None:
                raise ValueError("无法在已被切分的现有边上定位第二个接入点")
            split_edges = split_with_existing_node(
                chosen_sub[0],
                chosen_sub[1],
                chosen_sub[2],
                node_id,
                chosen_loc[0],
                chosen_loc[1],
            )
            split_replacements[target_canon] = [
                e for e in split_replacements[target_canon] if e != chosen_sub
            ] + split_edges
            changed_edges.extend(split_edges)
        else:
            raise ValueError(f"待接入切分的边 {target_edge!r} 不存在")

    return node_id, changed_edges
