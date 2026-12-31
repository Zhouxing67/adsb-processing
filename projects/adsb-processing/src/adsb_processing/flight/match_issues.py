"""PostgreSQL persistence for archived flight issues (public.issues)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import ColumnElement, delete, exists, literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from adsb_processing.db import ConnectionProvider

from .keys import database_flight_key
from .tables import FlightRow, MatchIssueRow

BATCH_MUTATION_SIZE = 200


def make_issue_id(movement: str, flight_id: str) -> str:
    seed = f"{movement}\0{flight_id}".encode("utf-8")
    return f"iss-{hashlib.sha256(seed).hexdigest()[:16]}"


@dataclass(frozen=True, slots=True)
class MatchIssueEntry:
    issue_id: str
    movement: str
    flight_id: str
    reason: str | None = None
    graph_id: str | None = None
    created_at: datetime | None = None


def _row_to_entry(row: MatchIssueRow) -> MatchIssueEntry:
    return MatchIssueEntry(
        issue_id=row.issue_id,
        movement=row.movement,
        flight_id=row.flight_id,
        reason=row.reason,
        graph_id=row.graph_id,
        created_at=row.created_at,
    )


def _in_catalogue() -> ColumnElement[bool]:
    return exists(
        select(literal(1)).where(
            FlightRow.movement == MatchIssueRow.movement,
            FlightRow.flight_id == MatchIssueRow.flight_id,
            FlightRow.start_time.is_not(None),
            FlightRow.end_time.is_not(None),
        )
    )


class MatchIssueRepository:
    """Manage archived problematic flights in public.issues."""

    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def catalogue_keys(self) -> list[str]:
        stmt = select(MatchIssueRow.movement, MatchIssueRow.flight_id).where(_in_catalogue())
        with self._database.session() as session:
            return sorted(database_flight_key(m, fid) for m, fid in session.execute(stmt))

    def list_all(self, *, catalogue_only: bool = False) -> list[MatchIssueEntry]:
        stmt = select(MatchIssueRow).order_by(
            MatchIssueRow.created_at.desc(), MatchIssueRow.issue_id
        )
        if catalogue_only:
            stmt = stmt.where(_in_catalogue())
        with self._database.session() as session:
            rows = session.scalars(stmt).all()
        return [_row_to_entry(row) for row in rows]

    def add(
        self,
        items: Sequence[tuple[str, str, str | None, str | None]],
    ) -> tuple[int, int]:
        """Idempotently archive (movement, flight_id, reason, graph_id) entries.

        Returns ``(inserted_count, existing_count)``.
        """
        if not items:
            return 0, 0
        deduped = list(
            {
                (movement, flight_id): (movement, flight_id, reason, graph_id)
                for movement, flight_id, reason, graph_id in items
            }.values()
        )
        now = datetime.now(timezone.utc)
        inserted = 0
        existing = 0
        with self._database.session(write=True) as session:
            for offset in range(0, len(deduped), BATCH_MUTATION_SIZE):
                chunk = deduped[offset : offset + BATCH_MUTATION_SIZE]
                payload = [
                    {
                        "issue_id": make_issue_id(movement, flight_id),
                        "movement": movement,
                        "flight_id": flight_id,
                        "reason": (reason.strip() or None) if reason is not None else None,
                        "graph_id": graph_id,
                        "created_at": now,
                    }
                    for movement, flight_id, reason, graph_id in chunk
                ]
                stmt = (
                    pg_insert(MatchIssueRow)
                    .values(payload)
                    .on_conflict_do_nothing(index_elements=["movement", "flight_id"])
                    .returning(MatchIssueRow.issue_id)
                )
                chunk_inserted = len(session.scalars(stmt).all())
                inserted += chunk_inserted
                existing += len(chunk) - chunk_inserted
        return inserted, existing

    def remove(self, pairs: Sequence[tuple[str, str]]) -> int:
        """Remove archived flights by (movement, flight_id). Returns deleted count."""
        if not pairs:
            return 0
        deduped = list(dict.fromkeys(pairs))
        deleted = 0
        with self._database.session(write=True) as session:
            for offset in range(0, len(deduped), BATCH_MUTATION_SIZE):
                chunk = deduped[offset : offset + BATCH_MUTATION_SIZE]
                stmt = (
                    delete(MatchIssueRow)
                    .where(tuple_(MatchIssueRow.movement, MatchIssueRow.flight_id).in_(chunk))
                    .returning(MatchIssueRow.issue_id)
                )
                deleted += len(session.scalars(stmt).all())
        return deleted
