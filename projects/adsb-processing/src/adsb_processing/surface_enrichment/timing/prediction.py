"""Translate project timing evidence to the replaceable prediction backend."""

from collections.abc import Mapping
from datetime import UTC, datetime
from math import isfinite

from adsb_processing.flight.timing.models import (
    BlockPrediction,
    EventEstimate,
    GroundPoint,
    OccupancyQuantiles,
    RunwayTimePoint,
    TimeFlight,
    TimingPrediction,
    TimingRow,
)
from adsb_processing.flight.timing.resolution import Estimates
from adsb_processing.flight.timing.resolution import classify as classify_row
from adsb_processing.flight.turnaround import XY
from adsb_processing.pek_legacy.timing import ShortTimes, terminal
from adsb_processing.pek_legacy.timing.chronology import validate_times as validate_times
from adsb_processing.pek_legacy.timing.proxies import (
    ProjectedAnchors,
    overlapping_blocks,
    preferred_evidence,
    terminal_observation,
)
from adsb_processing.pek_legacy.timing.roll import roll_evidence as roll_evidence

__all__ = [
    "ProjectedAnchors",
    "ShortTimes",
    "Training",
    "overlapping_blocks",
    "terminal",
    "terminal_observation",
    "classify",
]


def classify(
    f: TimeFlight, r: Estimates, peer: int | None = None, pair_issue: str | None = None
) -> TimingRow:
    return classify_row(f, r, peer, pair_issue, preferred=preferred_evidence(f.event, r))


def _finite(value: float | None) -> float | None:
    return value if value is not None and isfinite(value) else None


class Training:
    """One batch, with read-only evidence and predictions keyed by flight_pk."""

    def __init__(self, anchors: Mapping[str, XY]) -> None:
        from adsb_processing.pek_legacy.timing.batch import Training as Backend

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

    def review_blocks(
        self, results: Mapping[int, Estimates], peers: Mapping[int, int]
    ) -> dict[int, EventEstimate]:
        return self._backend.review_blocks(results, peers)

    def calibrate_edges(self) -> dict[int, float]:
        return {
            pk: offset for pk, offset in self._backend.calibrate_edges().items() if isfinite(offset)
        }

    def predict_batch(
        self, results: Mapping[int, Estimates], *, peers: Mapping[int, int] | None = None
    ) -> dict[int, TimingPrediction]:
        predictions = {}
        for row in self._backend.predict_batch(results, peers or {}):
            quantiles = None
            if isfinite(row.p10) and isfinite(row.p50) and isfinite(row.p90):
                quantiles = OccupancyQuantiles(row.p10, row.p50, row.p90)
            block = None
            if isfinite(row.total):
                block = BlockPrediction(row.method, row.total, _finite(row.end_elapsed))
            predictions[row.pk] = TimingPrediction(
                wheel_shift_s=_finite(row.shift),
                occupancy_baseline_s=_finite(row.baseline),
                occupancy_quantiles=quantiles,
                provider_correction_s=_finite(row.correction),
                block=block,
                block_withdrawn=row.withdrawn,
                block_prior=datetime.fromtimestamp(row.prior_epoch, UTC)
                if isfinite(row.prior_epoch)
                else None,
            )
        return predictions
