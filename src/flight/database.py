"""Composed flight persistence repositories (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select, tuple_, update
from sqlalchemy.orm import Session, load_only

from db import ConnectionProvider, PostgresConnection
from db.connection import TransactionConnection

from .catalogue import CataloguePageRow, FlightCatalogueRepository
from .keys import database_flight_key, parse_flight_key, split_flight_keys
from .match_issues import MatchIssueRepository
from .match_results import FlightMatchResultRepository
from .observations import FlightObservationRepository, ObservationDetail
from .od_mutation import (
    UNSET,
    ODMutation,
    ODRevisionSource,
    UnsetType,
    build_od_update,
    compute_od_mutation,
)
from .surface_builds import mark_surface_stale
from .tables import FlightRow

__all__ = [
    "DatabaseConfig",
    "FlightDatabase",
    "ODMutation",
    "ODRevisionSource",
    "StandRepository",
    "UNSET",
    "build_od_update",
    "compute_od_mutation",
    "database_flight_key",
    "flight_source_name",
    "parse_flight_key",
    "split_flight_keys",
    "write_od_updates",
]


class DatabaseConfig(Protocol):
    dsn: str


def flight_source_name(movement: str) -> str:
    return f"public.flights:{movement}"


type ODUpdate = tuple[FlightRow, dict[str, Any]]


def write_od_updates(session: Session, changes: list[ODUpdate]) -> None:
    """Invalidate shared inputs even when a backfill preserves the physical match."""
    if not changes:
        return
    airports = {
        row.dst_name if row.movement == "arrival" else row.org_name for row, _ in changes
    }
    # Group identical SET columns for executemany.
    session.execute(update(FlightRow), sorted((values for _, values in changes), key=tuple))
    for airport in sorted(a for a in airports if a):
        mark_surface_stale(session, airport=airport, reason="od_updated")


class StandRepository:
    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def _update_od_batch(
        self,
        pairs: Sequence[tuple[str, str]],
        *,
        stand: str | None | UnsetType = UNSET,
        runway: str | None | UnsetType = UNSET,
        source: ODRevisionSource = "manual",
        error_message: str,
        graph_id: str | None,
    ) -> list[tuple[str, str]]:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return []
        if not isinstance(runway, UnsetType):
            for movement, _flight_id in deduped:
                if movement not in ("departure", "arrival"):
                    raise ValueError(f"未知进出港方向不能修改跑道: {movement}")
        now = datetime.now(UTC)
        try:
            with self._database.session(write=True) as session:
                rows = session.scalars(
                    select(FlightRow)
                    .options(load_only(
                        FlightRow.flight_pk,
                        FlightRow.movement,
                        FlightRow.flight_id,
                        FlightRow.stand,
                        FlightRow.runway,
                        FlightRow.dst_name,
                        FlightRow.org_name,
                        FlightRow.conflict_fields,
                        FlightRow.od_review,
                    ))
                    .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(deduped))
                    .order_by(FlightRow.flight_pk)
                    .with_for_update()
                ).all()
                if len(rows) != len(deduped):
                    raise ValueError("部分航班在数据库中没有观测记录")
                changed_pairs: list[tuple[str, str]] = []
                updates: list[ODUpdate] = []
                for row in rows:
                    values = build_od_update(
                        row, stand=stand, runway=runway, source=source, now=now
                    )
                    if values is not None:
                        changed_pairs.append((row.movement, row.flight_id))
                        updates.append((row, values))
                write_od_updates(session, updates)
                if changed_pairs:
                    FlightMatchResultRepository(TransactionConnection(session)).delete_many(
                        graph_id, changed_pairs
                    )
                return changed_pairs
        except self._database.database_error as error:
            raise RuntimeError(error_message) from error

    def update_batch(
        self, pairs: Sequence[tuple[str, str]], stand: str | None, *, graph_id: str | None
    ) -> list[tuple[str, str]]:
        return self._update_od_batch(
            pairs,
            stand=stand,
            source="manual",
            graph_id=graph_id,
            error_message="机位批量更新事务失败",
        )

    def update_runway_batch(
        self, pairs: Sequence[tuple[str, str]], runway: str | None, *, graph_id: str | None
    ) -> list[tuple[str, str]]:
        return self._update_od_batch(
            pairs,
            runway=runway,
            source="manual",
            graph_id=graph_id,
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

    def detail(
        self, flight_key: str, *, result_graph_id: str, raw: bool
    ) -> tuple[CataloguePageRow, ObservationDetail] | None:
        result = self.catalogue.detail_row(flight_key, result_graph_id)
        if result is None:
            return None
        entry, flight = result
        return entry, self.observations.detail_for_row(flight, raw=raw)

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
