"""Domain models and deterministic identifiers for the airport route library."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from airport_surface import AirportGraph, graph_id
from path_map import DirectedEdge, Path, PathRecord


class AnomalyStatus(StrEnum):
    UNCHECKED = "unchecked"
    PASSED = "passed"
    ANOMALOUS = "anomalous"


type AnomalyReasons = list[dict[str, str]]


class RouteStatus(StrEnum):
    """Lifecycle and review status of a stored taxi route."""

    CANDIDATE = "candidate"
    VERIFIED = "verified"
    REJECTED = "rejected"
    MANUAL = "manual"


class RouteSource(StrEnum):
    """How a route entry entered the library."""

    MATCHED = "matched"
    MANUAL = "manual"


def normalize_stand_ref(stand_ref: str) -> str:
    value = stand_ref.strip().upper()
    if not value:
        raise ValueError("stand_ref must be a non-empty string")
    return value


def normalize_runway_ref(runway_ref: str) -> str:
    value = runway_ref.strip().upper()
    if not value:
        raise ValueError("runway_ref must be a non-empty string")
    return value


def normalize_movement(movement: str) -> str:
    value = movement.strip().lower()
    if value not in ("departure", "arrival"):
        raise ValueError(f"Unsupported movement: {movement!r}")
    return value


def serialize_edges(edges: Sequence[DirectedEdge]) -> str:
    """Serialize directed edges in the same compact JSON shape as PathRecord."""
    payload = [[edge.from_, edge.to_, edge.key_] for edge in edges]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def deserialize_edges(edges_json: str) -> tuple[DirectedEdge, ...]:
    raw = json.loads(edges_json)
    return tuple(DirectedEdge(str(edge[0]), str(edge[1]), int(edge[2])) for edge in raw)


def make_route_id(
    graph_identity: str,
    movement: str,
    stand_ref: str,
    runway_ref: str,
    edges_json: str,
) -> str:
    """Build a deterministic, idempotent route identifier scoped to graph and OD."""
    seed = "\0".join(
        (
            graph_identity,
            normalize_movement(movement),
            normalize_stand_ref(stand_ref),
            normalize_runway_ref(runway_ref),
            edges_json,
        )
    ).encode("utf-8")
    return f"r-{hashlib.sha256(seed).hexdigest()[:20]}"


@dataclass(frozen=True, slots=True)
class RouteFlightMatch:
    """One deduplicated (route_id, movement, flight_id) historical match."""

    route_id: str
    movement: str
    flight_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "movement", normalize_movement(self.movement))
        cleaned_flight = str(self.flight_id).strip()
        if not cleaned_flight:
            raise ValueError("flight_id must be a non-empty string")
        object.__setattr__(self, "flight_id", cleaned_flight)


@dataclass(frozen=True, slots=True)
class RouteEntry:
    """One deduplicated taxi route template stored in PostgreSQL."""

    route_id: str
    graph_id: str
    movement: str
    stand_ref: str
    runway_ref: str
    runway_interface_node: str
    edges: tuple[DirectedEdge, ...]
    edge_count: int
    total_length_m: float
    flight_count: int = 0
    status: RouteStatus = RouteStatus.CANDIDATE
    source: RouteSource = RouteSource.MATCHED
    note: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    anomaly_status: AnomalyStatus = AnomalyStatus.UNCHECKED
    anomaly_reasons: tuple[dict[str, str], ...] = ()

    @property
    def edges_json(self) -> str:
        return serialize_edges(self.edges)

    def to_path_record(self) -> PathRecord:
        return PathRecord(self.graph_id, self.edges)

    def resolve(
        self, airport_graph: AirportGraph, *, actual_graph_id: str | None = None
    ) -> Path:
        return self.to_path_record().resolve(
            airport_graph, actual_graph_id=actual_graph_id
        )

    @classmethod
    def from_path(
        cls,
        airport_graph: AirportGraph,
        path: Path,
        *,
        movement: str,
        stand_ref: str,
        runway_ref: str,
        graph_identity: str | None = None,
        total_length_m: float | None = None,
        flight_count: int = 0,
        status: RouteStatus = RouteStatus.CANDIDATE,
        source: RouteSource = RouteSource.MATCHED,
        note: str | None = None,
    ) -> RouteEntry:
        if not path.edges:
            raise ValueError("Cannot create a RouteEntry from an empty Path")
        normalized_movement = normalize_movement(movement)
        normalized_stand = normalize_stand_ref(stand_ref)
        normalized_runway = normalize_runway_ref(runway_ref)
        identity = graph_identity or graph_id(airport_graph)
        edges_json = serialize_edges(path.edges)
        od = path.od
        if od is not None and od.movement == normalized_movement:
            interface_node = str(od.interface_node)
        else:
            interface_node = (
                str(path.edges[-1].to_)
                if normalized_movement == "departure"
                else str(path.edges[0].from_)
            )
        resolved_length = (
            float(total_length_m) if total_length_m is not None else float(path.total_length)
        )
        return cls(
            route_id=make_route_id(
                identity,
                normalized_movement,
                normalized_stand,
                normalized_runway,
                edges_json,
            ),
            graph_id=identity,
            movement=normalized_movement,
            stand_ref=normalized_stand,
            runway_ref=normalized_runway,
            runway_interface_node=interface_node,
            edges=path.edges,
            edge_count=len(path.edges),
            total_length_m=resolved_length,
            flight_count=max(0, int(flight_count)),
            status=status,
            source=source,
            note=note,
        )
