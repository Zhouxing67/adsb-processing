from __future__ import annotations

import networkx as nx
import pandas as pd
import pytest
from shapely.geometry import LineString, Point

from adsb_processing.airport_surface.models import AirportGraph
from adsb_processing.airport_surface.traffic_builder import (
    _build_airport_graph_from_osm,
    _merge_point_stand_positions,
    resolve_projection,
)


def test_explicit_metric_projection_is_accepted():
    projection = resolve_projection("EPSG:32618")

    assert projection.crs.to_epsg() == 32618


@pytest.mark.parametrize("specification", ["EPSG:4326", "EPSG:2263"])
def test_non_projected_or_non_metric_projection_is_rejected(specification):
    with pytest.raises(ValueError):
        resolve_projection(specification)


def test_merge_point_stand_positions_is_pure_and_reports_conflicts():
    original = {"10": (0.0, 0.0)}
    frame = pd.DataFrame(
        [
            {
                "type_": "node",
                "id_": 10,
                "aeroway": "parking_position",
                "geometry": Point(1.0, 1.0),
            },
            {
                "type_": "node",
                "id_": 20,
                "aeroway": "parking_position",
                "geometry": Point(2.0, 2.0),
            },
        ]
    )

    merged, issues = _merge_point_stand_positions(frame, original)

    assert original == {"10": (0.0, 0.0)}
    assert merged == {"10": (0.0, 0.0), "20": (2.0, 2.0)}
    assert issues == ["OSM node '10' has inconsistent coordinates"]


def test_build_airport_graph_from_osm_builds_indices_once(monkeypatch):
    raw = nx.MultiGraph()
    raw.add_edge(
        1,
        3,
        geometry=LineString([(0.0, 0.0), (0.001, 0.0), (0.002, 0.0)]),
        nodes=(1, 2, 3),
        aeroway="runway",
        ref="01/19",
    )
    raw.add_edge(
        2,
        4,
        geometry=LineString([(0.001, 0.0), (0.001, 0.001)]),
        nodes=(2, 4),
        aeroway="taxiway",
        ref="A",
    )
    raw.add_edge(
        4,
        5,
        geometry=LineString([(0.001, 0.001), (0.0015, 0.001)]),
        nodes=(4, 5),
        aeroway="parking_position",
        ref="101",
    )
    frame = pd.DataFrame(
        [
            {
                "type_": "node",
                "id_": 99,
                "aeroway": "parking_position",
                "ref": "P99",
                "geometry": Point(0.003, 0.003),
            }
        ]
    )

    calls = {"stand": 0, "runway": 0}
    orig_stand = AirportGraph.rebuild_stand_index
    orig_runway = AirportGraph.rebuild_runway_interfaces

    def count_stand(self):
        calls["stand"] += 1
        return orig_stand(self)

    def count_runway(self):
        calls["runway"] += 1
        return orig_runway(self)

    monkeypatch.setattr(AirportGraph, "rebuild_stand_index", count_stand)
    monkeypatch.setattr(AirportGraph, "rebuild_runway_interfaces", count_runway)

    graph = _build_airport_graph_from_osm(raw, frame, resolve_projection("EPSG:3857"), "TEST")

    assert calls == {"stand": 1, "runway": 1}
    assert "01" in graph.runway_to_edges and "19" in graph.runway_to_edges
    assert "101" in graph.stand_to_edges
    assert graph.graph.nodes["99"]["aeroway"] == "parking_position"
