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
    "runway_conflict_column",
    "stand_conflict_column",
]

type ODRevisionSource = Literal["manual", "backfill"]


class UnsetType:
    pass


UNSET: Final = UnsetType()


@dataclass(frozen=True, slots=True)
class ODMutation:
    stand: str | None
    stand_count: int
    stand_updated_at: datetime | None
    org_runway: str | None
    dst_runway: str | None
    conflict_fields: dict[str, Any]
    od_review: dict[str, Any]
    updated_at: datetime


def stand_conflict_column(movement: str) -> str:
    return "dep_stand_position" if movement == "departure" else "arr_stand_position"


def runway_conflict_column(movement: str) -> str:
    return "org_runway" if movement == "departure" else "dst_runway"


def _format_optional_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    ts = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return ts.isoformat()


def _copy_conflicts(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, list):
        return list(value) if value else None
    return value


def _normalize_legacy_original(value: Any) -> Any:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return value


def _build_revision_entry(
    existing: Any,
    *,
    field: Literal["stand", "runway"],
    current_value: str | None,
    source: ODRevisionSource,
    updated_at: str,
    original_conflicts: Any = None,
    stand_count: int | None = None,
    stand_updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build or update a per-field OD revision entry while preserving the original baseline."""
    if isinstance(existing, Mapping) and "original_value" in existing:
        entry = dict(existing)
        entry["previous_value"] = current_value
        entry["source"] = source
        entry["updated_at"] = updated_at
        return entry

    copied_conflicts = _copy_conflicts(original_conflicts)
    if (
        isinstance(existing, Mapping)
        and existing.get("written") is True
        and "previous_value" in existing
    ):
        original_value = _normalize_legacy_original(existing["previous_value"])
        entry = {
            "original_value": original_value,
            "previous_value": current_value,
            "source": source,
            "updated_at": updated_at,
        }
        if copied_conflicts is not None:
            entry["original_conflicts"] = copied_conflicts
        if field == "stand":
            if "previous_stand_count" in existing:
                entry["original_stand_count"] = existing["previous_stand_count"]
            elif stand_count is not None:
                entry["original_stand_count"] = stand_count
            if "previous_stand_updated_at" in existing:
                entry["original_stand_updated_at"] = existing["previous_stand_updated_at"]
            else:
                entry["original_stand_updated_at"] = _format_optional_timestamp(stand_updated_at)
        entry["legacy"] = dict(existing)
        return entry

    entry = {
        "original_value": current_value,
        "previous_value": current_value,
        "source": source,
        "updated_at": updated_at,
    }
    if copied_conflicts is not None:
        entry["original_conflicts"] = copied_conflicts
    if field == "stand" and (
        copied_conflicts is not None
        or (stand_count is not None and stand_count > 1)
        or stand_updated_at is not None
    ):
        entry["original_stand_count"] = stand_count
        entry["original_stand_updated_at"] = _format_optional_timestamp(stand_updated_at)
    if isinstance(existing, Mapping) and existing:
        entry["legacy"] = dict(existing)
    return entry


def compute_od_mutation(
    *,
    movement: str,
    current_stand: str | None,
    current_stand_count: int,
    current_stand_updated_at: datetime | None,
    current_org_runway: str | None,
    current_dst_runway: str | None,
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
    departure = movement == "departure"

    next_stand = current_stand
    next_stand_count = current_stand_count
    next_stand_updated_at = current_stand_updated_at
    next_org_runway = current_org_runway
    next_dst_runway = current_dst_runway
    conflicts = dict(current_conflicts or {})
    history = dict(current_od_review or {})
    changed = False

    if not isinstance(stand, UnsetType):
        stand_col = stand_conflict_column(movement)
        expected_stand_count = 0 if stand is None else 1
        has_stand_conflict = (
            stand_col in conflicts or current_stand_count != expected_stand_count
        )
        if stand != current_stand or (source == "manual" and has_stand_conflict):
            stand_conflict = conflicts.pop(stand_col, None)
            history["stand"] = _build_revision_entry(
                history.get("stand"),
                field="stand",
                current_value=current_stand,
                source=source,
                updated_at=now_iso,
                original_conflicts=stand_conflict,
                stand_count=current_stand_count,
                stand_updated_at=current_stand_updated_at,
            )
            next_stand = stand
            next_stand_count = expected_stand_count
            next_stand_updated_at = now_ts
            changed = True

    if not isinstance(runway, UnsetType):
        current_runway = current_org_runway if departure else current_dst_runway
        runway_col = runway_conflict_column(movement)
        has_runway_conflict = runway_col in conflicts
        if runway != current_runway or (source == "manual" and has_runway_conflict):
            runway_conflict = conflicts.pop(runway_col, None)
            history["runway"] = _build_revision_entry(
                history.get("runway"),
                field="runway",
                current_value=current_runway,
                source=source,
                updated_at=now_iso,
                original_conflicts=runway_conflict,
            )
            if departure:
                next_org_runway = runway
            else:
                next_dst_runway = runway
            changed = True

    if not changed:
        return None

    return ODMutation(
        stand=next_stand,
        stand_count=next_stand_count,
        stand_updated_at=next_stand_updated_at,
        org_runway=next_org_runway,
        dst_runway=next_dst_runway,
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
        movement=flight.movement,
        current_stand=flight.stand,
        current_stand_count=flight.stand_count,
        current_stand_updated_at=flight.stand_updated_at,
        current_org_runway=flight.org_runway,
        current_dst_runway=flight.dst_runway,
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
        values.update(
            stand=mutation.stand,
            stand_count=mutation.stand_count,
            stand_updated_at=mutation.stand_updated_at,
        )
    if not isinstance(runway, UnsetType):
        if flight.movement == "departure":
            values["org_runway"] = mutation.org_runway
        else:
            values["dst_runway"] = mutation.dst_runway
    return values
