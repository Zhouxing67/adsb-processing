"""PEK P0 regression from raw fixes through the production timing adapter."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from flight_builders import make_flight

from adsb_processing.airport_surface.runway.direction import DirectedAxis
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import TimeFlight
from adsb_processing.flight.timing.pipeline import Context, Phase
from adsb_processing.flight.timing.reader import time_flights
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.flight.timing.store import values
from adsb_processing.flight.turnaround import Event
from adsb_processing.surface_enrichment.timing.batch import extract
from adsb_processing.surface_enrichment.timing.prediction import ShortTimes, Training, classify

T = datetime(2024, 7, 1, tzinfo=UTC)


def observe(f, points, anchors, training=None, *, runway=False):
    metric = Mock()
    metric.project_points.side_effect = lambda fixes: [(p.longitude, p.latitude) for p in fixes]
    baseline = Mock()
    baseline.at.return_value = 30
    fixes = [
        TimedFix(f.event.time + timedelta(seconds=t), x, y, kmh / 1.852, alt, deleted)
        for t, x, y, kmh, alt, deleted in points
    ]
    axes = {"36": DirectedAxis((0, 0), (1, 0), 3000)} if runway else {}
    return extract(
        f, fixes, metric, anchors, axes, {"36": 30}, baseline, ShortTimes(), True, training
    )


def departure(pk, x, seconds, training=None, *, stand="A", day=0):
    t = T + timedelta(days=day)
    f = TimeFlight(Event(pk, "AB", "departure", t, stand), "2024-07", "36", False, scheduled=t)
    points = [
        (dt - seconds, x + d, 0, v, 0, False)
        for dt, d, v in [(-20, 0, 0), (-10, 0, 0), (0, 30, 10), (10, 100, 20)]
    ]
    return f, observe(f, points, {"A": (0, 0)}, training)


@pytest.mark.parametrize(
    "x,stand,seconds,issue",
    [
        (65, "A", 90, None),
        (66, "A", 90, "stop_far_from_assigned_stand"),
        (70, None, 90, None),
        (71, None, 90, "stop_far_from_assigned_stand"),
        (110, None, 89, "time_inconsistent"),
        (130, "A", 89, "time_inconsistent"),
        (131, "A", 89, "location_inconsistent"),
    ],
)
def test_align_time_precedes_turn_distance(x, stand, seconds, issue):
    _, r = departure(1, x, seconds, stand=stand)
    if issue:
        assert r.block.time is None and r.block.reasons == (issue,)
    else:
        assert r.block.method == "transition" and r.block.time == T - timedelta(seconds=seconds)


def test_far_hold_reaches_review_through_real_cross_fold_model():
    training = Training({"A": (0, 0)})
    f = TimeFlight(Event(1, "AB", "departure", T, "A"), "2024-07", "36", False, scheduled=T)
    dep = observe(
        f,
        [
            (-85, 0, 110, 0, 0, False),
            (-75, 0, 110, 0, 0, False),
            (-65, 30, 110, 10, 0, False),
            (-55, 100, 90, 20, 0, False),
            (-50, 150, 60, 43.2, 0, False),
            (-40, 210, 0, 43.2, 0, False),
            (-20, 800, 0, 180, 0, False),
        ],
        {"A": (0, 0)},
        training,
        runway=True,
    )
    assert dep.edge.method == "crossing" and dep.edge.time == T - timedelta(seconds=45)
    assert dep.block.reasons == ("time_inconsistent",)
    _, reference = departure(2, 0, 600, training, day=1)
    arrival = TimeFlight(
        Event(3, "AB", "arrival", T - timedelta(seconds=1800), "A"), "2024-07", "36", False
    )
    peer = observe(
        arrival,
        [
            (500, 100, 0, 20, 0, False),
            (510, 30, 0, 10, 0, False),
            (520, 0, 0, 0, 0, False),
            (530, 0, 0, 0, 0, False),
        ],
        {"A": (0, 0)},
        training,
    )
    results = {1: dep, 2: reference, 3: peer}
    peers = {1: 3, 3: 1}
    prediction = training.predict_batch(results, peers=peers)[1]
    resolve_phase(Phase.MODEL, Context(f, dep, provider=True, prediction=prediction))
    assert dep.block.time is None
    recovered = training.review_blocks(results, peers)[1]
    assert recovered.method == "duration_after_review"
    assert recovered.time == T - timedelta(seconds=600)


@pytest.mark.parametrize(
    "gap,near,assigned,tier",
    [
        (13, 50, 55, "priority"),
        (20, 50, 55, "priority"),
        (21, 50, 55, "estimated"),
        (20, 51, 55, "estimated"),
        (20, 50, 56, "estimated"),
        (20, 30, 30, "priority"),
    ],
)
def test_calibrated_crossing_to_stored_tier(gap, near, assigned, tier):
    f = TimeFlight(Event(1, "AB", "arrival", T, "A"), "2024-07", "36", False, updated_at=T)
    anchors = {"A": (2000 + assigned, 300), "B": (2000 + near, 300)}
    points = [
        (-17, -700, 0, 252, 84.4, True),
        (-7, 0, 0, 252, 48, False),
        (0, 490, 0, 234, 30, False),
        (6, 800, 0, 144, 30, False),
        (26, 1400, 0, 72, 30, False),
        (26 + gap, 1520, 60, 36, 30, False),
        (580, 1900, 300, 20, 30, False),
        (590, 1970, 300, 10, 30, False),
        (600, 2000, 300, 0, 30, False),
    ]
    if near != 30:
        points.append((610, 2000, 300, 0, 30, False))
    r = observe(f, points, anchors, runway=True)
    assert r.wheel.confidence == "medium" and r.edge.method == "crossing"
    assert r.block.method == ("stop_near_stand" if near == 30 else "transition")
    resolve_phase(Phase.CALIBRATE, Context(f, r, offset=6.5))
    row = values(classify(f, r), "test", "graph")
    assert row["runway_exit"] == T + timedelta(seconds=32)
    assert row["evidence"]["includes_deleted_fast"]
    assert "edge_calibrated" in row["evidence"]["runway_exit"]["reasons"]
    assert row["tier"] == tier


def test_reader_distinguishes_conflict_from_unknown_for_remaining(
    flight_database_factory, monkeypatch
):
    from adsb_processing.pek_legacy.timing import batch

    db = flight_database_factory(
        [
            make_flight(
                name,
                [(116, 40), (116, 40.01)],
                movement="departure",
                org_name="test",
                actual_dep=T,
                observation_metadata=metadata,
            )
            for name, metadata in [
                ("unknown", [{}, {}]),
                ("fast", [{"number": "FAST"}, {"number": "FAST"}]),
                ("conflict", [{"stand": "A"}, {"stand": "B"}]),
            ]
        ]
    ).postgres
    with db.session() as session:
        flights = time_flights(session, "test")
    assert {f.stand_conflict for f in flights.values()} == {True, False}
    training = Training({"A": (0, 0)})
    results = {}
    for pk, f in flights.items():
        assert f.event.stand is None
        speed = 71 if f.number == "FAST" else 70
        r = observe(
            f,
            [(-300, 50, 0, speed, 0, False), (-280, 150, 0, 20, 0, False)],
            {"A": (0, 0)},
            training,
        )
        assert ("stand_review" in classify(f, r).reasons) == f.stand_conflict
        results[pk] = r
    _, results[99] = departure(99, 0, 600, training, day=1)
    seen = []
    original = batch.remaining

    def inspect(d, base, fe, z):
        seen.extend(z.loc[z.gap.isna(), "ix"].map(d.movement_id))
        return original(d, base, fe, z)

    monkeypatch.setattr(batch, "remaining", inspect)
    predictions = training.predict_batch(results)
    assert len(seen) == 1
    assert seen == [pk for pk, f in flights.items() if not f.stand_conflict and f.number != "FAST"]
    assert all(predictions[pk].block is not None for pk in flights)
