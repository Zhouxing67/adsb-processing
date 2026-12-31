"""Boundary tests for unified time-ordered TimedFix and time_tracks streaming."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from sqlalchemy import Engine, event, text

from adsb_processing.airport_surface.runway.direction import DirectedAxis
from adsb_processing.flight import observations as observations_module
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.observations import time_tracks
from adsb_processing.flight.timing.models import GroundPoint, TimeFlight
from adsb_processing.flight.turnaround import Event
from adsb_processing.surface_enrichment.shared.ground import ground_points
from adsb_processing.surface_enrichment.timing.batch import extract
from adsb_processing.surface_enrichment.timing.prediction import ShortTimes


def test_time_tracks_order_duplicates_ties_and_nulls(flight_database_factory) -> None:
    """Verify (ts, observation_id) order, rk reversal, duplicates, nulls, and UTC precision."""
    base = make_flight(
        "f_timed",
        [(116.0, 40.0)],
        movement="arrival",
        dst_name="PEK",
    )
    db = flight_database_factory([base], movement_types=["arrival"])
    t0 = datetime(2024, 7, 1, 12, 0, 0, 250_000, tzinfo=UTC)
    t1 = datetime(2024, 7, 1, 12, 0, 1, 500_000, tzinfo=UTC)
    t2 = datetime(2024, 7, 1, 12, 0, 2, 0, tzinfo=UTC)

    with db.postgres.session(write=True) as session:
        pk = session.scalar(
            text("SELECT flight_pk FROM public.flights WHERE flight_id = 'f_timed'")
        )
        assert pk is not None
        session.execute(
            text("DELETE FROM public.adsb_observations WHERE flight_pk = :pk"),
            {"pk": pk},
        )
        # Deliberately set rk opposite to ts, include exact duplicates, same-ts conflicts,
        # NULL vs 0.0 for speed/altitude, and deleted=True.
        rows = [
            (201, pk, t2, 10, 116.3, 40.0, None, None, False),
            (202, pk, t1, 20, 116.2, 40.0, 0.0, 0.0, False),
            (203, pk, t1, 20, 116.2, 40.0, 0.0, 0.0, False),
            (204, pk, t1, 25, 116.25, 40.0, 12.0, 10.0, False),
            (205, pk, t0, 30, 116.1, 40.0, 60.0, 15.0, True),
        ]
        for obs_id, fpk, ts, rk, lon, lat, gs, alt, deleted in rows:
            session.execute(
                text("""
                    INSERT INTO public.adsb_observations
                        (observation_id, flight_pk, ts, rk, longitude, latitude,
                         groundspeed, altitude, deleted)
                    VALUES (:obs_id, :fpk, :ts, :rk, :lon, :lat, :gs, :alt, :deleted)
                """),
                {
                    "obs_id": obs_id,
                    "fpk": fpk,
                    "ts": ts,
                    "rk": rk,
                    "lon": lon,
                    "lat": lat,
                    "gs": gs,
                    "alt": alt,
                    "deleted": deleted,
                },
            )

    with db.postgres.session() as session:
        result = dict(time_tracks(session, "PEK", {pk}, active_only=False))
        active = dict(time_tracks(session, "PEK", {pk}, active_only=True))

    expected_all = [
        TimedFix(t0, 116.1, 40.0, 60.0, 15.0, True),
        TimedFix(t1, 116.2, 40.0, 0.0, 0.0, False),
        TimedFix(t1, 116.2, 40.0, 0.0, 0.0, False),
        TimedFix(t1, 116.25, 40.0, 12.0, 10.0, False),
        TimedFix(t2, 116.3, 40.0, None, None, False),
    ]
    assert result[pk] == expected_all
    assert active[pk] == expected_all[1:]
    # Exact duplicate rows stay in stream, collapse in set; None vs 0.0 remain distinct.
    assert result[pk][1] == result[pk][2]
    assert len(set(result[pk])) == 4
    assert result[pk][4].speed_kt is None and result[pk][4].altitude_m is None
    assert result[pk][1].speed_kt == 0.0 and result[pk][1].altitude_m == 0.0
    assert result[pk][0].timestamp.tzinfo is not None
    assert result[pk][0].timestamp.microsecond == 250_000


def test_time_tracks_scope_speed_thresholds_and_batching(
    flight_database_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify airport filter, empty keys, 60 kt >= boundary, all-deleted, and chunking."""
    flights = [
        make_flight(
            "arr_pek",
            [(116.0, 40.0), (116.05, 40.0), (116.1, 40.0), (116.2, 40.0), (116.3, 40.0)],
            movement="arrival",
            dst_name="PEK",
            observation_metadata=[
                {"groundspeed": None},
                {"groundspeed": 0.0},
                {"groundspeed": 59.9},
                {"groundspeed": 60.0},
                {"groundspeed": 60.1},
            ],
        ),
        make_flight(
            "dep_pek",
            [(116.4, 40.0)],
            movement="departure",
            org_name="PEK",
            observation_metadata=[{"groundspeed": 60.0}],
        ),
        make_flight(
            "all_deleted",
            [(116.5, 40.0)],
            movement="arrival",
            dst_name="PEK",
            observation_metadata=[{"groundspeed": 80.0}],
        ),
        make_flight(
            "no_points",
            [(116.6, 40.0)],
            movement="arrival",
            dst_name="PEK",
        ),
        make_flight(
            "other_airport",
            [(116.7, 40.0)],
            movement="arrival",
            dst_name="PVG",
            observation_metadata=[{"groundspeed": 80.0}],
        ),
    ]
    db = flight_database_factory(
        flights, movement_types=["arrival", "departure", "arrival", "arrival", "arrival"]
    )
    with db.postgres.session(write=True) as session:
        pks = dict(session.execute(text("SELECT flight_id, flight_pk FROM public.flights")).all())
        session.execute(
            text("UPDATE public.adsb_observations SET deleted = TRUE WHERE flight_pk = :pk"),
            {"pk": pks["all_deleted"]},
        )
        session.execute(
            text("DELETE FROM public.adsb_observations WHERE flight_pk = :pk"),
            {"pk": pks["no_points"]},
        )

    statements: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        statements.append(statement.lower())

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        with db.postgres.session() as session:
            # Empty key set executes zero queries.
            assert list(time_tracks(session, "PEK", set(), active_only=False)) == []
            assert statements == []

            all_keys = set(pks.values())

            # active_only=True, min_speed_kt=None: keeps NULL and 0.0, excludes deleted/other/empty.
            active_all = dict(time_tracks(session, "PEK", all_keys, active_only=True))
            assert set(active_all) == {pks["arr_pek"], pks["dep_pek"]}
            assert [p.speed_kt for p in active_all[pks["arr_pek"]]] == [
                None,
                0.0,
                59.9,
                60.0,
                60.1,
            ]
            assert [p.speed_kt for p in active_all[pks["dep_pek"]]] == [60.0]

            # active_only=True, min_speed_kt=0: excludes NULL speed, keeps 0.0 and above.
            active_nonneg = dict(
                time_tracks(session, "PEK", all_keys, active_only=True, min_speed_kt=0)
            )
            assert set(active_nonneg) == {pks["arr_pek"], pks["dep_pek"]}
            assert [p.speed_kt for p in active_nonneg[pks["arr_pek"]]] == [0.0, 59.9, 60.0, 60.1]
            assert [p.speed_kt for p in active_nonneg[pks["dep_pek"]]] == [60.0]

            # active_only=True, min_speed_kt=60: >= 60 kt active only, excludes all_deleted.
            active_fast = dict(
                time_tracks(session, "PEK", all_keys, active_only=True, min_speed_kt=60)
            )
            assert set(active_fast) == {pks["arr_pek"], pks["dep_pek"]}
            assert [p.speed_kt for p in active_fast[pks["arr_pek"]]] == [60.0, 60.1]
            assert [p.speed_kt for p in active_fast[pks["dep_pek"]]] == [60.0]

            # active_only=False, min_speed_kt=60: includes soft-deleted 80 kt, excludes < 60 & NULL.
            all_fast = dict(
                time_tracks(session, "PEK", all_keys, active_only=False, min_speed_kt=60)
            )
            assert set(all_fast) == {pks["arr_pek"], pks["dep_pek"], pks["all_deleted"]}
            assert [p.speed_kt for p in all_fast[pks["arr_pek"]]] == [60.0, 60.1]
            assert [p.speed_kt for p in all_fast[pks["dep_pek"]]] == [60.0]
            assert [p.speed_kt for p in all_fast[pks["all_deleted"]]] == [80.0]

            # Cross-batch streaming: 5 keys with batch size 2 -> 3 SQL queries, sorted by pk.
            monkeypatch.setattr(observations_module, "TIME_TRACK_BATCH_SIZE", 2)
            statements.clear()
            streamed = list(time_tracks(session, "PEK", all_keys, active_only=False))
            assert [pk for pk, _ in streamed] == sorted(
                [pks["arr_pek"], pks["dep_pek"], pks["all_deleted"]]
            )
            assert len(statements) == 3
    finally:
        event.remove(Engine, "before_cursor_execute", capture)


def test_extract_deleted_runway_30kt_strict_boundary_and_unit_conversion() -> None:
    """Runway soft-deleted fixes require include_fast=True and speed_kt > 30 (strict)."""
    metric = Mock()
    metric.project_points.side_effect = lambda fixes: [(p.longitude, p.latitude) for p in fixes]
    baseline = Mock()
    baseline.at.return_value = 30.0
    flight = TimeFlight(
        Event(1, "ABC", "arrival", DEFAULT_START_UTC, "S1"), "2024-07", "36", False
    )
    axes = {"36": DirectedAxis((0.0, 0.0), (1.0, 0.0), 3000.0)}
    fixes_at_30 = [
        TimedFix(DEFAULT_START_UTC, 500.0, 0.0, 30.0, 30.0, True),
        TimedFix(DEFAULT_START_UTC + timedelta(seconds=1), 510.0, 0.0, None, 30.0, True),
    ]
    fixes_above_30 = [
        *fixes_at_30,
        TimedFix(DEFAULT_START_UTC + timedelta(seconds=2), 520.0, 0.0, 30.1, 30.0, True),
    ]

    est_at_30 = extract(
        flight, fixes_at_30, metric, {}, axes, {"36": 30}, baseline, ShortTimes(), True
    )
    assert est_at_30.fast_deleted is False

    est_off = extract(
        flight, fixes_above_30, metric, {}, axes, {"36": 30}, baseline, ShortTimes(), False
    )
    assert est_off.fast_deleted is False

    est_on = extract(
        flight, fixes_above_30, metric, {}, axes, {"36": 30}, baseline, ShortTimes(), True
    )
    assert est_on.fast_deleted is True

    # ground_points converts kt -> km/h via * 1.852 with 120 km/h upper bound.
    ok_kt = 120.0 / 1.852
    over_kt = ok_kt + 0.01
    t0 = DEFAULT_START_UTC
    t1 = DEFAULT_START_UTC + timedelta(seconds=1)
    gp = ground_points(
        [
            TimedFix(t0, 1.0, 2.0, ok_kt, 0.0, False),
            TimedFix(t1, 3.0, 4.0, over_kt, 0.0, False),
        ],
        [(1.0, 2.0), (3.0, 4.0)],
    )
    assert gp == [GroundPoint(t0, (1.0, 2.0), ok_kt * 1.852)]
