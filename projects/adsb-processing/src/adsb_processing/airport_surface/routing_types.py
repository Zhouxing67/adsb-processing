"""Shared metric coordinates, directed edge identities and routing options."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from math import hypot
from typing import Literal, Protocol

from shapely.geometry import LineString

from .geometry import DEFAULT_TANGENT_SAMPLE_M
from .identifiers import EdgeId, EdgeKey, NodeId

type Movement = Literal["arrival", "departure"]


class TaxiwayRole(StrEnum):
    NORMAL = "normal"
    CONNECTOR = "runway_connector"
    EXIT = "rapid_exit"
    ENTRY = "runway_entry"
    CROSSING = "runway_crossing"


type DirectedEdgeId = EdgeId
type ProjectedEdges = tuple[tuple[EdgeId, LineString], ...]


@dataclass(frozen=True, slots=True)
class RoutingConfig:
    max_turn_angle_deg: float = 130.0
    tangent_sample_m: float = DEFAULT_TANGENT_SAMPLE_M


@dataclass(frozen=True, slots=True)
class DirectedEdge:
    """
    路径中的一条由u到v的边。
    ``from_`` 和 ``to_`` 是边两端的节点 ID；``key_`` 用于区分 MultiGraph 中
    连接同一对节点的多条平行边。三者共同确定一条具体的边。
    """

    from_: NodeId
    to_: NodeId
    key_: EdgeKey

    @property
    def id(self) -> EdgeId:
        return self.from_, self.to_, self.key_


class PointLike(Protocol):
    """Minimal 2D metric point protocol satisfied by ``ProjectedPoint`` and Shapely ``Point``."""

    @property
    def x(self) -> float: ...

    @property
    def y(self) -> float: ...


@dataclass(frozen=True, slots=True)
class ProjectedPoint:
    """Lightweight pure-Python 2D metric point avoiding per-observation GEOS allocations."""

    x: float
    y: float

    def distance(self, other: PointLike) -> float:
        return hypot(self.x - other.x, self.y - other.y)
