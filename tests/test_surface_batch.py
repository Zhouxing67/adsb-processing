from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import networkx as nx
import pytest
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.flight.timing.models import (
    BlockPrediction,
    GroundPoint,
    OccupancyQuantiles,
    Proxy,
    TimingPrediction,
    missing,
)
from adsb_processing.flight.timing.pipeline import Context, Phase
from adsb_processing.flight.timing.reader import TimeFlight
from adsb_processing.flight.timing.resolution import (
    Estimates,
    Limits,
    Priors,
    calibrate_edge,
    edge_limits,
    reconcile_turnaround,
)
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.flight.timing.runway import EventEstimate, RunwayTimePoint
from adsb_processing.flight.turnaround import Event
from adsb_processing.pek_legacy.timing.proxies import Cut
from adsb_processing.surface_enrichment.timing import batch
from adsb_processing.surface_enrichment.timing.batch import surface_batch
from adsb_processing.surface_enrichment.timing.prediction import ShortTimes, classify, terminal

T = datetime(2024, 6, 1, 1, tzinfo=UTC)


def at(sec):
    return T + timedelta(seconds=sec)


@pytest.mark.parametrize("op,s", [("arrival", 1), ("departure", -1)])
def test_terminal_rules(op, s):
    e = Event(1, "ABC", op, T, "A")

    def estimate(seq):
        g = [GroundPoint(at(s * t), (x, 0), v) for t, x, v in seq]
        return terminal(e, sorted(g, key=lambda p: p.time), {"A": (0, 0)}, ShortTimes())[0]

    base = [(200, 100, 15), (215, 15, 8)]
    one = estimate(base + [(225, 0, 0)])
    assert one.method == "stop_near_stand"
    assert one.time == at(s * (225 if s == 1 else 215))
    full = estimate(base + [(225, 0, 0), (230, 1, 0)])
    assert full.method == "transition"
    assert full.time == one.time
    assert estimate(base + [(225, 0, 3)]).method == "slow_near_stand"
    assert estimate([(225, 0, 0)]).time is None
    assert estimate([(223, 100, 15), (225, 0, 0)]).reasons == ("position_jump",)


def test_terminal_distance_uses_the_current_batch_anchors():
    from adsb_processing.surface_enrichment.timing.prediction import (
        ProjectedAnchors,
        terminal_observation,
    )

    # align.py:55–68 accepts a single stop at 38 m without an assigned stand.
    e = Event(1, "ABC", "arrival", T, None)
    points = [
        GroundPoint(at(t), (x, 0), v)
        for t, x, v in [(200, 100, 15), (215, 15, 8), (225, 0, 0)]
    ]
    coords = {str(i): (100.0 + i, 0.0) for i in range(9)}
    coords["8"] = (38.0, 0.0)
    first = ProjectedAnchors(coords)
    coords["8"] = (39.0, 0.0)
    second = ProjectedAnchors(coords)
    for anchors, distance in [(first, 38), (second, 39), (first, 38)]:
        result, _, endpoint = terminal_observation(e, points, anchors, None)
        assert endpoint and endpoint.nearest == distance
        if distance == 38:
            assert result.method == "stop_near_stand" and result.time == at(225)
        else:
            assert result.time is None and result.reasons == ("insufficient_stop_evidence",)


def test_proxy_requires_independent_flights():
    model = ShortTimes()
    e = Event(1, "ABC", "departure", T, "A")
    points = [GroundPoint(at(-300), (70, 0), 10), GroundPoint(at(-270), (170, 0), 18)]
    _, p = terminal(e, points, {"A": (0, 0)}, model)
    assert p
    model.cuts[p.key] = [Cut(i, 1, 30) for i in range(52)] + [Cut(100, 5, 30)] * 18
    model.fit()
    assert model.predict(p) is None
    model.cuts[p.key].extend(Cut(i, 5, 30) for i in range(101, 118))
    model.fit()
    result = model.predict(p)
    assert result and result.time == at(-330) and result.source == "track_extrapolated"


def obs(t, method):
    return EventEstimate(
        at(t), method, "track_observed", "medium", at(t - 5), at(t + 5), ("support_roll",)
    )


@pytest.mark.parametrize("ar,s", [(True, 1), (False, -1)])
def test_duration_is_constrained_by_observed_ground_points(ar, s):
    along = 2500 if ar else 500
    points = [
        RunwayTimePoint(at(s * 45), along, 0, 0, 50),
        RunwayTimePoint(at(s * 75), along, 55, 0, 10),
    ]
    limits = edge_limits(sorted(points, key=lambda p: p.timestamp), T, ar, 3000, 30)
    assert limits == Limits(at(s * 45), at(s * 75))
    prior = missing("no_connected_crossing")
    assert limits.estimate(T, ar, 40, prior).time == at(s * 46)
    assert limits.estimate(T, ar, 90, prior).time == at(s * 74)
    assert limits.estimate(T, ar, 55, prior).method == "runway_median"
    conflict = Limits(at(s * 75), at(s * 45)).estimate(T, ar, 40, prior)
    assert conflict.time == at(s * 40) and "disagreeing_bounds" in conflict.reasons


def test_priors_and_checks():
    f = TimeFlight(Event(1, "ABC", "arrival", T, "A"), "2024-06", "36", False)
    pool = Priors()
    direct = Estimates(
        obs(0, "fit"),
        obs(60, "crossing"),
        obs(600, "transition"),
        nearest_stand_m=0,
        assigned_stand_m=0,
    )
    for _ in range(15):
        pool.learn(f, direct)
    assert classify(f, direct).tier == "priority"
    assert classify(f, direct, 2, "turnaround_inversion").times.taxi_in_s is None
    blank = missing("no_track")
    r = Estimates(obs(0, "fit"), blank, blank)
    resolve_phase(Phase.PRIOR, Context(f, r, provider=False, priors=pool))
    assert r.edge.time == at(60) and r.block.time is None
    assert classify(f, r).tier == "missing_duration"
    reverse = Estimates(blank, obs(60, "crossing"), blank)
    resolve_phase(Phase.PRIOR, Context(f, reverse, provider=False, priors=pool))
    assert reverse.wheel.method == "edge_backcast" and reverse.wheel.time == T
    r = Estimates(blank, blank, blank)
    resolve_phase(Phase.PRIOR, Context(f, r, provider=False, priors=pool))
    assert classify(f, r).tier == "missing_duration"
    resolve_phase(Phase.PRIOR, Context(f, r, provider=True, priors=pool))
    assert r.wheel.method == "provider_calibrated"
    bad = Estimates(obs(0, "fit"), obs(60, "crossing"), obs(20, "transition"))
    assert classify(f, bad).tier == "block_check"
    assert classify(f, bad).times.surface_taxi_s is None


@pytest.mark.parametrize("movement,s", [("arrival", 1), ("departure", -1)])
@pytest.mark.parametrize("provider", [False, True])
def test_prior_backcast_and_block_protection(movement, s, provider):
    f = TimeFlight(Event(1, "ABC", movement, at(1), "A"), "2024-06", "36", False)
    pool = Priors()
    pool.occupancy[movement, "36", ""] = [60.5] * 15
    edge = obs(s * 65, "crossing")
    low = EventEstimate(at(s * 500), "slow_near_stand", "track_observed", "low", None, None)
    for block in (low, missing("position_jump"), missing("time_inconsistent")):
        r = Estimates(missing("no_fit"), edge, block)
        resolve_phase(Phase.PRIOR, Context(f, r, provider=provider, priors=pool))
        assert r.wheel == EventEstimate(
            at(1) if provider else at(s * 5),
            "provider_only" if provider else "edge_backcast",
            "reported" if provider else "model_estimated",
            "low",
            None,
            None,
            ("no_fit",),
        )
        assert r.block == block


@pytest.mark.parametrize("models", [False, True])
@pytest.mark.parametrize("provider", [False, True])
def test_batch_extrapolates_once_before_models(monkeypatch, models, provider):
    f = TimeFlight(Event(1, "ABC", "arrival", T, "A"), "2024-06", "36", False)
    proxy = Proxy(("arrival", 1, 1), at(570), 570)
    r = Estimates(missing("no_fit"), obs(60, "crossing"), missing("pending_proxy"), proxy)
    extrapolated = EventEstimate(
        at(600), "short_extrapolation", "track_extrapolated", "low", at(590), at(610)
    )
    short = MagicMock()
    short.predict.return_value = extrapolated
    training = MagicMock()

    def predict(results, *, peers):
        assert not peers
        assert results[1].block == extrapolated
        assert results[1].edge.time == at(58)
        assert "edge_calibrated" in results[1].edge.reasons
        return {1: TimingPrediction(provider_correction_s=7)}

    training.calibrate_edges.return_value = {1: 3}
    training.predict_batch.side_effect = predict
    monkeypatch.setattr(batch, "Training", lambda anchors: training)
    monkeypatch.setattr(batch, "ShortTimes", lambda: short)
    monkeypatch.setattr(batch, "time_flights", lambda *args: {1: f})
    monkeypatch.setattr(batch, "shared_tracks", lambda *args: [])
    monkeypatch.setattr(batch, "time_tracks", lambda *args, **kw: [(1, [])])
    monkeypatch.setattr(batch, "extract", lambda *args: r)
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))

    def run():
        return surface_batch(
            MagicMock(), graph, "test", half_widths={}, models=models, provider=provider
        )

    if provider:
        assert run()["block/short_extrapolation"] == 1
    else:
        with pytest.raises(ValueError, match="missing_wheel"):
            run()
    assert r.block == extrapolated
    short.predict.assert_called_once_with(proxy)
    assert training.calibrate_edges.call_count == training.predict_batch.call_count == int(models)
    assert r.wheel.time == (at(7 if models else 0) if provider else None)


@pytest.mark.parametrize("movement,s", [("arrival", 1), ("departure", -1)])
def test_model_event_dependencies_and_clock_origin(movement, s):
    f = TimeFlight(Event(47, "AB", movement, T, "A"), "2024-06", "36", False)
    blank = missing("no_fit")
    r = Estimates(blank, blank, blank)
    prediction = TimingPrediction(
        wheel_shift_s=5,
        occupancy_quantiles=OccupancyQuantiles(40, 60, 80),
        provider_correction_s=12,
        block=BlockPrediction("duration_model", 600, 590),
    )
    resolve_phase(Phase.MODEL, Context(f, r, provider=True, prediction=prediction))
    assert r.wheel.time == at(5) and r.wheel.method == "sparse_fix_model"
    assert r.edge.time == at(5 + s * 60)
    assert (r.edge.lower, r.edge.upper) == tuple(sorted((at(5 + s * 40), at(5 + s * 80))))
    assert r.block.time == at(s * 600)

    edge = obs(s * 60, "crossing")
    calibrated = calibrate_edge(edge, 3, arrival=s == 1)
    assert calibrated == replace(
        edge,
        time=at(s * 58),
        source="model_estimated",
        confidence="low",
        reasons=("support_roll", "edge_calibrated"),
    )
    assert calibrate_edge(edge, 3.5, arrival=s == 1).time == at(s * 59)
    assert calibrate_edge(edge, 11, arrival=s == 1) == edge


def test_model_rejection_preserves_missing_block_and_keeps_zero_offsets():
    f = TimeFlight(Event(47, "AB", "arrival", T, "A"), "2024-06", "36", False)
    blank = missing("no_fit")
    r = Estimates(blank, obs(60, "crossing"), blank)
    prediction = TimingPrediction(
        wheel_shift_s=0,
        occupancy_baseline_s=55,
        provider_correction_s=0,
        block=BlockPrediction("taxi_remaining_stand", 500, 501),
    )
    resolve_phase(Phase.MODEL, Context(f, r, provider=True, prediction=prediction))
    assert r.wheel.time == T and r.wheel.method == "sparse_fix_model"
    assert r.block == blank
    pool = Priors()
    resolve_phase(Phase.PRIOR, Context(f, r, provider=True, priors=pool))
    assert r.block == blank

    r = Estimates(blank, missing("multiple_crossings"), blank)
    resolve_phase(
        Phase.MODEL,
        Context(
            f,
            r,
            prediction=TimingPrediction(
                provider_correction_s=0, occupancy_quantiles=OccupancyQuantiles(40, 60, 80)
            ),
            provider=True,
        ),
    )
    assert r.wheel.method == "provider_only" and r.wheel.source == "reported"
    assert r.edge.time == at(60) and "multiple_crossings" in r.edge.reasons


@pytest.mark.parametrize(
    "left,right,gap,minutes,issue",
    [
        ("model_estimated", "track_observed", 0, 25, "turnaround_inversion"),
        ("track_observed", "model_estimated", -1, 24, "turnaround_inversion"),
        ("model_estimated", "model_estimated", -1, 60, "turnaround_inversion"),
        ("track_extrapolated", "track_observed", -1, 24, "turnaround_inversion"),
        ("track_observed", "track_observed", 0, 25, "turnaround_inversion"),
        ("model_estimated", "model_estimated", 1, 24, "short_pair"),
    ],
)
def test_turnaround_conflicts(left, right, gap, minutes, issue):
    aibt = replace(obs(600, "arrival"), source=left)
    aobt = replace(obs(600 + gap, "departure"), source=right)
    arrival = Estimates(obs(0, "fit"), obs(60, "crossing"), aibt)
    departure = Estimates(obs(minutes * 60, "fit"), obs(minutes * 60 - 60, "crossing"), aobt)
    assert reconcile_turnaround(arrival, departure, minutes) == issue
    for result, original in ((arrival, aibt), (departure, aobt)):
        assert result.block == original


@pytest.mark.parametrize("duration", [59, 60, 61])
def test_batch_checks_merged_block_without_reverting_to_prior(monkeypatch, duration):
    f = TimeFlight(Event(1, "ABC", "arrival", T, "A"), "2024-06", "36", False)
    graph = AirportGraph(nx.MultiGraph(), Proj("EPSG:32650"))
    monkeypatch.setattr(batch, "time_flights", lambda *args: {1: f})
    monkeypatch.setattr(batch, "shared_tracks", lambda *args: [])
    monkeypatch.setattr(batch, "time_tracks", lambda *args, **kw: [(1, [])])
    # 159/160/161 seconds total, compared to a final 160-second edge.
    monkeypatch.setattr(
        batch,
        "extract",
        lambda *args: Estimates(obs(0, "fit"), obs(160, "crossing"), missing("no_stop")),
    )
    prediction = TimingPrediction(
        block=BlockPrediction("taxi_remaining_location", 100 + duration, None),
        block_prior=at(600),
    )
    monkeypatch.setattr(batch.Training, "predict_batch", lambda *args, **kw: {1: prediction})
    traces = {1: []}

    def run():
        return surface_batch(MagicMock(), graph, "test", half_widths={}, models=True, traces=traces)

    if duration <= 60:
        with pytest.raises(
            ValueError, match="flight_pk=1.*block_order.*taxi_remaining_location.*prior=2024"
        ):
            run()
    else:
        assert run()["block/taxi_remaining_location"] == 1
    assert any(t.rule == "taxi_model" and t.outcome == "accept" for t in traces[1])


def test_batch_transaction_and_pair_refresh(flight_database_factory, monkeypatch):
    g = nx.MultiGraph()
    coords = [(116.0, 40.0), (116.0, 40.03)]
    for i, pos in enumerate(coords, 1):
        g.add_node(str(i), pos=pos)
    g.add_edge("1", "2", aeroway="runway", ref="18/36", geometry=LineString(coords))
    graph = AirportGraph(g, Proj("EPSG:32650"))
    arr = make_flight(
        "a", coords, movement="arrival", runway="36", dst_name="test", a_num="AB", actual_arr=T
    )
    dep = make_flight(
        "b",
        coords,
        movement="departure",
        runway="18",
        org_name="test",
        a_num="AB",
        actual_dep=at(3600),
        start_time=at(3100),
    )
    db = flight_database_factory([arr, dep]).postgres
    with db.session(write=True) as session:
        session.execute(
            text("""INSERT INTO surface_builds(graph_id, airport)
                VALUES (:g, 'test'), ('previous', 'test'), ('elsewhere', 'other')"""),
            {"g": graph_id(graph)},
        )

    def run(**kw):
        return surface_batch(db, graph, "test", half_widths={"18": 30, "36": 30}, **kw)

    def read():
        with db.session() as session:
            return session.execute(
                text("""SELECT flight_pk,aldt,atot,uses_paired_turnaround,
                timing_evidence FROM flight_surface_profiles ORDER BY flight_pk""")
            ).all()

    with pytest.raises(ValueError, match="missing_edge"):
        run(write=True)
    assert not read()
    edges = {"arrival": obs(60, "crossing"), "departure": obs(3540, "crossing")}
    monkeypatch.setattr(
        "adsb_processing.flight.timing.rules.estimate_edge",
        lambda *args, movement, **kw: edges[movement],
    )
    assert run()["total"] == 2
    assert not read()
    with db.session() as session:
        assert not session.scalar(text("SELECT count(*) FROM surface_builds WHERE stale"))
    run(write=True, provider=True)
    with db.session() as session:
        assert dict(session.execute(text(
            "SELECT graph_id, stale_reason FROM surface_builds WHERE stale"
        )).all()) == {graph_id(graph): "timings_updated", "previous": "timings_updated"}
    first = read()
    assert len(first) == 2 and all(row[3] for row in first)
    assert {row[1] or row[2] for row in first} == {T, at(3600)}
    pk = first[0][0]
    traces = {pk: []}
    assert run(write=True, provider=True, keys={pk}, traces=traces)["total"] == 2
    assert {t.flight_pk for t in traces[pk]} == {pk}
    assert traces[pk][0].phase == Phase.OBSERVE
    assert traces[pk][-1].phase == Phase.TURNAROUND
    assert any(t.rule == "historical_provider" and t.outcome == "accept" for t in traces[pk])
    assert read() == first
    with pytest.raises(ValueError):
        run(write=True, keys={-1})
    from adsb_processing.flight.timing.store import save_times

    def broken(*args):
        save_times(*args)
        raise RuntimeError("rollback")

    monkeypatch.setattr("adsb_processing.surface_enrichment.timing.batch.save_times", broken)
    with pytest.raises(RuntimeError, match="rollback"):
        run(write=True)
    assert read() == first
    monkeypatch.setattr("adsb_processing.surface_enrichment.timing.batch.save_times", save_times)
    edges["departure"] = obs(3600, "crossing")
    with pytest.raises(ValueError, match="runway_order"):
        run(write=True, keys={pk})
    assert read() == first
    with db.session(write=True) as session:
        session.execute(
            text("UPDATE flights SET a_num=NULL,updated_at=now() WHERE movement='departure'")
        )
    # Previous peer also belongs to this refresh, even after the pairing is removed.
    with pytest.raises(ValueError, match="runway_order"):
        run(write=True, keys={pk})
    edges["departure"] = obs(3540, "crossing")
    assert run(write=True, keys={first[0][0]})["total"] == 2
    assert not any(row[3] for row in read())
    # Once detached, an invalid training-only row must not block a scoped write.
    edges["departure"] = missing("no_axis")
    assert run(write=True, keys={pk})["total"] == 1
    with pytest.raises(ValueError, match="missing_edge"):
        run()


@pytest.mark.parametrize("seconds", [1799, 1800, 1801])
def test_final_paired_models_must_be_strictly_ordered(monkeypatch, seconds):
    flights = {
        1: TimeFlight(Event(1, "AB", "arrival", T, "A"), "2024-06", "36", False),
        2: TimeFlight(Event(2, "AB", "departure", at(3600), "A"), "2024-06", "36", False),
    }
    monkeypatch.setattr(batch, "time_flights", lambda *args: flights)
    monkeypatch.setattr(batch, "shared_tracks", lambda *args: [])
    monkeypatch.setattr(batch, "time_tracks", lambda *args, **kw: [])

    def observed(f, *args):
        ar = f.event.movement == "arrival"
        return Estimates(
            obs(0 if ar else 3600, "fit"), obs(60 if ar else 3540, "crossing"), missing("no_stop")
        )

    monkeypatch.setattr(batch, "extract", observed)

    def predict(self, results, *, peers):
        assert peers == {1: 2, 2: 1}
        return {
            pk: TimingPrediction(block=BlockPrediction("duration_model", seconds, None))
            for pk in results
        }

    monkeypatch.setattr(batch.Training, "predict_batch", predict)

    def run():
        return surface_batch(
            MagicMock(),
            AirportGraph(nx.MultiGraph(), Proj("EPSG:32650")),
            "test",
            half_widths={},
            models=True,
            keys={1},
        )

    if seconds == 1799:
        assert run()["block/duration_model"] == 2
    else:
        with pytest.raises(ValueError, match="turnaround_order") as failure:
            run()
        assert str(failure.value).count("turnaround_order") == 2


def test_only_empty_quarantined_tracks_are_exempt(monkeypatch):
    flights = {
        1: TimeFlight(Event(1, "AB", "arrival", T, "A"), "2024-06", "36", False),
        2: TimeFlight(Event(2, "CD", "arrival", T, "A"), "2024-06", "36", False),
    }
    monkeypatch.setattr(batch, "time_flights", lambda *args: flights)
    monkeypatch.setattr(batch, "shared_tracks", lambda *args: [(1, 2, 8)])
    monkeypatch.setattr(batch, "time_tracks", lambda *args, **kw: [])

    def run():
        return surface_batch(
            MagicMock(), AirportGraph(nx.MultiGraph(), Proj("EPSG:32650")), "test", half_widths={}
        )

    counts = run()
    assert counts["total"] == counts["tier/shared_track"] == counts["isolated_shared"] == 2

    def partial(phase, ctx, trace):
        if ctx.flight.event.pk == 1:
            ctx.result.wheel = obs(0, "fit")

    monkeypatch.setattr(batch, "resolve_phase", partial)
    with pytest.raises(ValueError, match="missing_edge"):
        run()


def test_save_times_failure_rolls_back_profiles_turnarounds_and_builds(
    flight_database_factory, monkeypatch
):
    """Scenario 3: failure after save_times rolls back profiles, turnarounds, and surface_builds."""
    from adsb_processing.flight.timing.store import save_times as real_save_times
    from adsb_processing.flight.turnaround.stops import StopConfig
    from adsb_processing.surface_enrichment.turnaround.batch import save_screening
    from adsb_processing.surface_enrichment.turnaround.screening import preview_turnarounds

    g = nx.MultiGraph()
    pts = [(116.60, 40.08), (116.6015, 40.08), (116.603, 40.08)]
    for i, pos in enumerate(pts, 1):
        g.add_node(str(i), pos=pos)
    for i, stand in enumerate(("501", "503")):
        g.add_edge(
            str(i + 1),
            str(i + 2),
            aeroway="parking_position",
            ref=stand,
            geometry=LineString(pts[i : i + 2]),
        )
    graph = AirportGraph(g, Proj("EPSG:32650"))
    identity = graph_id(graph)
    airport = "北京首都"

    def metadata(seq: list[int]) -> list[dict[str, int]]:
        return [dict(groundspeed=v, altitude=0) for v in seq]

    arr = make_flight(
        "a",
        [pts[1], pts[0], pts[0]],
        movement="arrival",
        stand="501",
        a_num="AB",
        actual_arr=T,
        dst_name=airport,
        start_time=at(300),
        observation_metadata=metadata([8, 0, 0]),
    )
    dep = make_flight(
        "b",
        [pts[2], pts[2], pts[1]],
        movement="departure",
        stand="503",
        a_num="AB",
        actual_dep=at(3600),
        org_name=airport,
        start_time=at(2800),
        observation_metadata=metadata([0, 0, 8]),
    )
    db = flight_database_factory([arr, dep]).postgres

    edges = {"arrival": obs(60, "crossing"), "departure": obs(3540, "crossing")}
    original_extract = batch.extract

    def with_edge(f, *args, **kwargs):
        result = original_extract(f, *args, **kwargs)
        result.edge = edges[f.event.movement]
        return result

    monkeypatch.setattr(batch, "extract", with_edge)

    preview = preview_turnarounds(db, graph, airport, stop_config=StopConfig())
    save_screening(db, graph, preview)
    surface_batch(db, graph, airport, half_widths={}, write=True)

    # Seed non-stale surface_builds and clear dwell_min so the next save_times visibly mutates
    # all three tables (profiles, turnarounds, surface_builds) inside the transaction.
    with db.session(write=True) as s:
        s.execute(
            text("INSERT INTO surface_builds(graph_id, airport) VALUES (:g, :a)"),
            {"g": identity, "a": airport},
        )
        s.execute(text("UPDATE flight_turnarounds SET dwell_min = NULL"))

    def read_state(session):
        profiles = session.execute(
            text("""
                SELECT flight_pk, aldt, runway_exit, aibt, aobt, runway_entry, atot,
                       runway_occupancy_s, taxi_in_s, taxi_out_s, surface_taxi_s,
                       block_source_tier, sample_tier, uses_post_hoc_track,
                       uses_paired_turnaround, timing_evidence
                FROM flight_surface_profiles ORDER BY flight_pk
            """)
        ).all()
        turnarounds = session.execute(
            text("""
                SELECT arrival_flight_pk, departure_flight_pk,
                       dwell_min, tow_status, tow_confidence, reason
                FROM flight_turnarounds ORDER BY arrival_flight_pk
            """)
        ).all()
        builds = session.execute(
            text("SELECT graph_id, stale, stale_reason FROM surface_builds ORDER BY graph_id")
        ).all()
        return profiles, turnarounds, builds

    with db.session() as s:
        before = read_state(s)
    assert before[1][0][2] is None  # dwell_min pre-cleared
    assert before[2] == [(identity, False, None)]  # build not stale before call

    edges["arrival"] = obs(70, "crossing")
    in_tx: dict[str, object] = {}

    def broken_save_times(session, ap, gid, keys, rows):
        real_save_times(session, ap, gid, keys, rows)
        in_tx["runway_exit"] = session.scalar(
            text("SELECT runway_exit FROM flight_surface_profiles WHERE movement='arrival'")
        )
        in_tx["dwell_min"] = session.scalar(text("SELECT dwell_min FROM flight_turnarounds"))
        in_tx["build"] = session.execute(
            text("SELECT stale, stale_reason FROM surface_builds WHERE graph_id=:g"),
            {"g": identity},
        ).one()
        raise RuntimeError("simulated post-save failure")

    monkeypatch.setattr(batch, "save_times", broken_save_times)

    with pytest.raises(RuntimeError, match="simulated post-save failure"):
        surface_batch(db, graph, airport, half_widths={}, write=True)

    # Confirm all three tables genuinely changed inside the aborted transaction.
    assert in_tx["runway_exit"] == at(70)
    assert in_tx["dwell_min"] is not None
    assert in_tx["build"] == (True, "timings_updated")

    # Confirm a fresh session observes the exact pre-call snapshot across all three tables.
    with db.session() as s:
        after = read_state(s)
    assert after == before
