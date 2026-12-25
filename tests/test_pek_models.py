from datetime import UTC, datetime, timedelta

from flight.runway_times import EventEstimate, RunwayTimePoint
from flight.time_proxies import GroundPoint, missing
from flight.time_reader import TimeFlight
from flight.time_resolution import Estimates
from flight.turnaround import Event
from match_pipeline.pek_batch import Training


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
