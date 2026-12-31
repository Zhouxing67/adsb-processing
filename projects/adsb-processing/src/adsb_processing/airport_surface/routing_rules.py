"""Compile physical edge attributes once for both movement directions."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from shapely import LineString, Point, STRtree

from .geometry import edge_end_tangents
from .identifiers import EdgeId, NodeId
from .models import AirportGraph, canonical_edge_id
from .routing_types import Movement, ProjectedEdges, TaxiwayRole

RULE_VERSION = 3


@dataclass(frozen=True, slots=True)
class RoutingIssue:
    code: str
    edges: tuple[EdgeId, ...]
    blocking: bool = True


class RoutingConflict(ValueError):
    def __init__(self, issues: tuple[RoutingIssue, ...]):
        self.issues = issues
        super().__init__(f"{len(issues)} routing conflicts: {issues[0]}")


@dataclass(frozen=True, slots=True)
class EdgeRule:
    role: TaxiwayRole | None
    effective: str
    root: NodeId | None
    arrival: tuple[EdgeId, ...]
    departure: tuple[EdgeId, ...]
    conflict: str | None = None

    @property
    def source(self) -> str:
        return "manual" if self.role is not None else "inferred"

    def directions(self, movement: Movement) -> tuple[EdgeId, ...]:
        return self.arrival if movement == "arrival" else self.departure

    def disabled_reason(self, movement: Movement) -> str | None:
        return None if self.directions(movement) else self.conflict or self.effective


@dataclass(frozen=True, slots=True)
class RoutingRules:
    edges: Mapping[EdgeId, EdgeRule]
    issues: tuple[RoutingIssue, ...]
    runway_nodes: frozenset[NodeId]
    runway_edges: frozenset[EdgeId]
    crossing_pairs: Mapping[EdgeId, EdgeId]
    version: int = RULE_VERSION

    def validate(self) -> None:
        conflicts = tuple(i for i in self.issues if i.blocking)
        if conflicts:
            raise RoutingConflict(conflicts)

    def allows(self, incoming: EdgeId, outgoing: EdgeId, movement: Movement) -> bool:
        # A two-ended stand admits both orientations, never through traffic.
        terminal = outgoing if movement == "departure" else incoming
        if self.edges[canonical_edge_id(terminal)].effective == "parking_position":
            return False
        if incoming[1] not in self.runway_nodes:
            return True
        first, second = canonical_edge_id(incoming), canonical_edge_id(outgoing)
        if first in self.crossing_pairs or second in self.crossing_pairs:
            return self.crossing_pairs.get(first) == second
        # Only runway roll or a single movement-appropriate boundary crossing.
        before = first in self.runway_edges
        after = second in self.runway_edges
        return after if movement == "departure" else before


def reverse(e: EdgeId) -> EdgeId:
    return e[1], e[0], e[2]


def _crossings(projected: ProjectedEdges, runways: set[EdgeId]) -> list[RoutingIssue]:
    """Flag interior intersections without a common topological junction."""
    lines = [(e, line) for e, line in projected if e in runways]
    tree = STRtree([line for _, line in lines])
    issues = []
    for edge, shape in projected:
        if edge in runways:
            continue
        for i in sorted(tree.query(shape, predicate="crosses")):
            runway, line = lines[i]
            shared = set(edge[:2]).intersection(runway[:2])
            if shared and _only_shared_endpoints(shape, line, edge, shared):
                continue
            issues.append(RoutingIssue("unlinked_crossing", (edge, runway), blocking=False))
    return issues


def _only_shared_endpoints(
    shape: LineString, runway: LineString, edge: EdgeId, shared: set[NodeId]
) -> bool:
    # Projection may shift a shared endpoint a few nanometres into both lines.
    # Still report any second crossing farther down the same pair of lines.
    ends = [Point(shape.coords[0 if node == edge[0] else -1]) for node in shared]
    crossing = shape.intersection(runway)
    points = getattr(crossing, "geoms", (crossing,))
    return all(any(point.distance(end) < 1e-6 for end in ends) for point in points)


class _Compiler:
    def __init__(self, airport: AirportGraph, projected: ProjectedEdges):
        self.airport = airport
        self.lines = dict(projected)
        self.pairs: dict[EdgeId, EdgeId] = {}
        self.incident: dict[NodeId, list[EdgeId]] = defaultdict(list)
        self.kinds: dict[EdgeId, str] = {}
        self.roles: dict[EdgeId, TaxiwayRole] = {}
        self.rules: dict[EdgeId, EdgeRule] = {}
        self.issues: list[RoutingIssue] = []
        self.invalid: dict[EdgeId, str] = {}
        for e, _ in projected:
            u, v, _key = e
            data = airport.graph.edges[e]
            kind = data.get("aeroway") or "other"
            self.kinds[e] = kind
            self.incident[u].append(e)
            self.incident[v].append(e)
            if data.get("role") is not None:
                if kind != "taxiway":
                    raise ValueError(f"role on non-taxiway {e}")
                self.roles[e] = TaxiwayRole(data["role"])
            effective = "normal" if kind == "taxiway" else kind
            self.rules[e] = EdgeRule(
                self.roles.get(e), effective, None, (e, reverse(e)), (e, reverse(e))
            )
        self.runways = {e for e, k in self.kinds.items() if k == "runway"}
        self.roots = {n for e in self.runways for n in e[:2]}
        self.issues.extend(_crossings(projected, self.runways))

    def fail(self, code: str, *edges: EdgeId) -> None:
        issue = RoutingIssue(code, tuple(sorted(set(edges))))
        if issue not in self.issues:
            self.issues.append(issue)
        for e in edges:
            self.invalid[e] = code

    def stands(self) -> None:
        for e, kind in self.kinds.items():
            if kind != "parking_position":
                continue
            marked = [
                n for n in e[:2] if self.airport.graph.nodes[n].get("aeroway") == "parking_position"
            ]
            if not marked and all(
                any(self.kinds[other] == "taxiway" for other in self.incident[node])
                for node in e[:2]
            ):
                continue
            ends = marked or [n for n in e[:2] if len(self.incident[n]) == 1]
            if len(ends) != 1:
                self.fail("ambiguous_stand", e)
                continue
            out = e if ends[0] == e[0] else reverse(e)
            self.rules[e] = EdgeRule(None, kind, ends[0], (reverse(out),), (out,))

    def _opposite_sides(self, root: NodeId, a: EdgeId, b: EdgeId) -> bool:
        def outward(edge: EdgeId) -> tuple[float, float]:
            start, end = edge_end_tangents(self.lines[edge])
            return start if edge[0] == root else (-end[0], -end[1])

        ax, ay = outward(a)
        bx, by = outward(b)
        for runway in self.incident[root]:
            if runway in self.runways:
                dx, dy = outward(runway)
                if (dx * ay - dy * ax) * (dx * by - dy * bx) >= 0:
                    return False
        return True

    def crossings(self) -> None:
        """Accept a simple marked chain through exactly one runway junction."""
        pending = {e for e, role in self.roles.items() if role == TaxiwayRole.CROSSING}
        marked: dict[NodeId, list[EdgeId]] = defaultdict(list)
        for edge in sorted(pending):
            for node in edge[:2]:
                marked[node].append(edge)
        while pending:
            stack = [min(pending)]
            chain: set[EdgeId] = set()
            nodes: set[NodeId] = set()
            while stack:
                edge = stack.pop()
                if edge not in pending:
                    continue
                pending.remove(edge)
                chain.add(edge)
                for node in edge[:2]:
                    if node not in nodes:
                        nodes.add(node)
                        stack.extend(marked[node])
            roots = nodes & self.roots
            if not roots:
                self.fail("orphan_crossing", *chain)
                continue
            if (
                len(roots) != 1
                or len(nodes) != len(chain) + 1
                or any(len(marked[n]) > 2 for n in nodes)
            ):
                self.fail("ambiguous_crossing", *chain)
                continue
            root = roots.pop()
            if len(marked[root]) != 2:
                self.fail("incomplete_crossing", *chain)
                continue
            a, b = marked[root]
            if not self._opposite_sides(root, a, b):
                self.fail("same_side_crossing", *chain)
                continue
            self.pairs[a], self.pairs[b] = b, a
            for edge in chain:
                both = (edge, reverse(edge))
                role = TaxiwayRole.CROSSING
                self.rules[edge] = EdgeRule(role, role.value, root, both, both)

    def _interface_arms(self) -> set[EdgeId]:
        """Find incoming arms before expanding any manually labelled junction branches."""
        arms: set[EdgeId] = set()
        for root in sorted(self.roots):
            for edge in self.incident[root]:
                if self.kinds[edge] != "taxiway":
                    continue
                node = root
                while edge not in arms and self.roles.get(edge) not in (
                    TaxiwayRole.NORMAL,
                    TaxiwayRole.CROSSING,
                ):
                    arms.add(edge)
                    node = edge[1] if node == edge[0] else edge[0]
                    incident = self.incident[node]
                    if len(incident) != 2 or node in self.roots:
                        break
                    other = incident[1] if incident[0] == edge else incident[0]
                    if self.kinds[other] != "taxiway":
                        break
                    edge = other
        return arms

    def connectors(self) -> None:
        # Traverse away from every runway. Never infer a continuation across a junction.
        queue: deque[tuple[NodeId, EdgeId, EdgeId | None]] = deque()
        for interface in sorted(self.airport.iter_runway_interfaces(), key=lambda i: i.node):
            root = interface.node
            for e in sorted(interface.taxiway_edges):
                if (
                    e in self.kinds
                    and root in self.roots
                    and self.roles.get(e) != TaxiwayRole.CROSSING
                ):
                    queue.append((root, e if e[0] == root else reverse(e), None))
        arms = self._interface_arms()
        claimed: dict[EdgeId, tuple[NodeId, EdgeId]] = {}
        while queue:
            root, direct, previous = queue.popleft()
            e = canonical_edge_id(direct)
            if e in claimed:
                old_root, old_dir = claimed[e]
                if old_root != root or old_dir != direct or previous is not None:
                    self.fail("multiple_roots" if old_root != root else "connector_cycle", e)
                continue
            claimed[e] = (root, direct)
            role = self.roles.get(e)
            if role == TaxiwayRole.NORMAL:
                self.fail("normal_at_runway", e)
                continue
            end = direct[1]
            if end in self.roots:
                self.fail("runway_to_runway", e)
                continue
            effective = role or TaxiwayRole.CONNECTOR
            self.rules[e] = EdgeRule(
                role,
                effective.value,
                root,
                () if role == TaxiwayRole.ENTRY else (direct,),
                () if role == TaxiwayRole.EXIT else (reverse(direct),),
            )
            if previous is not None:
                upstream = self.rules[previous]
                for movement in ("arrival", "departure"):
                    if self.rules[e].directions(movement) and not upstream.directions(movement):
                        self.fail("disconnected_role", previous, e)
                if role in (TaxiwayRole.EXIT, TaxiwayRole.ENTRY) and upstream.role is None:
                    self.issues.append(RoutingIssue("unmarked_gap", (previous, e), False))
            incident = self.incident[end]
            for other in incident:
                if other == e or self.kinds[other] != "taxiway":
                    continue
                next_role = self.roles.get(other)
                if role in (TaxiwayRole.EXIT, TaxiwayRole.ENTRY) and next_role is None:
                    continue
                if next_role in (TaxiwayRole.NORMAL, TaxiwayRole.CROSSING) or (
                    len(incident) != 2 and next_role is None
                ):
                    continue
                # An independent interface branch can finish at the same public junction.
                if len(incident) > 2 and other in arms:
                    continue
                queue.append((root, other if other[0] == end else reverse(other), e))
        for e, role in self.roles.items():
            if role not in (TaxiwayRole.NORMAL, TaxiwayRole.CROSSING) and e not in claimed:
                self.fail("orphan_connector", e)

    def compile(self) -> RoutingRules:
        self.stands()
        self.crossings()
        self.connectors()
        for e, code in self.invalid.items():
            r = self.rules[e]
            self.rules[e] = EdgeRule(r.role, r.effective, None, (), (), code)
        return RoutingRules(
            MappingProxyType(self.rules),
            tuple(self.issues),
            frozenset(self.roots),
            frozenset(self.runways),
            MappingProxyType(self.pairs),
        )


def compile_rules(airport: AirportGraph, projected: ProjectedEdges) -> RoutingRules:
    return _Compiler(airport, projected).compile()
