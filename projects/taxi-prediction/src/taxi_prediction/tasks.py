"""Task definitions independent of training and evaluation policy."""

from pathlib import Path

from .contracts import TaskData
from .data import ATTRIBUTES, QUALITY, read_arrivals

_TARGETS = {
    "aldt": "prediction_at",
    "aibt": "target_end_at",
    "taxi_in_s": "target_s",
    "aldt_source": "start_source",
    "aibt_source": "end_source",
    "aldt_confidence": "start_confidence",
    "aibt_confidence": "end_confidence",
}


def load_taxi_in(path: str | Path) -> TaskData:
    """Keep every arrival, including missing, suppressed and estimated labels."""
    metadata, arrivals, events = read_arrivals(path, list(_TARGETS))
    targets = arrivals[[*_TARGETS, *QUALITY]].rename(columns=_TARGETS)
    # Label availability is unknown until the experiment declares a policy.
    return TaskData("taxi_in_at_aldt", metadata, arrivals[ATTRIBUTES], targets, events)
