"""Boundary tests for FlightHeader decoupling and shared OD SQL normalization."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from sqlalchemy import Engine, event, select, text

from adsb_processing.flight.catalogue import FlightQuery
from adsb_processing.flight.header import header_from_row
from adsb_processing.flight.inference_store import targets
from adsb_processing.flight.models import FlightHeader
from adsb_processing.flight.recovery.runway_reader import deleted_runway_rows
from adsb_processing.flight.reference_quality import inputs, timing_pool
from adsb_processing.flight.tables import FlightRow
from adsb_processing.flight.timing.reader import time_flights
from adsb_processing.flight.turnaround.reader import read_events


def test_flight_header_detached_zero_sql_and_no_observation_flights(
    flight_database_factory,
) -> None:
    """FlightHeader works without observations, after session close, and without mutating source."""
    arr = make_flight(
        "same",
        [(116.0, 40.0)],
        movement="arrival",
        dst_name="PEK",
        stand=" 009 ",
        runway=" 18r ",
    )
    dep = make_flight(
        "same",
        [(116.1, 40.0)],
        movement="departure",
        org_name="PEK",
        stand="010",
        runway="36L",
    )
    empty = make_flight("empty", [(116.2, 40.0)], movement="arrival", dst_name="PEK")
    all_del = make_flight("all_del", [(116.3, 40.0)], movement="arrival", dst_name="PEK")
    db = flight_database_factory(
        [arr, dep, empty, all_del],
        movement_types=["arrival", "departure", "arrival", "arrival"],
    )
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
                UPDATE public.flights
                SET stand = ' 009 ',
                    runway = ' 18r ',
                    conflict_fields = '{"stand": [{"value": "009"}, {"value": "010"}]}'::jsonb,
                    od_review = '{"stand": {"source": "manual"}}'::jsonb
                WHERE movement = 'arrival' AND flight_id = 'same'
            """)
        )
        session.execute(
            text("""
                DELETE FROM public.adsb_observations
                WHERE flight_pk = (SELECT flight_pk FROM public.flights WHERE flight_id = 'empty')
            """)
        )
        session.execute(
            text("""
                UPDATE public.flights
                SET start_time = NULL, end_time = NULL, point_count = 0, effective_point_count = 0
                WHERE flight_id = 'empty'
            """)
        )
        session.execute(
            text("""
                UPDATE public.adsb_observations SET deleted = TRUE
                WHERE flight_pk = (SELECT flight_pk FROM public.flights WHERE flight_id = 'all_del')
            """)
        )

    statements: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        statements.append(statement.lower())

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        with db.postgres.session() as session:
            rows = session.scalars(select(FlightRow).order_by(FlightRow.flight_pk)).all()
            statements.clear()
            headers = [header_from_row(row) for row in rows]
            assert statements == []

        # Readable after session closes, distinct by (movement, flight_id) / flight_pk.
        by_key = {(h.movement, h.flight_id): h for h in headers}
        assert len(by_key) == 4
        arr_h = by_key[("arrival", "same")]
        dep_h = by_key[("departure", "same")]
        empty_h = by_key[("arrival", "empty")]
        del_h = by_key[("arrival", "all_del")]
        assert isinstance(arr_h, FlightHeader)
        assert arr_h.flight_pk != dep_h.flight_pk
        expected_conflicts = {"stand": [{"value": "009"}, {"value": "010"}]}
        assert (arr_h.stand, arr_h.runway) == (" 009 ", " 18r ")
        assert arr_h.conflict_fields == expected_conflicts
        assert arr_h.od_review == {"stand": {"source": "manual"}}
        assert empty_h.od_review is None and del_h.od_review is None
        with pytest.raises(TypeError):
            arr_h.conflict_fields["stand"] = []  # type: ignore[index]

        # Catalogue detail_row omits NULL start/end_time flights; db.detail uses 2 queries.
        assert db.catalogue.detail_row("arrival:empty", "g1") is None
        statements.clear()
        detail = db.detail("arrival:same", result_graph_id="g1", raw=False)
        assert detail is not None
        assert len(statements) == 2
        _, (_, fields, conflicts, _, _) = detail
        assert (fields["stand"], fields["runway"]) == (" 009 ", " 18r ")
        assert conflicts == expected_conflicts

        # Direct detail_for_header() on the same Header must isolate nested conflict mutations.
        _, _, direct_conflicts, _, _ = db.observations.detail_for_header(arr_h, raw=False)
        assert direct_conflicts == expected_conflicts
        direct_conflicts["stand"][0]["value"] = "999"
        direct_conflicts["stand"].append({"value": "888"})
        assert arr_h.conflict_fields == expected_conflicts

        # MatchTrack omits empty/all-deleted flights and preserves raw stand/runway & od_error.
        tracks = db.observations.match_tracks_batch("arrival", ["same", "empty", "all_del"])
        assert set(tracks) == {"same"}
        assert (tracks["same"].stand, tracks["same"].runway) == (" 009 ", " 18r ")
        assert tracks["same"].od_error == "Conflicting OD fields: stand"
    finally:
        event.remove(Engine, "before_cursor_execute", capture)


def test_od_text_normalization_and_consumer_differences(flight_database_factory) -> None:
    """Compare raw preservation vs SQL normalization across detail, matcher, catalogue & readers."""
    cases = [
        ("f_null", None, None),
        ("f_empty", "", ""),
        ("f_blank", "   ", "   "),
        ("f_lower", " 09l ", " 18r "),
        ("f_zero", "009", "01"),
    ]
    flights = [
        make_flight(
            fid,
            [(116.0 + idx * 0.01, 40.0)],
            movement="arrival",
            dst_name="PEK",
            stand=stand,
            runway=runway,
            actual_arr=DEFAULT_START_UTC + timedelta(minutes=idx),
        )
        for idx, (fid, stand, runway) in enumerate(cases)
    ]
    db = flight_database_factory(flights, movement_types=["arrival"] * len(flights))
    with db.postgres.session(write=True) as session:
        for fid, raw_stand, raw_runway in cases:
            session.execute(
                text("""
                    UPDATE public.flights
                    SET stand = :stand, runway = :runway
                    WHERE flight_id = :fid
                """),
                {"stand": raw_stand, "runway": raw_runway, "fid": fid},
            )
    tracks = db.observations.match_tracks_batch("arrival", [fid for fid, _, _ in cases])

    for fid, raw_stand, raw_runway in cases:
        _, fields, _, _, _ = db.observations.detail("arrival", fid)
        assert (fields["stand"], fields["runway"]) == (raw_stand, raw_runway)
        assert (tracks[fid].stand, tracks[fid].runway) == (raw_stand, raw_runway)

    # Catalogue runway filter trims via btrim without auto-uppercasing (" 18r " -> "18r" != "18R").
    page_upper, total_upper, _ = db.catalogue.query_catalogue_page(
        FlightQuery(runways=("18R",)), result_graph_id="g1"
    )
    page_lower, total_lower, _ = db.catalogue.query_catalogue_page(
        FlightQuery(runways=("18r",)), result_graph_id="g1"
    )
    assert (total_upper, [r.summary.flight_id for r in page_upper]) == (0, [])
    assert (total_lower, [r.summary.flight_id for r in page_lower]) == (1, ["f_lower"])

    with db.postgres.session() as session:
        events_by_id = {r.flight_id: r for r in read_events(session, "PEK", "g1")}
        runways_by_id = {r.identifier: r for r in deleted_runway_rows(session, "PEK")}
        timing_by_pk = time_flights(session, "PEK")
        pk_by_id = {
            fid: pk
            for fid, pk in session.execute(
                text("SELECT flight_id, flight_pk FROM public.flights")
            ).all()
        }

    expected_norm = {
        "f_null": (None, None),
        "f_empty": (None, None),
        "f_blank": (None, None),
        "f_lower": ("09L", "18R"),
        "f_zero": ("009", "01"),
    }
    for fid, (norm_stand, norm_runway) in expected_norm.items():
        assert events_by_id[fid].stand == norm_stand
        assert runways_by_id[fid].runway == norm_runway
        tf = timing_by_pk[pk_by_id[fid]]
        assert (tf.event.stand, tf.runway) == (norm_stand, norm_runway)


@pytest.mark.parametrize(
    "conflict_json,od_review_json,expected_od_error,expected_detail_keys,"
    "expected_protected,expected_timing_stand,expected_stand_conflict,expected_runway_conflict",
    [
        ({"stand": True}, None, None, set(), True, None, True, False),
        ({"stand": ["009"]}, None, None, set(), True, None, True, False),
        (
            {"stand": ["009", "010"]},
            None,
            "Conflicting OD fields: stand",
            {"stand"},
            True,
            None,
            True,
            False,
        ),
        (
            {"runway": ["18L", "36R"], "stand": ["009", "010"]},
            None,
            "Conflicting OD fields: stand, runway",
            {"stand", "runway"},
            True,
            None,
            True,
            True,
        ),
        (
            {"runway": ["18L", "36R"]},
            None,
            "Conflicting OD fields: runway",
            {"runway"},
            True,
            "009",
            False,
            True,
        ),
        ({}, None, None, set(), False, "009", False, False),
        ({}, {}, None, set(), True, "009", False, False),
        (
            {},
            {"stand": {"source": "backfill", "original_value": None}},
            None,
            set(),
            True,
            "009",
            False,
            False,
        ),
    ],
)
def test_conflict_and_od_review_semantics_preserved_across_consumers(
    flight_database_factory,
    conflict_json,
    od_review_json,
    expected_od_error,
    expected_detail_keys,
    expected_protected,
    expected_timing_stand,
    expected_stand_conflict,
    expected_runway_conflict,
) -> None:
    """Verify exact conflict/protection differences between Matcher, detail, turnaround & timing."""
    flight = make_flight(
        "f1",
        [(116.0, 40.0)],
        movement="arrival",
        dst_name="PEK",
        stand=" 009 ",
        runway=" 18l ",
        actual_arr=DEFAULT_START_UTC,
    )
    db = flight_database_factory([flight], movement_types=["arrival"])
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
                UPDATE public.flights
                SET stand = ' 009 ',
                    runway = ' 18l ',
                    conflict_fields = CAST(:cf AS jsonb),
                    od_review = CAST(:rev AS jsonb)
                WHERE flight_id = 'f1'
            """),
            {
                "cf": json.dumps(conflict_json),
                "rev": None if od_review_json is None else json.dumps(od_review_json),
            },
        )

    # Matcher & detail
    track = db.observations.match_tracks_batch("arrival", ["f1"])["f1"]
    assert (track.stand, track.runway) == (" 009 ", " 18l ")
    assert track.od_error == expected_od_error
    _, _, detail_conflicts, _, _ = db.observations.detail("arrival", "f1")
    assert set(detail_conflicts) == expected_detail_keys

    # FlightHeader preserves exact od_review None vs {} distinction.
    with db.postgres.session() as session:
        row = session.scalar(select(FlightRow).where(FlightRow.flight_id == "f1"))
        assert row is not None
        header = header_from_row(row)
        assert header.od_review == od_review_json

        (ev,) = list(read_events(session, "PEK", "g1"))
        (rr,) = list(deleted_runway_rows(session, "PEK"))
        (tf,) = time_flights(session, "PEK").values()

    assert ev.protected is expected_protected
    assert rr.protected is expected_protected
    assert tf.event.stand == expected_timing_stand
    assert tf.runway == "18L"
    assert tf.stand_conflict is expected_stand_conflict
    assert tf.runway_conflict is expected_runway_conflict
    expected_rev = od_review_json.get("stand") if isinstance(od_review_json, dict) else None
    assert tf.stand_revision == expected_rev


def test_reference_timing_pool_fallback_freshness_and_target_mismatch(
    flight_database_factory,
) -> None:
    """Verify timing_pool runway fallback for unmatched flights, fresh check & IS DISTINCT FROM."""
    matched = make_flight(
        "f_matched",
        [(116.0, 40.0)],
        movement="arrival",
        dst_name="PEK",
        stand=" 009 ",
        runway="   ",
        actual_arr=DEFAULT_START_UTC,
    )
    unmatched = make_flight(
        "f_unmatched",
        [(116.1, 40.0)],
        movement="arrival",
        dst_name="PEK",
        stand=" 010 ",
        runway=None,
        actual_arr=DEFAULT_START_UTC + timedelta(minutes=1),
    )
    db = flight_database_factory([matched, unmatched], movement_types=["arrival", "arrival"])
    with db.postgres.session(write=True) as session:
        session.execute(
            text(
                "UPDATE public.flights SET stand = ' 009 ', runway = '   ' "
                "WHERE flight_id = 'f_matched'"
            )
        )
        session.execute(
            text(
                "UPDATE public.flights SET stand = ' 010 ', runway = NULL "
                "WHERE flight_id = 'f_unmatched'"
            )
        )
        rows = {
            fid: (pk, upd)
            for fid, pk, upd in session.execute(
                text("SELECT flight_id, flight_pk, updated_at FROM public.flights")
            ).all()
        }
        m_pk, m_upd = rows["f_matched"]
        u_pk, u_upd = rows["f_unmatched"]
        session.execute(
            text("INSERT INTO public.surface_builds (graph_id, airport) VALUES ('g1', 'PEK')")
        )
        session.execute(
            text("""
                INSERT INTO public.flight_match_results
                    (graph_id, movement, flight_id, status, failure_type, diagnostics)
                VALUES ('g1', 'arrival', 'f_matched', 'failed', 'no_candidates', '{}'::jsonb)
            """)
        )
        session.execute(
            text("""
                INSERT INTO public.flight_surface_profiles
                    (flight_pk, movement, airport, track_role, sample_tier,
                     screening_graph_id, screening_updated_at,
                     timing_graph_id, timing_updated_at, timing_computed_at,
                     aibt, block_source_tier,
                     uses_post_hoc_track, uses_paired_turnaround, timing_evidence)
                VALUES
                    (:m_pk, 'arrival', 'PEK', 'single', 'estimated',
                     'g1', :m_upd, 'g1', :m_upd, :m_upd, :m_upd, 'track_observed',
                     false, false,
                     '{"stand": "009", "runway": "18r", "reasons": []}'::jsonb),
                    (:u_pk, 'arrival', 'PEK', 'single', 'estimated',
                     'g1', :u_upd, 'g1', :u_upd, :u_upd, :u_upd, 'track_observed',
                     false, false,
                     '{"runway": " 36l ", "reasons": []}'::jsonb)
            """),
            {"m_pk": m_pk, "m_upd": m_upd, "u_pk": u_pk, "u_upd": u_upd},
        )
        session.execute(
            text("""
                INSERT INTO public.flight_surface_routes
                    (graph_id, movement, flight_id, flight_pk, source_month, stage,
                     admitted, reject_reasons, quality_metrics)
                VALUES
                    ('g1', 'arrival', 'f_matched', :m_pk, '2024-07', 'unknown',
                     false, ARRAY['match_failed'], '{}'::jsonb)
            """),
            {"m_pk": m_pk},
        )

    with db.postgres.session() as session:
        (match_in,) = list(inputs(session, "g1", "PEK"))
        assert (match_in.stand_ref, match_in.runway_ref, match_in.fresh) == ("009", None, True)

        _, pool_iter = timing_pool(session, "g1", "PEK")
        pool = {item.pk: item for item in pool_iter}
        # Both matched and unmatched flights remain in timing_pool, falling back to timing_evidence.
        assert set(pool) == {m_pk, u_pk}
        assert (pool[m_pk].stand, pool[m_pk].runway) == ("009", "18R")
        assert (pool[u_pk].stand, pool[u_pk].runway) == ("010", "36L")

        # IS DISTINCT FROM: timing_evidence->>'runway' ("18r") != NULL (from blank f.runway).
        (target,) = list(targets(session, "g1", "PEK"))
        assert target.timing_mismatch is True

    # Updating flight.updated_at marks fresh=False without altering normalized OD.
    with db.postgres.session(write=True) as session:
        session.execute(
            text("""
                UPDATE public.flights
                SET updated_at = updated_at + interval '1 second'
                WHERE flight_id = 'f_matched'
            """)
        )
    with db.postgres.session() as session:
        (stale_in,) = list(inputs(session, "g1", "PEK"))
        assert (stale_in.stand_ref, stale_in.fresh) == ("009", False)
