"""Elapsed wall time between consecutive checkpoints; CLI reports go to stderr."""

import logging
from time import perf_counter

_logger = logging.getLogger(__name__)


def enable_timings() -> None:
    logging.basicConfig(format="%(message)s")
    _logger.setLevel(logging.INFO)
    logging.getLogger("adsb_processing.flight.turnaround.refresh").setLevel(logging.INFO)


class StageTimer:
    def __init__(self, stage: str) -> None:
        self.stage = stage
        self.last = perf_counter()

    def mark(self, operation: str) -> None:
        now = perf_counter()
        _logger.info("%s.%s %.3fs", self.stage, operation, now - self.last)
        self.last = now
