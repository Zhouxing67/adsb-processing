"""Topology editing operations and browser workbench launch helpers."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from pathlib import Path as FilePath
from threading import RLock
from typing import Any, Callable, Generator, Generic, Mapping, Sequence, TypeVar

import networkx as nx
from shapely.geometry import LineString, Point

from airport_surface import (
    AirportGraph,
    EdgeId,
    SourceEdge,
    SourceSegment,
    StandCluster,
    TaxiwayRole,
    canonical_edge_id,
    cumulative_distances,
    edge_source_segments,
    mutable_source_attributes,
    save_graph,
    validate_edge_endpoints,
    validate_edge_sources,
)
from airport_surface.models import SURFACE_EDGE_AEROWAYS, normalize_surface_attributes
from airport_surface.source_chain import (
    geometry_from_source_interval,
    split_source_chain,
)

from .collapse import apply_collapse_nodes, plan_collapse_nodes
from .derive import (
    DERIVE_ENDPOINT_CANDIDATE_TOLERANCE_M,
    DERIVE_EXACT_MATCH_TOLERANCE_M,
    build_derive_source_preview,
    build_source_edges_feature_collection,
    materialize_derive_endpoint,
    merge_intervals,
)
from .diagnostics import (
    DEFAULT_MAX_TURN_ANGLE_DEG,
    DEFAULT_SHORT_EDGE_M,
    compute_topology_diagnostics,
)
from .edge_ops import (
    PROTECTED_EDGE_ATTRIBUTES,
    finalize_derived_edge_data,
    remap_stand_clusters,
)
from .node_deletion import (
    BUSINESS_BOUNDARY_ERROR,
    apply_node_deletion,
    build_node_deletion_plan,
    prepare_node_deletion_additions,
)

__all__ = [
    "BUSINESS_BOUNDARY_ERROR",
    "DERIVE_ENDPOINT_CANDIDATE_TOLERANCE_M",
    "DERIVE_EXACT_MATCH_TOLERANCE_M",
    "CommandResult",
    "EditorSession",
    "GraphObjectNotFound",
    "RevisionConflict",
]

T = TypeVar("T")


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
        self._history: list[AirportGraph] = []
        self.revision = 0
        self.lock = RLock()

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
                if (
                    (
                        self.graph.has_edge(*edge)
                        and self.graph.edges[edge].get("aeroway") == "parking_position"
                    )
                    or (
                        self.graph.has_edge(edge[1], edge[0], edge[2])
                        and self.graph.edges[edge[1], edge[0], edge[2]].get("aeroway")
                        == "parking_position"
                    )
                )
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
            with self._edit():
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
            with self._edit():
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
            with self._edit():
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
            with self._edit():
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
    def _edit(self) -> Any:
        """Make one graph edit atomic and record it only after success."""
        backup = self.airport_graph.copy()
        try:
            yield
            self._refresh()
        except Exception:
            self.airport_graph = backup
            raise
        self._history.append(backup)
        self.revision += 1
        if len(self._history) > 50:
            self._history.pop(0)

    def undo(self, *, expected_revision: int) -> CommandResult[None]:
        with self._checked(expected_revision):
            if not self._history:
                raise ValueError("没有可以撤销的操作")
            self.airport_graph = self._history.pop()
            self.revision += 1
            return CommandResult(None, self.revision)

    def _save_locked(self, path: str | FilePath) -> CommandResult[FilePath]:
        validate_edge_endpoints(self.airport_graph)
        validate_edge_sources(self.airport_graph)
        backup = self.airport_graph.copy()
        try:
            pruned = self.airport_graph.prune_empty_clusters()
            output = save_graph(self.airport_graph, path)
        except Exception:
            self.airport_graph = backup
            raise
        if pruned:
            self.revision += 1
        return CommandResult(output, self.revision)

    def save(self, path: str | FilePath, *, expected_revision: int) -> CommandResult[FilePath]:
        """Validate and save exactly the graph version acknowledged by the caller."""
        with self._checked(expected_revision):
            return self._save_locked(path)

    def finish(
        self,
        path: str | FilePath,
        on_finish: Callable[[], None],
        *,
        expected_revision: int,
    ) -> CommandResult[FilePath]:
        """Save and request shutdown without releasing the checked session lock."""
        with self._checked(expected_revision):
            result = self._save_locked(path)
            on_finish()
            return result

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

    @staticmethod
    def _validate_wgs84_point(point: Sequence[float]) -> tuple[float, float]:
        if (
            len(point) != 2
            or not all(isfinite(x) for x in point)
            or not -180 <= point[0] <= 180
            or not -90 <= point[1] <= 90
        ):
            raise ValueError("折线坐标必须是有效经纬度")
        return (float(point[0]), float(point[1]))

    def add_node(
        self,
        longitude: float,
        latitude: float,
        *,
        expected_revision: int,
    ) -> CommandResult[str]:
        """Create one standalone manual node at the given WGS84 coordinates."""
        with self._checked(expected_revision):
            position = self._validate_wgs84_point((longitude, latitude))
            with self._edit():
                node_id = self._new_node_id()
                self.graph.add_node(
                    node_id,
                    pos=position,
                    source_type="manual",
                    source="manual",
                )
            return CommandResult(node_id, self.revision)

    def draw_connection(
        self,
        u: Any,
        v: Any | None,
        intermediate_points: Sequence[tuple[float, float]],
        *,
        end_position: tuple[float, float] | None = None,
        aeroway: str = "taxiway",
        ref: str | None = None,
        expected_revision: int,
    ) -> CommandResult[Any]:
        """Create one manual source and edge; optionally create a new terminal node."""
        with self._checked(expected_revision):
            self.require_node(u)
            if v is not None and end_position is not None:
                raise ValueError("不能同时指定终点节点和终点坐标")
            if v is None and end_position is None:
                raise ValueError("必须指定终点节点或终点坐标")
            if v is not None:
                self.require_node(v)
                if u == v:
                    raise ValueError("起点和终点不能相同")
                end_coord = tuple(self.graph.nodes[v]["pos"][:2])
            else:
                assert end_position is not None
                end_coord = self._validate_wgs84_point(end_position)
            if aeroway not in SURFACE_EDGE_AEROWAYS:
                raise ValueError("不支持的线路类型")
            coordinates = [
                tuple(self.graph.nodes[u]["pos"][:2]),
                *[self._validate_wgs84_point(point) for point in intermediate_points],
                end_coord,
            ]
            for point in coordinates:
                self._validate_wgs84_point(point)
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
                target_v = v
                if target_v is None:
                    target_v = self._new_node_id()
                    self.graph.add_node(
                        target_v,
                        pos=end_coord,
                        source_type="manual",
                        source="manual",
                    )
                source_id = f"manual-connection-{self.revision}"
                while source_id in self.airport_graph.source_edges:
                    source_id += "-new"
                attributes = {"aeroway": aeroway, "ref": ref}
                self.airport_graph.source_edges[source_id] = SourceEdge(
                    source_id, geometry, "manual", attributes=attributes
                )
                edge_data = dict(attributes)
                finalize_derived_edge_data(
                    self.airport_graph,
                    edge_data,
                    u,
                    target_v,
                    (SourceSegment(source_id, 0.0, length),),
                )
                key = self.graph.add_edge(u, target_v, **edge_data)
                validate_edge_endpoints(self.airport_graph, edge_ids=[(u, target_v, key)])
                validate_edge_sources(self.airport_graph, edge_ids=[(u, target_v, key)])
            return CommandResult(key, self.revision)

    def remove_derived_edge(
        self, u: Any, v: Any, key: Any, *, expected_revision: int
    ) -> CommandResult[None]:
        """Remove only one derived topology edge; its SourceEdge is untouched."""
        with self._checked(expected_revision):
            u, v, key = self.require_edge(u, v, key)
            with self._edit():
                self.graph.remove_edge(u, v, key)
            return CommandResult(None, self.revision)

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

    def source_edges_feature_collection(self) -> dict[str, Any]:
        """Return all immutable SourceEdges as a read-only GeoJSON FeatureCollection."""
        return build_source_edges_feature_collection(self.airport_graph)

    def _previous_role(self, source_id: str, lo: float, hi: float) -> tuple[str | None, bool]:
        """Resolve a deleted interval only from the latest overlapping undo snapshot."""
        for old in reversed(self._history):
            roles: set[str | None] = set()
            intervals: list[tuple[float, float]] = []
            for _, _, data in old.graph.edges(data=True):
                for segment in edge_source_segments(data):
                    if segment.source_id != source_id:
                        continue
                    start = max(segment.source_start_m, lo)
                    end = min(segment.source_end_m, hi)
                    if end - start > 1e-3:
                        intervals.append((start, end))
                        roles.add(data.get("role"))
            if intervals:
                merged = merge_intervals(intervals)
                if (
                    len(roles) == 1
                    and len(merged) == 1
                    and merged[0][0] <= lo + 1e-3
                    and merged[0][1] >= hi - 1e-3
                ):
                    return roles.pop(), False
                return None, True
        return None, True

    def _derive_source_preview(
        self,
        source_id: str,
        start: Mapping[str, Any] | None = None,
        end: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        preview = build_derive_source_preview(
            self.airport_graph,
            source_id,
            start,
            end,
            tolerance_m=self.tolerance_m,
            require_edge=self.require_edge,
            not_found_cls=GraphObjectNotFound,
        )

        if preview["can_submit"] and preview["source"]["aeroway"] == "taxiway":
            role, review = self._previous_role(
                source_id, preview["source_start_m"], preview["source_end_m"]
            )
            preview["inherited_role"] = role
            preview["review_role"] = review
        return preview

    def derive_source_preview(
        self,
        source_id: str,
        start: Mapping[str, Any] | None = None,
        end: Mapping[str, Any] | None = None,
        *,
        expected_revision: int,
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            return CommandResult(self._derive_source_preview(source_id, start, end), self.revision)

    def derive_source_edge(
        self,
        source_id: str,
        start: Mapping[str, Any] | None = None,
        end: Mapping[str, Any] | None = None,
        *,
        expected_revision: int,
    ) -> CommandResult[tuple[Any, Any, Any]]:
        with self._checked(expected_revision):
            preview = self._derive_source_preview(source_id, start, end)
            if not preview["can_submit"]:
                raise ValueError(preview["block_reason"] or "无法从所选区间构造派生边")

            source = self.airport_graph.get_source_edge(source_id)
            lo = float(preview["source_start_m"])
            hi = float(preview["source_end_m"])
            reversed_flag = bool(preview["reversed"])
            segment = SourceSegment(source_id, lo, hi, reversed=reversed_flag)

            with self._edit():
                split_replacements: dict[EdgeId, list[tuple[Any, Any, Any]]] = {}
                start_node, changed_start = materialize_derive_endpoint(
                    self.airport_graph,
                    preview["start"],
                    split_replacements,
                    new_node_id=self._new_node_id,
                    split_with_existing_node=self._split_source_chain_with_existing_node,
                )
                end_node, changed_end = materialize_derive_endpoint(
                    self.airport_graph,
                    preview["end"],
                    split_replacements,
                    new_node_id=self._new_node_id,
                    split_with_existing_node=self._split_source_chain_with_existing_node,
                )
                if start_node == end_node:
                    raise ValueError("新派生边的起点和终点不能为同一节点")

                data = mutable_source_attributes(source.attributes)
                if preview.get("inherited_role"):
                    data["role"] = preview["inherited_role"]
                finalize_derived_edge_data(
                    self.airport_graph, data, start_node, end_node, (segment,)
                )

                key = self.graph.add_edge(start_node, end_node, **data)
                new_edge = (start_node, end_node, key)
                changed_edges = [
                    edge
                    for edge in (*changed_start, *changed_end, new_edge)
                    if self.graph.has_edge(*edge)
                ]
                validate_edge_endpoints(self.airport_graph, edge_ids=changed_edges)
                validate_edge_sources(self.airport_graph, edge_ids=changed_edges)
            return CommandResult(new_edge, self.revision)

    def topology_diagnostics(
        self,
        *,
        max_turn_angle_deg: float = DEFAULT_MAX_TURN_ANGLE_DEG,
        short_edge_m: float = DEFAULT_SHORT_EDGE_M,
    ) -> dict[str, Any]:
        """Compute full sharp-turn and complex-junction diagnostics for the current graph."""
        with self.lock:
            return compute_topology_diagnostics(
                self.airport_graph,
                max_turn_angle_deg=max_turn_angle_deg,
                short_edge_m=short_edge_m,
            )

    def collapse_nodes_preview(
        self,
        node_ids: Sequence[Any],
        hub_node_id: Any | None = None,
        hub_position: Sequence[float] | None = None,
        *,
        max_turn_angle_deg: float = DEFAULT_MAX_TURN_ANGLE_DEG,
        expected_revision: int,
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            try:
                plan = plan_collapse_nodes(
                    self.airport_graph,
                    node_ids,
                    hub_node_id,
                    hub_position,
                    max_turn_angle_deg=max_turn_angle_deg,
                )
            except KeyError as error:
                raise GraphObjectNotFound(str(error.args[0])) from error
            return CommandResult(plan.preview(), self.revision)

    def collapse_nodes(
        self,
        node_ids: Sequence[Any],
        hub_node_id: Any | None = None,
        hub_position: Sequence[float] | None = None,
        *,
        max_turn_angle_deg: float = DEFAULT_MAX_TURN_ANGLE_DEG,
        expected_revision: int,
    ) -> CommandResult[Any]:
        with self._checked(expected_revision):
            try:
                plan = plan_collapse_nodes(
                    self.airport_graph,
                    node_ids,
                    hub_node_id,
                    hub_position,
                    max_turn_angle_deg=max_turn_angle_deg,
                )
            except KeyError as error:
                raise GraphObjectNotFound(str(error.args[0])) from error
            with self._edit():
                new_node_id = self._new_node_id() if plan.hub is None else None
                hub_id, _added = apply_collapse_nodes(
                    self.airport_graph,
                    plan,
                    revision=self.revision,
                    new_node_id=new_node_id,
                )
            return CommandResult(hub_id, self.revision)

    def node_deletion_plan(
        self, node: Any, *, expected_revision: int
    ) -> CommandResult[dict[str, Any]]:
        with self._checked(expected_revision):
            self.require_node(node)
            return CommandResult(build_node_deletion_plan(self.airport_graph, node), self.revision)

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
            additions = prepare_node_deletion_additions(
                self.airport_graph, node, pair_ids, discard_unpaired=discard_unpaired
            )
            with self._edit():
                apply_node_deletion(self.airport_graph, node, additions)
            return CommandResult(None, self.revision)

    def update_node_attributes(
        self, node: Any, attributes: dict[str, Any], *, expected_revision: int
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            self.require_node(node)
            attributes = deepcopy(attributes)
            attributes.pop("pos", None)
            with self._edit():
                position = self.graph.nodes[node]["pos"]
                self.graph.nodes[node].clear()
                self.graph.nodes[node].update(pos=position, **attributes)
            return CommandResult(None, self.revision)

    def _role_edges(self, edges: Sequence[EdgeId]) -> list[EdgeId]:
        selected = list(dict.fromkeys(canonical_edge_id(self.require_edge(*e)) for e in edges))
        for e in selected:
            if self.graph.edges[e].get("aeroway") != "taxiway":
                raise ValueError(f"仅能标注滑行道 {e}")
        return selected

    @staticmethod
    def _apply_roles(
        airport: AirportGraph, edges: Sequence[EdgeId], role: TaxiwayRole | None
    ) -> None:
        for e in edges:
            data = airport.graph.edges[e]
            if role is None:
                data.pop("role", None)
            else:
                data["role"] = role.value

    def set_edge_roles(
        self, edges: Sequence[EdgeId], role: TaxiwayRole | None, *, expected_revision: int
    ) -> CommandResult[int]:
        with self._checked(expected_revision):
            selected = self._role_edges(edges)
            if not selected:
                raise ValueError("请选择滑行道")
            with self._edit():
                self._apply_roles(self.airport_graph, selected, role)
            return CommandResult(len(selected), self.revision)

    def routing_snapshot(
        self, edges: Sequence[EdgeId], role: TaxiwayRole | None, *, expected_revision: int
    ) -> AirportGraph:
        with self._checked(expected_revision):
            selected = self._role_edges(edges)
            snapshot = self.airport_graph.copy()
            self._apply_roles(snapshot, selected, role)
            return snapshot

    def update_edge_attributes(
        self, u: Any, v: Any, key: Any, attributes: dict[str, Any], *, expected_revision: int
    ) -> CommandResult[None]:
        with self._checked(expected_revision):
            u, v, key = self.require_edge(u, v, key)
            clear_role = "role" in attributes and attributes["role"] is None
            attributes = normalize_surface_attributes(deepcopy(attributes), edge=True)
            existing = self.graph.edges[u, v, key]
            if existing.get("aeroway") and not attributes.get("aeroway"):
                raise ValueError("更新已分类的边时必须保留 aeroway")
            with self._edit():
                data = self.graph.edges[u, v, key]
                protected = {name: data[name] for name in PROTECTED_EDGE_ATTRIBUTES if name in data}
                for name in PROTECTED_EDGE_ATTRIBUTES:
                    attributes.pop(name, None)
                if clear_role or attributes.get("aeroway") != "taxiway":
                    data.pop("role", None)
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
                        "offset_m": abs(float(node_station) - station),
                        "source_station_m": node_station,
                        "position": source.geometry.coords[index],
                    }
                )
        candidates.sort(key=lambda item: (item["offset_m"], item["distance_m"]))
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

    def _split_source_chain_with_existing_node(
        self,
        u: Any,
        v: Any,
        key: Any,
        node: Any,
        segment_index: int,
        station: float,
        *,
        endpoint_error: str = "切分位置不能与目标边端点重合",
    ) -> list[tuple[Any, Any, Any]]:
        data = deepcopy(self.graph.edges[u, v, key])
        segments = edge_source_segments(data)
        left_segments, right_segments = split_source_chain(segments, segment_index, station)
        if not left_segments or not right_segments:
            raise ValueError(endpoint_error)
        first, last = data.get("first", u), data.get("last", v)
        left_data, right_data = deepcopy(data), deepcopy(data)
        finalize_derived_edge_data(self.airport_graph, left_data, first, node, left_segments)
        finalize_derived_edge_data(self.airport_graph, right_data, node, last, right_segments)
        self.graph.remove_edge(u, v, key)
        left_key = self.graph.add_edge(first, node, **left_data)
        right_key = self.graph.add_edge(node, last, **right_data)
        created = [(first, node, left_key), (node, last, right_key)]
        remap_stand_clusters(self.airport_graph, {(u, v, key): created})
        return created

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
                self._split_source_chain_with_existing_node(
                    u,
                    v,
                    key,
                    node,
                    segment_index,
                    station,
                    endpoint_error="切分位置不能与派生边端点重合",
                )
                validate_edge_endpoints(self.airport_graph)
                validate_edge_sources(self.airport_graph)
            return CommandResult(node, self.revision)
