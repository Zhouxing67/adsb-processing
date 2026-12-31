"""Pure OD label mutation, original-conflict cleanup, and revision-history rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal

from .tables import FlightRow

__all__ = [
    "ODMutation",
    "ODRevisionSource",
    "UNSET",
    "UnsetType",
    "build_od_update",
    "compute_od_mutation",
    "legacy_original",
    "legacy_unwritten",
]

type ODRevisionSource = Literal["manual", "backfill"]


class UnsetType:
    pass


UNSET: Final = UnsetType()


@dataclass(frozen=True, slots=True)
class ODMutation:
    stand: str | None
    runway: str | None
    conflict_fields: dict[str, Any]
    od_review: dict[str, Any]
    updated_at: datetime


def _copy_conflicts(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, list):
        return list(value) if value else None
    return value


def legacy_unwritten(entry: object) -> bool:
    if not isinstance(entry, Mapping):
        return False
    written = entry.get("written")
    return written is False or (written is None and entry.get("action") == "rejected")


def legacy_original(entry: Mapping[str, Any], current: str | None) -> str | None | UnsetType:
    """Distinguish a known null from a legacy record with no recoverable baseline."""
    if entry.get("written") is True:
        if "previous_value" not in entry:
            return UNSET
        value = entry["previous_value"]
        return (value.strip() or None) if isinstance(value, str) else value
    if legacy_unwritten(entry):
        return current
    return UNSET


def _build_revision_entry(
    existing: Any,
    *,
    current_value: str | None,
    source: ODRevisionSource,
    updated_at: str,
    original_conflicts: Any = None,
) -> dict[str, Any]:
    """Build or update a per-field OD revision entry while preserving the original baseline."""
    if isinstance(existing, Mapping) and "original_value" in existing:
        entry = dict(existing)
        entry["previous_value"] = current_value
        entry["source"] = source
        entry["updated_at"] = updated_at
        return entry

    copied_conflicts = _copy_conflicts(original_conflicts)
    original = legacy_original(existing, current_value) if isinstance(existing, Mapping) else UNSET
    # Preserve the mutation fallback for unrecognized legacy shapes.
    entry = {
        "original_value": current_value if isinstance(original, UnsetType) else original,
        "previous_value": current_value,
        "source": source,
        "updated_at": updated_at,
    }
    if copied_conflicts is not None:
        entry["original_conflicts"] = copied_conflicts
    if isinstance(existing, Mapping) and existing:
        entry["legacy"] = dict(existing)
    return entry


def compute_od_mutation(
    *,
    current_stand: str | None,
    current_runway: str | None,
    current_conflicts: Mapping[str, Any] | None,
    current_od_review: Mapping[str, Any] | None,
    stand: str | None | UnsetType = UNSET,
    runway: str | None | UnsetType = UNSET,
    source: ODRevisionSource,
    now: datetime,
) -> ODMutation | None:
    """Compute updated OD fields, conflict cleanup, and revision records if anything changed."""
    now_ts = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    now_iso = now_ts.isoformat()

    next_stand = current_stand
    next_runway = current_runway
    conflicts = dict(current_conflicts or {})
    history = dict(current_od_review or {})
    changed = False

    if not isinstance(stand, UnsetType):
        has_stand_conflict = "stand" in conflicts
        if stand != current_stand or (source == "manual" and has_stand_conflict):
            stand_conflict = conflicts.pop("stand", None)
            history["stand"] = _build_revision_entry(
                history.get("stand"),
                current_value=current_stand,
                source=source,
                updated_at=now_iso,
                original_conflicts=stand_conflict,
            )
            next_stand = stand
            changed = True

    if not isinstance(runway, UnsetType):
        has_runway_conflict = "runway" in conflicts
        if runway != current_runway or (source == "manual" and has_runway_conflict):
            runway_conflict = conflicts.pop("runway", None)
            history["runway"] = _build_revision_entry(
                history.get("runway"),
                current_value=current_runway,
                source=source,
                updated_at=now_iso,
                original_conflicts=runway_conflict,
            )
            next_runway = runway
            changed = True

    if not changed:
        return None

    return ODMutation(
        stand=next_stand,
        runway=next_runway,
        conflict_fields=conflicts,
        od_review=history,
        updated_at=now_ts,
    )


def build_od_update(
    flight: FlightRow,
    *,
    stand: str | None | UnsetType = UNSET,
    runway: str | None | UnsetType = UNSET,
    source: ODRevisionSource,
    now: datetime,
) -> dict[str, Any] | None:
    """Build a primary-key update from a locked flight without dirtying the ORM instance."""
    mutation = compute_od_mutation(
        current_stand=flight.stand,
        current_runway=flight.runway,
        current_conflicts=flight.conflict_fields,
        current_od_review=flight.od_review,
        stand=stand,
        runway=runway,
        source=source,
        now=now,
    )
    if mutation is None:
        return None
    values: dict[str, Any] = {
        "flight_pk": flight.flight_pk,
        "od_review": mutation.od_review,
        "updated_at": mutation.updated_at,
    }
    if mutation.conflict_fields != flight.conflict_fields:
        values["conflict_fields"] = mutation.conflict_fields
    if not isinstance(stand, UnsetType):
        values["stand"] = mutation.stand
    if not isinstance(runway, UnsetType):
        values["runway"] = mutation.runway
    return values
