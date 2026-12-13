"""Composed flight persistence repositories (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import Text, case, cast, func, select, tuple_, update

from db import ConnectionProvider, PostgresConnection

from .catalogue import FlightCatalogueRepository
from .keys import database_flight_key, parse_flight_key, split_flight_keys
from .match_issues import MatchIssueRepository
from .match_results import FlightMatchResultRepository
from .observations import FlightObservationRepository
from .od_review import ODReviewRepository
from .tables import FlightRow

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

    def update_batch(
        self, pairs: Sequence[tuple[str, str]], stand: str | None
    ) -> int:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return 0
        stand_count = 0 if stand is None else 1
        stand_col_expr = case(
            (FlightRow.movement == "departure", "dep_stand_position"),
            else_="arr_stand_position",
        )
        try:
            with self._database.session(write=True) as session:
                updated_pks = session.scalars(
                    update(FlightRow)
                    .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(deduped))
                    .values(
                        od_review=FlightRow.od_review.op("-")(cast("stand", Text)),
                        stand=stand,
                        stand_count=stand_count,
                        conflict_fields=FlightRow.conflict_fields.op("-")(stand_col_expr),
                        stand_updated_at=func.now(),
                        updated_at=func.now(),
                    )
                    .returning(FlightRow.flight_pk)
                ).all()
                if len(updated_pks) != len(deduped):
                    raise ValueError("部分航班在数据库中没有观测记录")
                return len(updated_pks)
        except self._database.database_error as error:
            raise RuntimeError("机位批量更新事务失败") from error

    def update_runway_batch(
        self, pairs: Sequence[tuple[str, str]], runway: str | None
    ) -> list[tuple[str, str]]:
        deduped = list(dict.fromkeys(pairs))
        if not deduped:
            return []
        for movement, _flight_id in deduped:
            if movement not in ("departure", "arrival"):
                raise ValueError(f"未知进出港方向不能修改跑道: {movement}")
        runway_col_expr = case(
            (FlightRow.movement == "departure", "org_runway"),
            else_="dst_runway",
        )
        try:
            with self._database.session(write=True) as session:
                rows = session.execute(
                    select(
                        FlightRow.flight_pk,
                        FlightRow.movement,
                        FlightRow.flight_id,
                        FlightRow.org_runway,
                        FlightRow.dst_runway,
                    )
                    .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(deduped))
                    .order_by(FlightRow.flight_pk)
                    .with_for_update()
                ).all()
                if len(rows) != len(deduped):
                    raise ValueError("部分航班在数据库中没有观测记录")
                changed_pairs = [
                    (row.movement, row.flight_id)
                    for row in rows
                    if (row.org_runway if row.movement == "departure" else row.dst_runway) != runway
                ]
                if not changed_pairs:
                    return []
                session.execute(
                    update(FlightRow)
                    .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(changed_pairs))
                    .values(
                        od_review=FlightRow.od_review.op("-")(cast("runway", Text)),
                        org_runway=case(
                            (FlightRow.movement == "departure", runway),
                            else_=FlightRow.org_runway,
                        ),
                        dst_runway=case(
                            (FlightRow.movement == "arrival", runway),
                            else_=FlightRow.dst_runway,
                        ),
                        conflict_fields=FlightRow.conflict_fields.op("-")(runway_col_expr),
                        updated_at=func.now(),
                    )
                )
                return changed_pairs
        except self._database.database_error as error:
            raise RuntimeError("跑道批量更新事务失败") from error


class FlightDatabase:
    """Own one PostgreSQL connection pool and its focused repositories."""

    def __init__(self, dsn: str) -> None:
        self._database = PostgresConnection(dsn)
        self.catalogue = FlightCatalogueRepository(self._database)
        self.observations = FlightObservationRepository(self._database)
        self.od_review = ODReviewRepository(self._database)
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
