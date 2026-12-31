"""Pure in-memory Stem / Link topological decomposition for exact surface routes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from math import ceil, isfinite
from typing import Literal

from adsb_processing.airport_surface import AirportGraph, EdgeId, NodeId

from .path import Path

type GroupKey = tuple[Literal["arrival", "departure"], str, str | None]


def _require_non_blank(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class DecompositionInput:
    """Validated exact route input for Stem / Link decomposition."""

    route_id: str
    movement: Literal["arrival", "departure"]
    runway_ref: str
    stand_ref: str
    path: Path
    apron_group: str | None = None

    def __post_init__(self) -> None:
        _require_non_blank(self.route_id, "route_id")
        if self.movement not in ("arrival", "departure"):
            raise ValueError(f"Unsupported movement: {self.movement!r}")
        _require_non_blank(self.runway_ref, "runway_ref")
        _require_non_blank(self.stand_ref, "stand_ref")
        if self.apron_group is not None:
            _require_non_blank(self.apron_group, "apron_group")
        if not isinstance(self.path, Path):
            raise ValueError("path must be a Path instance")
        if len(self.path) == 0:
            raise ValueError("path must not be empty")
        self.path.base_validate()


@dataclass(frozen=True, slots=True)
class DecompositionConfig:
    """Configuration for prefix-based Stem / Link clustering."""

    ratio: float = 0.80
    max_tail_edges: int | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.ratio, bool)
            or not isinstance(self.ratio, (int, float))
            or not isfinite(self.ratio)
            or self.ratio <= 0.0
            or self.ratio > 1.0
        ):
            raise ValueError("ratio must be a finite number in (0, 1]")
        if self.max_tail_edges is not None and (
            isinstance(self.max_tail_edges, bool)
            or not isinstance(self.max_tail_edges, int)
            or self.max_tail_edges < 0
        ):
            raise ValueError("max_tail_edges must be a non-negative integer or None")


@dataclass(frozen=True, slots=True)
class RouteParts:
    """Decomposed Stem, optional Link, and junction node for one exact route."""

    route_id: str
    stem: Path
    link: Path | None
    junction_node: NodeId | None


@dataclass(slots=True)
class _TrieNode:
    children: dict[EdgeId, _TrieNode] = field(default_factory=dict)
    active_count: int = 0
    stand_counts: dict[str, int] = field(default_factory=dict)
    terminal_routes: set[int] = field(default_factory=set)


def _min_shared_edges(seed_length: int, ratio: Fraction, max_tail_edges: int | None) -> int:
    threshold = ceil(seed_length * ratio)
    if max_tail_edges is not None:
        threshold = max(threshold, seed_length - max_tail_edges)
    return threshold


def _aligned_edge_ids(route: DecompositionInput) -> tuple[EdgeId, ...]:
    edges = route.path.edges
    if route.movement == "arrival":
        return tuple(edge.id for edge in edges)
    return tuple(edge.id for edge in reversed(edges))


def _insert_route(root: _TrieNode, edges: tuple[EdgeId, ...], idx: int, stand_ref: str) -> None:
    curr = root
    for edge_id in edges:
        child = curr.children.get(edge_id)
        if child is None:
            child = _TrieNode()
            curr.children[edge_id] = child
        child.active_count += 1
        child.stand_counts[stand_ref] = child.stand_counts.get(stand_ref, 0) + 1
        curr = child
    curr.terminal_routes.add(idx)


def _remove_route(root: _TrieNode, edges: tuple[EdgeId, ...], idx: int, stand_ref: str) -> None:
    curr = root
    for edge_id in edges:
        child = curr.children[edge_id]
        child.active_count -= 1
        if child.active_count == 0:
            del curr.children[edge_id]
            return
        remaining = child.stand_counts[stand_ref] - 1
        if remaining == 0:
            del child.stand_counts[stand_ref]
        else:
            child.stand_counts[stand_ref] = remaining
        curr = child
    curr.terminal_routes.remove(idx)


def _collect_subtree_routes(start: _TrieNode) -> list[int]:
    members: list[int] = []
    stack = [start]
    while stack:
        node = stack.pop()
        if node.terminal_routes:
            members.extend(node.terminal_routes)
        stack.extend(node.children.values())
    return members


def slice_route(route: DecompositionInput, stem_len: int, *, clustered: bool) -> RouteParts:
    path = route.path
    if not clustered:
        return RouteParts(
            route_id=route.route_id,
            stem=path,
            link=None,
            junction_node=None,
        )

    if route.movement == "arrival":
        stem = path.subpath(stop=stem_len)
        link = path.subpath(start=stem_len) if stem_len < len(path) else None
        junction_node = stem[-1].to_
    else:
        stem = path.subpath(start=-stem_len)
        link = path.subpath(stop=-stem_len) if stem_len < len(path) else None
        junction_node = stem[0].from_
    return RouteParts(
        route_id=route.route_id,
        stem=stem,
        link=link,
        junction_node=junction_node,
    )


def _decompose_group(
    group_routes: list[DecompositionInput],
    ratio: Fraction,
    max_tail_edges: int | None,
) -> list[RouteParts]:
    ordered = sorted(group_routes, key=lambda item: (-len(item.path), item.route_id))
    aligned = [_aligned_edge_ids(route) for route in ordered]

    root = _TrieNode()
    for idx, route in enumerate(ordered):
        _insert_route(root, aligned[idx], idx, route.stand_ref)

    assigned = [False] * len(ordered)
    parts: list[RouteParts] = []

    for seed_idx, seed in enumerate(ordered):
        if assigned[seed_idx]:
            continue

        seed_edges = aligned[seed_idx]
        threshold = _min_shared_edges(len(seed_edges), ratio, max_tail_edges)

        anchor = root
        for step in range(threshold):
            anchor = anchor.children[seed_edges[step]]

        if len(anchor.stand_counts) < 2:
            assigned[seed_idx] = True
            _remove_route(root, seed_edges, seed_idx, seed.stand_ref)
            parts.append(slice_route(seed, len(seed_edges), clustered=False))
            continue

        lcp_node = anchor
        stem_len = threshold
        while not lcp_node.terminal_routes and len(lcp_node.children) == 1:
            lcp_node = next(iter(lcp_node.children.values()))
            stem_len += 1

        member_indices = _collect_subtree_routes(lcp_node)
        for member_idx in member_indices:
            member = ordered[member_idx]
            assigned[member_idx] = True
            _remove_route(root, aligned[member_idx], member_idx, member.stand_ref)
            parts.append(slice_route(member, stem_len, clustered=True))

    return parts


def decompose_routes(
    routes: Sequence[DecompositionInput],
    config: DecompositionConfig = DecompositionConfig(),
) -> tuple[RouteParts, ...]:
    """Decompose deduplicated exact routes into deterministic Stem / Link parts."""
    if not isinstance(config, DecompositionConfig):
        raise ValueError("config must be a DecompositionConfig instance")
    if not routes:
        return ()

    first_graph: AirportGraph = routes[0].path.airport_graph
    seen_ids: set[str] = set()
    groups: dict[GroupKey, list[DecompositionInput]] = {}

    for route in routes:
        if route.route_id in seen_ids:
            raise ValueError(f"Duplicate route_id: {route.route_id!r}")
        if route.path.airport_graph is not first_graph:
            raise ValueError("All routes must share the same AirportGraph instance")
        seen_ids.add(route.route_id)
        key: GroupKey = (route.movement, route.runway_ref, route.apron_group)
        groups.setdefault(key, []).append(route)

    # Keep ceiling exact even when callers change the thread's decimal precision.
    ratio = Fraction(str(config.ratio))
    results: list[RouteParts] = []
    for group_routes in groups.values():
        results.extend(_decompose_group(group_routes, ratio, config.max_tail_edges))

    results.sort(key=lambda part: part.route_id)
    return tuple(results)
