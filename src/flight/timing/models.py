"""Project-owned inputs and interfaces for retrospective timing algorithms."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from flight.turnaround.pairing import XY, Event

from .runway import EventEstimate


@dataclass(frozen=True, slots=True)
class TimeFlight:
    event: Event
    month: str
    runway: str | None
    runway_conflict: bool
    updated_at: datetime | None = None
    number: str = ""
    aircraft: str = ""
    route: str = ""
    scheduled: datetime | None = None


type Bin = tuple[str, int, int]


@dataclass(frozen=True, slots=True)
class GroundPoint:
    time: datetime
    xy: XY
    kmh: float


@dataclass(frozen=True, slots=True)
class Proxy:
    key: Bin
    time: datetime
    elapsed: float


def missing(reason: str) -> EventEstimate:
    return EventEstimate(None, "missing", "missing", None, None, None, (reason,))


class ProxyPredictor(Protocol):
    def predict(self, p: Proxy) -> EventEstimate | None: ...
