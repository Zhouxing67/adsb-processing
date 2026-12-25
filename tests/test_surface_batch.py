from datetime import UTC, datetime, timedelta

import networkx as nx
import pytest
from flight_builders import make_flight
from pyproj import Proj
from shapely.geometry import LineString
from sqlalchemy import text

from airport_surface import AirportGraph
from flight.timing.models import GroundPoint, missing
from flight.timing.reader import TimeFlight
from flight.timing.resolution import Estimates, Limits, Priors, classify, edge_limits
from flight.timing.runway import EventEstimate, RunwayTimePoint
from flight.turnaround import Event
from pek_legacy.timing.proxies import Cut
from surface_enrichment.timing.batch import surface_batch
from surface_enrichment.timing.prediction import ShortTimes, terminal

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
    assert not conflict.time and "disagreeing_bounds" in conflict.reasons


def test_priors_and_checks():
    f = TimeFlight(Event(1, "ABC", "arrival", T, "A"), "2024-06", "36", False)
    pool = Priors()
    direct = Estimates(obs(0, "fit"), obs(60, "crossing"), obs(600, "transition"))
    for _ in range(15):
        pool.learn(f, direct)
    assert classify(f, direct).tier == "priority"
    assert classify(f, direct, 2, "turnaround_inversion").times.taxi_in_s is None
    blank = missing("no_track")
    r = Estimates(obs(0, "fit"), blank, blank)
    pool.resolve(f, r, ShortTimes(), provider=False)
    assert r.edge.time == at(60) and r.block.time == at(600)
    assert classify(f, r).tier == "estimated"
    reverse = Estimates(blank, obs(60, "crossing"), blank)
    pool.resolve(f, reverse, ShortTimes(), provider=False)
    assert reverse.wheel.method == "edge_backcast" and reverse.wheel.time == T
    r = Estimates(blank, blank, blank)
    pool.resolve(f, r, ShortTimes(), provider=False)
    assert classify(f, r).tier == "missing_duration"
    pool.resolve(f, r, ShortTimes(), provider=True)
    assert r.wheel.method == "provider_calibrated"
    bad = Estimates(obs(0, "fit"), obs(60, "crossing"), obs(20, "transition"))
    assert classify(f, bad).tier == "block_check"
    assert classify(f, bad).times.surface_taxi_s is None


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

    def run(**kw):
        return surface_batch(db, graph, "test", half_widths={"18": 30, "36": 30}, **kw)

    def read():
        with db.session() as session:
            return session.execute(
                text("""SELECT flight_pk,aldt,atot,uses_paired_turnaround,
                evidence_json FROM flight_surface_timings ORDER BY flight_pk""")
            ).all()

    assert run()["total"] == 2
    assert not read()
    run(write=True, provider=True)
    first = read()
    assert len(first) == 2 and all(row[3] for row in first)
    assert {row[1] or row[2] for row in first} == {T, at(3600)}
    assert run(write=True, provider=True, keys={first[0][0]})["total"] == 2
    assert read() == first
    with pytest.raises(ValueError):
        run(write=True, keys={-1})
    from flight.timing.store import save_times

    def broken(*args):
        save_times(*args)
        raise RuntimeError("rollback")

    monkeypatch.setattr("surface_enrichment.timing.batch.save_times", broken)
    with pytest.raises(RuntimeError, match="rollback"):
        run(write=True)
    assert read() == first
    monkeypatch.undo()
    with db.session(write=True) as session:
        session.execute(
            text("UPDATE flights SET a_num=NULL,updated_at=now() WHERE movement='departure'")
        )
    assert run(write=True, keys={first[0][0]})["total"] == 2
    assert not any(row[3] for row in read())
