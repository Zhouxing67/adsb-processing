"""Standard snapshot counters shared by publishers and readers."""

import pyarrow as pa

from .schema import ARRIVAL_EVENTS, DEPARTURE_EVENTS


def quality_summary(flights: pa.Table, events: pa.Table) -> dict[str, int]:
    counts = {
        f"{field}_present": len(flights) - flights[field].null_count
        for field in ("taxi_in_s", "taxi_out_s", "stand", "runway", "sample_tier")
    }
    for row in flights["movement"].value_counts().to_pylist():
        counts[f"{row['values']}_count"] = row["counts"]
    for field in ("timing_source_matches", "timing_graph_matches"):
        counts[field + "_false"] = sum(
            row["counts"]
            for row in flights[field].value_counts().to_pylist()
            if row["values"] is False
        )
        counts[field + "_unknown"] = flights[field].null_count
    for event in ARRIVAL_EVENTS + DEPARTURE_EVENTS:
        field = f"{event}_source"
        for row in flights[field].value_counts().to_pylist():
            if row["values"] is not None:
                counts[f"{field}.{row['values']}"] = row["counts"]
    counts["events_without_evidence"] = sum(
        row["counts"]
        for row in events["evidence_present"].value_counts().to_pylist()
        if row["values"] is False
    )
    return counts
