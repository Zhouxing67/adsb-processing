"""Composed flight persistence repositories (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from db import ConnectionProvider, PostgresConnection

from .flight_catalogue_repository import FlightCatalogueRepository
from .flight_observation_repository import FlightObservationRepository
from .keys import database_flight_key, parse_flight_key, split_flight_keys
from .match_issue_repository import MatchIssueRepository
from .match_result_repository import FlightMatchResultRepository

__all__ = [
    "DatabaseConfig",
    "FlightDatabase",
    "StandRepository",
    "database_flight_key",
    "flight_source_name",
    "parse_flight_key",
    "split_flight_keys",
]


class DatabaseConfig(Protocol):
    dsn: str


def flight_source_name(movement: str) -> str:
    return f"public.flights:{movement}"


class StandRepository:
    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def update(self, movement: str, flight_id: str, stand: str | None) -> None:
        stand_col = "dep_stand_position" if movement == "departure" else "arr_stand_position"
        stand_count = 0 if stand is None else 1
        try:
            with self._database.connection(write=True) as connection:
                row = connection.execute(
                    """
                    UPDATE public.flights
                    SET stand = :stand,
                        stand_count = :stand_count,
                        conflict_fields = conflict_fields - CAST(:stand_col AS TEXT),
                        stand_updated_at = now(),
                        updated_at = now()
                    WHERE movement = :movement AND flight_id = :flight_id
                    RETURNING flight_pk
                    """,
                    {
                        "stand": stand,
                        "stand_count": stand_count,
                        "stand_col": stand_col,
                        "movement": movement,
                        "flight_id": flight_id,
                    },
                ).fetchone()
                if row is None:
                    raise ValueError("数据库中没有该航班的观测记录")
        except self._database.database_error as error:
            raise RuntimeError("机位更新事务失败") from error

    def update_batch(
        self, pairs: Sequence[tuple[str, str]], stand: str | None
    ) -> int:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return 0
        stand_count = 0 if stand is None else 1
        movements = [movement for movement, _ in deduped]
        flight_ids = [flight_id for _, flight_id in deduped]
        try:
            with self._database.connection(write=True) as connection:
                rows = connection.execute(
                    """
                    UPDATE public.flights AS f
                    SET stand = :stand,
                        stand_count = :stand_count,
                        conflict_fields = f.conflict_fields - CASE
                            WHEN f.movement = 'departure' THEN 'dep_stand_position'
                            ELSE 'arr_stand_position'
                        END,
                        stand_updated_at = now(),
                        updated_at = now()
                    FROM unnest(
                        CAST(:movements AS TEXT[]),
                        CAST(:flight_ids AS TEXT[])
                    ) AS target(movement, flight_id)
                    WHERE f.movement = target.movement
                      AND f.flight_id = target.flight_id
                    RETURNING f.flight_pk
                    """,
                    {
                        "stand": stand,
                        "stand_count": stand_count,
                        "movements": movements,
                        "flight_ids": flight_ids,
                    },
                ).fetchall()
                if len(rows) != len(deduped):
                    raise ValueError("部分航班在数据库中没有观测记录")
                return len(rows)
        except self._database.database_error as error:
            raise RuntimeError("机位批量更新事务失败") from error


class FlightDatabase:
    """Own one PostgreSQL connection pool and its focused repositories."""

    def __init__(self, dsn: str, *, read_only: bool = False) -> None:
        self._database = PostgresConnection(dsn, read_only=read_only)
        self.catalogue = FlightCatalogueRepository(self._database)
        self.observations = FlightObservationRepository(self._database)
        self.stands = StandRepository(self._database)
        self.issues = MatchIssueRepository(self._database)
        self.match_results = FlightMatchResultRepository(self._database)

    @property
    def postgres(self) -> PostgresConnection:
        return self._database

    def connection(self, *, write: bool = False):
        return self._database.connection(write=write)

    def close(self) -> None:
        self._database.close()

    @property
    def read_only(self) -> bool:
        return self._database.read_only

    @property
    def database_error(self) -> type[Exception]:
        return self._database.database_error


def open_flight_database(settings: DatabaseConfig, *, read_only: bool = False) -> FlightDatabase:
    return FlightDatabase(settings.dsn, read_only=read_only)
