"""One compiler and shared geometry per airport snapshot, independent route caches."""

from __future__ import annotations

from .identifiers import EdgeId
from .models import AirportGraph
from .routing import RoutingGraph, _EdgeGeometry
from .routing_rules import compile_rules
from .routing_types import Movement, RoutingConfig


class RoutingGraphBuilder:
    def __init__(self, airport: AirportGraph):
        self.projected = airport.projected_edges()
        self.rules = compile_rules(airport, self.projected)
        self._geometry: dict[float, dict[EdgeId, _EdgeGeometry]] = {}
        self._routers: dict[tuple[Movement, RoutingConfig], RoutingGraph] = {}

    def build(
        self, movement: Movement, config: RoutingConfig, *, preview: bool = False
    ) -> RoutingGraph:
        if movement not in ("departure", "arrival"):
            raise ValueError(f"Invalid movement: {movement}")
        if not preview:
            self.rules.validate()
        key = (movement, config)
        if key not in self._routers:
            sample = config.tangent_sample_m
            if sample not in self._geometry:
                self._geometry[sample] = {
                    edge: _EdgeGeometry.from_line(line, sample) for edge, line in self.projected
                }
            self._routers[key] = RoutingGraph(
                self.projected,
                config,
                movement=movement,
                rules=self.rules,
                geometry=self._geometry[sample],
            )
        return self._routers[key]
