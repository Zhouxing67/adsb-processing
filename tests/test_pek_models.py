import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from flight.timing.models import GroundPoint, missing
from flight.timing.reader import TimeFlight
from flight.timing.resolution import Estimates
from flight.timing.runway import EventEstimate, RunwayTimePoint
from flight.turnaround import Event
from surface_enrichment.timing.prediction import Training


def test_without_models_does_not_load_training_stack():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, surface_enrichment.timing.batch; "
            "assert 'pek_legacy.timing.batch' not in sys.modules; "
            "assert 'lightgbm' not in sys.modules",
        ],
        check=True,
    )


def test_adapter_forwards_runway_geometry(monkeypatch):
    from pek_legacy.timing.edge import Calibration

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


def test_fit_on_other_days_and_preserve_observations():
    training = Training({"A": (0, 0)})
    results = {}
    for i in range(200):
        hint = datetime(2024, 6, 1, tzinfo=UTC) + timedelta(days=i % 8, minutes=i)

        def at(t):
            return hint + timedelta(seconds=t)

        def est(t, method):
            return EventEstimate(
                at(t), method, "track_observed", "medium", at(t - 5), at(t + 5), ("support_roll",)
            )

        f = TimeFlight(
            Event(i, "AB", "arrival", hint, "A"),
            "2024-06",
            "36",
            False,
            number="CA",
            scheduled=hint,
        )
        ground = [GroundPoint(at(t), (600 - t, 0), 10) for t in (200, 400, 550, 600)]
        block = est(600, "transition") if i < 198 else missing("no_track")
        r = Estimates(est(0, "fit"), est(60, "crossing") if i < 198 else missing("too_few"), block)
        results[i] = r
        training.collect(
            f, r, ground if i < 199 else [], [RunwayTimePoint(hint, 100, 0, 20, 120)], 20
        )
    training.apply(results)
    assert results[0].block.method == "transition"
    assert results[199].block.method == "duration_model"
    assert results[199].edge.method == "runway_quantile"
    assert results[199].block.source == "model_estimated"
    edge = results[199].edge
    assert edge.lower and edge.time and edge.upper
    assert edge.lower <= edge.time <= edge.upper
