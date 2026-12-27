"""Single-flight event rules. The batch owns training and phase boundaries."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from .models import EventEstimate, ProxyPredictor, RunwayTimePoint, TimeFlight, TimingPrediction
from .resolution import Estimates, Priors


class Phase(StrEnum):
    OBSERVE = "observe"
    EXTRAPOLATE = "extrapolate"
    CALIBRATE = "calibrate"
    MODEL = "model"
    PRIOR = "prior"
    TURNAROUND = "turnaround"


type EventName = Literal["wheel", "edge", "block"]
type Outcome = Literal["accept", "refine", "skip", "reject", "miss", "withdraw", "flag"]


@dataclass(frozen=True, slots=True)
class RuleTrace:
    flight_pk: int
    phase: Phase
    event: EventName
    rule: str
    outcome: Outcome
    reason: str | None
    before: datetime | None
    after: datetime | None
    method: str


def trace_turnaround(
    trace: list[RuleTrace], pk: int, old: EventEstimate, new: EventEstimate, issue: str | None
) -> None:
    outcome: Outcome = "flag" if issue else "skip"
    reason = issue or "no_conflict"
    if old.time is not None and new.time is None:
        outcome, reason = "withdraw", "turnaround_model_conflict"
    trace.append(
        RuleTrace(
            pk,
            Phase.TURNAROUND,
            "block",
            "reconcile_turnaround",
            outcome,
            reason,
            old.time,
            new.time,
            new.method,
        )
    )


@dataclass(slots=True)
class Observations:
    track: Sequence[RunwayTimePoint]
    length: float | None
    half_width: float | None
    elevation: float | None
    terminal: EventEstimate


@dataclass(slots=True)
class Context:
    flight: TimeFlight
    result: Estimates
    provider: bool = False
    observations: Observations | None = None
    short: ProxyPredictor | None = None
    offset: float | None = None
    prediction: TimingPrediction | None = None
    priors: Priors | None = None

    @property
    def arrival(self) -> bool:
        return self.flight.event.movement == "arrival"

    @property
    def runway(self) -> str | None:
        return None if self.flight.runway_conflict else self.flight.runway


@dataclass(frozen=True, slots=True)
class Rejected:
    reason: str


class Compute(Protocol):
    @property
    def __name__(self) -> str: ...

    def __call__(self, context: Context, /) -> EventEstimate | Rejected | None: ...


type Guard = Callable[[Context], str | None]


@dataclass(frozen=True, slots=True)
class Rule:
    phase: Phase
    mode: Literal["estimate", "refine", "fallback"]
    compute: Compute
    blocked_by: Guard | None = None


def estimate(compute: Compute) -> Rule:
    return Rule(Phase.OBSERVE, "estimate", compute)


def refine(compute: Compute) -> Rule:
    return Rule(Phase.CALIBRATE, "refine", compute)


def fallback(phase: Phase, compute: Compute, *, blocked_by: Guard | None = None) -> Rule:
    return Rule(phase, "fallback", compute, blocked_by)


@dataclass(frozen=True, slots=True)
class EventPipeline:
    event: EventName
    rules: tuple[Rule, ...]

    def run(self, phase: Phase, ctx: Context, trace: list[RuleTrace] | None = None) -> None:
        result = ctx.result
        for rule in self.rules:
            if rule.phase != phase:
                continue
            current: EventEstimate = getattr(result, self.event)
            reason = None
            outcome: Outcome = "skip"
            if result.shared:
                reason = "shared_track"
            elif phase == Phase.MODEL and (ctx.prediction is None or ctx.flight.event.time is None):
                reason = "no_model_row"
            elif rule.mode == "fallback" and current.time is not None:
                reason = "already_resolved"
            elif rule.mode == "refine" and current.time is None:
                reason = "missing_observation"
            elif rule.blocked_by and (blocked := rule.blocked_by(ctx)):
                reason = blocked
            else:
                candidate = rule.compute(ctx)
                if candidate is None:
                    outcome, reason = "miss", "no_candidate"
                elif isinstance(candidate, Rejected):
                    outcome, reason = "reject", candidate.reason
                elif candidate.time is None:
                    outcome = "miss"
                    reason = candidate.reasons[-1] if candidate.reasons else "missing"
                    if current.time is None:
                        setattr(result, self.event, candidate)
                else:
                    outcome = "refine" if rule.mode == "refine" else "accept"
                    setattr(result, self.event, candidate)
            if trace is not None:
                final: EventEstimate = getattr(result, self.event)
                trace.append(
                    RuleTrace(
                        ctx.flight.event.pk,
                        phase,
                        self.event,
                        rule.compute.__name__,
                        outcome,
                        reason,
                        current.time,
                        final.time,
                        final.method,
                    )
                )
