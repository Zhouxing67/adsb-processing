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

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.flight.database import database_flight_key
from adsb_processing.flight.od_backfill import ODBackfill
from adsb_processing.match_pipeline import MatchResultWriter
from adsb_processing.path_map import Path
from adsb_processing.route_library import RouteEntry, RouteLibraryRepository
from airport_workbench.flights.application import create_flight_app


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
    airport_graph=None,
) -> RouteEntry:
    graph = airport_graph or _surface_graph()
    path = Path(graph, [("1", "2", 0), ("2", "3", 0)])
    writer = MatchResultWriter(graph, gid, db.match_results, config={})
    item = writer.build_item(
        movement,
        flight_id,
        status="success",
        path=path,
        stand_ref=stand_ref or "009",
        runway_ref=runway_ref or "01",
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
    writer.write_batch([item])
    assert item.route is not None
    return item.route


def _fetch_match_row(gid: str, movement: str, flight_id: str) -> dict[str, object]:
    with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT diagnostics, route_id, stand_ref, runway_ref
            FROM public.flight_match_results
            WHERE graph_id = %s AND movement = %s AND flight_id = %s
            """,
            (gid, movement, flight_id),
        )
        row = cur.fetchone()
    assert row is not None
    return {
        "diagnostics": row[0],
        "route_id": row[1],
        "stand_ref": row[2],
        "runway_ref": row[3],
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
                    SET runway = %s, org_runway = %s, dst_runway = %s
                    WHERE movement = %s AND flight_id = %s
                    """,
                    (org_r if mov == "departure" else dst_r, org_r, dst_r, mov, fid),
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
        route = None
        for fid in ("f_both_s", "f_both_r", "f_both_all"):
            route = _seed_result(
                db, gid, "departure", fid, stand_ref="009", runway_ref="01",
                diagnostics={
                    "phase1_result": "label_conflict", "stage": "od_bounded",
                    "movement": "departure",
                    "reported_stand": "BAD", "reported_runway": "18L",
                    "conflicts": ["stand", "runway"],
                },
            )
        assert route is not None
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

            # 1. Single stand conflict (od_bounded) -> backfill stand -> match invalidated
            r1 = client.post("/api/od-backfill", json={
                "field": "stand",
                "targets": [{"flight_key": keys["f_stand"], "token": tokens[keys["f_stand"]]}],
            })
            assert r1.status_code == 200 and r1.json() == {
                "updated": 1, "preserved": 0, "invalidated": 1, "skipped": 0,
                "invalidated_keys": [keys["f_stand"]],
            }

            # 2. Single runway conflict (od_bounded) -> backfill runway -> match invalidated
            r2 = client.post("/api/od-backfill", json={
                "field": "runway",
                "targets": [{"flight_key": keys["f_runway"], "token": tokens[keys["f_runway"]]}],
            })
            assert r2.status_code == 200 and r2.json() == {
                "updated": 1, "preserved": 0, "invalidated": 1, "skipped": 0,
                "invalidated_keys": [keys["f_runway"]],
            }

            # 3. Dual conflict -> stand only -> match invalidated, runway remains original
            r3 = client.post("/api/od-backfill", json={
                "field": "stand",
                "targets": [{"flight_key": keys["f_both_s"], "token": tokens[keys["f_both_s"]]}],
            })
            assert r3.status_code == 200 and r3.json() == {
                "updated": 1, "preserved": 0, "invalidated": 1, "skipped": 0,
                "invalidated_keys": [keys["f_both_s"]],
            }

            # 4. Dual conflict -> runway only -> match invalidated, stand remains original
            r4 = client.post("/api/od-backfill", json={
                "field": "runway",
                "targets": [{"flight_key": keys["f_both_r"], "token": tokens[keys["f_both_r"]]}],
            })
            assert r4.status_code == 200 and r4.json() == {
                "updated": 1, "preserved": 0, "invalidated": 1, "skipped": 0,
                "invalidated_keys": [keys["f_both_r"]],
            }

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
            assert r5.status_code == 200 and r5.json() == {
                "updated": 2, "preserved": 0, "invalidated": 2, "skipped": 2,
                "invalidated_keys": [keys["f_both_all"], keys["f_ambig"]],
            }

            # Verify stale token is rejected without modifying DB
            r_stale = client.post("/api/od-backfill", json={
                "field": "both",
                "targets": [{"flight_key": keys["f_both_s"], "token": tokens[keys["f_both_s"]]}],
            })
            assert r_stale.status_code == 200 and r_stale.json() == {
                "updated": 0, "preserved": 0, "invalidated": 0, "skipped": 1,
                "invalidated_keys": [],
            }

            # All od_bounded/label_conflict backfilled flights are now unmatched;
            # routes with zero remaining supporting flights are deleted automatically.
            for mov, fid in (
                ("departure", "f_stand"),
                ("arrival", "f_runway"),
                ("departure", "f_both_s"),
                ("departure", "f_both_r"),
                ("departure", "f_both_all"),
                ("departure", "f_ambig"),
            ):
                assert db.match_results.get_by_keys(gid, [f"{mov}:{fid}"]) == {}
            assert RouteLibraryRepository(db.postgres).get(route.route_id) is None

            # Partial-backfill flights kept their unedited fields intact
            both_s = client.get(f"/api/flights/{keys['f_both_s']}").json()["summary"]
            assert both_s["stand_position"] == "009" and both_s["runway"] == "18L"
            both_r = client.get(f"/api/flights/{keys['f_both_r']}").json()["summary"]
            assert both_r["stand_position"] == "BAD" and both_r["runway"] == "01"

            # Unchanged flights (f_ambig_missing, f_ambig_keep) preserved their matches
            for fid, expected in (
                ("f_ambig", "18L"), ("f_ambig_missing", None), ("f_ambig_keep", "01")
            ):
                summary = client.get(f"/api/flights/{keys[fid]}").json()["summary"]
                assert summary["runway"] == expected
            for fid in ("f_ambig_missing", "f_ambig_keep"):
                assert _fetch_match_row(gid, "departure", fid)["route_id"] is not None

            detail = client.get(f"/api/flights/{keys['f_both_all']}").json()
            assert detail["match"]["status"] == "unmatched"
            assert detail["match"]["diagnostics"] is None

            geom = client.get(f"/api/flights/{keys['f_both_all']}/geometry").json()
            assert geom["match"]["status"] == "unmatched"
            assert geom["path"] is None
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
        dir_out = backfill.apply({dir_key: snaps[dir_key].token}, "both")
        assert (dir_out.updated, dir_out.preserved, dir_out.invalidated) == (0, 0, 0)
        dir_diag = _fetch_match_row(gid, "departure", "f_dir")["diagnostics"]
        assert dir_diag["phase1_result"] == "direction_mismatch"  # type: ignore[index]

        # Simulate transaction failure during match deletion -> both label & match roll back
        from adsb_processing.flight.match_results import FlightMatchResultRepository

        def _boom(*_args, **_kwargs):
            raise RuntimeError("simulated backfill failure")

        monkeypatch.setattr(FlightMatchResultRepository, "delete_many", _boom)
        with pytest.raises(RuntimeError, match="simulated backfill failure"):
            backfill.apply({inc_key: snaps[inc_key].token}, "stand")
        assert db.catalogue.get_by_keys([inc_key])[inc_key].stand_position == "BAD"
        assert _fetch_match_row(gid, "departure", "f_inc")["diagnostics"]["reported_stand"] == "BAD"  # type: ignore[index]
        monkeypatch.undo()

        # Real apply on incomplete_od updates stand and invalidates the match record
        inc_out = backfill.apply({inc_key: snaps[inc_key].token}, "stand")
        assert (inc_out.updated, inc_out.preserved, inc_out.invalidated) == (1, 0, 1)
        assert db.catalogue.get_by_keys([inc_key])[inc_key].stand_position == "009"
        assert db.match_results.get_by_keys(gid, [inc_key]) == {}
    finally:
        db.close()


def test_backfill_preserves_phase1_accepted_and_excludes_invalidated_from_route_import() -> None:
    airport_graph = _surface_graph()
    gid = graph_id(airport_graph)
    flights = [
        # p1_stand: phase1 accepted + trajectory + missing stand -> preserved with route_id
        make_flight(
            "p1_stand",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
            movement="departure",
            stand=None,
            runway="01",
        ),
        # p1_runway: phase1 accepted + trajectory + missing runway + 01/19 -> preserved
        make_flight(
            "p1_runway",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 2, 0, tzinfo=timezone.utc),
            movement="departure",
            stand="009",
            runway=None,
        ),
        # p1_failed_accepted: status=failed even with phase1_result=accepted -> invalidated
        make_flight(
            "p1_failed_accepted",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 3, 0, tzinfo=timezone.utc),
            movement="departure",
            stand=None,
            runway="01",
        ),
        # p2_conflict: od_bounded -> invalidated and excluded from route import
        make_flight(
            "p2_conflict",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 4, 0, tzinfo=timezone.utc),
            movement="departure",
            stand="BAD",
            runway="01",
        ),
    ]
    db = create_flight_database(flights, ["departure"] * len(flights))
    try:
        route = RouteEntry.from_path(
            airport_graph,
            Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
            movement="departure",
            stand_ref="009",
            runway_ref="01/19",
        )
        routes = RouteLibraryRepository(db.postgres)
        route = _seed_result(
            db, gid, "departure", "p1_stand", stand_ref="009", runway_ref="01/19",
            diagnostics={
                "phase1_result": "accepted", "stage": "trajectory", "movement": "departure",
                "conflicts": [],
            },
            airport_graph=airport_graph,
        )
        writer = MatchResultWriter(airport_graph, gid, db.match_results, config={})
        writer.write_batch([
            writer.build_item(
                "departure", "p1_runway", status="success",
                path=Path(airport_graph, [("1", "2", 0), ("2", "3", 0)]),
                stand_ref="009", runway_ref="01/19",
                observation_count=2, elapsed_seconds=0.1,
                diagnostics={
                    "phase1_result": "accepted", "stage": "trajectory", "movement": "departure",
                    "decoded_od": {"stand": "009", "runway": "01", "runways": ["01", "19"]},
                    "conflicts": [],
                },
            ),
            writer.build_item(
                "departure", "p1_failed_accepted", status="failed", failure_type="system",
                diagnostics={
                    "phase1_result": "accepted", "stage": "trajectory", "movement": "departure",
                    "decoded_od": {"stand": "009", "runway": "01", "runways": ["01", "19"]},
                },
            ),
        ])
        _seed_result(
            db, gid, "departure", "p2_conflict", stand_ref="009", runway_ref="01/19",
            diagnostics={
                "phase1_result": "label_conflict", "stage": "od_bounded", "movement": "departure",
                "conflicts": ["stand"],
            },
            airport_graph=airport_graph,
        )

        keys = {
            fid: database_flight_key("departure", fid)
            for fid in ("p1_stand", "p1_runway", "p1_failed_accepted", "p2_conflict")
        }
        with TestClient(create_flight_app(airport_graph, flight_database=db)) as client:
            snaps = client.post(
                "/api/od-backfill/preview", json={"flight_keys": list(keys.values())}
            ).json()
            by_key = {row["flight_key"]: row for row in snaps}
            assert by_key[keys["p1_stand"]]["preserves_match"] is True
            assert by_key[keys["p1_runway"]]["preserves_match"] is True
            assert by_key[keys["p1_failed_accepted"]]["preserves_match"] is False
            assert by_key[keys["p2_conflict"]]["preserves_match"] is False

            res = client.post("/api/od-backfill", json={
                "field": "both",
                "targets": [{"flight_key": k, "token": by_key[k]["token"]} for k in keys.values()],
            })
            assert res.status_code == 200
            assert res.json() == {
                "updated": 4,
                "preserved": 2,
                "invalidated": 2,
                "skipped": 0,
                "invalidated_keys": [keys["p1_failed_accepted"], keys["p2_conflict"]],
            }

            # Preserved flights keep diagnostics and route_id
            assert _fetch_match_row(gid, "departure", "p1_stand")["route_id"] == route.route_id
            assert _fetch_match_row(gid, "departure", "p1_runway")["route_id"] == route.route_id

            # Invalidated flights are deleted from flight_match_results -> visible to CLI --resume
            existing = db.match_results.existing_flight_ids(gid, "departure")
            assert existing == {"p1_stand", "p1_runway"}

            # Route library support count reflects only preserved flights (2 instead of 3)
            stored_route = routes.get(route.route_id)
            assert stored_route is not None
            assert stored_route.flight_count == 2
    finally:
        db.close()


def test_preview_field_matches_execution_preservation_and_invalidated_keys() -> None:
    """Single-field preview must match actual execution preservation verdict."""
    airport_graph = _surface_graph()
    gid = graph_id(airport_graph)
    flights = [
        make_flight(
            "f_partial_stand",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 1, 0, tzinfo=timezone.utc),
            movement="departure",
            stand=None,
            runway="18L",
        ),
        make_flight(
            "f_partial_runway",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 2, 0, tzinfo=timezone.utc),
            movement="departure",
            stand=None,
            runway="18L",
        ),
        make_flight(
            "f_partial_both",
            [(116.5800, 40.0700), (116.5810, 40.0700)],
            start_time=datetime(2024, 9, 1, 3, 0, tzinfo=timezone.utc),
            movement="departure",
            stand=None,
            runway="18L",
        ),
    ]
    db = create_flight_database(flights, ["departure"] * 3)
    try:
        for fid in ("f_partial_stand", "f_partial_runway", "f_partial_both"):
            _seed_result(
                db,
                gid,
                "departure",
                fid,
                stand_ref="009",
                runway_ref="01/19",
                diagnostics={
                    "phase1_result": "accepted",
                    "stage": "trajectory",
                    "movement": "departure",
                    "conflicts": ["runway"],
                },
            )
            with psycopg.connect(_psycopg_dsn()) as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.flight_match_results
                    SET diagnostics = jsonb_set(
                        diagnostics,
                        '{decoded_od}',
                        '{"stand": "009", "runway": "01", "runways": ["01", "19"]}'::jsonb
                    )
                    WHERE graph_id = %s AND movement = 'departure' AND flight_id = %s
                    """,
                    (gid, fid),
                )
                conn.commit()

        k_s = database_flight_key("departure", "f_partial_stand")
        k_r = database_flight_key("departure", "f_partial_runway")
        k_b = database_flight_key("departure", "f_partial_both")

        with TestClient(create_flight_app(airport_graph, flight_database=db)) as client:
            p_stand = {
                row["flight_key"]: row
                for row in client.post(
                    "/api/od-backfill/preview",
                    json={"flight_keys": [k_s], "field": "stand"},
                ).json()
            }
            p_runway = {
                row["flight_key"]: row
                for row in client.post(
                    "/api/od-backfill/preview",
                    json={"flight_keys": [k_r], "field": "runway"},
                ).json()
            }
            p_both = {
                row["flight_key"]: row
                for row in client.post(
                    "/api/od-backfill/preview",
                    json={"flight_keys": [k_b], "field": "both"},
                ).json()
            }

            assert p_stand[k_s]["preserves_match"] is False
            assert p_runway[k_r]["preserves_match"] is True
            assert p_both[k_b]["preserves_match"] is True

            res_s = client.post(
                "/api/od-backfill",
                json={
                    "field": "stand",
                    "targets": [{"flight_key": k_s, "token": p_stand[k_s]["token"]}],
                },
            ).json()
            assert res_s == {
                "updated": 1,
                "preserved": 0,
                "invalidated": 1,
                "skipped": 0,
                "invalidated_keys": [k_s],
            }

            res_r = client.post(
                "/api/od-backfill",
                json={
                    "field": "runway",
                    "targets": [{"flight_key": k_r, "token": p_runway[k_r]["token"]}],
                },
            ).json()
            assert res_r == {
                "updated": 1,
                "preserved": 1,
                "invalidated": 0,
                "skipped": 0,
                "invalidated_keys": [],
            }

            res_b = client.post(
                "/api/od-backfill",
                json={
                    "field": "both",
                    "targets": [{"flight_key": k_b, "token": p_both[k_b]["token"]}],
                },
            ).json()
            assert res_b == {
                "updated": 1,
                "preserved": 1,
                "invalidated": 0,
                "skipped": 0,
                "invalidated_keys": [],
            }
    finally:
        db.close()
