"""Fixed PEK branch examples. No dependency on the historical archive or live data."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.timing.models import (
    EventEstimate,
    GroundPoint,
    TimeFlight,
    TimingPrediction,
    missing,
)
from adsb_processing.flight.timing.pipeline import Context, Phase
from adsb_processing.flight.timing.resolution import Estimates
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.flight.turnaround import (
    BlockEvidence,
    Event,
    TurnaroundConfig,
    mask_arrival_stand,
    screen_turnarounds,
)
from adsb_processing.pek_legacy.timing.merge import baseline_blocks, merge_blocks
from adsb_processing.pek_legacy.timing.models import runway_duration
from adsb_processing.surface_enrichment.shared.ground import ground_points
from adsb_processing.surface_enrichment.timing.prediction import (
    Training,
    overlapping_blocks,
    roll_evidence,
)
from adsb_processing.surface_enrichment.turnaround.adapter import stand_rule

T = datetime(2024, 7, 1, tzinfo=UTC)
ARR = Event(1, "AB", "arrival", T, None)
DEP = Event(2, "AB", "departure", T + timedelta(hours=4), "A")
EMPTY = missing("no_axis")


def at(seconds):
    return T + timedelta(seconds=seconds)


def observed(seconds):
    return EventEstimate(at(seconds), "crossing", "track_observed", "medium", None, None)


@pytest.mark.parametrize(
    "event,offset,gap,shift,method",
    [
        (ARR, 1, 23, None, "provider_calibrated"),
        (ARR, 1, 97, None, "provider_calibrated"),
        (ARR, 1, 98, None, "edge_backcast"),
        (DEP, 1, 40, None, "provider_calibrated"),
        (DEP, 1, 215, None, "provider_calibrated"),
        (DEP, 1, 39, None, "edge_backcast"),
        (DEP, 0, 60, None, "edge_backcast"),
        (ARR, 0, 60, 0, "sparse_fix_model"),
    ],
)
def test_resolve_uses_raw_minute_and_corrected_occupancy(event, offset, gap, shift, method):
    sign = 1 if event.movement == "arrival" else -1
    edge = offset + 9 + sign * gap
    flight = TimeFlight(replace(event, time=at(offset)), "2024-07", "36", False)
    r = Estimates(EMPTY, observed(edge), EMPTY)
    p = TimingPrediction(wheel_shift_s=shift, occupancy_baseline_s=55, provider_correction_s=9)
    resolve_phase(Phase.MODEL, Context(flight, r, provider=True, prediction=p))
    assert r.wheel.method == method
    assert r.wheel.time == at(
        {
            "provider_calibrated": offset + 9,
            "edge_backcast": edge - sign * 55,
            "sparse_fix_model": offset,
        }[method]
    )


@pytest.mark.parametrize("jump,bound", [(False, 620), (True, 500)])
def test_time_model_censors_only_trusted_endpoints_and_reverts_crossing_update(jump, bound):
    d = pd.DataFrame(
        {
            "movement_id": [1, 2],
            "peer": [2, 1],
            "operation": ["arrival", "departure"],
            "event_epoch": [0.0, 1500.0],
            "block_supported": [float("nan")] * 2,
            "physical_primary": True,
            "ground_n": 2,
            "jump": [jump, False],
            "timing_issue": ["position_jump" if jump else "", ""],
            "end_elapsed": [620.0, 120.0],
            "runway_offset": [60.0, -70.0],
        }
    )
    base = pd.DataFrame({"median": [500.0, 600.0], "new": [550.0, 1100.0], "sparse": 700.0})
    features = pd.DataFrame({"dnum40": [3, 3], "schedule_gap": 2})
    baseline_blocks(d, base)
    merge_blocks(d, base, features, {})
    assert list(d.total) == [bound, 600]
    assert d.method[0] == ("duration_model" if jump else "censored_by_track")
    assert d.method[1] == "duration_model"
    merge_blocks(d, base, features, {1: ("taxi_remaining_stand", 100)})
    assert list(d.total) == [bound, 600]


def test_review_reconstructs_transition_only_with_independent_wheel_fit():
    training = Training({"A": (0, 0)})
    f = TimeFlight(replace(ARR, stand="A"), "2024-07", "36", False)
    r = Estimates(
        replace(observed(-120), source="track_fit"), observed(-30), missing("time_inconsistent")
    )
    ground = [
        GroundPoint(at(t), (x, 0), speed)
        for t, x, speed in [(10, 100, 10), (45, 10, 8), (60, 0, 0), (65, 0, 0)]
    ]
    training.collect(f, r, ground, [], None)
    block = training.review_blocks({1: r}, {})[1]
    assert block.method == "rechecked_transition" and block.time == at(60)
    assert (block.lower, block.upper) == (at(45), at(60))
    r.wheel = replace(r.wheel, source="reported")
    assert not training.review_blocks({1: r}, {})


@pytest.mark.parametrize(
    "distance,method,accepted",
    [
        (95, "transition", True),
        (95.01, "transition", False),
        (120, "stop_near_stand", False),
        (120, "slow_near_stand", True),
    ],
)
def test_turn_prefers_block_gap_and_limits_position_veto(distance, method, accepted):
    arr = replace(ARR, block=BlockEvidence(at(600), method, (distance, 0), 0))
    dep = replace(DEP, block=BlockEvidence(at(11400), "transition", (0, 0), 0))

    def pair(left, right):
        return screen_turnarounds(
            [left, right], {"A": (0, 0)}, shared={}, stand_rule=stand_rule
        ).pairs[0]

    result = pair(arr, dep)
    assert result.event_gap_min == 240
    assert bool(result.stand_candidate) == accepted
    if accepted:
        assert result.interval_rule == "block_3h"
    else:
        assert result.reason == "position_conflict"
    assert pair(ARR, dep).reason == "long_interval"
    assert pair(ARR, replace(dep, time=at(3600))).interval_rule == "event_3h"
    assert pair(arr, replace(dep, block=replace(dep.block, time=at(899)))).reason == "short_dwell"


def test_masking_does_not_reuse_stand_conditioned_block():
    arr = replace(ARR, stand="B", block=BlockEvidence(at(600), "transition", (100, 0), 0))
    dep = replace(DEP, block=BlockEvidence(at(11400), "transition", (0, 0), 0))
    args = (arr, dep, {"A": (0, 0)}, TurnaroundConfig())
    assert mask_arrival_stand(*args, stand_rule=stand_rule).reason == "long_interval"
    masked = BlockEvidence(at(600), "transition", (0, 0), 0)
    result = mask_arrival_stand(*args, stand_rule=stand_rule, masked_block=masked)
    assert result.interval_rule == "block_3h"


def test_small_folds_include_low_quality_fits_in_clock_and_runway_training():
    # final_model.py:21-33,63-70. Four days suffice for held-out clock estimates.
    events = [i * 86400 + 1 for i in range(4)]
    d = pd.DataFrame(
        {
            "event_epoch": events,
            "wheel_epoch": [e + 12 for e in events],
            "operation": "arrival",
            "quality": "low",
            "delta_s": 12.0,
            "fold": range(4),
            "month": "2024-07",
            "physical_primary": True,
            "runway": "36",
            "stand": "A",
            "aircraft_type": "B",
            "flight_id": "XX",
            "origin": "X",
            "destination": "Y",
            "wheel_m": 200.0,
            "baseline_m": 0.0,
            "threshold_epoch": events,
            "before_epoch": events,
            "after_epoch": events,
            "edge_cal_epoch": [e + 72 for e in events],
            "confirmed": "roll",
            "gap_s": 10,
            "edge_method": "crossing",
            "correction": 0.0,
        }
    )
    runway_duration(d)
    assert d.correction.eq(12).all()
    assert d.baseline.eq(60).all() and d.p50.eq(60).all()


def test_ground_filters_before_deduplicating():
    p = TimedFix(T, 1.0, 2.0, 0.0, 10.0, False)
    fixes = [p, p, replace(p, deleted=True), replace(p, altitude_m=70)]
    assert ground_points(fixes, [(1.0, 2.0)] * len(fixes)) == [
        GroundPoint(T, (1.0, 2.0), 0.0)
    ]
    assert ground_points([p, replace(p, longitude=2.0)], [(1, 2), (2, 2)]) == []


def test_crossing_model_baselines_are_withdrawn_on_both_sides():
    d = pd.DataFrame(
        {
            "movement_id": [9, 3],
            "peer": [3, 9],
            "operation": ["arrival", "departure"],
            "event_epoch": [0.0, 1000.0],
            "block_supported": [float("nan")] * 2,
            "physical_primary": True,
            "ground_n": 0,
            "jump": False,
            "timing_issue": "",
            "end_elapsed": float("nan"),
        }
    )
    baseline_blocks(d, pd.DataFrame({"median": [500.0, 500.0]}))
    assert d.withdrawn.all() and not d.eligible.any()
    d.loc[0, "block_supported"] = 500.0
    baseline_blocks(d, pd.DataFrame({"median": [500.0, 500.0]}))
    assert not d.withdrawn[0] and d.withdrawn[1] and d.prior[0] == 500


def test_departure_review_needs_independent_peer_and_strict_five_minutes():
    from adsb_processing.pek_legacy.timing.batch import Training as Backend

    training = Backend({})
    training.departure_review[2] = at(1000).timestamp(), 500
    dep = Estimates(observed(1000), observed(680), missing("time_inconsistent"))
    arr = Estimates(EMPTY, EMPTY, observed(200))
    assert not training.review_blocks({1: arr, 2: dep}, {2: 1})
    arr.block = observed(199)
    block = training.review_blocks({1: arr, 2: dep}, {2: 1})[2]
    assert block.method == "duration_after_review" and block.time == at(500)


def test_supported_pair_overlap_is_checked_before_training():
    assert overlapping_blocks(at(700), at(700), T, at(900)) == (True, True)
    assert overlapping_blocks(at(901), None, T, at(900)) == (True, False)
    assert overlapping_blocks(None, T, T, at(900)) == (False, True)
    assert overlapping_blocks(at(601), at(602), T, at(900)) == (False, False)


def test_roll_evidence_uses_directional_segment_not_crossing_time():
    axes = {"01": ((0, 0), (1, 0), 3000), "19": ((3000, 0), (-1, 0), 3000)}
    points = [(-20, 100, 0, 0), (-10, 400, 0, 0)]
    assert roll_evidence(axes, points, True) == ("centerline_roll", -20)
    assert roll_evidence(axes, points, False) == ("centerline_roll", -10)
    assert roll_evidence(axes, points + [(0, 100, 0, 0)], True) == ("ambiguous", None)
    assert roll_evidence(axes, [(-1, -800, 0, 300), (9, -400, 0, 200)], True) == (
        "approach_extension",
        -1,
    )
