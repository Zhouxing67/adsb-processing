"""Tests for AirportGraph OD extraction and PostgreSQL public.airports_od sync."""

from __future__ import annotations

import networkx as nx
import pytest
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph, AirportOdRecord, extract_airport_od
from adsb_processing.db import PostgresConnection
from adsb_processing.route_library import AirportOdRepository
from tests.flight_database_fixture import reset_test_database


def _sample_graph(
    *,
    stands: tuple[str | None, ...] = ("201", "101", "201", "", None),
    runways: tuple[str | None, ...] = ("18L/36R", "01/19", "18l/36r", None),
) -> AirportGraph:
    graph = nx.MultiGraph()
    node_idx = 1

    def add_segment(attrs: dict[str, object]) -> None:
        nonlocal node_idx
        u = str(node_idx)
        v = str(node_idx + 1)
        node_idx += 2
        p1 = (116.6 + node_idx * 0.0001, 40.08)
        p2 = (116.6 + (node_idx + 1) * 0.0001, 40.08)
        graph.add_node(u, pos=p1)
        graph.add_node(v, pos=p2)
        graph.add_edge(u, v, key=0, geometry=LineString([p1, p2]), **attrs)

    for stand_ref in stands:
        attrs: dict[str, object] = {"aeroway": "parking_position"}
        if stand_ref is not None:
            attrs["ref"] = stand_ref
        add_segment(attrs)

    add_segment({"aeroway": "taxiway", "ref": "A1"})

    for runway_ref in runways:
        attrs = {"aeroway": "runway"}
        if runway_ref is not None:
            attrs["ref"] = runway_ref
        add_segment(attrs)

    return AirportGraph(graph, Proj("EPSG:32650"))


def test_extract_airport_od_deduplicates_splits_and_orders():
    graph = _sample_graph()
    records = extract_airport_od(graph)

    assert records == [
        AirportOdRecord(ref="01", type="runway"),
        AirportOdRecord(ref="18L", type="runway"),
        AirportOdRecord(ref="19", type="runway"),
        AirportOdRecord(ref="36R", type="runway"),
        AirportOdRecord(ref="101", type="stand"),
        AirportOdRecord(ref="201", type="stand"),
    ]


def test_airport_od_record_rejects_blank_ref():
    with pytest.raises(ValueError, match="non-empty"):
        AirportOdRecord(ref="   ", type="stand")


def test_airport_od_repository_sync_is_idempotent_and_preserves_odids():
    dsn = reset_test_database()
    connection = PostgresConnection(dsn)
    try:
        repo = AirportOdRepository(connection)

        initial = repo.sync_graph(_sample_graph())
        assert initial.stands == 2
        assert initial.runways == 4
        assert initial.total == 6
        assert initial.inserted == 6
        assert initial.existing == 0
        assert initial.deleted == 0

        rows_before = {(row.type, row.ref): row.odid for row in repo.list_all()}
        assert len(rows_before) == 6
        assert [row.ref for row in repo.list_all(od_type="stand")] == ["101", "201"]
        assert [row.ref for row in repo.list_all(od_type="runway")] == ["01", "18L", "19", "36R"]

        # Idempotent re-sync
        repeat = repo.sync_graph(_sample_graph())
        assert repeat.inserted == 0
        assert repeat.existing == 6
        assert repeat.deleted == 0
        assert {(row.type, row.ref): row.odid for row in repo.list_all()} == rows_before

        # Replace sync: drop stand 101 & runway 01/19, add stand 301 & runway 18R/36L
        updated_graph = _sample_graph(stands=("201", "301"), runways=("18L/36R", "18R/36L"))
        replaced = repo.sync_graph(updated_graph, replace=True)
        assert replaced.stands == 2
        assert replaced.runways == 4
        assert replaced.inserted == 3  # 301, 18R, 36L
        assert replaced.existing == 3  # 201, 18L, 36R
        assert replaced.deleted == 3  # 101, 01, 19

        rows_after = {(row.type, row.ref): row.odid for row in repo.list_all()}
        assert rows_after[("stand", "201")] == rows_before[("stand", "201")]
        assert rows_after[("runway", "18L")] == rows_before[("runway", "18L")]
        assert ("stand", "101") not in rows_after
        assert ("stand", "301") in rows_after

        # Append mode preserves existing rows while adding back 101
        appended = repo.sync_graph(_sample_graph(stands=("101",), runways=()), replace=False)
        assert appended.inserted == 1
        assert appended.deleted == 0
        assert ("stand", "101") in {(row.type, row.ref) for row in repo.list_all()}
        assert ("stand", "301") in {(row.type, row.ref) for row in repo.list_all()}
    finally:
        connection.close()
