"""Cross-phase behaviour and opt-in diagnostics for surface timing."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from adsb_cli import app
from adsb_processing.flight.timing.models import (
    BlockPrediction,
    EventEstimate,
    OccupancyQuantiles,
    TimeFlight,
    TimingPrediction,
    missing,
)
from adsb_processing.flight.timing.pipeline import Context, Phase, trace_turnaround
from adsb_processing.flight.timing.resolution import Estimates, Limits, Priors, reconcile_turnaround
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.flight.turnaround import Event

T = datetime(2024, 6, 1, tzinfo=UTC)
F = TimeFlight(Event(57, "AB", "arrival", T, "A"), "2024-06", "36", False)
EMPTY = missing("no_fit")


def observed(seconds):
    t = T + timedelta(seconds=seconds)
    return EventEstimate(
        t, "crossing", "track_observed", "low", t - timedelta(seconds=5), t + timedelta(seconds=5)
    )


@pytest.mark.parametrize("baseline,rule", [(60, "model_backcast"), (None, "historical_backcast")])
def test_trace_distinguishes_backcasts_without_changing_results(baseline, rule):
    pool = Priors()
    pool.occupancy["arrival", "36", ""] = [60] * 15
    prediction = TimingPrediction(
        occupancy_baseline_s=baseline,
        block=BlockPrediction("taxi_remaining_stand", 500, 501),
    )

    def run(trace):
        r = Estimates(EMPTY, observed(60), EMPTY)
        ctx = Context(F, r, prediction=prediction, priors=pool)
        resolve_phase(Phase.MODEL, ctx, trace)
        resolve_phase(Phase.PRIOR, ctx, trace)
        return r

    trace = []
    r = run(trace)
    assert r == run(None)
    assert r.wheel.method == "edge_backcast"
    assert [t.rule for t in trace if t.outcome == "accept"] == [rule]
    rejected = next(t for t in trace if t.rule == "taxi_model")
    assert rejected.outcome == "reject" and rejected.reason == "before_track_end"
    assert rejected.before is rejected.after is None
    assert r.block.time is None


def test_phase_protects_observations_and_retains_blocking_reasons():
    block = missing("position_jump")
    wheel = observed(0)
    r = Estimates(
        wheel, EMPTY, block, limits=Limits(T + timedelta(seconds=70), T + timedelta(seconds=45))
    )
    ctx = Context(
        F,
        r,
        prediction=TimingPrediction(
            wheel_shift_s=3,
            occupancy_quantiles=OccupancyQuantiles(40, 60, 80),
            block=BlockPrediction("duration_model", 600, None),
        ),
        priors=Priors(),
    )
    trace = []
    resolve_phase(Phase.MODEL, ctx, trace)
    resolve_phase(Phase.PRIOR, ctx, trace)
    assert r.wheel == wheel and r.block.time == T + timedelta(seconds=600)
    assert "position_jump" in r.block.reasons
    assert r.edge.time == T + timedelta(seconds=60)
    assert "disagreeing_bounds" in r.edge.reasons
    assert all(t.reason == "already_resolved" for t in trace if t.event == "wheel")
    assert [t.rule for t in trace if t.outcome == "accept"] == ["runway_quantile", "taxi_model"]


def test_trace_refinement_and_final_inversion():
    r = Estimates(EMPTY, observed(60), EMPTY)
    trace = []
    resolve_phase(Phase.CALIBRATE, Context(F, r, offset=3), trace)
    assert trace[-1].outcome == "refine" and trace[-1].before == observed(60).time
    assert trace[-1].after == observed(58).time
    resolve_phase(
        Phase.MODEL,
        Context(
            F,
            r,
            prediction=TimingPrediction(
                block=BlockPrediction("duration_model", 600, None),
            ),
        ),
        trace,
    )
    old = r.block
    issue = reconcile_turnaround(r, Estimates(EMPTY, EMPTY, observed(600)), 45)
    trace_turnaround(trace, F.event.pk, old, r.block, issue)
    assert trace[-1].outcome == "flag"
    assert trace[-1].after == trace[-1].before == observed(600).time
    assert trace[-1].reason == "turnaround_inversion"


def test_cli_trace_requires_explicit_selection():
    result = CliRunner().invoke(app, ["surface", "timing", "--trace"])
    assert result.exit_code == 2
    assert "requires --flight-pk" in result.output


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize(
    "extra,provider", [([], True), (["--no-provider"], False), (["--provider"], True)]
)
def test_cli_trace_is_opt_in_and_json_serializable(monkeypatch, enabled, extra, provider):
    from adsb_processing.surface_enrichment.timing import batch as timing_batch

    args = ["surface", "timing", "--flight-pk", "57"] + extra + (["--trace"] if enabled else [])
    settings = SimpleNamespace(database=SimpleNamespace(dsn="unused"), graph_path="unused")
    monkeypatch.setattr("adsb_cli.settings.load_settings", lambda: settings)
    monkeypatch.setattr("adsb_processing.airport_surface.load_graph", MagicMock())
    monkeypatch.setattr("adsb_processing.db.PostgresConnection", MagicMock())

    def preview(*args, traces, keys, write, **kwargs):
        assert keys == {57} and not write
        assert kwargs["provider"] is provider
        if enabled:
            assert traces == {57: []}
            r = Estimates(EMPTY, observed(60), EMPTY)
            resolve_phase(Phase.CALIBRATE, Context(F, r, offset=3), traces[57])
        else:
            assert traces is None
        return {"total": 1}

    monkeypatch.setattr(timing_batch, "surface_batch", preview)
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["counts"] == {"total": 1}
    assert ("traces" in data) == enabled
    if enabled:
        step = data["traces"]["57"][0]
        assert step["phase"] == "calibrate" and step["after"] == observed(58).time.isoformat()
