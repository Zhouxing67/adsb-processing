"""Node deletion planning and half-edge pair reconnection helpers for EditorSession."""

from __future__ import annotations

from copy import deepcopy
from itertools import combinations
from math import acos, degrees
from typing import Any, Sequence, TypedDict

from shapely.geometry import Point, mapping

from airport_surface import (
    AirportGraph,
    EdgeId,
    SourceSegment,
    edge_source_segments,
    geometry_from_source_segments,
    validate_edge_endpoints,
    validate_edge_sources,
)
from airport_surface.source_chain import compact_source_segments, reverse_source_segments

from .edge_ops import (
    PROTECTED_EDGE_ATTRIBUTES,
    finalize_derived_edge_data,
    remap_stand_clusters,
)

BUSINESS_BOUNDARY_ERROR = "该节点连接不同业务类型的边，必须保留"


class _NodeDeletionCandidate(TypedDict):
    pair_id: str
    left: str
    right: str
    endpoints: list[Any]
    source_ids: list[str]
    same_source: bool
    angle_degrees: float
    geometry: dict[str, Any]
    recommended: bool


def incident_records(airport_graph: AirportGraph, node: Any) -> list[dict[str, Any]]:
    records = []
    for index, (u, v, key, data) in enumerate(
        airport_graph.graph.edges(node, keys=True, data=True)
    ):
        outer = v if u == node else u
        records.append(
            {
                "half_id": f"h{index}",
                "outer": outer,
                "u": u,
                "v": v,
                "key": key,
                "data": data,
            }
        )
    return records


def _segments_between(record: dict[str, Any], start: Any) -> tuple[SourceSegment, ...]:
    segments = edge_source_segments(record["data"])
    if not segments:
        raise ValueError(f"边 {(record['u'], record['v'], record['key'])!r} 没有来源片段")
    return (
        segments
        if record["data"].get("first", record["u"]) == start
        else reverse_source_segments(segments)
    )


def _pair_angle(
    airport_graph: AirportGraph, node: Any, left: dict[str, Any], right: dict[str, Any]
) -> float:
    center = Point(airport_graph.project.transform(*airport_graph.graph.nodes[node]["pos"][:2]))

    def outward(record: dict[str, Any]) -> tuple[float, float]:
        line = airport_graph.project_shape(record["data"]["geometry"])
        start = Point(line.coords[0])
        coordinates = list(line.coords)
        if start.distance(center) > Point(line.coords[-1]).distance(center):
            coordinates.reverse()
        for coordinate in coordinates[1:]:
            dx, dy = coordinate[0] - center.x, coordinate[1] - center.y
            if dx * dx + dy * dy > 1e-8:
                return dx, dy
        return 0.0, 0.0

    lx, ly = outward(left)
    rx, ry = outward(right)
    denominator = (lx * lx + ly * ly) ** 0.5 * (rx * rx + ry * ry) ** 0.5
    if denominator == 0:
        return 0.0
    cosine = max(-1.0, min(1.0, (lx * rx + ly * ry) / denominator))
    return degrees(acos(cosine))


def _incident_aeroways(records: Sequence[dict[str, Any]]) -> set[str | None]:
    kinds: set[str | None] = set()
    for record in records:
        raw = record["data"].get("aeroway")
        normalized = raw.strip() if isinstance(raw, str) else raw
        kinds.add(normalized if normalized else None)
    return kinds


def check_business_boundary(records: Sequence[dict[str, Any]]) -> None:
    kinds = _incident_aeroways(records)
    if len(kinds) > 1:
        labels = "、".join(sorted(kind if kind is not None else "未分类" for kind in kinds))
        raise ValueError(f"{BUSINESS_BOUNDARY_ERROR}（当前连接：{labels}）")


def _pair_segments(
    node: Any, left: dict[str, Any], right: dict[str, Any]
) -> tuple[SourceSegment, ...]:
    left_segments = _segments_between(left, left["outer"])
    right_segments = _segments_between(right, node)
    return compact_source_segments((*left_segments, *right_segments))


def build_node_deletion_plan(airport_graph: AirportGraph, node: Any) -> dict[str, Any]:
    records = incident_records(airport_graph, node)
    check_business_boundary(records)
    candidates: list[_NodeDeletionCandidate] = []
    for index, (left, right) in enumerate(combinations(records, 2)):
        if left["outer"] == right["outer"]:
            continue
        try:
            segments = _pair_segments(node, left, right)
            geometry = geometry_from_source_segments(
                airport_graph, segments, left["outer"], right["outer"]
            )
        except ValueError:
            continue
        source_ids = [segment.source_id for segment in segments]
        candidates.append(
            {
                "pair_id": f"p{index}",
                "left": left["half_id"],
                "right": right["half_id"],
                "endpoints": [left["outer"], right["outer"]],
                "source_ids": source_ids,
                "same_source": len(set(source_ids)) == 1,
                "angle_degrees": round(_pair_angle(airport_graph, node, left, right), 1),
                "geometry": mapping(geometry),
                "recommended": False,
            }
        )
    used: set[str] = set()
    for candidate in candidates:
        if candidate["same_source"]:
            candidate["recommended"] = True
            used.update((candidate["left"], candidate["right"]))
    for candidate in sorted(candidates, key=lambda item: abs(180 - item["angle_degrees"])):
        if (
            not candidate["same_source"]
            and candidate["left"] not in used
            and candidate["right"] not in used
        ):
            candidate["recommended"] = True
            used.update((candidate["left"], candidate["right"]))
    return {
        "node": node,
        "degree": airport_graph.graph.degree[node],
        "half_edges": [
            {
                "half_id": record["half_id"],
                "edge": repr((record["u"], record["v"], record["key"])),
                "outer_node": record["outer"],
                "source_ids": [
                    segment.source_id for segment in edge_source_segments(record["data"])
                ],
            }
            for record in records
        ],
        "pair_candidates": candidates,
        "recommended_unpaired": [
            record["half_id"] for record in records if record["half_id"] not in used
        ],
    }


type OldEdgePair = tuple[EdgeId, EdgeId]
type NodeDeletionAddition = tuple[Any, Any, dict[str, Any], OldEdgePair]


def prepare_node_deletion_additions(
    airport_graph: AirportGraph,
    node: Any,
    pair_ids: Sequence[str],
    discard_unpaired: bool = False,
) -> list[NodeDeletionAddition]:
    record_list = incident_records(airport_graph, node)
    check_business_boundary(record_list)
    records = {record["half_id"]: record for record in record_list}
    candidates = {
        f"p{index}": {
            "pair_id": f"p{index}",
            "left": left["half_id"],
            "right": right["half_id"],
        }
        for index, (left, right) in enumerate(combinations(record_list, 2))
        if left["outer"] != right["outer"]
    }
    selected = []
    selected_ids: set[str] = set()
    used: set[str] = set()
    for pair_id in pair_ids:
        if pair_id not in candidates:
            raise ValueError(f"未知的半边配对: {pair_id}")
        if pair_id in selected_ids:
            raise ValueError(f"半边配对被重复提交: {pair_id}")
        candidate = candidates[pair_id]
        selected_ids.add(pair_id)
        used.update((candidate["left"], candidate["right"]))
        selected.append(candidate)
    unpaired = set(records) - used
    if unpaired and not discard_unpaired:
        raise ValueError(f"仍有未配对半边 {sorted(unpaired)!r}；请取消删除或明确丢弃")

    additions: list[NodeDeletionAddition] = []
    for candidate in selected:
        left, right = records[candidate["left"]], records[candidate["right"]]
        if left["data"].get("role") != right["data"].get("role"):
            raise ValueError("两段运行用途不同，请先统一标注")
        first, last = left["outer"], right["outer"]
        segments = _pair_segments(node, left, right)
        data = {
            name: deepcopy(value)
            for name, value in left["data"].items()
            if name not in PROTECTED_EDGE_ATTRIBUTES
        }
        if "length" in left["data"] or "length" in right["data"]:
            data["length"] = 0.0
        if "length_m" in left["data"] or "length_m" in right["data"]:
            data["length_m"] = 0.0
        finalize_derived_edge_data(airport_graph, data, first, last, segments)
        old_pair = (
            (left["u"], left["v"], left["key"]),
            (right["u"], right["v"], right["key"]),
        )
        additions.append((first, last, data, old_pair))
    return additions


def apply_node_deletion(
    airport_graph: AirportGraph,
    node: Any,
    additions: Sequence[NodeDeletionAddition],
) -> None:
    airport_graph.graph.remove_node(node)
    added_edges = []
    cluster_replacements: dict[EdgeId, list[EdgeId]] = {}
    for first, last, data, (old_left, old_right) in additions:
        key = airport_graph.graph.add_edge(first, last, **data)
        new_edge = (first, last, key)
        added_edges.append(new_edge)
        cluster_replacements[old_left] = [new_edge]
        cluster_replacements[old_right] = [new_edge]
    remap_stand_clusters(airport_graph, cluster_replacements)
    validate_edge_endpoints(airport_graph, edge_ids=added_edges)
    validate_edge_sources(airport_graph, edge_ids=added_edges)
