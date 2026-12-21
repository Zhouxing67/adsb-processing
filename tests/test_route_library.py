from __future__ import annotations

import json

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from airport_surface import (
    AirportGraph,
    SourceEdge,
    SourceNode,
    SourceSegment,
    graph_id,
    save_graph,
)
from cli.batch_matching import BatchMatchingRunner, DatabaseDataset
from flight import Flight, MovementType
from flight.catalogue import FlightQuery
from match_pipeline import import_routes_from_match_results
from path_map import DirectedEdge, Path, PathGraphMismatch
from route_library import (
    RouteEntry,
    RouteFlightMatch,
    RouteLibraryRepository,
    RouteSource,
    RouteStatus,
)
from tests.flight_database_fixture import create_flight_database


def _persisted_od_graph() -> tuple[AirportGraph, Transformer]:
    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    projected_positions = {
        "1": (450_000.0, 4_428_000.0),
        "2": (450_010.0, 4_428_000.0),
        "3": (450_020.0, 4_428_000.0),
        "5": (450_030.0, 4_428_000.0),
    }
    positions = {
        node: to_wgs84.transform(*position) for node, position in projected_positions.items()
    }
    graph = nx.MultiGraph()
    source_nodes: dict[str, SourceNode] = {}
    for node, position in positions.items():
        graph.add_node(node, pos=position)
        source_nodes[node] = SourceNode(node, position, (node,))

    source_edges: dict[str, SourceEdge] = {}
    edge_specs = (
        ("src_stand", "1", "2", 0, {"aeroway": "parking_position", "ref": "009"}),
        ("src_taxi", "2", "3", 1, {"aeroway": "taxiway"}),
        ("src_rwy", "3", "5", 0, {"aeroway": "runway", "ref": "01/19"}),
    )
    for source_id, u, v, key, attrs in edge_specs:
        line = LineString([positions[u], positions[v]])
        source_edges[source_id] = SourceEdge(
            source_id=source_id,
            geometry=line,
            source_type="manual",
            osm_node_ids=(u, v),
            attributes=attrs,
        )
        graph.add_edge(
            u,
            v,
            key=key,
            first=u,
            last=v,
            geometry=line,
            source_segments=(SourceSegment(source_id, 0.0, 10.0),),
            **attrs,
        )

    airport_graph = AirportGraph(
        graph,
        projection,
        source_nodes=source_nodes,
        source_edges=source_edges,
    )
    return airport_graph, to_wgs84


def _make_flight(
    flight_id: str,
    movement: str,
    xs: tuple[float, ...],
    to_wgs84: Transformer,
    *,
    stand_ref: str = "009",
    runway_ref: str | None = "01",
) -> Flight:
    from flight_builders import make_flight

    points = [to_wgs84.transform(x, 4_428_000.0) for x in xs]
    return make_flight(
        flight_id,
        points,
        movement=movement,
        step_seconds=5,
        stand=stand_ref,
        runway=runway_ref,
    )


@pytest.mark.parametrize(
    ("error", "status"), [(RuntimeError, "failed"), (KeyboardInterrupt, "cancelled")]
)
def test_cli_keeps_partial_report_on_second_write_error(tmp_path, monkeypatch, error, status):
    graph, to_wgs84 = _persisted_od_graph()
    graph_path = tmp_path / "graph.json"
    save_graph(graph, graph_path)
    database = create_flight_database(
        [
            _make_flight("ARR", "arrival", (450019.0, 450011.0, 450001.0), to_wgs84),
            _make_flight("DEP", "departure", (450001.0, 450009.0, 450019.0), to_wgs84),
        ],
        movement_types=("arrival", "departure"),
    )
    datasets = (
        DatabaseDataset("arrival", MovementType.ARRIVAL, database),
        DatabaseDataset("departure", MovementType.DEPARTURE, database),
    )
    upsert = database.match_results.upsert_many
    calls = 0

    def write(rows):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise error("interrupted write")
        return upsert(rows)

    monkeypatch.setattr(database.match_results, "upsert_many", write)
    try:
        with pytest.raises(error, match="interrupted write"):
            BatchMatchingRunner(
                graph_path, datasets, tmp_path, workers=1, progress_interval=0
            ).run()
        summary, = tmp_path.glob("*/summary.json")
        report = json.loads(summary.read_text(encoding="utf-8"))
        assert report["status"] == status
        assert report["total_flights"] == 2
        assert report["performance"]["written_flights"] == 1
        assert [b["performance"]["written_flights"] for b in report["batches"]] == [1, 0]
    finally:
        database.close()


def test_batch_matching_persists_od_and_imports_into_route_library(tmp_path):
    airport_graph, to_wgs84 = _persisted_od_graph()
    graph_path = tmp_path / "graph.json"
    save_graph(airport_graph, graph_path)
    expected_graph_id = graph_id(airport_graph)

    flights = [
        _make_flight(
            "DEP1", "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84, runway_ref="01"
        ),
        _make_flight(
            "DEP2", "departure", (450_002.0, 450_011.0, 450_018.0), to_wgs84, runway_ref="01"
        ),
        _make_flight(
            "DEP_NO_RWY",
            "departure",
            (450_001.0, 450_012.0, 450_019.0),
            to_wgs84,
            runway_ref=None,
        ),
        _make_flight(
            "ARR1", "arrival", (450_019.0, 450_011.0, 450_001.0), to_wgs84, runway_ref="01"
        ),
    ]
    database = create_flight_database(
        flights,
        movement_types=("departure", "departure", "departure", "arrival"),
    )

    output_dir = tmp_path / "outputs"
    datasets = (
        DatabaseDataset("arrival", MovementType.ARRIVAL, database),
        DatabaseDataset("departure", MovementType.DEPARTURE, database),
    )
    report = BatchMatchingRunner(graph_path, datasets, output_dir, progress_interval=1).run()

    run_dirs = [path for path in output_dir.iterdir() if path.is_dir()]
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    assert json.loads((run_dir / "summary.json").read_text(encoding="utf-8")) == report
    assert report["source"] == "cli"
    assert report["status"] == "completed"
    assert report["read_batch_size"] == report["write_batch_size"] == 1000
    assert report["performance"]["read_batches"] == 2
    assert report["performance"]["write_batches"] == 2
    assert report["performance"]["written_flights"] == 4
    assert [b["performance"]["write_batches"] for b in report["batches"]] == [1, 1]
    for name, value in report["performance"].items():
        assert value == sum(b["performance"][name] for b in report["batches"])
    assert not (run_dir / "matches.jsonl").exists()
    assert not (run_dir / "paths.jsonl").exists()
    assert not (run_dir / "graph.json").exists()

    # Verify PostgreSQL flight_match_results contains stand_ref and runway_ref.
    stored_rows = database.match_results.list_for_graph(expected_graph_id)
    by_id = {row.flight_id: row for row in stored_rows}
    assert by_id["DEP1"].stand_ref == "009"
    assert by_id["DEP1"].runway_ref == "01"
    assert by_id["DEP_NO_RWY"].stand_ref == "009"
    assert by_id["DEP_NO_RWY"].runway_ref == "01/19"
    assert by_id["ARR1"].stand_ref == "009"
    assert by_id["ARR1"].runway_ref == "01"

    # First import: 4 matched rows collapse to 3 unique OD routes (DEP1 & DEP2 share one).
    routes = RouteLibraryRepository(database.postgres)
    summary = import_routes_from_match_results(
        airport_graph, database.match_results, routes, graph_identity=expected_graph_id
    )
    assert summary.graph_id == expected_graph_id
    assert summary.total_match_rows == 4
    assert summary.matched_rows == 4
    assert summary.skipped_missing_od == 0
    assert summary.unique_routes == 3
    assert summary.inserted_routes == 3
    assert summary.existing_routes == 0

    # Query by OD grouping key index.
    dep_01 = routes.find_by_od(
        graph_id=expected_graph_id,
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    assert len(dep_01) == 1
    assert dep_01[0].anomaly_status == "passed"
    assert not dep_01[0].anomaly_reasons
    assert dep_01[0].runway_interface_node == "3"
    assert dep_01[0].edge_count == 2
    assert dep_01[0].total_length_m == pytest.approx(20.0, abs=0.1)
    assert dep_01[0].resolve(airport_graph).edge_ids == (("1", "2", 0), ("2", "3", 1))

    dep_inferred_rwy = routes.find_by_od(
        graph_id=expected_graph_id,
        movement="departure",
        stand_ref="009",
        runway_ref="01/19",
    )
    assert len(dep_inferred_rwy) == 1
    assert dep_inferred_rwy[0].runway_ref == "01/19"

    arr_01 = routes.find_by_od(
        graph_id=expected_graph_id,
        movement="arrival",
        stand_ref="009",
        runway_ref="01",
    )
    assert len(arr_01) == 1
    assert arr_01[0].runway_interface_node == "3"
    assert arr_01[0].resolve(airport_graph).edge_ids == (("3", "2", 1), ("2", "1", 0))

    # Update review status and verify default re-import replaces candidates
    # while preserving verified routes and their notes.
    updated = routes.update_status(
        dep_01[0].route_id, RouteStatus.VERIFIED, note="Confirmed standard taxi route"
    )
    assert updated.status == RouteStatus.VERIFIED
    assert updated.note == "Confirmed standard taxi route"

    # Default mode: 2 candidates replaced, 1 verified preserved.
    second_summary = import_routes_from_match_results(
        airport_graph, database.match_results, routes, graph_identity=expected_graph_id
    )
    assert second_summary.deleted_candidates == 2
    assert second_summary.inserted_routes == 2
    assert second_summary.existing_routes == 1

    # Append mode: nothing deleted, all 3 existing skipped.
    append_summary = import_routes_from_match_results(
        airport_graph,
        database.match_results,
        routes,
        graph_identity=expected_graph_id,
        replace_candidates=False,
    )
    assert append_summary.deleted_candidates == 0
    assert append_summary.inserted_routes == 0
    assert append_summary.existing_routes == 3

    fetched = routes.get(dep_01[0].route_id)
    assert fetched is not None
    assert fetched.status == RouteStatus.VERIFIED
    assert fetched.note == "Confirmed standard taxi route"

    verified_only = routes.find_by_od(
        graph_id=expected_graph_id,
        status=RouteStatus.VERIFIED,
    )
    assert [entry.route_id for entry in verified_only] == [dep_01[0].route_id]



def test_runway_ref_required_and_enforced_by_database(tmp_path):
    airport_graph, to_wgs84 = _persisted_od_graph()
    path = Path(airport_graph, (DirectedEdge("1", "2", 0), DirectedEdge("2", "3", 1)))

    with pytest.raises(ValueError, match="runway_ref"):
        RouteEntry.from_path(
            airport_graph,
            path,
            movement="departure",
            stand_ref="009",
            runway_ref="   ",
        )

    # PostgreSQL schema itself enforces NOT NULL and non-blank CHECK on runway_ref.
    flight = _make_flight(
        "DEP1", "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84, runway_ref="01"
    )
    database = create_flight_database([flight], movement_types=("departure",))
    from sqlalchemy import text

    with pytest.raises(database.database_error):
        with database.postgres.session(write=True) as session:
            session.execute(
                text(
                    """
                    INSERT INTO public.route_library (
                        route_id, graph_id, movement, stand_ref, runway_ref,
                        runway_interface_node, edges_json, edge_count, total_length_m
                    ) VALUES (
                        'r-null-test', 'g1', 'departure', '009', NULL,
                        '3', '[["1","2",0]]', 1, 10.0
                    )
                    """
                )
            )
    with pytest.raises(database.database_error):
        with database.postgres.session(write=True) as session:
            session.execute(
                text(
                    """
                    INSERT INTO public.route_library (
                        route_id, graph_id, movement, stand_ref, runway_ref,
                        runway_interface_node, edges_json, edge_count, total_length_m
                    ) VALUES (
                        'r-blank-test', 'g1', 'departure', '009', '   ',
                        '3', '[["1","2",0]]', 1, 10.0
                    )
                    """
                )
            )


def test_import_stream_projects_only_eligible_matches(flight_database_factory):
    from dataclasses import replace

    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    from flight.match_results import FlightMatchResultRecord

    database = flight_database_factory([])
    matches = database.match_results
    valid = FlightMatchResultRecord(
        graph_id="g", movement="arrival", flight_id="A", status="success",
        edges_json='[["1","2",0]]', diagnostics={"large": "x" * 4096},
    )
    matches.upsert_many([
        valid,
        replace(valid, flight_id="B", status="failed"),
        replace(valid, flight_id="C", config={"trajectory_only": True}),
        replace(valid, flight_id="D", edges_json=None),
        replace(valid, graph_id="other"),
    ])
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        queries.append((statement.lower(), cursor.name))

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        (total, row), = matches.iter_route_import("g")
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    assert total == 4 and row is not None and row.flight_id == "A"
    (sql, cursor_name), = queries
    assert cursor_name and "diagnostics" not in sql
    keys = ["arrival:A", "arrival:A", "arrival:B", "invalid"]
    assert list(matches.iter_route_import("g", keys)) == [(2, row)]
    assert list(matches.iter_route_import("g", ["arrival:B"])) == [(1, None)]
    assert list(matches.iter_route_import("g", [])) == [(0, None)]
    assert list(matches.iter_route_import("missing")) == [(0, None)]


def test_route_import_excludes_trajectory_only_results():
    from dataclasses import replace

    from flight.match_results import FlightMatchResultRecord
    from route_library import serialize_edges

    graph, to_wgs84 = _persisted_od_graph()
    gid = graph_id(graph)
    flights = [
        _make_flight(key, "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84)
        for key in ("DEP1", "DEP2")
    ]
    database = create_flight_database(flights, movement_types=("departure", "departure"))
    matches = database.match_results
    routes = RouteLibraryRepository(database.postgres)
    standard = FlightMatchResultRecord(
        graph_id=gid, movement="departure", flight_id="DEP1", status="success",
        stand_ref="009", runway_ref="01",
        edges_json=serialize_edges((DirectedEdge("1", "2", 0), DirectedEdge("2", "3", 1))),
        diagnostics={"stage": "trajectory", "phase1_result": "accepted"},
    )
    decoded = replace(standard, flight_id="DEP2", config={"trajectory_only": True})
    matches.upsert_many([standard, decoded])

    # Even identical edges must not bind a decode to the formal route.
    mixed = import_routes_from_match_results(
        graph, matches, routes, flight_keys=["departure:DEP1", "departure:DEP2"],
        replace_candidates=False,
    )
    assert mixed.total_match_rows == 2
    assert mixed.evaluated_flights == mixed.inserted_routes == 1
    candidate, = routes.find_by_od(graph_id=gid)
    assert candidate.flight_count == 1

    matches.upsert_many([replace(standard, config={"trajectory_only": True})])
    summary = import_routes_from_match_results(graph, matches, routes)
    assert summary.total_match_rows == 2
    assert summary.evaluated_flights == summary.deleted_candidates == summary.inserted_routes == 0
    assert routes.get(candidate.route_id) is not None


def test_import_skips_legacy_match_rows_without_stand_ref(tmp_path):
    airport_graph, to_wgs84 = _persisted_od_graph()
    graph_path = tmp_path / "graph.json"
    save_graph(airport_graph, graph_path)

    flights = [
        _make_flight(
            "DEP1", "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84, runway_ref="01"
        ),
    ]
    database = create_flight_database(
        flights,
        movement_types=("departure",),
    )

    output_dir = tmp_path / "outputs"
    BatchMatchingRunner(
        graph_path,
        (DatabaseDataset("departure", MovementType.DEPARTURE, database),),
        output_dir,
    ).run()
    routes = RouteLibraryRepository(database.postgres)
    first = import_routes_from_match_results(airport_graph, database.match_results, routes)
    assert first.inserted_routes == 1
    candidate = routes.find_by_od(graph_id=graph_id(airport_graph))[0]
    # Strip stand_ref to simulate a match result without stand OD.
    from dataclasses import replace

    stored_rows = [
        replace(row, stand_ref=None)
        for row in database.match_results.list_for_graph(graph_id(airport_graph))
    ]

    database.match_results.upsert_many(stored_rows)
    summary = import_routes_from_match_results(airport_graph, database.match_results, routes)
    assert summary.matched_rows == 1
    assert summary.skipped_missing_od == 1
    assert summary.unique_routes == 0
    assert summary.deleted_candidates == 0
    assert summary.inserted_routes == 0
    assert routes.get(candidate.route_id) is not None


def test_replace_candidates_only_clears_same_graph_candidates(tmp_path):
    airport_graph, to_wgs84 = _persisted_od_graph()
    graph_path = tmp_path / "graph.json"
    save_graph(airport_graph, graph_path)
    expected_graph_id = graph_id(airport_graph)

    flights = [
        _make_flight(
            "DEP1", "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84, runway_ref="01"
        ),
    ]
    database = create_flight_database(
        flights,
        movement_types=("departure",),
    )
    output_dir = tmp_path / "outputs"
    BatchMatchingRunner(
        graph_path,
        (DatabaseDataset("departure", MovementType.DEPARTURE, database),),
        output_dir,
    ).run()
    # Seed stale candidate (same graph), manual route (same graph), and other-graph candidate.
    routes = RouteLibraryRepository(database.postgres)
    first_summary = import_routes_from_match_results(
        airport_graph, database.match_results, routes, graph_identity=expected_graph_id
    )
    assert first_summary.inserted_routes == 1
    base_entry = routes.find_by_od(graph_id=expected_graph_id)[0]
    base_path = base_entry.resolve(airport_graph)

    stale_candidate = RouteEntry.from_path(
        airport_graph,
        base_path,
        movement="departure",
        stand_ref="009",
        runway_ref="19",
        graph_identity=expected_graph_id,
        status=RouteStatus.CANDIDATE,
    )
    manual_entry = RouteEntry.from_path(
        airport_graph,
        base_path,
        movement="departure",
        stand_ref="010",
        runway_ref="01",
        graph_identity=expected_graph_id,
        status=RouteStatus.MANUAL,
        source=RouteSource.MANUAL,
        note="Hand-drawn",
    )
    other_graph_candidate = RouteEntry.from_path(
        airport_graph,
        base_path,
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        graph_identity="other-graph-id",
        status=RouteStatus.CANDIDATE,
    )
    routes.upsert_routes([stale_candidate, manual_entry, other_graph_candidate])

    routes = RouteLibraryRepository(database.postgres)
    summary = import_routes_from_match_results(
        airport_graph, database.match_results, routes, graph_identity=expected_graph_id
    )
    # Both same-graph candidates (base_entry + stale_candidate) were deleted; only base_entry
    # is re-inserted from run_dir.
    assert summary.deleted_candidates == 2
    assert summary.inserted_routes == 1
    assert routes.get(stale_candidate.route_id) is None
    assert routes.get(manual_entry.route_id) is not None
    assert routes.get(other_graph_candidate.route_id) is not None


def test_route_entry_resolve_accepts_precomputed_graph_id_without_rehashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    airport_graph, _ = _persisted_od_graph()
    path = Path(airport_graph, (DirectedEdge("1", "2", 0), DirectedEdge("2", "3", 1)))
    expected_graph_id = graph_id(airport_graph)
    entry = RouteEntry.from_path(
        airport_graph,
        path,
        movement="departure",
        stand_ref="009",
        runway_ref="01",
        graph_identity=expected_graph_id,
    )

    def _boom(_graph: AirportGraph) -> str:
        raise AssertionError("graph_id() must not be recomputed when actual_graph_id is supplied")

    monkeypatch.setattr("path_map.path.graph_id", _boom)

    resolved = entry.resolve(airport_graph, actual_graph_id=expected_graph_id)
    assert resolved.edges == path.edges

    with pytest.raises(PathGraphMismatch):
        entry.resolve(airport_graph, actual_graph_id="sha256:different")


def test_route_binding_uses_transaction_local_custom_plan_before_batches(monkeypatch):
    from unittest.mock import Mock

    from sqlalchemy.orm import Session

    monkeypatch.setattr("route_library.repository.BATCH_INSERT_SIZE", 1)
    session = Mock(spec=Session)
    routes = RouteLibraryRepository(Mock())
    routes._bind_flight_matches(session, [])
    session.execute.assert_not_called()
    routes._bind_flight_matches(
        session, [RouteFlightMatch("route", "departure", str(i)) for i in range(12)]
    )
    statements = [str(call.args[0]) for call in session.execute.call_args_list]
    assert statements[0] == "SET LOCAL plan_cache_mode = force_custom_plan"
    assert len(statements) == 13
    for stmt in statements[1:]:
        assert stmt.startswith("UPDATE ")
        assert "IS DISTINCT FROM" in stmt


def test_flight_count_is_idempotent_after_incremental_import(tmp_path):
    from airport_surface import StandCluster

    airport_graph, to_wgs84 = _persisted_od_graph()
    # Add a second stand "010" grouped in the same cluster as "009"
    pos_4 = to_wgs84.transform(450_000.0, 4_428_010.0)
    airport_graph.graph.add_node("4", pos=pos_4)
    airport_graph.source_nodes["4"] = SourceNode("4", pos_4, ("4",))
    stand_010_line = LineString([pos_4, airport_graph.graph.nodes["2"]["pos"]])
    airport_graph.source_edges["src_stand_010"] = SourceEdge(
        source_id="src_stand_010",
        geometry=stand_010_line,
        source_type="manual",
        osm_node_ids=("4", "2"),
        attributes={"aeroway": "parking_position", "ref": "010"},
    )
    airport_graph.graph.add_edge(
        "4",
        "2",
        key=0,
        first="4",
        last="2",
        geometry=stand_010_line,
        source_segments=(SourceSegment("src_stand_010", 0.0, 10.0),),
        aeroway="parking_position",
        ref="010",
    )
    airport_graph.stand_clusters = {
        1: StandCluster(c_id=1, stands=(("1", "2", 0), ("4", "2", 0)), name="Gate A")
    }
    airport_graph.rebuild_stand_index()
    airport_graph.rebuild_cluster_index()

    graph_path = tmp_path / "graph.json"
    save_graph(airport_graph, graph_path)
    expected_graph_id = graph_id(airport_graph)

    flights = [
        _make_flight(
            "DEP1",
            "departure",
            (450_001.0, 450_009.0, 450_019.0),
            to_wgs84,
            stand_ref="009",
            runway_ref="01",
        ),
        _make_flight(
            "DEP2",
            "departure",
            (450_002.0, 450_011.0, 450_018.0),
            to_wgs84,
            stand_ref="009",
            runway_ref="01",
        ),
    ]
    database = create_flight_database(flights, movement_types=("departure", "departure"))
    output_dir = tmp_path / "outputs"
    BatchMatchingRunner(
        graph_path,
        (DatabaseDataset("departure", MovementType.DEPARTURE, database),),
        output_dir,
    ).run()
    routes = RouteLibraryRepository(database.postgres)
    import_routes_from_match_results(
        airport_graph, database.match_results, routes, graph_identity=expected_graph_id
    )
    # Re-importing with append must keep flight_count strictly idempotent at 2.
    import_routes_from_match_results(
        airport_graph,
        database.match_results,
        routes,
        graph_identity=expected_graph_id,
        replace_candidates=False,
    )

    entries = routes.find_by_od(
        graph_id=expected_graph_id, movement="departure", stand_ref="009", runway_ref="01"
    )
    assert len(entries) == 1
    assert entries[0].flight_count == 2
    assert database.catalogue.query_flight_keys(FlightQuery(route_id=entries[0].route_id)) == [
        "departure:DEP1", "departure:DEP2"
    ]


def test_import_matched_paths_deduplicates_before_entry_and_caches_edge_lengths(monkeypatch):
    from route_library.importer import MatchedRouteItem, import_matched_paths

    airport_graph, _ = _persisted_od_graph()
    gid = graph_id(airport_graph)
    dep_path = Path(airport_graph, (DirectedEdge("1", "2", 0), DirectedEdge("2", "3", 1)))
    arr_path = Path(airport_graph, (DirectedEdge("3", "2", 1), DirectedEdge("2", "1", 0)))

    length_calls = 0
    original_length = airport_graph.length

    def counted_length(geometry):
        nonlocal length_calls
        length_calls += 1
        return original_length(geometry)

    monkeypatch.setattr(airport_graph, "length", counted_length)

    recorded: dict[str, object] = {}

    class FakeRepo:
        def replace_candidates(self, target_graph_id, entries, *, flight_matches=()):
            recorded["graph_id"] = target_graph_id
            recorded["entries"] = list(entries)
            recorded["flight_matches"] = list(flight_matches)
            return 0, len(entries), 0

    items = [
        MatchedRouteItem(f"DEP_{i}", "departure", "009", "01", dep_path) for i in range(50)
    ] + [
        MatchedRouteItem(f"ARR_{i}", "arrival", "009", "01", arr_path) for i in range(50)
    ]
    monkeypatch.setattr("route_library.anomalies.graph_id", lambda _: pytest.fail("graph rehash"))
    result = import_matched_paths(airport_graph, gid, items, FakeRepo())  # type: ignore[arg-type]

    # Only 2 unique undirected edges exist across all 100 flights -> at most 2 projections.
    assert length_calls == 2
    assert result.evaluated_flights == 100
    assert result.unique_routes == 2
    entries = recorded["entries"]
    assert len(entries) == 2
    assert all(entry.anomaly_status == "passed" for entry in entries)
    assert len(recorded["flight_matches"]) == 100
    assert all(entry.total_length_m == pytest.approx(20.0, abs=0.1) for entry in entries)


def test_automatic_detection_preserves_review_and_rolls_back_before_replacement(monkeypatch):
    from route_library.importer import MatchedRouteItem, import_matched_paths

    graph, _ = _persisted_od_graph()
    gid = graph_id(graph)
    store = create_flight_database([])
    repo = RouteLibraryRepository(store.postgres)
    path = Path(graph, [("1", "2", 0), ("2", "3", 1), ("3", "2", 1)], validate=False)
    items = [MatchedRouteItem(None, "arrival", stand, "01", path) for stand in ("A", "B")]
    try:
        import_matched_paths(graph, gid, items, repo)
        first, second = repo.query_route_ids(graph_id=gid, anomaly_status="anomalous")
        assert repo.get(first).anomaly_reasons[0]["code"] == "invalid_reversal"
        repo.update_status(first, RouteStatus.VERIFIED, note="reviewed")

        def fail(*args, **kwargs):
            raise RuntimeError("detection failed")

        monkeypatch.setattr("route_library.importer.detect_route_anomalies", fail)
        with pytest.raises(RuntimeError, match="detection failed"):
            import_matched_paths(graph, gid, items, repo)
        assert repo.get(second).anomaly_status == "anomalous"
        assert repo.get(first).status == RouteStatus.VERIFIED
        assert repo.get(first).note == "reviewed"
    finally:
        store.close()


def test_import_routes_from_match_results_does_not_recompute_graph_id_per_path(monkeypatch):
    from flight.match_results import FlightMatchResultRecord
    from route_library import serialize_edges

    airport_graph, _ = _persisted_od_graph()
    gid = graph_id(airport_graph)

    dep_edges = serialize_edges((DirectedEdge("1", "2", 0), DirectedEdge("2", "3", 1)))
    arr_edges = serialize_edges((DirectedEdge("3", "2", 1), DirectedEdge("2", "1", 0)))
    records = [
        FlightMatchResultRecord(
            graph_id=gid,
            movement="departure",
            flight_id="F1",
            status="success",
            stand_ref="009",
            runway_ref="01",
            edges_json=dep_edges,
        ),
        FlightMatchResultRecord(
            graph_id=gid,
            movement="arrival",
            flight_id="F2",
            status="success",
            stand_ref="009",
            runway_ref="01",
            edges_json=arr_edges,
        ),
    ]

    def fail_if_called(_graph):
        raise AssertionError(
            "graph_id() must not be recomputed per path during route import"
        )

    monkeypatch.setattr("match_pipeline.route_import.graph_id", fail_if_called)
    monkeypatch.setattr("route_library.models.graph_id", fail_if_called)

    class FakeMatchResults:
        def iter_route_import(self, identity, flight_keys):
            assert identity == gid
            for record in records:
                yield len(records), record

    class FakeRepo:
        def replace_candidates(self, _gid, entries, *, flight_matches=()):
            return 0, len(entries), 0

    summary = import_routes_from_match_results(
        airport_graph,
        FakeMatchResults(),  # type: ignore[arg-type]
        FakeRepo(),  # type: ignore[arg-type]
        graph_identity=gid,
    )
    assert summary.unique_routes == 2
    assert summary.matched_rows == 2


def test_workbench_persists_and_reads_postgres_match_results_across_restarts(tmp_path):
    import time

    from airport_workbench.flights import FlightFilter, FlightWorkbench

    airport_graph, to_wgs84 = _persisted_od_graph()
    graph_path = tmp_path / "graph.json"
    save_graph(airport_graph, graph_path)
    expected_graph_id = graph_id(airport_graph)

    flights = [
        _make_flight(
            "DEP1", "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84, runway_ref="01"
        ),
        _make_flight(
            "ARR1", "arrival", (450_019.0, 450_009.0, 450_001.0), to_wgs84, runway_ref="01"
        ),
    ]
    database = create_flight_database(flights, movement_types=("departure", "arrival"))

    # 1. Run CLI batch on arrival only -> writes to PostgreSQL flight_match_results.
    BatchMatchingRunner(
        graph_path,
        (DatabaseDataset("arrival", MovementType.ARRIVAL, database),),
        tmp_path / "outputs",
    ).run()

    # 2. Open Workbench #1: should immediately see CLI batch result for ARR1 and match DEP1.
    wb1 = FlightWorkbench(airport_graph, database, match_workers=1, match_output_dir=tmp_path)
    try:
        items = {item["flight_id"]: item for item in wb1.catalogue()["items"]}
        assert items["ARR1"]["match"]["status"] == "success"
        assert items["ARR1"]["match"]["has_path"] is True
        assert items["DEP1"]["match"]["status"] == "unmatched"
        assert items["DEP1"]["effective_point_count"] == 3

        dep_key = items["DEP1"]["flight_key"]
        wb1.submit([dep_key])
        deadline = time.monotonic() + 10.0
        while not wb1.task_status()["progress"]["complete"]:
            assert time.monotonic() < deadline
            time.sleep(0.02)

        # Completed flight is persisted to PostgreSQL and evicted from in-flight memory.
        assert not wb1.match_tasks.is_active(dep_key)
        stored = {
            row.flight_id: row for row in database.match_results.list_for_graph(expected_graph_id)
        }
        assert stored["DEP1"].status == "success"
        assert stored["DEP1"].phase1_succeeded is not None
        assert stored["DEP1"].coverage_ratio == pytest.approx(1.0, abs=1e-3)
        assert stored["DEP1"].max_gap_m is not None
        assert stored["ARR1"].status == "success"
        assert stored["ARR1"].phase1_succeeded is not None
        assert stored["ARR1"].coverage_ratio == pytest.approx(1.0, abs=1e-3)
        assert stored["ARR1"].max_gap_m is not None
    finally:
        wb1.match_tasks.close()

    # 3. Open brand-new Workbench #2 (simulating restart): sees both persisted results & geometry.
    wb2 = FlightWorkbench(airport_graph, database, match_workers=1)
    try:
        success_page = wb2.catalogue(FlightFilter(status="success"))
        assert {item["flight_id"] for item in success_page["items"]} == {"DEP1", "ARR1"}
        dep_key = next(
            item["flight_key"] for item in success_page["items"] if item["flight_id"] == "DEP1"
        )
        geom = wb2.geometry(dep_key)
        assert geom["path"] is not None
        assert geom["match"]["status"] == "success"

        # Editing stand invalidates the persisted match result in PostgreSQL.
        wb2.update_stand(dep_key, "010")
        assert wb2.detail(dep_key)["match"]["status"] == "unmatched"
        remaining = {
            row.flight_id for row in database.match_results.list_for_graph(expected_graph_id)
        }
        assert remaining == {"ARR1"}

        # Running tasks keep the last persisted result visible in catalogue filters.
        arr_key = next(
            item["flight_key"] for item in success_page["items"] if item["flight_id"] == "ARR1"
        )
        with wb2.lock:
            wb2.match_tasks.active_keys = frozenset({arr_key})
        success_ids = [
            item["flight_id"] for item in wb2.catalogue(FlightFilter(status="success"))["items"]
        ]
        assert success_ids == ["ARR1"]
        with pytest.raises(ValueError, match="unknown match status"):
            wb2.catalogue(FlightFilter(status="matching"))
    finally:
        wb2.close()


def test_filtered_counts_include_unbound_routes_and_sort_before_paging(flight_database_factory):
    from flight.match_results import FlightMatchResultRecord

    graph, _ = _persisted_od_graph()
    store = flight_database_factory([])
    repo = RouteLibraryRepository(store.postgres)
    path = Path(graph, [("1", "2", 0), ("2", "3", 1)])
    entries = [
        RouteEntry.from_path(graph, path, movement="departure", stand_ref=stand, runway_ref=rw)
        for stand, rw in [("009", "01"), ("009", "19"), ("010", "19")]
    ]
    gid = entries[0].graph_id
    store.match_results.upsert_many([
        FlightMatchResultRecord(graph_id=gid, movement="departure", flight_id=fid, status="success")
        for fid in ("A", "B", "C")
    ])
    repo.upsert_routes(entries, flight_matches=[
        RouteFlightMatch(route_id=entries[index].route_id, movement="departure", flight_id=fid)
        for fid, index in [("A", 1), ("B", 2), ("C", 2)]
    ])
    for direction, offset, expected in [("desc", 0, 1), ("desc", 1, 0), ("asc", 0, 0)]:
        page = repo.query_metadata_page(
            graph_id=gid, stand_refs=["009"], sort_by="flight_count", sort_dir=direction,
            limit=1, offset=offset,
        )
        assert page["total"] == 2
        assert page["status_counts"]["candidate"] == 3
        assert page["items"][0]["flight_count"] == expected
        assert page["items"][0]["route_id"] == entries[expected].route_id


def test_route_filters_support_plural_page_queries_and_singular_find_by_od():
    airport_graph, _ = _persisted_od_graph()
    store = create_flight_database([], movement_types=[])
    try:
        repo = RouteLibraryRepository(store.postgres)
        base_path = Path(airport_graph, [("1", "2", 0), ("2", "3", 1)])
        entries = [
            RouteEntry.from_path(
                airport_graph, base_path, movement="departure", stand_ref="009", runway_ref="01"
            ),
            RouteEntry.from_path(
                airport_graph, base_path, movement="departure", stand_ref="010", runway_ref="01"
            ),
            RouteEntry.from_path(
                airport_graph, base_path, movement="departure", stand_ref="009", runway_ref="19"
            ),
        ]
        repo.upsert_routes(entries)
        gid = entries[0].graph_id

        stand_page = repo.query_metadata_page(graph_id=gid, stand_refs=["009"])
        assert {item["stand_ref"] for item in stand_page["items"]} == {"009"}
        assert len(stand_page["items"]) == 2
        stand_ids = repo.query_route_ids(graph_id=gid, stand_refs=["009"])
        assert set(stand_ids) == {entries[0].route_id, entries[2].route_id}

        runway_page = repo.query_metadata_page(graph_id=gid, runway_refs=["01"])
        assert {item["runway_ref"] for item in runway_page["items"]} == {"01"}
        assert len(runway_page["items"]) == 2
        runway_ids = repo.query_route_ids(graph_id=gid, runway_refs=["01"])
        assert set(runway_ids) == {entries[0].route_id, entries[1].route_id}

        singular_matches = repo.find_by_od(graph_id=gid, stand_ref="009", runway_ref="01")
        assert [entry.route_id for entry in singular_matches] == [entries[0].route_id]

        mixed = repo.find_by_od(
            graph_id=gid,
            stand_ref=" 009 ",
            stand_refs=["009", "010"],
            runway_ref="01",
            runway_refs=[" 01 ", "19"],
        )
        assert [entry.route_id for entry in mixed] == [entries[0].route_id]
        assert repo.find_by_od(graph_id=gid, stand_ref="009", stand_refs=["010"]) == []
        assert repo.find_by_od(graph_id=gid, runway_ref="01", runway_refs=["19"]) == []
        assert repo.find_by_od(graph_id=gid, stand_ref="009", stand_refs=[]) == []
        assert repo.find_by_od(graph_id=gid, runway_ref="01", runway_refs=[]) == []
        with pytest.raises(ValueError, match="runway_ref"):
            repo.find_by_od(graph_id=gid, runway_ref=" ")
    finally:
        store.close()


def test_cross_domain_table_projections_are_isolated_from_shared_metadata():
    from flight.tables import FlightMatchResultRow, route_library_status_table
    from route_library.tables import RouteLibraryRow, match_result_route_ref_table

    assert list(route_library_status_table.c.keys()) == ["route_id", "status"]
    assert list(match_result_route_ref_table.c.keys()) == [
        "graph_id",
        "movement",
        "flight_id",
        "route_id",
    ]
    assert route_library_status_table.metadata is not RouteLibraryRow.metadata
    assert match_result_route_ref_table.metadata is not FlightMatchResultRow.metadata
