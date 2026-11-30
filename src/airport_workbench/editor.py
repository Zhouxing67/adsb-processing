"""Topology editing operations and browser workbench launch helpers."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from itertools import combinations
from math import acos, degrees, isfinite
from pathlib import Path as FilePath
from threading import RLock
from typing import Any, Callable, Generator, Generic, Sequence, TypedDict, TypeVar

import networkx as nx
from shapely.geometry import LineString, Point, mapping

from airport_surface import (
    AirportGraph,
    EdgeId,
    SourceEdge,
    SourceNode,
    SourceSegment,
    StandCluster,
    canonical_edge_id,
    cumulative_distances,
    edge_source_segments,
    geometry_from_source_segments,
    mutable_source_attributes,
    save_graph,
    validate_edge_endpoints,
    validate_edge_sources,
)
from airport_surface.source_chain import (
    apply_source_segments,
    compact_source_segments,
    geometry_from_source_interval,
    reverse_source_segments,
    split_source_chain,
)

MANUAL_SOURCE_TOLERANCE_M = 0.5
MERGE_CANDIDATE_TOLERANCE_M = 0.5
MANUAL_MERGE_MAX_DISTANCE_M = 2.0
BUSINESS_BOUNDARY_ERROR = "该节点连接不同业务类型的边，必须保留"
MANUAL_NODE_TO_EDGE_MAX_DISTANCE_M = 10.0
RESTORE_CANDIDATE_LIMIT = 5
RESTORE_MAX_SOURCE_EDGES = 8

T = TypeVar("T")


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


class RevisionConflict(Exception):
    def __init__(self, current_revision: int) -> None:
        super().__init__("图已变更，请重新检查操作")
        self.current_revision = current_revision


class GraphObjectNotFound(Exception):
    pass


@dataclass(frozen=True)
class CommandResult(Generic[T]):
    value: T
    revision: int


class EditorSession:
    """Own and directly mutate one AirportGraph during an editing session."""

    def __init__(self, airport_graph: AirportGraph, tolerance_m: float = 8) -> None:
        self.tolerance_m = tolerance_m
        self.airport_graph = airport_graph.copy()
        self._history: list[tuple[AirportGraph, bool]] = []
        self.revision = 0
        self.topology_revision = 0
        self.lock = RLock()
        self._source_path_graph = self._build_source_path_graph()

    @property
    def graph(self) -> nx.MultiGraph:
        return self.airport_graph.graph

    def _refresh(self) -> None:
        current = self.airport_graph
        cleaned_clusters: dict[int, StandCluster] = {}
        for c_id, cluster in current.stand_clusters.items():
            alive_stands = tuple(
                edge
                for edge in cluster.stands
                if self.graph.has_edge(*edge) or self.graph.has_edge(edge[1], edge[0], edge[2])
            )
            cleaned_clusters[c_id] = StandCluster(
                c_id=cluster.c_id,
                stands=alive_stands,
                name=cluster.name,
            )
        self.airport_graph = AirportGraph(
            self.graph,
            current.projection,
            source_nodes=current.source_nodes,
            source_edges=current.source_edges,
            node_aliases=current.node_aliases,
            metadata=current.metadata,
            stand_clusters=cleaned_clusters,
        )

    def _resolve_stand_cluster_edges(self, edges: Sequence[EdgeId]) -> list[EdgeId]:
        """Validate parking_position edges and expand sibling segments sharing a stand_ref."""
        if not edges:
            raise ValueError("请至少选择一条机位边")
        resolved: list[EdgeId] = []
        seen: set[EdgeId] = set()
        for u, v, key in edges:
            edge = self.require_edge(u, v, key)
            data = self.graph.edges[edge]
            if data.get("aeroway") != "parking_position":
                raise ValueError(f"只能对机位边（parking_position）进行聚类：{edge!r}")
            stand_ref = self.airport_graph.stand_for_edge(edge)
            related = (
                self.airport_graph.stand_to_edges.get(stand_ref, (edge,))
                if stand_ref is not None
                else (edge,)
            )
            for candidate in related:
                canon = canonical_edge_id(candidate)
                if canon not in seen:
                    seen.add(canon)
                    resolved.append(candidate)
        return resolved

    def _remove_edges_from_clusters(self, target_canon_ids: set[EdgeId]) -> None:
        updated: dict[int, StandCluster] = {}
        for c_id, cluster in self.airport_graph.stand_clusters.items():
            remaining = tuple(
                edge for edge in cluster.stands if canonical_edge_id(edge) not in target_canon_ids
            )
            updated[c_id] = StandCluster(c_id=cluster.c_id, stands=remaining, name=cluster.name)
        self.airport_graph.stand_clusters = updated

    def create_stand_cluster(
        self,
        edges: Sequence[EdgeId],
        *,
        name: str | None = None,
        expected_revision: int,
    ) -> CommandResult[StandCluster]:
        with self._checked(expected_revision):
            resolved = self._resolve_stand_cluster_edges(edges)
            target_canon = {canonical_edge_id(edge) for edge in resolved}
            with self._edit(topology_change=False):
                self._remove_edges_from_clusters(target_canon)
                c_id = self.airport_graph.next_cluster_id()
                created = StandCluster(c_id=c_id, stands=tuple(resolved), name=name)
                self.airport_graph.stand_clusters[c_id] = created
            return CommandResult(self.airport_graph.stand_clusters[c_id], self.revision)

    def assign_stands_to_cluster(
        self,
        edges: Sequence[EdgeId],
        c_id: int | None,
        *,
        expected_revision: int,
    ) -> CommandResult[int | None]:
        with self._checked(expected_revision):
            resolved = self._resolve_stand_cluster_edges(edges)
            if c_id is not None and c_id not in self.airport_graph.stand_clusters:
                raise GraphObjectNotFound(f"机位类别不存在: {c_id!r}")
            target_canon = {canonical_edge_id(edge) for edge in resolved}
            with self._edit(topology_change=False):
                self._remove_edges_from_clusters(target_canon)
                if c_id is not None:
                    existing = self.airport_graph.stand_clusters[c_id]
                    self.airport_graph.stand_clusters[c_id] = StandCluster(
                        c_id=existing.c_id,
                        stands=(*existing.stands, *resolved),
                        name=existing.name,
                    )
            return CommandResult(c_id, self.revision)

    def rename_stand_cluster(
        self,
        c_id: int,
        name: str | None,
        *,
        expected_revision: int,
    ) -> CommandResult[StandCluster]:
        with self._checked(expected_revision):
            if c_id not in self.airport_graph.stand_clusters:
                raise GraphObjectNotFound(f"机位类别不存在: {c_id!r}")
            with self._edit(topology_change=False):
                existing = self.airport_graph.stand_clusters[c_id]
                self.airport_graph.stand_clusters[c_id] = StandCluster(
                    c_id=existing.c_id,
                    stands=existing.stands,
                    name=name,
                )
            return CommandResult(self.airport_graph.stand_clusters[c_id], self.revision)

    def delete_stand_cluster(
        self,
        c_id: int,
        *,
        expected_revision: int,
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            if c_id not in self.airport_graph.stand_clusters:
                raise GraphObjectNotFound(f"机位类别不存在: {c_id!r}")
            with self._edit(topology_change=False):
                del self.airport_graph.stand_clusters[c_id]
            return CommandResult(None, self.revision)

    @property
    def can_undo(self) -> bool:
        return bool(self._history)

    def _check_revision(self, expected_revision: int) -> None:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise TypeError("expected_revision 必须是整数")
        if expected_revision != self.revision:
            raise RevisionConflict(self.revision)

    @contextmanager
    def _checked(self, expected_revision: int) -> Generator[None]:
        """Hold the session lock and verify expected_revision for one public operation."""
        with self.lock:
            self._check_revision(expected_revision)
            yield

    def require_node(self, node: Any) -> Any:
        if node not in self.graph:
            raise GraphObjectNotFound(f"节点不存在: {node!r}")
        return node

    def require_edge(self, u: Any, v: Any, key: Any) -> tuple[Any, Any, Any]:
        if self.graph.has_edge(u, v, key):
            return u, v, key
        if self.graph.has_edge(v, u, key):
            return v, u, key
        raise GraphObjectNotFound(f"边不存在: {(u, v, key)!r}")

    @contextmanager
    def _edit(self, *, topology_change: bool = True) -> Any:
        """Make one graph edit atomic and record it only after success."""
        backup = self.airport_graph.copy()
        source_path_backup = self._source_path_graph
        try:
            yield
            self._refresh()
        except Exception:
            self.airport_graph = backup
            self._source_path_graph = source_path_backup
            raise
        self._history.append((backup, topology_change))
        self.revision += 1
        if topology_change:
            self.topology_revision += 1
        if len(self._history) > 50:
            self._history.pop(0)

    def undo(self, *, expected_revision: int) -> CommandResult[None]:
        with self._checked(expected_revision):
            if not self._history:
                raise ValueError("没有可以撤销的操作")
            current_graph = self.airport_graph
            current_source_path_graph = self._source_path_graph
            restored_graph, topology_change = self._history[-1]
            try:
                self.airport_graph = restored_graph
                restored_source_path_graph = self._build_source_path_graph()
            except Exception:
                self.airport_graph = current_graph
                self._source_path_graph = current_source_path_graph
                raise
            self._history.pop()
            self._source_path_graph = restored_source_path_graph
            self.revision += 1
            if topology_change:
                self.topology_revision += 1
            return CommandResult(None, self.revision)

    def save(self, path: str | FilePath, *, expected_revision: int) -> CommandResult[FilePath]:
        """Validate and save exactly the graph version acknowledged by the caller."""
        with self._checked(expected_revision):
            validate_edge_endpoints(self.airport_graph)
            validate_edge_sources(self.airport_graph)
            backup = self.airport_graph.copy()
            pruned = self.airport_graph.prune_empty_clusters()
            try:
                output = save_graph(self.airport_graph, path)
            except Exception:
                self.airport_graph = backup
                raise
            if pruned:
                self.revision += 1
            return CommandResult(output, self.revision)

    def finish(
        self,
        path: str | FilePath,
        on_finish: Callable[[], None],
        *,
        expected_revision: int,
    ) -> CommandResult[FilePath]:
        """Save and request shutdown without releasing the checked session lock."""
        with self._checked(expected_revision):
            validate_edge_endpoints(self.airport_graph)
            validate_edge_sources(self.airport_graph)
            backup = self.airport_graph.copy()
            pruned = self.airport_graph.prune_empty_clusters()
            try:
                output = save_graph(self.airport_graph, path)
            except Exception:
                self.airport_graph = backup
                raise
            if pruned:
                self.revision += 1
            on_finish()
            return CommandResult(output, self.revision)

    def _new_node_id(self) -> str:
        reserved = (
            set(self.graph)
            | set(self.airport_graph.source_nodes)
            | set(self.airport_graph.node_aliases)
            | set(self.airport_graph.node_aliases.values())
        )
        candidate = -1
        while str(candidate) in reserved:
            candidate -= 1
        return str(candidate)

    def draw_connection(
        self,
        u: Any,
        v: Any,
        intermediate_points: Sequence[tuple[float, float]],
        *,
        aeroway: str = "taxiway",
        ref: str | None = None,
        expected_revision: int,
    ) -> CommandResult[Any]:
        """Create one manual source and edge; interior coordinates are shape points only."""
        with self._checked(expected_revision):
            self.require_node(u)
            self.require_node(v)
            if u == v:
                raise ValueError("起点和终点不能相同")
            if aeroway not in {"taxiway", "runway", "parking_position"}:
                raise ValueError("不支持的线路类型")
            coordinates = [
                tuple(self.graph.nodes[u]["pos"][:2]),
                *[tuple(point) for point in intermediate_points],
                tuple(self.graph.nodes[v]["pos"][:2]),
            ]
            for point in coordinates:
                if (
                    len(point) != 2
                    or not all(isfinite(x) for x in point)
                    or not -180 <= point[0] <= 180
                    or not -90 <= point[1] <= 90
                ):
                    raise ValueError("折线坐标必须是有效经纬度")
            coordinates = [
                point
                for i, point in enumerate(coordinates)
                if i == 0 or point != coordinates[i - 1]
            ]
            if len(coordinates) < 2:
                raise ValueError("连接长度必须大于零")
            geometry = LineString(coordinates)
            length = self.airport_graph.length(geometry)
            if not isfinite(length) or length <= 1e-3:
                raise ValueError("连接长度必须大于 1 毫米")
            with self._edit():
                source_id = f"manual-connection-{self.revision}"
                while source_id in self.airport_graph.source_edges:
                    source_id += "-new"
                attributes = {"aeroway": aeroway, "ref": ref}
                self.airport_graph.source_edges[source_id] = SourceEdge(
                    source_id, geometry, "manual", attributes=attributes
                )
                key = self.graph.add_edge(
                    u,
                    v,
                    geometry=geometry,
                    first=u,
                    last=v,
                    source_type="manual",
                    source_segments=(SourceSegment(source_id, 0.0, length),),
                    **attributes,
                )
                validate_edge_endpoints(self.airport_graph, edge_ids=[(u, v, key)])
                validate_edge_sources(self.airport_graph, edge_ids=[(u, v, key)])
            return CommandResult(key, self.revision)

    def remove_derived_edge(
        self, u: Any, v: Any, key: Any, *, expected_revision: int
    ) -> CommandResult[dict[str, Any]]:
        """Remove only one derived topology edge; its SourceEdge is untouched."""
        with self._checked(expected_revision):
            u, v, key = self.require_edge(u, v, key)
            data = self.graph.edges[u, v, key]
            preview = {
                "edge": repr((u, v, key)),
                "endpoints": [u, v],
                "source_segments": [
                    {
                        "source_id": segment.source_id,
                        "source_start_m": segment.source_start_m,
                        "source_end_m": segment.source_end_m,
                        "reversed": segment.reversed,
                    }
                    for segment in edge_source_segments(data)
                ],
            }
            with self._edit():
                self.graph.remove_edge(u, v, key)
            return CommandResult(preview, self.revision)

    def derived_edge_removal_preview(
        self, u: Any, v: Any, key: Any, *, expected_revision: int
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            u, v, key = self.require_edge(u, v, key)
            data = self.graph.edges[u, v, key]
            return CommandResult(
                {
                    "edge": repr((u, v, key)),
                    "endpoints": [u, v],
                    "source_segments": [
                        {
                            "source_id": segment.source_id,
                            "source_start_m": segment.source_start_m,
                            "source_end_m": segment.source_end_m,
                            "reversed": segment.reversed,
                        }
                        for segment in edge_source_segments(data)
                    ],
                    "source_preserved": True,
                },
                self.revision,
            )

    def _build_source_path_graph(self) -> nx.Graph:
        """Build an immutable-OSM routing index used only for manual restoration."""
        graph = nx.Graph()
        for source_id, source in self.airport_graph.source_edges.items():
            projected = self.airport_graph.project_shape(source.geometry)
            distances = [0.0]
            for left, right in zip(projected.coords, projected.coords[1:]):
                distances.append(distances[-1] + Point(left).distance(Point(right)))
            canonical = [self.airport_graph.canonical_node_id(node) for node in source.osm_node_ids]
            for index, (left, right) in enumerate(zip(canonical, canonical[1:])):
                length = distances[index + 1] - distances[index]
                if left == right or length <= 1e-3:
                    continue
                option = {
                    "source_id": source_id,
                    "left": left,
                    "right": right,
                    "source_start_m": distances[index],
                    "source_end_m": distances[index + 1],
                    "length_m": length,
                }
                if graph.has_edge(left, right):
                    graph[left][right]["options"].append(option)
                    graph[left][right]["weight"] = min(graph[left][right]["weight"], length)
                else:
                    graph.add_edge(left, right, weight=length, options=[option])
        return graph

    def _segments_for_source_path(self, nodes: list[Any]) -> tuple[SourceSegment, ...]:
        segments = []
        for left, right in zip(nodes, nodes[1:]):
            options = self._source_path_graph[left][right]["options"]
            option = min(options, key=lambda item: item["length_m"])
            segments.append(
                SourceSegment(
                    option["source_id"],
                    option["source_start_m"],
                    option["source_end_m"],
                    option["left"] != left,
                )
            )
        return compact_source_segments(segments)

    def _connection_candidates(self, u: Any, v: Any) -> list[dict[str, Any]]:
        self.require_node(u)
        self.require_node(v)
        """Find short continuous paths through one or more immutable SourceEdges."""
        canonical_u = self.airport_graph.canonical_node_id(u)
        canonical_v = self.airport_graph.canonical_node_id(v)
        if canonical_u not in self._source_path_graph or canonical_v not in self._source_path_graph:
            return []
        start_point = Point(self.airport_graph.project.transform(*self.graph.nodes[u]["pos"][:2]))
        end_point = Point(self.airport_graph.project.transform(*self.graph.nodes[v]["pos"][:2]))
        maximum_length = max(100.0, start_point.distance(end_point) * 4)
        candidates: list[dict[str, Any]] = []
        try:
            paths = nx.shortest_simple_paths(
                self._source_path_graph,
                canonical_u,
                canonical_v,
                weight="weight",
            )
            for path in paths:
                segments = self._segments_for_source_path(path)
                source_ids = tuple(dict.fromkeys(segment.source_id for segment in segments))
                length_m = sum(
                    segment.source_end_m - segment.source_start_m for segment in segments
                )
                if length_m > maximum_length:
                    break
                if len(self._source_aeroways(segments)) > 1:
                    continue
                if len(source_ids) > RESTORE_MAX_SOURCE_EDGES:
                    continue
                geometry = geometry_from_source_segments(self.airport_graph, segments, u, v)
                candidates.append(
                    {
                        "candidate_id": f"r{len(candidates)}",
                        "source_ids": source_ids,
                        "osm_way_ids": tuple(
                            self.airport_graph.get_source_edge(source_id).osm_way_id
                            for source_id in source_ids
                        ),
                        "refs": tuple(
                            self.airport_graph.get_source_edge(source_id).attributes.get("ref")
                            for source_id in source_ids
                        ),
                        "length_m": length_m,
                        "first": u,
                        "last": v,
                        "segments": segments,
                        "geometry": geometry,
                    }
                )
                if len(candidates) >= RESTORE_CANDIDATE_LIMIT:
                    break
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return []
        return candidates

    def connection_candidates(
        self, u: Any, v: Any, *, expected_revision: int
    ) -> CommandResult[list[dict[str, Any]]]:
        with self._checked(expected_revision):
            return CommandResult(self._connection_candidates(u, v), self.revision)

    def restore_source_connection(
        self, u: Any, v: Any, candidate_id: str, *, expected_revision: int
    ) -> CommandResult[Any]:
        with self._checked(expected_revision):
            self.require_node(u)
            self.require_node(v)
            candidates = [
                candidate
                for candidate in self._connection_candidates(u, v)
                if candidate["candidate_id"] == candidate_id
            ]
            if len(candidates) != 1:
                raise ValueError("恢复候选已失效，请重新预览")
            candidate = candidates[0]
            if any(
                edge_source_segments(data) == candidate["segments"]
                for _eu, _ev, _key, data in self.graph.edges(keys=True, data=True)
            ):
                raise ValueError("该来源路径已经存在于图中")
            first_source = self.airport_graph.get_source_edge(candidate["source_ids"][0])
            data = mutable_source_attributes(first_source.attributes)
            data.update(
                geometry=candidate["geometry"],
                first=candidate["first"],
                last=candidate["last"],
                source_type="composite",
            )
            apply_source_segments(data, candidate["segments"])
            if len(candidate["segments"]) == 1:
                data["source_type"] = first_source.source_type
                data["osm_node_ids"] = self._source_nodes_in_interval(
                    candidate["segments"][0].source_id,
                    candidate["segments"][0].source_start_m,
                    candidate["segments"][0].source_end_m,
                )
            with self._edit():
                key = self.graph.add_edge(candidate["first"], candidate["last"], **data)
                edge_ids = [(candidate["first"], candidate["last"], key)]
                validate_edge_endpoints(self.airport_graph, edge_ids=edge_ids)
                validate_edge_sources(self.airport_graph, edge_ids=edge_ids)
            return CommandResult(key, self.revision)

    def merge_candidates(
        self, tolerance_m: float = MERGE_CANDIDATE_TOLERANCE_M
    ) -> list[dict[str, Any]]:
        """Return complete-link groups of nearby graph nodes; never merge automatically."""
        nodes = list(self.graph)
        positions = {
            node: Point(self.airport_graph.project.transform(*self.graph.nodes[node]["pos"][:2]))
            for node in nodes
        }
        cells: dict[tuple[int, int], list[Any]] = {}
        proximity = nx.Graph()
        proximity.add_nodes_from(nodes)
        for node, point in positions.items():
            cell = (int(point.x // tolerance_m), int(point.y // tolerance_m))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for other in cells.get((cell[0] + dx, cell[1] + dy), ()):
                        if point.distance(positions[other]) <= tolerance_m:
                            proximity.add_edge(node, other)
            cells.setdefault(cell, []).append(node)
        groups = []
        for members in nx.find_cliques(proximity):
            if len(members) < 2:
                continue
            members = sorted(members, key=repr)
            maximum = max(
                positions[left].distance(positions[right])
                for left, right in combinations(members, 2)
            )
            groups.append(
                {
                    "candidate_id": f"m{len(groups)}",
                    "node_ids": members,
                    "max_distance_m": maximum,
                    "nodes": [
                        {
                            "node_id": node,
                            "position": self.graph.nodes[node]["pos"][:2],
                            "is_graph_node": True,
                            "manual": node not in self.airport_graph.source_nodes,
                            "degree": self.graph.degree(node),
                        }
                        for node in members
                    ],
                }
            )
        return sorted(groups, key=lambda item: item["max_distance_m"])

    def _merge_nodes(self, node_ids: Sequence[Any]) -> tuple[Any, ...]:
        canonical = tuple(dict.fromkeys(node_ids))
        if len(canonical) < 2:
            raise ValueError("至少需要两个尚未合并的图节点")
        internal = [node for node in canonical if node not in self.graph]
        if internal:
            raise GraphObjectNotFound(f"节点不存在: {internal!r}")
        return canonical

    def _merge_nodes_preview(
        self, node_ids: Sequence[Any], canonical_node: Any | None = None
    ) -> dict[str, Any]:
        members = self._merge_nodes(node_ids)
        points = {
            node: Point(self.airport_graph.project.transform(*self.graph.nodes[node]["pos"][:2]))
            for node in members
        }
        maximum = max(
            points[left].distance(points[right]) for left, right in combinations(members, 2)
        )
        if maximum > MANUAL_MERGE_MAX_DISTANCE_M:
            raise ValueError(
                f"节点最大距离 {maximum:.3f} m，超过人工合并上限 "
                f"{MANUAL_MERGE_MAX_DISTANCE_M:.3f} m"
            )
        if canonical_node is None:
            canonical_node = min(
                members,
                key=lambda node: sum(points[node].distance(points[other]) for other in members),
            )
        if canonical_node not in members:
            raise ValueError("规范节点必须属于待合并节点")
        source_membership = {
            node: [
                source_id
                for source_id, source in self.airport_graph.source_edges.items()
                if node
                in {self.airport_graph.canonical_node_id(item) for item in source.osm_node_ids}
            ]
            for node in members
        }
        for attribute in ("layer", "bridge", "tunnel"):
            values = {
                self.airport_graph.get_source_edge(source_id).attributes.get(attribute)
                for source_ids in source_membership.values()
                for source_id in source_ids
                if self.airport_graph.get_source_edge(source_id).attributes.get(attribute)
                is not None
            }
            if len(values) > 1:
                raise ValueError(
                    f"来源的 {attribute} 属性冲突，不能合并: {sorted(values, key=repr)!r}"
                )
        direct_edges = [
            (u, v, key)
            for u, v, key in self.graph.edges(keys=True)
            if u in members and v in members
        ]
        affected = [
            (u, v, key) for u, v, key in self.graph.edges(keys=True) if u in members or v in members
        ]
        warnings = []
        if direct_edges:
            warnings.append("成员节点之间存在直接边；合并时这些边会成为自环并被移除")
        if maximum > MERGE_CANDIDATE_TOLERANCE_M:
            warnings.append("节点距离超过普通候选范围，请重点检查")
        common_sources = set.intersection(*(set(source_membership[node]) for node in members))
        if common_sources:
            warnings.append("成员节点位于同一个 SourceEdge 上，请确认它们不是两个真实的相邻形状点")
        aeroways = {
            self.airport_graph.get_source_edge(source_id).attributes.get("aeroway")
            for source_ids in source_membership.values()
            for source_id in source_ids
        }
        if len(aeroways - {None}) > 1:
            warnings.append("成员节点关联的道路类型不同，请检查是否确实属于同一拓扑点")
        return {
            "node_ids": list(members),
            "canonical_node_id": canonical_node,
            "max_distance_m": maximum,
            "nodes": [
                {
                    "node_id": node,
                    "position": self.graph.nodes[node]["pos"][:2],
                    "source_ids": source_membership[node],
                    "is_graph_node": True,
                    "manual": node not in self.airport_graph.source_nodes,
                    "degree": self.graph.degree(node),
                }
                for node in members
            ],
            "affected_edges": [repr(edge) for edge in affected],
            "removed_self_loop_edges": [repr(edge) for edge in direct_edges],
            "warnings": warnings,
            "source_edges_unchanged": True,
        }

    def merge_nodes_preview(
        self,
        node_ids: Sequence[Any],
        canonical_node: Any | None = None,
        *,
        expected_revision: int,
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            return CommandResult(
                self._merge_nodes_preview(node_ids, canonical_node), self.revision
            )

    def merge_nodes(
        self,
        node_ids: Sequence[Any],
        canonical_node: Any | None = None,
        *,
        expected_revision: int,
    ) -> CommandResult[Any]:
        with self._checked(expected_revision):
            preview = self._merge_nodes_preview(node_ids, canonical_node)
            members = tuple(preview["node_ids"])
            canonical = preview["canonical_node_id"]
            original_positions = {
                member: tuple(self.graph.nodes[member]["pos"][:2]) for member in members
            }
            with self._edit():
                incident = [
                    (u, v, key, deepcopy(data))
                    for u, v, key, data in self.graph.edges(keys=True, data=True)
                    if u in members or v in members
                ]
                canonical_data = deepcopy(self.graph.nodes[canonical])
                for member in members:
                    if member in self.graph:
                        self.graph.remove_node(member)
                merged_osm_ids = tuple(
                    dict.fromkeys(
                        osm_id
                        for member in members
                        for osm_id in (
                            self.airport_graph.source_nodes[member].osm_node_ids
                            if member in self.airport_graph.source_nodes
                            else ()
                        )
                    )
                )
                canonical_data.update(
                    pos=original_positions[canonical],
                    source_type="osm" if merged_osm_ids else "manual",
                    osm_node_ids=merged_osm_ids,
                )
                self.graph.add_node(canonical, **canonical_data)
                added_edges = []
                for u, v, _key, data in incident:
                    first = canonical if data.get("first", u) in members else data.get("first", u)
                    last = canonical if data.get("last", v) in members else data.get("last", v)
                    if first == last:
                        continue
                    segments = edge_source_segments(data)
                    data.update(
                        first=first,
                        last=last,
                        geometry=geometry_from_source_segments(
                            self.airport_graph, segments, first, last
                        ),
                    )
                    length_m = self.airport_graph.length(data["geometry"])
                    if "length" in data:
                        data["length"] = length_m
                    if "length_m" in data:
                        data["length_m"] = length_m
                    key = self.graph.add_edge(first, last, **data)
                    added_edges.append((first, last, key))
                attributes = (
                    mutable_source_attributes(
                        self.airport_graph.source_nodes[canonical].attributes
                    )
                    if canonical in self.airport_graph.source_nodes
                    else {}
                )
                self.airport_graph.source_nodes[canonical] = SourceNode(
                    canonical,
                    original_positions[canonical],
                    merged_osm_ids,
                    attributes,
                )
                for member in members:
                    if member != canonical:
                        self.airport_graph.source_nodes.pop(member, None)
                for alias, target in list(self.airport_graph.node_aliases.items()):
                    if target in members:
                        self.airport_graph.node_aliases[alias] = canonical
                for member in members:
                    if member != canonical:
                        self.airport_graph.node_aliases[member] = canonical
                validate_edge_endpoints(self.airport_graph, edge_ids=added_edges)
                validate_edge_sources(self.airport_graph, edge_ids=added_edges)
                self._source_path_graph = self._build_source_path_graph()
            return CommandResult(canonical, self.revision)

    def _incident_records(self, node: Any) -> list[dict[str, Any]]:
        records = []
        for index, (u, v, key, data) in enumerate(self.graph.edges(node, keys=True, data=True)):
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

    def _segments_between(self, record: dict[str, Any], start: Any) -> tuple[SourceSegment, ...]:
        segments = edge_source_segments(record["data"])
        if not segments:
            raise ValueError(f"边 {(record['u'], record['v'], record['key'])!r} 没有来源片段")
        return (
            segments
            if record["data"].get("first", record["u"]) == start
            else reverse_source_segments(segments)
        )

    def _pair_angle(self, node: Any, left: dict[str, Any], right: dict[str, Any]) -> float:
        center = Point(self.airport_graph.project.transform(*self.graph.nodes[node]["pos"][:2]))

        def outward(record: dict[str, Any]) -> tuple[float, float]:
            line = self.airport_graph.project_shape(record["data"]["geometry"])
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

    def _source_aeroways(self, segments: Sequence[SourceSegment]) -> set[str | None]:
        return {
            self.airport_graph.get_source_edge(segment.source_id).attributes.get("aeroway")
            for segment in segments
        }

    def _incident_aeroways(self, records: Sequence[dict[str, Any]]) -> set[str | None]:
        kinds: set[str | None] = set()
        for record in records:
            raw = record["data"].get("aeroway")
            normalized = raw.strip() if isinstance(raw, str) else raw
            kinds.add(normalized if normalized else None)
        return kinds

    def _check_business_boundary(self, records: Sequence[dict[str, Any]]) -> None:
        kinds = self._incident_aeroways(records)
        if len(kinds) > 1:
            labels = "、".join(
                sorted(kind if kind is not None else "未分类" for kind in kinds)
            )
            raise ValueError(f"{BUSINESS_BOUNDARY_ERROR}（当前连接：{labels}）")

    def _pair_segments(
        self, node: Any, left: dict[str, Any], right: dict[str, Any]
    ) -> tuple[SourceSegment, ...]:
        left_segments = self._segments_between(left, left["outer"])
        right_segments = self._segments_between(right, node)
        return compact_source_segments((*left_segments, *right_segments))

    def node_deletion_plan(
        self, node: Any, *, expected_revision: int
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            self.require_node(node)
            records = self._incident_records(node)
            self._check_business_boundary(records)
            candidates: list[_NodeDeletionCandidate] = []
            for index, (left, right) in enumerate(combinations(records, 2)):
                if left["outer"] == right["outer"]:
                    continue
                try:
                    segments = self._pair_segments(node, left, right)
                    geometry = geometry_from_source_segments(
                        self.airport_graph, segments, left["outer"], right["outer"]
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
                        "angle_degrees": round(self._pair_angle(node, left, right), 1),
                        "geometry": mapping(geometry),
                        "recommended": False,
                    }
                )
            used: set[str] = set()
            for candidate in candidates:
                if candidate["same_source"]:
                    candidate["recommended"] = True
                    used.update((candidate["left"], candidate["right"]))
            for candidate in sorted(
                candidates, key=lambda item: abs(180 - item["angle_degrees"])
            ):
                if (
                    not candidate["same_source"]
                    and candidate["left"] not in used
                    and candidate["right"] not in used
                ):
                    candidate["recommended"] = True
                    used.update((candidate["left"], candidate["right"]))
            return CommandResult(
                {
                    "node": node,
                    "degree": self.graph.degree[node],
                    "half_edges": [
                        {
                            "half_id": record["half_id"],
                            "edge": repr((record["u"], record["v"], record["key"])),
                            "outer_node": record["outer"],
                            "source_ids": [
                                segment.source_id
                                for segment in edge_source_segments(record["data"])
                            ],
                        }
                        for record in records
                    ],
                    "pair_candidates": candidates,
                    "recommended_unpaired": [
                        record["half_id"] for record in records if record["half_id"] not in used
                    ],
                },
                self.revision,
            )

    def remove_node_with_pairs(
        self,
        node: Any,
        pair_ids: Sequence[str],
        discard_unpaired: bool = False,
        *,
        expected_revision: int,
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            self.require_node(node)
            record_list = self._incident_records(node)
            self._check_business_boundary(record_list)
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
                raise ValueError(
                    f"仍有未配对半边 {sorted(unpaired)!r}；请取消删除或明确丢弃"
                )

            additions: list[tuple[Any, Any, dict[str, Any]]] = []
            protected = {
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
            for candidate in selected:
                left, right = records[candidate["left"]], records[candidate["right"]]
                first, last = left["outer"], right["outer"]
                segments = self._pair_segments(node, left, right)
                data = {
                    name: deepcopy(value)
                    for name, value in left["data"].items()
                    if name not in protected
                }
                data.update(
                    geometry=geometry_from_source_segments(
                        self.airport_graph, segments, first, last
                    ),
                    first=first,
                    last=last,
                )
                length_m = self.airport_graph.length(data["geometry"])
                if "length" in left["data"] or "length" in right["data"]:
                    data["length"] = length_m
                if "length_m" in left["data"] or "length_m" in right["data"]:
                    data["length_m"] = length_m
                apply_source_segments(data, segments)
                if len(segments) == 1:
                    source = self.airport_graph.get_source_edge(segments[0].source_id)
                    data["source_type"] = source.source_type
                    data["osm_node_ids"] = self._source_nodes_in_interval(
                        segments[0].source_id,
                        segments[0].source_start_m,
                        segments[0].source_end_m,
                    )
                additions.append((first, last, data))
            with self._edit():
                self.graph.remove_node(node)
                added_edges = []
                for first, last, data in additions:
                    key = self.graph.add_edge(first, last, **data)
                    added_edges.append((first, last, key))
                validate_edge_endpoints(self.airport_graph, edge_ids=added_edges)
                validate_edge_sources(self.airport_graph, edge_ids=added_edges)
            return CommandResult(None, self.revision)

    def update_node_attributes(
        self, node: Any, attributes: dict[str, Any], *, expected_revision: int
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            self.require_node(node)
            attributes = deepcopy(attributes)
            attributes.pop("pos", None)
            with self._edit(topology_change=False):
                position = self.graph.nodes[node]["pos"]
                self.graph.nodes[node].clear()
                self.graph.nodes[node].update(pos=position, **attributes)
            return CommandResult(None, self.revision)

    def update_edge_attributes(
        self, u: Any, v: Any, key: Any, attributes: dict[str, Any], *, expected_revision: int
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            u, v, key = self.require_edge(u, v, key)
            attributes = deepcopy(attributes)
            with self._edit(topology_change=False):
                data = self.graph.edges[u, v, key]
                protected_names = {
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
                }
                protected = {name: data[name] for name in protected_names if name in data}
                for name in protected:
                    attributes.pop(name, None)
                data.clear()
                data.update(**protected, **attributes)
            return CommandResult(None, self.revision)

    def _source_split_preview(
        self, u: Any, v: Any, key: Any, longitude: float, latitude: float
    ) -> dict[str, Any]:
        u, v, key = self.require_edge(u, v, key)
        data = self.graph.edges[u, v, key]
        click = Point(self.airport_graph.project.transform(longitude, latitude))
        projected_edge = self.airport_graph.project_shape(data["geometry"])
        edge_station = projected_edge.project(click)
        if not 0.05 < edge_station < projected_edge.length - 0.05:
            raise ValueError("切分位置必须位于当前派生边内部")
        segments = edge_source_segments(data)
        if not segments:
            raise ValueError("该派生边没有可用于切分的 SourceSegment")
        segment_candidates = []
        for segment_index, segment in enumerate(segments):
            piece = self.airport_graph.project_shape(
                geometry_from_source_interval(
                    self.airport_graph,
                    segment.source_id,
                    segment.source_start_m,
                    segment.source_end_m,
                )
            )
            segment_candidates.append((piece.distance(click), segment_index, segment, piece))
        _distance, segment_index, segment, piece = min(segment_candidates)
        source_id = segment.source_id
        source = self.airport_graph.get_source_edge(source_id)
        projected_source = self.airport_graph.project_shape(source.geometry)
        start_m, end_m = segment.source_start_m, segment.source_end_m
        station = max(start_m, min(end_m, start_m + piece.project(click)))
        source_stations = cumulative_distances(self.airport_graph, source.geometry)
        candidates = []
        for index, (osm_node_id, coordinate, node_station) in enumerate(
            zip(source.osm_node_ids, projected_source.coords, source_stations)
        ):
            if not start_m - 1e-3 <= node_station <= end_m + 1e-3:
                continue
            distance = Point(coordinate).distance(click)
            if distance <= self.tolerance_m:
                candidates.append(
                    {
                        "osm_node_id": osm_node_id,
                        "canonical_node_id": self.airport_graph.canonical_node_id(osm_node_id),
                        "source_index": index,
                        "distance_m": distance,
                        "source_station_m": node_station,
                        "position": source.geometry.coords[index],
                    }
                )
        candidates.sort(key=lambda item: item["distance_m"])
        snapped = projected_source.interpolate(station)
        manual_position = self.airport_graph.to_wgs84.transform(*snapped.coords[0])
        return {
            "source_id": source_id,
            "segment_index": segment_index,
            "source_reversed": segment.reversed,
            "edge": repr((u, v, key)),
            "candidates": candidates,
            "recommended_node": candidates[0]["canonical_node_id"] if candidates else None,
            "manual_position": manual_position,
            "manual_station_m": station,
        }

    def source_split_preview(
        self,
        u: Any,
        v: Any,
        key: Any,
        longitude: float,
        latitude: float,
        *,
        expected_revision: int,
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            return CommandResult(
                self._source_split_preview(u, v, key, longitude, latitude), self.revision
            )

    def _manual_snap_preview(self, node: Any, u: Any, v: Any, key: Any) -> dict[str, Any]:
        """Preview an explicit user-selected graph-node to source-edge snap."""
        self.require_node(node)
        u, v, key = self.require_edge(u, v, key)
        if node in {u, v}:
            raise ValueError("该节点已经是目标边的拓扑端点")
        longitude, latitude = self.graph.nodes[node]["pos"][:2]
        split = self._source_split_preview(u, v, key, longitude, latitude)
        source = self.airport_graph.get_source_edge(split["source_id"])
        projected_source = self.airport_graph.project_shape(source.geometry)
        station = float(split["manual_station_m"])
        snapped = projected_source.interpolate(station)
        original = Point(self.airport_graph.project.transform(longitude, latitude))
        distance_m = original.distance(snapped)
        if distance_m > MANUAL_NODE_TO_EDGE_MAX_DISTANCE_M:
            raise ValueError(
                f"节点距离目标边 {distance_m:.3f} m，超过人工吸附上限 "
                f"{MANUAL_NODE_TO_EDGE_MAX_DISTANCE_M:.3f} m"
            )
        snapped_position = tuple(self.airport_graph.to_wgs84.transform(*snapped.coords[0]))
        return {
            "node": repr(node),
            "edge": repr((u, v, key)),
            "original_position": (longitude, latitude),
            "snapped_position": snapped_position,
            "distance_m": distance_m,
            "target_source_id": split["source_id"],
            "target_station_m": station,
            "segment_index": split["segment_index"],
            "target_geometry": mapping(self.graph.edges[u, v, key]["geometry"]),
            "connector_geometry": mapping(LineString([(longitude, latitude), snapped_position])),
            "source_edge_unchanged": True,
        }

    def manual_snap_preview(
        self, node: Any, u: Any, v: Any, key: Any, *, expected_revision: int
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            return CommandResult(self._manual_snap_preview(node, u, v, key), self.revision)

    def _split_source_chain_with_existing_node(
        self,
        u: Any,
        v: Any,
        key: Any,
        node: Any,
        segment_index: int,
        station: float,
    ) -> list[tuple[Any, Any, Any]]:
        data = deepcopy(self.graph.edges[u, v, key])
        segments = edge_source_segments(data)
        left_segments, right_segments = split_source_chain(segments, segment_index, station)
        if not left_segments or not right_segments:
            raise ValueError("人工吸附位置不能与目标边端点重合")
        first, last = data.get("first", u), data.get("last", v)
        left_data, right_data = deepcopy(data), deepcopy(data)
        left_data.update(
            geometry=geometry_from_source_segments(self.airport_graph, left_segments, first, node),
            first=first,
            last=node,
        )
        right_data.update(
            geometry=geometry_from_source_segments(self.airport_graph, right_segments, node, last),
            first=node,
            last=last,
        )
        apply_source_segments(left_data, left_segments)
        apply_source_segments(right_data, right_segments)
        for edge_data, chain in ((left_data, left_segments), (right_data, right_segments)):
            if len(chain) == 1:
                only = chain[0]
                edge_data["source_type"] = self.airport_graph.get_source_edge(
                    only.source_id
                ).source_type
                edge_data["osm_node_ids"] = self._source_nodes_in_interval(
                    only.source_id, only.source_start_m, only.source_end_m
                )
            length_m = self.airport_graph.length(edge_data["geometry"])
            if "length" in edge_data:
                edge_data["length"] = length_m
            if "length_m" in edge_data:
                edge_data["length_m"] = length_m
        self.graph.remove_edge(u, v, key)
        left_key = self.graph.add_edge(first, node, **left_data)
        right_key = self.graph.add_edge(node, last, **right_data)
        return [(first, node, left_key), (node, last, right_key)]

    def manual_snap_node_to_edge(
        self, node: Any, u: Any, v: Any, key: Any, *, expected_revision: int
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            self.require_node(node)
            u, v, key = self.require_edge(u, v, key)
            preview = self._manual_snap_preview(node, u, v, key)
            incident = [
                (eu, ev, edge_key)
                for eu, ev, edge_key in self.graph.edges(node, keys=True)
                if (eu, ev, edge_key) != (u, v, key)
            ]
            with self._edit():
                self.graph.nodes[node]["pos"] = tuple(preview["snapped_position"])
                changed_edges = []
                for eu, ev, edge_key in incident:
                    data = self.graph.edges[eu, ev, edge_key]
                    segments = edge_source_segments(data)
                    first, last = data.get("first", eu), data.get("last", ev)
                    data["geometry"] = geometry_from_source_segments(
                        self.airport_graph, segments, first, last
                    )
                    length_m = self.airport_graph.length(data["geometry"])
                    if "length" in data:
                        data["length"] = length_m
                    if "length_m" in data:
                        data["length_m"] = length_m
                    changed_edges.append((eu, ev, edge_key))
                changed_edges.extend(
                    self._split_source_chain_with_existing_node(
                        u,
                        v,
                        key,
                        node,
                        int(preview["segment_index"]),
                        float(preview["target_station_m"]),
                    )
                )
                validate_edge_endpoints(self.airport_graph, edge_ids=changed_edges)
                validate_edge_sources(self.airport_graph, edge_ids=changed_edges)
            return CommandResult(None, self.revision)

    def split_source_edge(
        self,
        u: Any,
        v: Any,
        key: Any,
        longitude: float,
        latitude: float,
        osm_node_id: Any | None = None,
        *,
        expected_revision: int,
    ) -> CommandResult[Any]:
        with self._checked(expected_revision):
            u, v, key = self.require_edge(u, v, key)
            preview = self._source_split_preview(u, v, key, longitude, latitude)
            data = deepcopy(self.graph.edges[u, v, key])
            segments = edge_source_segments(data)
            if osm_node_id is not None:
                canonical = self.airport_graph.canonical_node_id(osm_node_id)
                candidate = next(
                    (
                        item
                        for item in preview["candidates"]
                        if item["canonical_node_id"] == canonical
                    ),
                    None,
                )
                if candidate is None:
                    raise ValueError("所选 OSM Node 不属于当前 SourceEdge 切分候选")
                node = canonical
                position = tuple(candidate["position"][:2])
                split_station = float(candidate["source_station_m"])
                attributes = {
                    "source_type": "osm",
                    "osm_node_ids": self.airport_graph.get_source_node(node).osm_node_ids,
                }
            else:
                if preview["candidates"]:
                    raise ValueError("当前位置已有可用 OSM Node，必须优先使用它切分")
                node = self._new_node_id()
                position = tuple(preview["manual_position"][:2])
                split_station = float(preview["manual_station_m"])
                attributes = {"source_type": "manual", "source": "manual"}
            segment_index = int(preview["segment_index"])
            station = split_station
            left_segments, right_segments = split_source_chain(segments, segment_index, station)
            if not left_segments or not right_segments:
                raise ValueError("切分位置不能与派生边端点重合")
            with self._edit():
                if node not in self.graph:
                    self.graph.add_node(node, pos=position, **attributes)
                first, last = data.get("first", u), data.get("last", v)
                left_data, right_data = deepcopy(data), deepcopy(data)
                left_data.update(
                    geometry=geometry_from_source_segments(
                        self.airport_graph, left_segments, first, node
                    ),
                    first=first,
                    last=node,
                )
                right_data.update(
                    geometry=geometry_from_source_segments(
                        self.airport_graph, right_segments, node, last
                    ),
                    first=node,
                    last=last,
                )
                apply_source_segments(left_data, left_segments)
                apply_source_segments(right_data, right_segments)
                for edge_data, chain in (
                    (left_data, left_segments),
                    (right_data, right_segments),
                ):
                    if len(chain) == 1:
                        only = chain[0]
                        edge_data["source_type"] = self.airport_graph.get_source_edge(
                            only.source_id
                        ).source_type
                        edge_data["osm_node_ids"] = self._source_nodes_in_interval(
                            only.source_id, only.source_start_m, only.source_end_m
                        )
                self.graph.remove_edge(u, v, key)
                self.graph.add_edge(first, node, **left_data)
                self.graph.add_edge(node, last, **right_data)
                validate_edge_endpoints(self.airport_graph)
                validate_edge_sources(self.airport_graph)
            return CommandResult(node, self.revision)

    def _source_nodes_in_interval(
        self, source_id: str, start_m: float, end_m: float
    ) -> tuple[Any, ...]:
        """Return the original OSM nodes covered by one source interval."""
        source = self.airport_graph.get_source_edge(source_id)
        stations = cumulative_distances(self.airport_graph, source.geometry)
        result = []
        for node_id, station in zip(source.osm_node_ids, stations):
            if start_m - 1e-3 <= station <= end_m + 1e-3:
                result.append(node_id)
        return tuple(result)
