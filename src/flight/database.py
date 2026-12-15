"""Composed flight persistence repositories (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol

from sqlalchemy import select, tuple_, update

from db import ConnectionProvider, PostgresConnection

from .catalogue import FlightCatalogueRepository
from .keys import database_flight_key, parse_flight_key, split_flight_keys
from .match_issues import MatchIssueRepository
from .match_results import FlightMatchResultRepository
from .observations import FlightObservationRepository
from .tables import FlightRow

__all__ = [
    "DatabaseConfig",
    "FlightDatabase",
    "ODMutation",
    "ODRevisionSource",
    "StandRepository",
    "apply_flight_od_mutation",
    "compute_od_mutation",
    "database_flight_key",
    "flight_source_name",
    "parse_flight_key",
    "runway_conflict_column",
    "split_flight_keys",
    "stand_conflict_column",
]

type ODRevisionSource = Literal["manual", "backfill"]


class _UnsetType:
    pass


_UNSET: Final = _UnsetType()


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
        raw_original = existing["previous_value"]
        original_value = None if raw_original == "" else raw_original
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
    stand: str | None | _UnsetType = _UNSET,
    runway: str | None | _UnsetType = _UNSET,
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

    if not isinstance(stand, _UnsetType) and stand != current_stand:
        stand_conflict = conflicts.pop(stand_conflict_column(movement), None)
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
        next_stand_count = 0 if stand is None else 1
        next_stand_updated_at = now_ts
        changed = True

    if not isinstance(runway, _UnsetType):
        current_runway = current_org_runway if departure else current_dst_runway
        if runway != current_runway:
            runway_conflict = conflicts.pop(runway_conflict_column(movement), None)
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


def apply_flight_od_mutation(
    flight: FlightRow,
    *,
    stand: str | None | _UnsetType = _UNSET,
    runway: str | None | _UnsetType = _UNSET,
    source: ODRevisionSource,
    now: datetime,
) -> bool:
    """Mutate a locked FlightRow's OD labels, record revisions, and clear stale conflicts."""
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
        return False
    flight.stand = mutation.stand
    flight.stand_count = mutation.stand_count
    flight.stand_updated_at = mutation.stand_updated_at
    flight.org_runway = mutation.org_runway
    flight.dst_runway = mutation.dst_runway
    flight.conflict_fields = mutation.conflict_fields
    flight.od_review = mutation.od_review
    flight.updated_at = mutation.updated_at
    return True


class DatabaseConfig(Protocol):
    dsn: str


def flight_source_name(movement: str) -> str:
    return f"public.flights:{movement}"


class StandRepository:
    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def _update_od_batch(
        self,
        pairs: Sequence[tuple[str, str]],
        *,
        stand: str | None | _UnsetType = _UNSET,
        runway: str | None | _UnsetType = _UNSET,
        source: ODRevisionSource = "manual",
        error_message: str,
    ) -> list[tuple[str, str]]:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return []
        if not isinstance(runway, _UnsetType):
            for movement, _flight_id in deduped:
                if movement not in ("departure", "arrival"):
                    raise ValueError(f"未知进出港方向不能修改跑道: {movement}")
        now = datetime.now(UTC)
        try:
            with self._database.session(write=True) as session:
                rows = session.execute(
                    select(
                        FlightRow.flight_pk,
                        FlightRow.movement,
                        FlightRow.flight_id,
                        FlightRow.stand,
                        FlightRow.stand_count,
                        FlightRow.stand_updated_at,
                        FlightRow.org_runway,
                        FlightRow.dst_runway,
                        FlightRow.conflict_fields,
                        FlightRow.od_review,
                    )
                    .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(deduped))
                    .order_by(FlightRow.flight_pk)
                    .with_for_update()
                ).all()
                if len(rows) != len(deduped):
                    raise ValueError("部分航班在数据库中没有观测记录")
                changed_pairs: list[tuple[str, str]] = []
                updates: list[dict[str, Any]] = []
                for row in rows:
                    mutation = compute_od_mutation(
                        movement=row.movement,
                        current_stand=row.stand,
                        current_stand_count=row.stand_count,
                        current_stand_updated_at=row.stand_updated_at,
                        current_org_runway=row.org_runway,
                        current_dst_runway=row.dst_runway,
                        current_conflicts=row.conflict_fields,
                        current_od_review=row.od_review,
                        stand=stand,
                        runway=runway,
                        source=source,
                        now=now,
                    )
                    if mutation is None:
                        continue
                    changed_pairs.append((row.movement, row.flight_id))
                    updates.append(
                        {
                            "flight_pk": row.flight_pk,
                            "stand": mutation.stand,
                            "stand_count": mutation.stand_count,
                            "stand_updated_at": mutation.stand_updated_at,
                            "org_runway": mutation.org_runway,
                            "dst_runway": mutation.dst_runway,
                            "conflict_fields": mutation.conflict_fields,
                            "od_review": mutation.od_review,
                            "updated_at": mutation.updated_at,
                        }
                    )
                if not updates:
                    return []
                session.execute(update(FlightRow), updates)
                return changed_pairs
        except self._database.database_error as error:
            raise RuntimeError(error_message) from error

    def update_batch(
        self, pairs: Sequence[tuple[str, str]], stand: str | None
    ) -> list[tuple[str, str]]:
        return self._update_od_batch(
            pairs,
            stand=stand,
            source="manual",
            error_message="机位批量更新事务失败",
        )

    def update_runway_batch(
        self, pairs: Sequence[tuple[str, str]], runway: str | None
    ) -> list[tuple[str, str]]:
        return self._update_od_batch(
            pairs,
            runway=runway,
            source="manual",
            error_message="跑道批量更新事务失败",
        )


class FlightDatabase:
    """Own one PostgreSQL connection pool and its focused repositories."""

    def __init__(self, dsn: str) -> None:
        self._database = PostgresConnection(dsn)
        self.catalogue = FlightCatalogueRepository(self._database)
        self.observations = FlightObservationRepository(self._database)
        self.stands = StandRepository(self._database)
        self.issues = MatchIssueRepository(self._database)
        self.match_results = FlightMatchResultRepository(self._database)

    @property
    def postgres(self) -> PostgresConnection:
        return self._database

    def close(self) -> None:
        self._database.close()

    @property
    def database_error(self) -> type[Exception]:
        return self._database.database_error


def open_flight_database(settings: DatabaseConfig) -> FlightDatabase:
    return FlightDatabase(settings.dsn)
