"""Boundary tests for logical-order MatchTrack loading and matching."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from sqlalchemy import Engine, event, text
from test_dual_matching import BASE, CONFIG, EXIT, airport, edge

from adsb_processing.flight import MatchPoint, MatchTrack
from adsb_processing.flight import observations as observations_module
from adsb_processing.path_map import MapMatchingError, Matcher, ParallelBatchMatcher
from adsb_processing.path_map.batch import _RawMatchInput


def test_match_track_and_point_contracts() -> None:
    with pytest.raises(ValueError, match="at least one point"):
        MatchTrack(flight_id="empty", points=())

    point = MatchPoint(longitude=116.5, latitude=40.1, track=180.0)
    missing_track = MatchPoint(longitude=116.5, latitude=40.1)
    assert not hasattr(point, "timestamp")
    assert missing_track.track is None

    track = MatchTrack(
        flight_id="f1",
        points=(point, missing_track),
        movement="arrival",
        stand="301",
        runway="18R",
        od_error="Conflicting OD fields: stand",
    )
    assert (track.stand_ref, track.runway_ref, track.point_count) == ("301", "18R", 2)
    updated = replace(track, stand="302", od_error=None)
    assert (updated.stand_ref, updated.od_error) == ("302", None)
    assert updated.points is track.points


def test_match_tracks_batch_preserves_logical_order_ties_repeats_and_track(
    flight_database_factory,
) -> None:
    """Verify (rk, ts, observation_id) ordering, duplicates, track/None, and deleted filtering."""
    base_flight = make_flight(
        "f_order",
        [(116.0, 40.0)],
        movement="arrival",
        stand="S1",
        runway="18R",
    )
    db = flight_database_factory([base_flight], movement_types=["arrival"])
    with db.postgres.session(write=True) as session:
        flight_pk = session.scalar(
            text("SELECT flight_pk FROM public.flights WHERE flight_id = 'f_order'")
        )
        assert flight_pk is not None
        session.execute(
            text("DELETE FROM public.adsb_observations WHERE flight_pk = :pk"),
            {"pk": flight_pk},
        )
        # Rows deliberately test:
        # - rk order opposite to ts order (rk=10 has t+50, rk=20 has t+40, rk=30 has t+10)
        # - same rk=20 disambiguated by ts (t+20 before t+40)
        # - same rk=20 and same ts=t+20 disambiguated by observation_id (1002 before 1005)
        # - repeated coordinate (116.2, 40.0) preserved with its own track / None
        # - soft-deleted row with rk=15 excluded
        t = DEFAULT_START_UTC
        rows = [
            (1001, flight_pk, t + timedelta(seconds=50), 10, 116.1, 40.0, 90.0, False),
            (1006, flight_pk, t + timedelta(seconds=15), 15, 116.9, 40.0, 45.0, True),
            (1005, flight_pk, t + timedelta(seconds=20), 20, 116.2, 40.0, None, False),
            (1002, flight_pk, t + timedelta(seconds=20), 20, 116.2, 40.0, 180.5, False),
            (1003, flight_pk, t + timedelta(seconds=40), 20, 116.3, 40.0, 270.0, False),
            (1004, flight_pk, t + timedelta(seconds=10), 30, 116.4, 40.0, None, False),
        ]
        for obs_id, pk, ts, rk, lon, lat, trk, deleted in rows:
            session.execute(
                text("""
                    INSERT INTO public.adsb_observations
                        (observation_id, flight_pk, ts, rk, longitude, latitude, track, deleted)
                    VALUES (:obs_id, :pk, :ts, :rk, :lon, :lat, :trk, :deleted)
                """),
                {
                    "obs_id": obs_id,
                    "pk": pk,
                    "ts": ts,
                    "rk": rk,
                    "lon": lon,
                    "lat": lat,
                    "trk": trk,
                    "deleted": deleted,
                },
            )

    repo = db.observations
    loaded = repo.match_tracks_batch("arrival", ["f_order"])
    assert set(loaded) == {"f_order"}
    track = loaded["f_order"]
    assert isinstance(track, MatchTrack)
    assert (track.movement, track.stand_ref, track.runway_ref, track.od_error) == (
        "arrival",
        "S1",
        "18R",
        None,
    )
    assert track.points == (
        MatchPoint(116.1, 40.0, 90.0),
        MatchPoint(116.2, 40.0, 180.5),
        MatchPoint(116.2, 40.0, None),
        MatchPoint(116.3, 40.0, 270.0),
        MatchPoint(116.4, 40.0, None),
    )

    # Chronological batch remains real-timestamp ordered by (ts, observation_id).
    timed = repo.chronological_flights_batch("arrival", ["f_order"])["f_order"]
    assert [obs.timestamp for obs in timed.observations] == [
        DEFAULT_START_UTC + timedelta(seconds=s) for s in (10, 20, 20, 40, 50)
    ]
    assert [(obs.longitude, obs.metadata["track"]) for obs in timed.observations] == [
        (116.4, None),
        (116.2, 180.5),
        (116.2, None),
        (116.3, 270.0),
        (116.1, 90.0),
    ]


def test_match_tracks_batch_and_iterate_edge_cases_and_query_count(
    flight_database_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    flights = [
        make_flight(f"f{i}", [(116.0 + i * 0.01, 40.0)], movement="arrival")
        for i in range(1, 6)
    ]
    db = flight_database_factory(flights, movement_types=["arrival"] * len(flights))
    with db.postgres.session(write=True) as session:
        # f2: zero observations in adsb_observations
        session.execute(
            text("""
                DELETE FROM public.adsb_observations
                WHERE flight_pk = (SELECT flight_pk FROM public.flights WHERE flight_id = 'f2')
            """)
        )
        # f4: all observations soft-deleted
        session.execute(
            text("""
                UPDATE public.adsb_observations SET deleted = TRUE
                WHERE flight_pk = (SELECT flight_pk FROM public.flights WHERE flight_id = 'f4')
            """)
        )

    repo = db.observations
    statements: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        statements.append(statement.lower())

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        # Empty request issues no SQL queries.
        assert repo.match_tracks_batch("arrival", []) == {}
        assert statements == []

        # Duplicate, unknown, empty-observation, and all-deleted IDs.
        batch = repo.match_tracks_batch(
            "arrival", ["f1", "f1", "missing", "f2", "f4", "f3"]
        )
        assert set(batch) == {"f1", "f3"}
        assert all(track.point_count > 0 for track in batch.values())
        assert len(statements) == 2

        # Cross-batch iteration with batch_size=2 over 5 candidate rows (3 batches):
        # 1 ID query + 2 queries per batch = 7 queries total, no per-flight query.
        monkeypatch.setattr(observations_module, "FLIGHT_READ_BATCH_SIZE", 2)
        statements.clear()
        chunks = list(repo.iterate_batches("arrival", None))
        assert [[track.flight_id for track in chunk] for chunk in chunks] == [
            ["f1"],
            ["f3"],
            ["f5"],
        ]
        assert len(statements) == 1 + 3 * 2
    finally:
        event.remove(Engine, "before_cursor_execute", capture)


def test_matcher_and_parallel_workers_match_identically_on_match_track() -> None:
    g = airport(EXIT, edges=[*BASE, "9-3"])
    m = Matcher(g, CONFIG)

    def make_pair(
        fid: str,
        movement: str,
        nodes: tuple[int, ...],
        *,
        stand: str | None = "P",
        runway: str | None = "09",
        od_error: str | None = None,
    ):
        coords = [g.graph.nodes[str(i)]["pos"] for i in nodes]
        tracks = [90.0 if idx % 2 == 0 else None for idx in range(len(coords))]
        flight = make_flight(
            fid,
            coords,
            movement=movement,
            stand=stand,
            runway=runway,
            observation_metadata=[{"track": t} if t is not None else {} for t in tracks],
            od_error=od_error,
        )
        track = MatchTrack(
            flight_id=fid,
            points=tuple(
                MatchPoint(lon, lat, trk) for (lon, lat), trk in zip(coords, tracks, strict=True)
            ),
            movement=movement,
            stand=stand,
            runway=runway,
            od_error=od_error,
        )
        return flight, track

    # Success cases: arrival & departure
    for fid, movement, nodes in [
        ("arr_ok", "arrival", (1, 5, 12)),
        ("dep_ok", "departure", (12, 5, 5, 4)),
    ]:
        flight, track = make_pair(fid, movement, nodes)
        f_path, f_diag = m.match_with_diagnostics(flight)
        t_path, t_diag = m.match_with_diagnostics(track)
        assert t_path.edge_ids == f_path.edge_ids
        assert t_diag == f_diag

    # Failure cases: missing OD, invalid OD conflict, no candidates
    for fid, movement, nodes, stand, od_error in [
        ("missing_od", "departure", (12, 7), None, None),
        ("invalid_od", "arrival", (1, 5, 12), "P", "Conflicting OD fields: stand"),
        ("no_cand", "departure", (5,), "P", None),
    ]:
        flight, track = make_pair(fid, movement, nodes, stand=stand, od_error=od_error)
        with pytest.raises(MapMatchingError) as f_exc:
            m.match_with_diagnostics(flight)
        with pytest.raises(MapMatchingError) as t_exc:
            m.match_with_diagnostics(track)
        assert t_exc.value.code == f_exc.value.code
        assert t_exc.value.diagnostics == f_exc.value.diagnostics
        assert t_exc.value.phase2_attempted == f_exc.value.phase2_attempted

    # Worker payload preserves track & None without timestamps, and serial == parallel
    _, arr_track = make_pair("a", "arrival", (1, 5, 12))
    _, dep_track = make_pair("d", "departure", (12, 4))
    _, blocked_track = make_pair("blocked", "departure", (5,))
    raw = _RawMatchInput.from_flight("a", arr_track)
    round_tripped = raw.to_match_track()
    assert round_tripped == arr_track

    inputs = [("a", arr_track), ("d", dep_track), ("blocked", blocked_track)]
    expected_tracks = dict(inputs)
    with ParallelBatchMatcher(g, CONFIG, workers=1, chunk_size=1) as serial_pool:
        serial_list = list(serial_pool.match_iter(inputs))
    with ParallelBatchMatcher(g, CONFIG, workers=2, chunk_size=1) as worker_pool:
        parallel_list = list(worker_pool.match_iter(inputs))

    assert len(serial_list) == len(inputs)
    assert len(parallel_list) == len(inputs)
    assert [o.key for o in serial_list] == ["a", "d", "blocked"]
    assert {o.key for o in parallel_list} == {"a", "d", "blocked"}

    serial = {o.key: o for o in serial_list}
    parallel = {o.key: o for o in parallel_list}
    for key, track in expected_tracks.items():
        s_out, p_out = serial[key], parallel[key]
        assert p_out.status == s_out.status
        assert (p_out.path.edge_ids if p_out.path else None) == (
            s_out.path.edge_ids if s_out.path else None
        )
        assert p_out.failure_type == s_out.failure_type
        assert p_out.diagnostics == s_out.diagnostics
        assert s_out.observation_count == track.point_count
        assert p_out.observation_count == track.point_count
        assert (s_out.stand_ref, s_out.runway_ref) == ("P", "09")
        assert (p_out.stand_ref, p_out.runway_ref) == ("P", "09")
        if s_out.status == "success":
            assert s_out.coverage_ratio is not None and p_out.coverage_ratio is not None
            assert s_out.max_gap_m is not None and p_out.max_gap_m is not None
            assert p_out.coverage_ratio == pytest.approx(s_out.coverage_ratio, rel=0, abs=1e-9)
            assert p_out.max_gap_m == pytest.approx(s_out.max_gap_m, rel=0, abs=1e-6)
        else:
            assert s_out.coverage_ratio is None and p_out.coverage_ratio is None
            assert s_out.max_gap_m is None and p_out.max_gap_m is None

    assert serial["a"].path is not None and edge("2-5") in serial["a"].path.edge_ids
    assert serial["d"].path is not None and edge("9-3") in serial["d"].path.edge_ids
    assert serial["blocked"].failure_type == "no_candidates"
