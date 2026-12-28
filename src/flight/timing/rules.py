"""Ordered event decisions. Each phase reads only evidence available at that point."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from .models import EventEstimate, missing
from .pipeline import Context, EventPipeline, Phase, Rejected, RuleTrace, estimate, fallback, refine
from .resolution import backcast_wheel, calibrate_edge, model_time, quantile_edge
from .runway_edge import estimate_edge
from .wheel import estimate_wheel


def physical_wheel(c: Context) -> EventEstimate:
    obs = c.observations
    assert obs is not None
    if obs.length is None:
        return missing("no_axis")
    e = c.flight.event
    return estimate_wheel(
        obs.track,
        movement=e.movement,
        event_hint=e.time,
        runway_length_m=obs.length,
        field_elevation_m=obs.elevation,
    )


def geometric_crossing(c: Context) -> EventEstimate:
    obs = c.observations
    assert obs is not None
    if obs.length is None or obs.half_width is None:
        return missing("no_axis")
    e = c.flight.event
    return estimate_edge(
        obs.track,
        movement=e.movement,
        event_hint=e.time,
        runway_length_m=obs.length,
        half_width_m=obs.half_width,
    )


def terminal_observation(c: Context) -> EventEstimate:
    assert c.observations is not None
    return c.observations.terminal


def short_extrapolation(c: Context) -> EventEstimate | None:
    proxy = c.result.proxy
    if proxy is None:
        return None
    assert c.short is not None
    value = c.short.predict(proxy)
    c.result.proxy = None
    return value or missing("unsupported_proxy_bin")


def calibrated_crossing(c: Context) -> EventEstimate | Rejected | None:
    if c.offset is None:
        return None
    edge = c.result.edge
    updated = calibrate_edge(edge, c.offset, arrival=c.arrival)
    return Rejected("invalid_bracket") if updated is edge else updated


def sparse_wheel(c: Context) -> EventEstimate | None:
    assert c.prediction is not None and c.flight.event.time is not None
    shift = c.prediction.wheel_shift_s
    if shift is None:
        return None
    time = c.flight.event.time.astimezone(UTC) + timedelta(seconds=shift)
    return model_time(time, "sparse_fix_model", c.result.wheel)


def model_backcast(c: Context) -> EventEstimate | Rejected | None:
    assert c.prediction is not None
    seconds = c.prediction.occupancy_baseline_s
    if seconds is None or not c.result.edge.time:
        return None
    if c.provider and c.flight.event.time:
        corrected = model_provider(c).time
        assert corrected is not None
        if prefer_provider(c, corrected):
            return Rejected("prefer_provider")
    return backcast_wheel(c.result, seconds, arrival=c.arrival)


def provider_disabled(c: Context) -> str | None:
    if not c.provider:
        return "provider_disabled"
    return None if c.flight.event.time else "no_hint"


def model_provider(c: Context) -> EventEstimate:
    assert c.prediction is not None and c.flight.event.time is not None
    hint = c.flight.event.time.astimezone(UTC)
    correction = c.prediction.provider_correction_s
    if correction:
        return model_time(
            hint + timedelta(seconds=correction), "provider_calibrated", c.result.wheel
        )
    return replace(
        c.result.wheel, time=hint, method="provider_only", source="reported", confidence="low"
    )


def missing_wheel(c: Context) -> str | None:
    return None if c.result.wheel.time else "missing_wheel"


def runway_quantile(c: Context) -> EventEstimate | None:
    assert c.prediction is not None
    q = c.prediction.occupancy_quantiles
    return quantile_edge(c.result, q, arrival=c.arrival) if q else None


def block_risk(c: Context) -> str | None:
    for reason in (
        "time_inconsistent",
        "turnaround_time_conflict",
        "runway_time_conflict",
        "turnaround_model_conflict",
    ):
        if reason in c.result.block.reasons:
            return reason
    return None


def taxi_model(c: Context) -> EventEstimate | Rejected | None:
    assert c.prediction is not None and c.flight.event.time is not None
    block = c.prediction.block
    if block is None:
        if c.prediction.block_withdrawn:
            return missing("turnaround_model_conflict")
        return None
    limit = 5400 if block.method.startswith("taxi_remaining") and not c.arrival else 3600
    if (
        block.method not in ("duration_model", "censored_by_track")
        and not 100 <= block.duration_s <= limit
    ):
        return Rejected("duration_out_of_range")
    total = block.duration_s if block.method == "censored_by_track" else round(block.duration_s)
    method = block.method
    if (
        block.end_elapsed_s is not None
        and block.end_elapsed_s > total
        and "position_jump" not in c.result.block.reasons
    ):
        if method != "duration_model":
            return Rejected("before_track_end")
        total = block.end_elapsed_s
        method = "censored_by_track"
    sign = 1 if c.arrival else -1
    candidate = c.flight.event.time.astimezone(UTC) + timedelta(seconds=sign * total)
    for time in (c.result.wheel.time, c.result.edge.time):
        if time and (candidate - time).total_seconds() * sign <= 0:
            return Rejected("event_order")
    return model_time(candidate, method, c.result.block)


def occupancy(c: Context) -> float | None:
    assert c.priors is not None
    if not c.runway:
        return None
    return c.priors.lookup("occupancy", (c.flight.event.movement, c.runway, ""))


def prefer_provider(c: Context, corrected: datetime) -> bool:
    # resolve.py:46 uses the raw timestamp for minute alignment, corrected time for duration.
    hint, edge = c.flight.event.time, c.result.edge.time
    if not hint or not edge or hint.timestamp() % 60 == 0:
        return False
    gap = (edge - corrected).total_seconds() * (1 if c.arrival else -1)
    return 23 <= gap <= 97 if c.arrival else 40 <= gap <= 215


def historical_backcast(c: Context) -> EventEstimate | Rejected | None:
    edge = c.result.edge.time
    if edge is None:
        return None
    run = occupancy(c)
    if run is None:
        return None
    if c.provider and c.flight.event.time:
        corrected = historical_provider(c).time
        assert corrected is not None
        if prefer_provider(c, corrected):
            return Rejected("prefer_provider")
    return backcast_wheel(c.result, run, arrival=c.arrival)


def historical_provider(c: Context) -> EventEstimate:
    e = c.flight.event
    assert c.priors is not None and e.time is not None
    if c.runway:
        delta = c.priors.lookup("clock", (e.movement, c.runway, c.flight.month))
        if delta is not None:
            time = e.time + timedelta(seconds=round(delta))
            return model_time(time, "provider_calibrated", c.result.wheel)
    return EventEstimate(
        e.time, "provider_only", "reported", "low", None, None, c.result.wheel.reasons
    )


def runway_median(c: Context) -> EventEstimate | Rejected | None:
    run = occupancy(c)
    if run is None:
        return None
    assert c.result.wheel.time is not None
    return c.result.limits.estimate(c.result.wheel.time, c.arrival, run, c.result.edge)


def historical_taxi_median(c: Context) -> EventEstimate | Rejected | None:
    assert c.priors is not None
    e, r = c.flight.event, c.result
    if not c.runway or not e.stand or not r.wheel.time or not r.edge.time:
        return None
    taxi = c.priors.lookup("taxi", (e.movement, c.runway, e.stand))
    if taxi is None:
        return None
    sign = 1 if c.arrival else -1
    candidate = r.wheel.time + timedelta(seconds=sign * round(taxi))
    if (candidate - r.edge.time).total_seconds() * sign < 70:
        return Rejected("short_surface_taxi")
    return model_time(candidate, "matched_taxi_median", r.block)


WHEEL = EventPipeline(
    "wheel",
    (
        estimate(physical_wheel),
        fallback(Phase.MODEL, sparse_wheel),
        fallback(Phase.MODEL, model_backcast),
        fallback(Phase.MODEL, model_provider, blocked_by=provider_disabled),
        fallback(Phase.PRIOR, historical_backcast),
        fallback(Phase.PRIOR, historical_provider, blocked_by=provider_disabled),
    ),
)
EDGE = EventPipeline(
    "edge",
    (
        estimate(geometric_crossing),
        refine(calibrated_crossing),
        fallback(Phase.MODEL, runway_quantile, blocked_by=missing_wheel),
        fallback(Phase.PRIOR, runway_median, blocked_by=missing_wheel),
    ),
)
BLOCK = EventPipeline(
    "block",
    (
        estimate(terminal_observation),
        fallback(Phase.EXTRAPOLATE, short_extrapolation),
        fallback(Phase.MODEL, taxi_model, blocked_by=block_risk),
        fallback(Phase.PRIOR, historical_taxi_median, blocked_by=block_risk),
    ),
)

PHASE_PLAN = {
    Phase.OBSERVE: (WHEEL, EDGE, BLOCK),
    Phase.EXTRAPOLATE: (BLOCK,),
    Phase.CALIBRATE: (EDGE,),
    Phase.MODEL: (WHEEL, EDGE, BLOCK),
    Phase.PRIOR: (WHEEL, EDGE, BLOCK),
}


def resolve_phase(phase: Phase, ctx: Context, trace: list[RuleTrace] | None = None) -> None:
    for pipeline in PHASE_PLAN[phase]:
        pipeline.run(phase, ctx, trace)
