"""PostgreSQL regression tests for OD backfill conflict diagnostic reconciliation."""

from __future__ import annotations

from datetime import datetime, timezone

import networkx as nx
import psycopg
import pytest
from fastapi.testclient import TestClient
from flight_builders import make_flight
from flight_database_fixture import create_flight_database
from flight_database_fixture import test_database_dsn as _get_test_dsn
from pyproj import Proj
from shapely.geometry import LineString

from airport_surface import AirportGraph, graph_id
from airport_workbench.flights.application import create_flight_app
from flight.database import database_flight_key
from flight.match_results import FlightMatchResultRecord
from flight.od_backfill import ODBackfill
from path_map import Path
from route_library import RouteEntry, RouteFlightMatch, RouteLibraryRepository


def _surface_graph() -> AirportGraph:
    graph = nx.MultiGraph()
    coords = {
        "1": (116.5800, 40.0700),
        "2": (116.5810, 40.0700),
        "3": (116.5820, 40.0700),
        "4": (116.5830, 40.0700),
        "5": (116.5820, 40.0715),
        "6": (116.5830, 40.0715),
    }
    for node_id, pos in coords.items():
        graph.add_node(node_id, pos=pos)
    for u, v, aeroway, ref in (
        ("1", "2", "parking_position", "009"),
        ("2", "3", "taxiway", "T1"),
        ("3", "4", "runway", "01/19"),
        ("5", "6", "runway", "18L/36R"),
    ):
        graph.add_edge(
            u,
            v,
            key=0,
            geometry=LineString([coords[u], coords[v]]),
            first=u,
            last=v,
            source_type="manual",
            aeroway=aeroway,
            ref=ref,
        )
    return AirportGraph(graph, Proj("EPSG:32650"))


def _psycopg_dsn() -> str:
    dsn = _get_test_dsn()
    return (
        "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
        if dsn.startswith("postgresql+psycopg://")
        else dsn
    )


def _seed_result(
    db,
    gid: str,
    movement: str,
    flight_id: str,
    *,
    stand_ref: str | None,
    runway_ref: str | None,
    diagnostics: dict[str, object],
) -> None:
    db.match_results.upsert_many(
        [
            FlightMatchResultRecord(
                graph_id=gid,
                movement=movement,
                flight_id=flight_id,
                status="success",
                stand_ref=stand_ref,
                runway_ref=runway_ref,
                edges_json='[["1","2",0],["2","3",0]]',
                edge_count=2,
                total_length_m=100.0,
                observation_count=2,
                elapsed_seconds=0.1,
                diagnostics={
                    **diagnostics,
                    "decoded_od": {
                        "stand": stand_ref,
                        "runway": runway_ref if runway_ref != "01/19" else None,
                        "runways": ["01", "19"] if runway_ref else [],
                    },
                },
            )
        ]
    )


def _fetch_match_row(gid: str, movement: str, flight_id: str) -> dict[str, object]:
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT diagnostics, edges_json, route_id, stand_ref, runway_ref
            FROM public.flight_match_results
            WHERE graph_id = %s AND movement = %s AND flight_id = %s
            """,
            (gid, movement, flight_id),
        )
        row = cur.fetchone()
    assert row is not None
    return {
        "diagnostics": row[0],
        "edges_json": row[1],
        "route_id": row[2],
        "stand_ref": row[3],
        "runway_ref": row[4],
    }


def test_backfill_reconciles_single_partial_full_and_ambiguous_conflicts() -> None:
    airport_graph = _surface_graph()
    gid = graph_id(airport_graph)
    flights = [
        # f_stand: stand conflict only
        make_flight(
            "f_stand",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "BAD", "org_runway": "01"},
                {"dep_stand_position": "BAD", "org_runway": "01"},
            ],
        ),
        # f_runway: runway conflict only
        make_flight(
            "f_runway",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 2, 0, tzinfo=timezone.utc),
            movement="arrival",
            observation_metadata=[
                {"arr_stand_position": "009", "dst_runway": "18L"},
                {"arr_stand_position": "009", "dst_runway": "18L"},
            ],
        ),
        # f_both_s: dual conflict -> backfill stand only -> runway conflict remains
        make_flight(
            "f_both_s",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 3, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "BAD", "org_runway": "18L"},
                {"dep_stand_position": "BAD", "org_runway": "18L"},
            ],
        ),
        # f_both_r: dual conflict -> backfill runway only -> stand conflict remains
        make_flight(
            "f_both_r",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 4, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "BAD", "org_runway": "18L"},
                {"dep_stand_position": "BAD", "org_runway": "18L"},
            ],
        ),
        # f_both_all: dual conflict -> backfill both -> no conflict
        make_flight(
            "f_both_all",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 5, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "BAD", "org_runway": "18L"},
                {"dep_stand_position": "BAD", "org_runway": "18L"},
            ],
        ),
        # Ambiguous direction allows stand correction only. Keep the runway conflict.
        make_flight(
            "f_ambig",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 6, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "BAD", "org_runway": "18L"},
                {"dep_stand_position": "BAD", "org_runway": "18L"},
            ],
        ),
        # Missing runway stays missing when the direction is ambiguous.
        make_flight(
            "f_ambig_missing",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 7, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "009"},
                {"dep_stand_position": "009"},
            ],
        ),
        # f_ambig_keep: valid single-direction runway "01" must NOT be downgraded to "01/19"
        make_flight(
            "f_ambig_keep",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 8, 0, tzinfo=timezone.utc),
            movement="departure",
            observation_metadata=[
                {"dep_stand_position": "009", "org_runway": "01"},
                {"dep_stand_position": "009", "org_runway": "01"},
            ],
        ),
    ]
    movements = [
        "departure", "arrival", "departure", "departure",
        "departure", "departure", "departure", "departure",
    ]
    db = create_flight_database(flights, movements)
    try:
        with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
            for mov, fid, org_r, dst_r in (
                ("departure", "f_stand", "01", None),
                ("arrival", "f_runway", None, "18L"),
                ("departure", "f_both_s", "18L", None),
                ("departure", "f_both_r", "18L", None),
                ("departure", "f_both_all", "18L", None),
                ("departure", "f_ambig", "18L", None),
                ("departure", "f_ambig_missing", None, None),
                ("departure", "f_ambig_keep", "01", None),
            ):
                cur.execute(
                    """
                    UPDATE public.flights
                    SET org_runway = %s, dst_runway = %s
                    WHERE movement = %s AND flight_id = %s
                    """,
                    (org_r, dst_r, mov, fid),
                )
            conn.commit()
        _seed_result(
            db, gid, "departure", "f_stand", stand_ref="009", runway_ref="01",
            diagnostics={
                "phase1_result": "label_conflict", "stage": "od_bounded", "movement": "departure",
                "reported_stand": "BAD", "reported_runway": "01", "conflicts": ["stand"],
            },
        )
        _seed_result(
            db, gid, "arrival", "f_runway", stand_ref="009", runway_ref="19",
            diagnostics={
                "phase1_result": "label_conflict", "stage": "od_bounded", "movement": "arrival",
                "reported_stand": "009", "reported_runway": "18L", "conflicts": ["runway"],
            },
        )
        for fid in ("f_both_s", "f_both_r", "f_both_all"):
            _seed_result(
                db, gid, "departure", fid, stand_ref="009", runway_ref="01",
                diagnostics={
                    "phase1_result": "label_conflict", "stage": "od_bounded",
                    "movement": "departure",
                    "reported_stand": "BAD", "reported_runway": "18L",
                    "conflicts": ["stand", "runway"],
                },
            )
        _seed_result(
            db, gid, "departure", "f_ambig", stand_ref="009", runway_ref="01/19",
            diagnostics={
                "phase1_result": "label_conflict", "stage": "od_bounded", "movement": "departure",
                "reported_stand": "BAD", "reported_runway": "18L",
                "conflicts": ["stand", "runway"],
            },
        )
        _seed_result(
            db, gid, "departure", "f_ambig_missing", stand_ref="009", runway_ref="01/19",
            diagnostics={
                "phase1_result": "accepted", "stage": "trajectory", "movement": "departure",
                "reported_stand": "009", "reported_runway": None,
                "conflicts": [],
            },
        )
        _seed_result(
            db, gid, "departure", "f_ambig_keep", stand_ref="009", runway_ref="01/19",
            diagnostics={
                "phase1_result": "accepted", "stage": "trajectory", "movement": "departure",
                "reported_stand": "009", "reported_runway": "01",
                "conflicts": [],
            },
        )

        # Link f_both_all to a route_library entry to verify route_id and path stay untouched
        route = RouteEntry.from_path(
            airport_graph,
            Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
            movement="departure",
            stand_ref="009",
            runway_ref="01",
        )
        RouteLibraryRepository(db.postgres).upsert_routes(
            [route],
            flight_matches=[
                RouteFlightMatch(
                    route_id=route.route_id, movement="departure", flight_id="f_both_all"
                )
            ],
        )

        keys = {
            fid: database_flight_key(mov, fid)
            for fid, mov in zip(
                (
                    "f_stand", "f_runway", "f_both_s", "f_both_r",
                    "f_both_all", "f_ambig", "f_ambig_missing", "f_ambig_keep",
                ),
                movements,
                strict=True,
            )
        }

        with TestClient(create_flight_app(airport_graph, flight_database=db)) as client:
            preview = client.post(
                "/api/od-backfill/preview", json={"flight_keys": list(keys.values())}
            )
            assert preview.status_code == 200
            preview_by_key = {row["flight_key"]: row for row in preview.json()}
            tokens = {key: row["token"] for key, row in preview_by_key.items()}
            for fid in ("f_ambig", "f_ambig_missing", "f_ambig_keep"):
                assert preview_by_key[keys[fid]]["decoded_runway"] is None

            # 1. Single stand conflict -> backfill stand -> no current conflicts
            r1 = client.post("/api/od-backfill", json={
                "field": "stand",
                "targets": [{"flight_key": keys["f_stand"], "token": tokens[keys["f_stand"]]}],
            })
            assert r1.status_code == 200 and r1.json()["updated"] == 1

            # 2. Single runway conflict -> backfill runway -> no current conflicts
            r2 = client.post("/api/od-backfill", json={
                "field": "runway",
                "targets": [{"flight_key": keys["f_runway"], "token": tokens[keys["f_runway"]]}],
            })
            assert r2.status_code == 200 and r2.json()["updated"] == 1

            # 3. Dual conflict -> stand only -> runway conflict remains
            r3 = client.post("/api/od-backfill", json={
                "field": "stand",
                "targets": [{"flight_key": keys["f_both_s"], "token": tokens[keys["f_both_s"]]}],
            })
            assert r3.status_code == 200 and r3.json()["updated"] == 1

            # 4. Dual conflict -> runway only -> stand conflict remains
            r4 = client.post("/api/od-backfill", json={
                "field": "runway",
                "targets": [{"flight_key": keys["f_both_r"], "token": tokens[keys["f_both_r"]]}],
            })
            assert r4.status_code == 200 and r4.json()["updated"] == 1

            # 5. Batch backfill "both" for f_both_all + f_ambig + f_ambig_missing + f_ambig_keep
            r5 = client.post("/api/od-backfill", json={
                "field": "both",
                "targets": [
                    {"flight_key": keys["f_both_all"], "token": tokens[keys["f_both_all"]]},
                    {"flight_key": keys["f_ambig"], "token": tokens[keys["f_ambig"]]},
                    {
                        "flight_key": keys["f_ambig_missing"],
                        "token": tokens[keys["f_ambig_missing"]],
                    },
                    {"flight_key": keys["f_ambig_keep"], "token": tokens[keys["f_ambig_keep"]]},
                ],
            })
            assert r5.status_code == 200 and r5.json()["updated"] == 2

            # Verify stale token is rejected without modifying DB
            r_stale = client.post("/api/od-backfill", json={
                "field": "both",
                "targets": [{"flight_key": keys["f_both_s"], "token": tokens[keys["f_both_s"]]}],
            })
            assert r_stale.status_code == 200 and r_stale.json()["updated"] == 0

            # Verify diagnostics & preserved path / route_id
            m_stand = _fetch_match_row(gid, "departure", "f_stand")["diagnostics"]
            assert m_stand["phase1_result"] == "label_conflict"  # type: ignore[index]
            assert m_stand["conflicts"] == []  # type: ignore[index]
            assert m_stand["reported_stand"] == "BAD"  # type: ignore[index]

            m_runway = _fetch_match_row(gid, "arrival", "f_runway")["diagnostics"]
            assert m_runway["phase1_result"] == "label_conflict"  # type: ignore[index]
            assert m_runway["conflicts"] == []  # type: ignore[index]
            assert m_runway["reported_runway"] == "18L"  # type: ignore[index]

            m_both_s = _fetch_match_row(gid, "departure", "f_both_s")["diagnostics"]
            assert m_both_s["phase1_result"] == "label_conflict"  # type: ignore[index]
            assert m_both_s["conflicts"] == ["runway"]  # type: ignore[index]
            assert m_both_s["reported_stand"] == "BAD"  # type: ignore[index]
            assert m_both_s["reported_runway"] == "18L"  # type: ignore[index]

            m_both_r = _fetch_match_row(gid, "departure", "f_both_r")["diagnostics"]
            assert m_both_r["phase1_result"] == "label_conflict"  # type: ignore[index]
            assert m_both_r["conflicts"] == ["stand"]  # type: ignore[index]
            assert m_both_r["reported_stand"] == "BAD"  # type: ignore[index]
            assert m_both_r["reported_runway"] == "18L"  # type: ignore[index]

            m_both_all_row = _fetch_match_row(gid, "departure", "f_both_all")
            evidence = m_both_all_row["diagnostics"]
            assert isinstance(evidence, dict)
            assert evidence["phase1_result"] == "label_conflict"
            assert evidence["stage"] == "od_bounded"
            assert evidence["decoded_od"] == {
                "stand": "009", "runway": "01", "runways": ["01", "19"]
            }
            assert m_both_all_row["diagnostics"]["conflicts"] == []  # type: ignore[index]
            assert m_both_all_row["edges_json"] == '[["1","2",0],["2","3",0]]'
            assert m_both_all_row["route_id"] == route.route_id

            m_ambig = _fetch_match_row(gid, "departure", "f_ambig")["diagnostics"]
            assert m_ambig["phase1_result"] == "label_conflict"  # type: ignore[index]
            assert m_ambig["conflicts"] == ["runway"]  # type: ignore[index]
            assert m_ambig["reported_stand"] == "BAD"  # type: ignore[index]
            assert m_ambig["reported_runway"] == "18L"  # type: ignore[index]
            for fid, expected in (
                ("f_ambig", "18L"), ("f_ambig_missing", None), ("f_ambig_keep", "01")
            ):
                summary = client.get(f"/api/flights/{keys[fid]}").json()["summary"]
                assert summary["runway"] == expected

            # Verify conflict filters, pagination, selection, detail, and geometry all agree
            def _keys_for(conflict_type: str) -> set[str]:
                cat = client.get(
                    "/api/flights", params={"conflict_type": conflict_type, "page_size": 20}
                )
                sel = client.get("/api/flight-selection", params={"conflict_type": conflict_type})
                assert cat.status_code == 200 and sel.status_code == 200
                cat_keys = {item["flight_key"] for item in cat.json()["items"]}
                sel_keys = set(sel.json()["flight_keys"])
                assert cat_keys == sel_keys
                return cat_keys

            assert _keys_for("none") == {
                keys["f_stand"],
                keys["f_runway"],
                keys["f_both_all"],
                keys["f_ambig_missing"],
                keys["f_ambig_keep"],
            }
            assert _keys_for("stand") == {keys["f_both_r"]}
            assert _keys_for("runway") == {keys["f_both_s"], keys["f_ambig"]}
            assert _keys_for("both") == set()
            assert _keys_for("any") == {keys["f_both_r"], keys["f_both_s"], keys["f_ambig"]}

            detail = client.get(f"/api/flights/{keys['f_both_all']}").json()
            assert detail["match"]["diagnostics"]["phase1_result"] == "label_conflict"
            assert detail["match"]["diagnostics"]["conflicts"] == []

            geom = client.get(f"/api/flights/{keys['f_both_all']}/geometry").json()
            assert geom["match"]["diagnostics"]["phase1_result"] == "label_conflict"
            assert geom["match"]["diagnostics"]["conflicts"] == []
            assert geom["path"] is not None
    finally:
        db.close()


def test_backfill_preserves_incomplete_od_direction_mismatch_and_rolls_back_on_error(
    monkeypatch,
) -> None:
    airport_graph = _surface_graph()
    gid = graph_id(airport_graph)
    f_inc = make_flight(
        "f_inc",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
        movement="departure",
        observation_metadata=[
            {"dep_stand_position": "BAD", "org_runway": "01"},
            {"dep_stand_position": "BAD", "org_runway": "01"},
        ],
    )
    f_dir = make_flight(
        "f_dir",
        [(116.5800, 40.0700), (116.5810, 40.0700)],
        start_time=datetime(2024, 9, 1, 2, 0, tzinfo=timezone.utc),
        movement="departure",
        observation_metadata=[
            {"dep_stand_position": "BAD", "org_runway": "18L"},
            {"dep_stand_position": "BAD", "org_runway": "18L"},
        ],
    )
    db = create_flight_database([f_inc, f_dir], ["departure", "departure"])
    try:
        _seed_result(
            db, gid, "departure", "f_inc", stand_ref="009", runway_ref=None,
            diagnostics={
                "phase1_result": "incomplete_od", "stage": "od_bounded",
                "movement": None,
                "reported_stand": "BAD", "reported_runway": "01", "conflicts": [],
            },
        )
        _seed_result(
            db, gid, "departure", "f_dir", stand_ref="009", runway_ref="01",
            diagnostics={
                "phase1_result": "direction_mismatch", "stage": "od_bounded",
                "movement": "arrival",
                "reported_stand": "BAD", "reported_runway": "18L", "conflicts": [],
            },
        )

        inc_key = database_flight_key("departure", "f_inc")
        dir_key = database_flight_key("departure", "f_dir")
        backfill = ODBackfill(
            db.postgres, gid, frozenset({"009"}), frozenset({"01", "19", "18L", "36R"})
        )
        snaps = {s.flight_key: s for s in backfill.preview([inc_key, dir_key])}

        # direction_mismatch yields no decoded endpoints and stays untouched
        assert snaps[dir_key].decoded_stand is None and snaps[dir_key].decoded_runway is None
        assert backfill.apply({dir_key: snaps[dir_key].token}, "both") == 0
        dir_diag = _fetch_match_row(gid, "departure", "f_dir")["diagnostics"]
        assert dir_diag["phase1_result"] == "direction_mismatch"  # type: ignore[index]

        # Simulate transaction failure midway -> both flight label and diagnostics roll back
        from flight import od_backfill as mod

        def _boom(*_args, **_kwargs):
            raise RuntimeError("simulated backfill failure")

        monkeypatch.setattr(mod, "reconcile_backfill_diagnostics", _boom)
        with pytest.raises(RuntimeError, match="simulated backfill failure"):
            backfill.apply({inc_key: snaps[inc_key].token}, "stand")
        assert db.catalogue.get_by_keys([inc_key])[inc_key].stand_position == "BAD"
        assert _fetch_match_row(gid, "departure", "f_inc")["diagnostics"]["reported_stand"] == "BAD"  # type: ignore[index]
        monkeypatch.undo()

        # Real apply on incomplete_od updates stand while keeping phase1_result='incomplete_od'
        assert backfill.apply({inc_key: snaps[inc_key].token}, "stand") == 1
        assert db.catalogue.get_by_keys([inc_key])[inc_key].stand_position == "009"
        inc_diag = _fetch_match_row(gid, "departure", "f_inc")["diagnostics"]
        assert inc_diag["phase1_result"] == "incomplete_od"  # type: ignore[index]
        assert inc_diag["reported_stand"] == "BAD"  # type: ignore[index]
        assert inc_diag["conflicts"] == []  # type: ignore[index]
    finally:
        db.close()
