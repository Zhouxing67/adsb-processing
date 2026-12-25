"""Translate project timing evidence to the replaceable prediction backend."""

from collections.abc import Mapping

from flight.timing.models import GroundPoint, TimeFlight
from flight.timing.resolution import Estimates
from flight.timing.runway import RunwayTimePoint
from flight.turnaround import XY
from pek_legacy.timing import ShortTimes, terminal

__all__ = ["ShortTimes", "Training", "terminal"]


class Training:
    """One batch, keyed by flight_pk. Predictions update the supplied estimates in place."""

    def __init__(self, anchors: Mapping[str, XY]) -> None:
        from pek_legacy.timing.batch import Training as Backend

        self._backend = Backend(anchors)

    def collect(
        self,
        flight: TimeFlight,
        estimates: Estimates,
        ground: list[GroundPoint],
        track: list[RunwayTimePoint],
        height: float | None,
        *,
        runway_length: float | None = None,
        half_width: float | None = None,
    ) -> None:
        if (runway_length is None) != (half_width is None):
            raise ValueError("runway length and half width must be supplied together")
        runway = None
        if runway_length is not None and half_width is not None:
            runway = (runway_length, half_width)
        self._backend.collect(flight, estimates, ground, track, height, runway=runway)

    def apply(self, results: dict[int, Estimates], *, provider: bool = False) -> None:
        self._backend.apply(results, provider=provider)
