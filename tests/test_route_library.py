from __future__ import annotations

import json

import networkx as nx
import pytest
from flight_builders import make_flight
from pyproj import Proj, Transformer
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_cli.batch_matching import BatchMatchingRunner, DatabaseDataset
from adsb_processing.airport_surface import (
    AirportGraph,
    SourceEdge,
    SourceNode,
    SourceSegment,
    graph_id,
    save_graph,
)
from adsb_processing.flight import Flight, MovementType
from adsb_processing.match_pipeline import MatchResultWriter
from adsb_processing.path_map import DirectedEdge, Path
from adsb_processing.route_library import (
    RouteEntry,
    RouteLibraryRepository,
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
    orig_write_batch = MatchResultWriter.write_batch
    calls = 0

    def write(self, items):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise error("interrupted write")
        return orig_write_batch(self, items)

    monkeypatch.setattr(MatchResultWriter, "write_batch", write)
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


def test_batch_matching_auto_populates_route_library_and_tracks_support_count(tmp_path):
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

    # Verify PostgreSQL flight_match_results binds directly to route_library.
    stored_rows = database.match_results.list_for_graph(expected_graph_id)
    by_id = {row.flight_id: row for row in stored_rows}
    assert by_id["DEP1"].stand_ref == "009"
    assert by_id["DEP1"].runway_ref == "01"
    assert by_id["DEP1"].route_id is not None
    assert by_id["DEP1"].route_id == by_id["DEP2"].route_id
    assert by_id["DEP_NO_RWY"].stand_ref == "009"
    assert by_id["DEP_NO_RWY"].runway_ref == "01/19"
    assert by_id["ARR1"].stand_ref == "009"
    assert by_id["ARR1"].runway_ref == "01"

    # Route library is populated automatically without any separate import step.
    routes = RouteLibraryRepository(database.postgres)
    assert routes.count_graph(expected_graph_id) == 3

    dep_01 = routes.find_by_od(
        graph_id=expected_graph_id,
        movement="departure",
        stand_ref="009",
        runway_ref="01",
    )
    assert len(dep_01) == 1
    assert dep_01[0].flight_count == 2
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
    assert dep_inferred_rwy[0].flight_count == 1

    arr_01 = routes.find_by_od(
        graph_id=expected_graph_id,
        movement="arrival",
        stand_ref="009",
        runway_ref="01",
    )
    assert len(arr_01) == 1
    assert arr_01[0].flight_count == 1
    assert arr_01[0].runway_interface_node == "3"
    assert arr_01[0].resolve(airport_graph).edge_ids == (("3", "2", 1), ("2", "1", 0))

    # Rematching the same route preserves review status and count.
    updated = routes.update_status(
        dep_01[0].route_id, RouteStatus.VERIFIED, note="Confirmed standard taxi route"
    )
    assert updated.status == RouteStatus.VERIFIED
    assert updated.note == "Confirmed standard taxi route"

    BatchMatchingRunner(graph_path, datasets, output_dir, progress_interval=1).run()
    fetched = routes.get(dep_01[0].route_id)
    assert fetched is not None
    assert fetched.flight_count == 2
    assert fetched.status == RouteStatus.VERIFIED
    assert fetched.note == "Confirmed standard taxi route"
    database.close()


def test_rematch_lifecycle_updates_support_counts_and_deletes_zero_support_routes():
    airport_graph, _ = _persisted_od_graph()
    gid = graph_id(airport_graph)
    database = create_flight_database([], movement_types=[])
    try:
        routes = RouteLibraryRepository(database.postgres)
        writer = MatchResultWriter(airport_graph, gid, database.match_results, config={})
        path_dep = Path(airport_graph, [("1", "2", 0), ("2", "3", 1)])

        # 1. Two flights match route R1 -> support_count == 2.
        w1 = writer.build_item(
            "departure", "F1", status="success", path=path_dep, stand_ref="009", runway_ref="01"
        )
        w2 = writer.build_item(
            "departure", "F2", status="success", path=path_dep, stand_ref="009", runway_ref="01"
        )
        writer.write_batch([w1, w2])
        assert w1.route is not None
        r1_id = w1.route.route_id
        r1 = routes.get(r1_id)
        assert r1 is not None and r1.flight_count == 2

        # ON DELETE RESTRICT prevents deleting a route still referenced by flights.
        with pytest.raises(database.database_error):
            with database.postgres.session(write=True) as session:
                session.execute(
                    text("DELETE FROM public.route_library WHERE route_id = :rid"),
                    {"rid": r1_id},
                )

        # Mark R1 verified; rematching F1 to the same route keeps review metadata & count=2.
        routes.update_status(r1_id, RouteStatus.VERIFIED, note="Keep me")
        writer.write_batch([w1])
        r1_same = routes.get(r1_id)
        assert r1_same is not None
        assert r1_same.flight_count == 2
        assert r1_same.status == RouteStatus.VERIFIED
        assert r1_same.note == "Keep me"

        # 2. Rematch F1 to a different OD route R2 -> R1 drops to 1, R2 created with 1.
        w1_new = writer.build_item(
            "departure", "F1", status="success", path=path_dep, stand_ref="009", runway_ref="19"
        )
        writer.write_batch([w1_new])
        assert w1_new.route is not None
        r2_id = w1_new.route.route_id
        assert r2_id != r1_id
        assert routes.get(r1_id).flight_count == 1  # type: ignore[union-attr]
        assert routes.get(r2_id).flight_count == 1  # type: ignore[union-attr]

        # 3. Rematch F2 to failed -> R1 drops to 0 and is deleted automatically (even if verified).
        w2_fail = writer.build_item(
            "departure", "F2", status="failed", failure_type="no_path", reason="failed"
        )
        writer.write_batch([w2_fail])
        assert routes.get(r1_id) is None
        assert routes.get(r2_id).flight_count == 1  # type: ignore[union-attr]

        # 4. Deleting F1's match result via delete_many decrements R2 to 0 and deletes it.
        deleted = database.match_results.delete_many(gid, [("departure", "F1")])
        assert deleted == 1
        assert routes.get(r2_id) is None
        assert routes.count_graph(gid) == 0
    finally:
        database.close()


@pytest.mark.parametrize("edit", ["observation", "stand", "runway"])
def test_edit_releases_all_graphs_and_preserves_other_support(flight_database_factory, edit):
    graph, _ = _persisted_od_graph()
    db = flight_database_factory([
        make_flight(fid, [(116.58, 40.07), (116.581, 40.07)], movement="departure", org_name="A")
        for fid in ("F1", "F2")
    ])
    path = Path(graph, [("1", "2", 0), ("2", "3", 1)])
    for gid, flights in (("first", ["F1", "F2"]), ("second", ["F1"])):
        writer = MatchResultWriter(graph, gid, db.match_results, config={})
        items = [
            writer.build_item(
                "departure", fid, status="success", path=path, stand_ref="009", runway_ref="01"
            )
            for fid in flights
        ]
        assert writer.write_batch([*items, items[0]]) == len(flights)

    with db.postgres.session(write=True) as session:
        session.execute(text("""
            INSERT INTO surface_builds(graph_id, airport)
            VALUES ('first', 'A'), ('second', 'A'), ('no-match', 'A'), ('other', 'B')
        """))
        point = session.scalar(text("""
            SELECT min(o.observation_id) FROM adsb_observations o JOIN flights f USING (flight_pk)
            WHERE f.flight_id='F1'
        """))
    if edit == "observation":
        db.observations.edit("departure", "F1", point)
    elif edit == "stand":
        db.stands.update_batch([("departure", "F1")], "010")
    else:
        db.stands.update_runway_batch([("departure", "F1")], "19")
    for gid in ("first", "second"):
        assert "F1" not in db.match_results.existing_flight_ids(gid, "departure", {})

    with db.postgres.session() as session:
        assert session.execute(text("""
            SELECT r.graph_id, r.support_count, count(m.route_id), min(m.flight_id)
            FROM route_library r LEFT JOIN flight_match_results m USING (route_id)
            GROUP BY r.route_id
        """)).all() == [("first", 1, 1, "F2")]
        assert set(session.scalars(text("SELECT graph_id FROM surface_builds WHERE stale"))) == {
            "first", "second", "no-match"
        }


def test_runway_ref_required_and_enforced_by_database():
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

    flight = _make_flight(
        "DEP1", "departure", (450_001.0, 450_009.0, 450_019.0), to_wgs84, runway_ref="01"
    )
    database = create_flight_database([flight], movement_types=("departure",))
    try:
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
        # CHECK ((status = 'success') = (route_id IS NOT NULL))
        with pytest.raises(database.database_error):
            with database.postgres.session(write=True) as session:
                session.execute(
                    text(
                        """
                        INSERT INTO public.flight_match_results (
                            graph_id, movement, flight_id, status, route_id
                        ) VALUES ('g1', 'departure', 'DEP1', 'success', NULL)
                        """
                    )
                )
    finally:
        database.close()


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
    routes = RouteLibraryRepository(database.postgres)

    # 1. Run CLI batch on arrival only -> writes to PostgreSQL and auto-inserts ARR1 route.
    BatchMatchingRunner(
        graph_path,
        (DatabaseDataset("arrival", MovementType.ARRIVAL, database),),
        tmp_path / "outputs",
    ).run()
    assert routes.count_graph(expected_graph_id) == 1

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

        assert not wb1.match_tasks.is_active(dep_key)
        stored = {
            row.flight_id: row for row in database.match_results.list_for_graph(expected_graph_id)
        }
        assert stored["DEP1"].status == "success"
        assert stored["DEP1"].route_id is not None
        assert stored["DEP1"].coverage_ratio == pytest.approx(1.0, abs=1e-3)
        assert stored["ARR1"].status == "success"
        assert stored["ARR1"].route_id is not None
        assert routes.count_graph(expected_graph_id) == 2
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

        # Editing stand invalidates the persisted match result AND removes its 0-support route.
        wb2.update_stand(dep_key, "010")
        assert wb2.detail(dep_key)["match"]["status"] == "unmatched"
        remaining = {
            row.flight_id for row in database.match_results.list_for_graph(expected_graph_id)
        }
        assert remaining == {"ARR1"}
        assert routes.count_graph(expected_graph_id) == 1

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
        database.close()


def test_filtered_counts_sort_before_paging(flight_database_factory):
    graph, _ = _persisted_od_graph()
    gid = graph_id(graph)
    store = flight_database_factory([])
    repo = RouteLibraryRepository(store.postgres)
    path = Path(graph, [("1", "2", 0), ("2", "3", 1)])
    writer = MatchResultWriter(graph, gid, store.match_results, config={})
    items = [
        writer.build_item(
            "departure", "A1", status="success", path=path, stand_ref="009", runway_ref="01"
        ),
        writer.build_item(
            "departure", "B1", status="success", path=path, stand_ref="009", runway_ref="19"
        ),
        writer.build_item(
            "departure", "B2", status="success", path=path, stand_ref="009", runway_ref="19"
        ),
        writer.build_item(
            "departure", "C1", status="success", path=path, stand_ref="010", runway_ref="19"
        ),
    ]
    writer.write_batch(items)
    r_01 = items[0].route.route_id  # type: ignore[union-attr]
    r_19 = items[1].route.route_id  # type: ignore[union-attr]

    for direction, offset, expected_count, expected_rid in [
        ("desc", 0, 2, r_19),
        ("desc", 1, 1, r_01),
        ("asc", 0, 1, r_01),
    ]:
        page = repo.query_metadata_page(
            graph_id=gid,
            stand_refs=["009"],
            sort_by="flight_count",
            sort_dir=direction,
            limit=1,
            offset=offset,
        )
        assert page["total"] == 2
        assert page["status_counts"]["candidate"] == 3
        assert page["items"][0]["flight_count"] == expected_count
        assert page["items"][0]["route_id"] == expected_rid


def test_route_filters_support_plural_page_queries_and_singular_find_by_od():
    airport_graph, _ = _persisted_od_graph()
    gid = graph_id(airport_graph)
    store = create_flight_database([], movement_types=[])
    try:
        repo = RouteLibraryRepository(store.postgres)
        base_path = Path(airport_graph, [("1", "2", 0), ("2", "3", 1)])
        writer = MatchResultWriter(airport_graph, gid, store.match_results, config={})
        items = [
            writer.build_item(
                "departure", "F1", status="success", path=base_path,
                stand_ref="009", runway_ref="01"
            ),
            writer.build_item(
                "departure", "F2", status="success", path=base_path,
                stand_ref="010", runway_ref="01"
            ),
            writer.build_item(
                "departure", "F3", status="success", path=base_path,
                stand_ref="009", runway_ref="19"
            ),
        ]
        writer.write_batch(items)
        r0, r1, r2 = (item.route.route_id for item in items)  # type: ignore[union-attr]

        stand_page = repo.query_metadata_page(graph_id=gid, stand_refs=["009"])
        assert {item["stand_ref"] for item in stand_page["items"]} == {"009"}
        assert len(stand_page["items"]) == 2
        stand_ids = repo.query_route_ids(graph_id=gid, stand_refs=["009"])
        assert set(stand_ids) == {r0, r2}

        runway_page = repo.query_metadata_page(graph_id=gid, runway_refs=["01"])
        assert {item["runway_ref"] for item in runway_page["items"]} == {"01"}
        assert len(runway_page["items"]) == 2
        runway_ids = repo.query_route_ids(graph_id=gid, runway_refs=["01"])
        assert set(runway_ids) == {r0, r1}

        singular_matches = repo.find_by_od(graph_id=gid, stand_ref="009", runway_ref="01")
        assert [entry.route_id for entry in singular_matches] == [r0]

        mixed = repo.find_by_od(
            graph_id=gid,
            stand_ref=" 009 ",
            stand_refs=["009", "010"],
            runway_ref="01",
            runway_refs=[" 01 ", "19"],
        )
        assert [entry.route_id for entry in mixed] == [r0]
        assert repo.find_by_od(graph_id=gid, stand_ref="009", stand_refs=["010"]) == []
        assert repo.find_by_od(graph_id=gid, runway_ref="01", runway_refs=["19"]) == []
        assert repo.find_by_od(graph_id=gid, stand_ref="009", stand_refs=[]) == []
        assert repo.find_by_od(graph_id=gid, runway_ref="01", runway_refs=[]) == []
        with pytest.raises(ValueError, match="runway_ref"):
            repo.find_by_od(graph_id=gid, runway_ref=" ")
    finally:
        store.close()


def test_cross_domain_table_projections_are_isolated_from_shared_metadata():
    from adsb_processing.flight.tables import FlightMatchResultRow, route_library_status_table
    from adsb_processing.route_library.tables import RouteLibraryRow, match_result_route_ref_table

    assert list(route_library_status_table.c.keys()) == [
        "route_id",
        "status",
        "edges_json",
        "edge_count",
        "total_length_m",
        "support_count",
    ]
    assert list(match_result_route_ref_table.c.keys()) == [
        "graph_id",
        "movement",
        "flight_id",
        "route_id",
    ]
    assert route_library_status_table.metadata is not RouteLibraryRow.metadata
    assert match_result_route_ref_table.metadata is not FlightMatchResultRow.metadata
