import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from adsb_processing.flight.timing.models import GroundPoint, missing
from adsb_processing.flight.timing.pipeline import Context, Phase
from adsb_processing.flight.timing.reader import TimeFlight
from adsb_processing.flight.timing.resolution import Estimates, calibrate_edge
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.flight.timing.runway import EventEstimate, RunwayTimePoint
from adsb_processing.flight.turnaround import Event
from adsb_processing.surface_enrichment.timing.prediction import Training


def test_without_models_does_not_load_training_stack():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, adsb_processing.surface_enrichment.timing.batch; "
            "assert 'adsb_processing.pek_legacy.timing.batch' not in sys.modules; "
            "assert 'lightgbm' not in sys.modules",
        ],
        check=True,
    )


def test_adapter_forwards_runway_geometry(monkeypatch):
    from adsb_processing.pek_legacy.timing.edge import Calibration

    calls = []
    monkeypatch.setattr(Calibration, "collect", lambda self, *args: calls.append(args))
    training = Training({})
    f = TimeFlight(Event(1, "AB", "arrival", None, "A"), "2024-06", "36", False)
    r = Estimates(missing("wheel"), missing("edge"), missing("block"))
    training.collect(f, r, [], [], None)
    assert not calls
    with pytest.raises(ValueError, match="half width"):
        training.collect(f, r, [], [], None, runway_length=3000)
    training.collect(f, r, [], [], None, runway_length=3000, half_width=30)
    assert calls == [(f, r.edge, [], 3000, 30)]
    assert training.calibrate_edges() == {}
    assert training.predict_batch({1: r}) == {}


def test_too_few_training_samples_keep_provider_row_without_predictions():
    training = Training({})
    hint = datetime(2024, 6, 1, tzinfo=UTC)
    f = TimeFlight(Event(71, "AB", "departure", hint, None), "2024-06", None, False)
    r = Estimates(missing("no_fit"), missing("no_axis"), missing("no_track"))
    training.collect(f, r, [], [], None)
    assert training.calibrate_edges() == {}
    predictions = training.predict_batch({71: r})
    p = predictions[71]
    assert p.wheel_shift_s is None and p.provider_correction_s == 0
    assert p.occupancy_baseline_s is None and p.occupancy_quantiles is None and p.block is None
    resolve_phase(Phase.MODEL, Context(f, r, provider=True, prediction=p))
    assert r.wheel.time == hint and r.wheel.method == "provider_only"


def test_fit_on_other_days_and_preserve_observations():
    training = Training({"A": (0, 0)})
    results = {}
    flights = {}
    for i in range(200):
        hint = datetime(2024, 6, 1, tzinfo=UTC) + timedelta(days=i % 8, minutes=i)

        def at(t):
            return hint + timedelta(seconds=t)

        def est(t, method):
            return EventEstimate(
                at(t), method, "track_observed", "medium", at(t - 5), at(t + 5), ("support_roll",)
            )

        f = TimeFlight(
            Event(5000 - i, "AB", "arrival", hint, "A"),
            "2024-06",
            "36",
            False,
            number="CA",
            scheduled=hint,
        )
        ground = [GroundPoint(at(t), (600 - t, 0), 10) for t in (200, 400, 550, 600)]
        block = est(600, "transition") if i < 198 else missing("no_track")
        r = Estimates(est(0, "fit"), est(60, "crossing") if i < 198 else missing("too_few"), block)
        if i == 194:
            r.edge = replace(r.edge, lower=at(50), upper=at(70))
        elif i == 195:
            r.wheel = missing("no_fit")
        elif i == 196:
            r.block = missing("position_jump")
        elif i == 197:
            r.block = missing("time_inconsistent")
        flights[f.event.pk] = f
        results[f.event.pk] = r
        times = (50, 70) if i == 194 else (45, 55, 65, 75)
        track = [RunwayTimePoint(hint, 100, 0, 20, 120)]
        track.extend(
            RunwayTimePoint(at(t), 1000 + (t - 60) * 5, 0 if t < 60 else 60, 0, 25) for t in times
        )
        training.collect(
            f, r, ground if i < 199 else [], track, 20, runway_length=3000, half_width=30
        )
    before = {pk: replace(r) for pk, r in results.items()}
    offsets = training.calibrate_edges()
    assert results == before
    wide_pk = 5000 - 194
    assert set(offsets) == {wide_pk}
    wide = results[wide_pk]
    wide.edge = calibrate_edge(wide.edge, offsets[wide_pk], arrival=True)
    assert wide.edge.lower < wide.edge.time < wide.edge.upper
    assert "edge_calibrated" in wide.edge.reasons
    before[wide_pk] = replace(wide)
    predictions = training.predict_batch(results)
    assert results == before
    assert predictions.keys() == results.keys()
    for pk, prediction in predictions.items():
        resolve_phase(
            Phase.MODEL, Context(flights[pk], results[pk], provider=False, prediction=prediction)
        )
    assert results[5000].block.method == "transition"
    reverse = results[5000 - 195]
    assert reverse.wheel.method == "edge_backcast"
    assert reverse.wheel.time == reverse.edge.time - timedelta(seconds=60)
    assert reverse.wheel.reasons == ("no_fit",)
    assert results[5000 - 196].block.method == "duration_model"
    assert "position_jump" in results[5000 - 196].block.reasons
    assert results[5000 - 197].block == missing("time_inconsistent")
    last = results[5000 - 199]
    assert last.block.method == "duration_model"
    assert last.edge.method == "runway_quantile"
    assert last.block.source == "model_estimated"
    edge = last.edge
    assert edge.lower and edge.time and edge.upper
    assert edge.lower <= edge.time <= edge.upper
