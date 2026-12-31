"""Translate source headers, OD revisions and timing summaries into public rows."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from adsb_processing.flight.od_mutation import UnsetType, legacy_original, legacy_unwritten
from research_data import ARRIVAL_EVENTS, DEPARTURE_EVENTS, flight_key


def _revision_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo is not None else None


def _map_od(
    row: dict[str, Any], name: str, history: Mapping[str, Any], conflicts: Mapping[str, Any]
) -> None:
    conflict = name in conflicts
    row[f"{name}_conflict"] = conflict
    entry = history.get(name)
    if not isinstance(entry, Mapping):
        entry = {}
    original_conflict: bool | None = None
    if name not in history:
        known, original = True, row[name]
        original_conflict = conflict
    elif "original_value" in entry:
        known, original = True, entry["original_value"]
        if "original_conflicts" in entry:
            original_conflict = bool(entry["original_conflicts"])
        elif "legacy" not in entry or legacy_unwritten(entry["legacy"]):
            original_conflict = False
    else:
        baseline = legacy_original(entry, row[name])
        if isinstance(baseline, UnsetType):
            known, original = False, None
        else:
            known, original = True, baseline
            if entry.get("written") is not True:
                original_conflict = conflict
    row[f"original_{name}"] = original
    row[f"original_{name}_known"] = known
    row[f"original_{name}_conflict"] = original_conflict
    row[f"{name}_revision_source"] = entry.get("source")
    row[f"{name}_revised_at"] = _revision_time(entry.get("updated_at"))


def flight_record(row: dict[str, Any], icao: str) -> dict[str, Any]:
    """Convert a fresh SQL row dictionary in place, keeping the source JSON untouched."""
    row["airport"] = icao
    row["flight_key"] = flight_key(icao, row["movement"], row["flight_id"])
    history = row.pop("od_review") or {}
    conflicts = row.pop("conflict_fields")
    for name in ("runway", "stand"):
        _map_od(row, name, history, conflicts)

    evidence = row.pop("timing_evidence") or {}
    for name in ("reasons", "stand", "runway"):
        row[f"timing_{name}"] = evidence.get(name)
    row["includes_deleted_fast"] = evidence.get("includes_deleted_fast")
    for event in ARRIVAL_EVENTS + DEPARTURE_EVENTS:
        details = evidence.get(event) or {}
        row[f"{event}_source"] = details.get("source")
        row[f"{event}_confidence"] = details.get("confidence")
    return row
