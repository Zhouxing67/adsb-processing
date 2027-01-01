"""Describe label provenance and discrepancies without selecting samples."""

import pandas as pd

from .contracts import TaskData
from .sampling import AllAvailableSampler, Populations


def audit_populations(populations: Populations) -> dict[str, object]:
    assignments = populations.assignments
    candidates = populations.training
    decisions = AllAvailableSampler().select(candidates).table
    return {
        "timezone": populations.timezone,
        "cutoff_utc": candidates.cutoff_at.isoformat(),
        "label_availability": "aibt_proxy",
        "sampler": "all_available",
        "period_counts": assignments["split"].value_counts().to_dict(),
        "excluded": assignments.loc[~assignments["eligible"], "reason"].value_counts().to_dict(),
        "training_candidates": len(candidates.flight_keys),
        "selected": int(decisions["selected"].sum()),
        "weight_sum": float(decisions["weight"].sum()),
        "validation": len(populations.evaluation("validation")),
        "test": len(populations.evaluation("test")),
    }


def duration_mismatches(targets: pd.DataFrame) -> pd.Index:
    elapsed = (targets["target_end_at"] - targets["prediction_at"]).dt.total_seconds()
    seconds = targets["target_s"]
    return targets.index[seconds.notna() & seconds.ne(elapsed)]


def audit_taxi_in(task: TaskData) -> dict[str, object]:
    metadata = task.metadata
    targets = task.targets
    flights = task.flights
    events = task.evidence
    start = targets["prediction_at"]
    end = targets["target_end_at"]
    seconds = targets["target_s"]
    # Published durations may be deliberately withheld. Never infer missing labels.
    elapsed = (end - start).dt.total_seconds()
    mismatch = duration_mismatches(targets)
    local = start.dt.tz_convert(metadata["airport"]["timezone"])
    pairs = targets.groupby(["start_source", "end_source"], dropna=False).size()
    return {
        "dataset_id": task.dataset_id,
        "schema_version": metadata["schema_version"],
        "airport": metadata["airport"],
        "tables": metadata["tables"],
        "warnings": metadata["warnings"],
        "task": task.task_name,
        "arrivals": len(targets),
        "endpoint_events": len(events),
        "without_evidence": int((~events["evidence_present"]).sum()),
        "missing_prediction_at": int(start.isna().sum()),
        "missing_target_end_at": int(end.isna().sum()),
        "missing_target_s": int(seconds.isna().sum()),
        "missing_target_with_endpoints": int((seconds.isna() & elapsed.notna()).sum()),
        "duration_mismatches": len(mismatch),
        "mismatch_examples": mismatch[:10].tolist(),
        "original_od": {
            field: {
                "unknown": int((~flights[field + "_known"]).sum()),
                "known_empty": int((flights[field + "_known"] & flights[field].isna()).sum()),
            }
            for field in ("original_runway", "original_stand")
        },
        "local_prediction_months": local.dt.strftime("%Y-%m").value_counts().sort_index().to_dict(),
        "source_pairs": [
            {
                "aldt": None if pd.isna(first) else first,
                "aibt": None if pd.isna(last) else last,
                "count": int(count),
            }
            for first, last, count in pairs.reset_index().itertuples(index=False, name=None)
        ],
    }
