"""A compact representation of a directed walk through an airport graph."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from typing import Any, Iterator, Literal, Sequence, overload

from shapely.geometry import LineString

from adsb_processing.airport_surface import (
    AirportGraph,
    EdgeId,
    NodeId,
    RunwayInterface,
    canonical_edge_id,
    graph_id,
)
from adsb_processing.airport_surface import (
    DirectedEdge as DirectedEdge,
)
from adsb_processing.airport_surface import (
    DirectedEdgeId as DirectedEdgeId,
)
from adsb_processing.airport_surface import (
    parse_runway_refs as parse_runway_refs,
)


def _is_reverse_edge(left: DirectedEdge, right: DirectedEdge) -> bool:
    return left.from_ == right.to_ and left.to_ == right.from_ and left.key_ == right.key_


def collapse_backtracks(edges: Sequence[DirectedEdge]) -> tuple[DirectedEdge, ...]:
    """Cancel consecutive reverse-same-edge backtracks (spurs) using a stack."""
    stack: list[DirectedEdge] = []
    for edge in edges:
        if stack and _is_reverse_edge(stack[-1], edge):
            stack.pop()
        else:
            stack.append(edge)
    return tuple(stack)


def find_closed_loop(edges: Sequence[DirectedEdge]) -> tuple[NodeId, int] | None:
    """Detect a true closed cycle after collapsing reverse-same-edge backtracks.

    Multi-edge pushback spurs (e.g. ``A -> B -> C -> B -> A``) collapse cleanly and
    are not treated as closed loops. Returns ``(node, cycle_edge_count)`` for the
    first detected cycle, or ``None``.
    """
    reduced = collapse_backtracks(edges)
    if len(reduced) < 2:
        return None
    first_seen: dict[NodeId, int] = {reduced[0].from_: 0}
    for step, edge in enumerate(reduced, start=1):
        node = edge.to_
        previous = first_seen.get(node)
        if previous is not None:
            cycle_edges = step - previous
            if cycle_edges >= 2:
                return node, cycle_edges
        else:
            first_seen[node] = step
    return None


def find_reversal_indices(edges: Sequence[DirectedEdge]) -> tuple[int, ...]:
    """Return start edge indices of consecutive 2-step reversals (``u -> v`` then ``v -> u``)."""
    return tuple(
        index
        for index, (left, right) in enumerate(pairwise(edges))
        if _is_reverse_edge(left, right)
    )


def find_reversals(edges: Sequence[DirectedEdge]) -> tuple[NodeId, ...]:
    """Return pivot nodes of consecutive 2-step reversals (``u -> v`` then ``v -> u``)."""
    return tuple(edges[index].to_ for index in find_reversal_indices(edges))


@dataclass(frozen=True, slots=True)
class PathOD:
    """Topology-derived surface OD for a path connecting a stand and a runway interface."""

    movement: Literal["departure", "arrival"]
    stand_ref: str
    runway_refs: frozenset[str]
    interface_node: NodeId
    runway_direction: str | None = None

    @property
    def runway_ref(self) -> str | None:
        if self.runway_direction:
            return self.runway_direction
        return "/".join(sorted(self.runway_refs)) if 1 <= len(self.runway_refs) <= 2 else None

    @property
    def origin(self) -> str | None:
        return self.stand_ref if self.movement == "departure" else self.runway_ref

    @property
    def destination(self) -> str | None:
        return self.runway_ref if self.movement == "departure" else self.stand_ref


class Path(Sequence[DirectedEdge]):
    """AirportGraph 上有顺序、有方向且拓扑连续的路径。

    ``Path`` 只保存对机场图的引用，不复制整个图。``edges`` 按飞机实际经过
    的先后顺序保存。允许空路径，也允许重复经过同一条边，以表达折返或环路。
    """

    def __init__(
        self,
        airport_graph: AirportGraph,
        edges: Sequence[DirectedEdge | EdgeId],
        *,
        validate: bool = True,
        legacy_interfaces: bool = False,
    ) -> None:
        self.airport_graph = airport_graph
        self._legacy_interfaces = legacy_interfaces
        self._edges = tuple(e if isinstance(e, DirectedEdge) else DirectedEdge(*e) for e in edges)
        if validate:
            self.base_validate()

    def __len__(self) -> int:
        return len(self._edges)

    @overload
    def __getitem__(self, index: int) -> DirectedEdge: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[DirectedEdge, ...]: ...

    def __getitem__(self, index: int | slice) -> DirectedEdge | tuple[DirectedEdge, ...]:
        return self._edges[index]

    def __iter__(self) -> Iterator[DirectedEdge]:
        return iter(self._edges)

    @property
    def edges(self) -> tuple[DirectedEdge, ...]:
        """按实际遍历顺序返回有向边序列。"""
        return self._edges

    @property
    def edge_ids(self) -> tuple[EdgeId, ...]:
        """返回每条边的完整标识 ``(from_, to_, key_)``。"""
        return tuple(edge.id for edge in self)

    @property
    def nodes(self) -> tuple[Any, ...]:
        """根据边序列生成按遍历顺序排列的节点序列。"""
        if not self._edges:
            return ()
        return (self._edges[0].from_, *(edge.to_ for edge in self._edges))

    def base_validate(self) -> None:
        """检查所有边存在于图中，并检查相邻边是否首尾相接。"""
        for edge in self._edges:
            if edge.from_ == edge.to_:
                raise ValueError(f"Self-loop path direction is not supported: {edge.id!r}")
            if not self.airport_graph.graph.has_edge(edge.from_, edge.to_, edge.key_):
                raise ValueError(f"Unknown graph edge: {(edge.from_, edge.to_, edge.key_)!r}")
        for left, right in pairwise(self._edges):
            if left.to_ != right.from_:
                raise ValueError(f"Discontinuous path between {left!r} and {right!r}")

    def oriented_geometry(self, edge: DirectedEdge) -> LineString:
        """返回坐标顺序与 ``edge.from_ -> edge.to_`` 遍历方向一致的边几何。"""
        return self.airport_graph.oriented_edge_geometry(edge.from_, edge.to_, edge.key_)

    @property
    def geometry(self) -> LineString:
        """将所有有向边按遍历顺序拼接为一条完整路径几何。"""
        if not self._edges:
            return LineString()
        pieces = [self.oriented_geometry(edge) for edge in self._edges]
        coords = list(pieces[0].coords)
        for piece in pieces[1:]:
            coords.extend(list(piece.coords)[1:])
        return LineString(coords)

    @property
    def total_length(self) -> float:
        """返回路径总长度；重复经过的边会重复计入。单位为米。"""
        return sum(
            self.airport_graph.length(
                self.airport_graph.graph.edges[e.from_, e.to_, e.key_]["geometry"]
            )
            for e in self._edges
        )

    def _runway_interface(self, is_departure: bool) -> tuple[RunwayInterface, EdgeId] | None:
        if not self._edges:
            return None
        edge = self._edges[-1 if is_departure else 0]
        node = edge.to_ if is_departure else edge.from_
        interface = self.airport_graph.runway_interface_at(node)
        key = canonical_edge_id(edge.id)
        if interface is None or key not in interface.taxiway_edges:
            return None
        if not self._legacy_interfaces and self.airport_graph.is_runway_crossing(key):
            return None
        return interface, key

    def endpoints(
        self, *, is_departure: bool
    ) -> tuple[str | None, tuple[NodeId, frozenset[str]] | None]:
        """Resolve each end independently, including partially observed trajectories."""
        if not self._edges:
            return None, None
        stand = self.airport_graph.stand_for_edge(self._edges[0 if is_departure else -1].id)
        endpoint = self._runway_interface(is_departure)
        if endpoint is None:
            return stand, None
        interface, _ = endpoint
        return stand, (interface.node, interface.runway_refs)

    def runway_direction(self, *, is_departure: bool) -> str | None:
        """Resolve the matched interface even when the stand end is missing."""
        endpoint = self._runway_interface(is_departure)
        if endpoint is None:
            return None
        interface, key = endpoint
        return interface.direction(key, is_departure=is_departure)

    @cached_property
    def od(self) -> PathOD | None:
        for departure in (True, False):
            stand, runway = self.endpoints(is_departure=departure)
            if stand is not None and runway is not None:
                node, refs = runway
                return PathOD(
                    movement="departure" if departure else "arrival",
                    stand_ref=stand,
                    runway_refs=refs,
                    interface_node=node,
                    runway_direction=self.runway_direction(is_departure=departure),
                )
        return None

    @property
    def closed_loop(self) -> tuple[NodeId, int] | None:
        """返回首个长度 >= 3 的闭合环路 ``(节点, 环边数)``；排除 2 步推出折返。"""
        return find_closed_loop(self._edges)

    @property
    def has_closed_loop(self) -> bool:
        """路径是否包含长度 >= 3 的闭合环路。"""
        return self.closed_loop is not None

    @property
    def reversals(self) -> tuple[NodeId, ...]:
        """返回路径中连续 2 步同边折返的拐点节点序列。"""
        return find_reversals(self._edges)

    def subpath(self, start: int | None = None, stop: int | None = None) -> Path:
        """Return a contiguous edge slice preserving graph and runway interface mode."""
        return Path(
            self.airport_graph, self._edges[start:stop],
            validate=False, legacy_interfaces=self._legacy_interfaces,
        )

    def trim_runway_edges(
        self,
        *,
        is_departure: bool,
        runway_edges: frozenset[EdgeId] | None = None,
    ) -> Path:
        """裁剪跑道端的连续跑道滑跑边，返回新的 ``Path``（不修改原对象）。"""

        def _is_runway(edge: DirectedEdge) -> bool:
            if runway_edges is not None:
                return edge.id in runway_edges
            return (
                self.airport_graph.graph.edges[edge.from_, edge.to_, edge.key_].get("aeroway")
                == "runway"
            )

        if is_departure:
            end = len(self._edges)
            while end > 0 and _is_runway(self._edges[end - 1]):
                end -= 1
            return self.subpath(stop=end)
        else:
            start = 0
            while start < len(self._edges) and _is_runway(self._edges[start]):
                start += 1
            return self.subpath(start=start)

    def to_record(self) -> PathRecord:
        """将路径转换为绑定当前图版本的最小持久化记录。"""
        return PathRecord.from_path(self)


class PathGraphMismatch(ValueError):
    """Raised when a persisted path is resolved against a different graph."""


@dataclass(frozen=True, slots=True)
class PathRecord:
    """Minimal persistent representation of a path tied to one exact graph."""

    graph_id: str
    edges: tuple[DirectedEdge, ...]
    legacy_interfaces: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "edges",
            tuple(
                edge if isinstance(edge, DirectedEdge) else DirectedEdge(*edge)
                for edge in self.edges
            ),
        )

    @classmethod
    def from_path(cls, path: Path) -> PathRecord:
        return cls(graph_id(path.airport_graph), path.edges, path._legacy_interfaces)

    def resolve(self, airport_graph: AirportGraph, *, actual_graph_id: str | None = None) -> Path:
        resolved_graph_id = (
            actual_graph_id if actual_graph_id is not None else graph_id(airport_graph)
        )
        if resolved_graph_id != self.graph_id:
            raise PathGraphMismatch(
                f"Path requires graph {self.graph_id!r}, got {resolved_graph_id!r}"
            )
        return Path(airport_graph, self.edges, legacy_interfaces=self.legacy_interfaces)

    def to_dict(self) -> dict[str, Any]:
        return {
            "graph_id": self.graph_id,
            **({"legacy_interfaces": True} if self.legacy_interfaces else {}),
            "edges": [[edge.from_, edge.to_, edge.key_] for edge in self.edges],
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> PathRecord:
        return cls(
            graph_id=str(value["graph_id"]),
            legacy_interfaces=value.get("legacy_interfaces") is True,
            edges=tuple(DirectedEdge(*edge) for edge in value["edges"]),
        )


def path_total_length(
    airport_graph: AirportGraph,
    edges: Sequence[DirectedEdge],
    edge_lengths: dict[EdgeId, float] | None = None,
) -> float:
    """Compute total metric length of ``edges`` with an optional caller-owned edge length cache."""
    cache = edge_lengths if edge_lengths is not None else {}
    total = 0.0
    for edge in edges:
        key = edge.id
        length = cache.get(key)
        if length is None:
            length = float(
                airport_graph.length(
                    airport_graph.graph.edges[edge.from_, edge.to_, edge.key_]["geometry"]
                )
            )
            cache[key] = length
            cache[(edge.to_, edge.from_, edge.key_)] = length
        total += length
    return total
