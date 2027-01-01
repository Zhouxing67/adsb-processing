"""Read only the public snapshot fields used by the arrival task."""

from pathlib import Path

import pandas as pd
from research_data import Manifest, open_dataset

ATTRIBUTES = [
    "source_month",
    "flight_number",
    "aircraft_type",
    "original_runway",
    "original_runway_known",
    "original_runway_conflict",
    "original_stand",
    "original_stand_known",
    "original_stand_conflict",
]
QUALITY = [
    "sample_tier",
    "block_source_tier",
    "uses_post_hoc_track",
    "uses_paired_turnaround",
    "timing_graph_matches",
    "timing_source_matches",
    "timing_computed_at",
    "timing_reasons",
]
EVENT_COLUMNS = [
    "flight_key",
    "event",
    "event_at",
    "evidence_present",
    "source",
    "method",
    "confidence",
    "lower_at",
    "upper_at",
    "reasons",
]


def read_arrivals(
    path: str | Path, target_columns: list[str]
) -> tuple[Manifest, pd.DataFrame, pd.DataFrame]:
    dataset = open_dataset(path)
    dataset.validate()
    columns = ["flight_key", "movement", *ATTRIBUTES, *target_columns, *QUALITY]
    flights = dataset.flights(columns=columns).to_pandas()
    arrivals = flights.loc[flights["movement"] == "arrival"].set_index(
        "flight_key", verify_integrity=True
    )
    events = dataset.evidence().timing_events(columns=EVENT_COLUMNS).to_pandas()
    events = events.loc[events["event"].isin(["aldt", "aibt"])].copy()
    # Nested arrays would otherwise remain mutable even in a deep DataFrame copy.
    events["reasons"] = events["reasons"].map(tuple, na_action="ignore")
    arrivals["timing_reasons"] = arrivals["timing_reasons"].map(tuple, na_action="ignore")
    return dataset.metadata, arrivals, events.set_index(["flight_key", "event"])
