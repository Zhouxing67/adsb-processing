"""SQLAlchemy 2.0 table mappings for PostgreSQL flight and matching tables.

DDL ownership remains exclusively in ``sql/schema/create_core_tables.sql``; these
models only describe existing tables for type-safe ORM/Core queries.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Double,
    Float,
    Integer,
    MetaData,
    Table,
    Text,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import ColumnElement

from adsb_processing.db import Base


class FlightRow(Base):
    __tablename__ = "flights"
    __table_args__ = {"schema": "public"}

    flight_pk: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    movement: Mapped[str] = mapped_column(Text, nullable=False)
    flight_id: Mapped[str] = mapped_column(Text, nullable=False)
    number: Mapped[str | None] = mapped_column(Text)
    a_num: Mapped[str | None] = mapped_column(Text)
    r_type: Mapped[str | None] = mapped_column(Text)
    org_name: Mapped[str | None] = mapped_column(Text)
    dst_name: Mapped[str | None] = mapped_column(Text)
    org_runway: Mapped[str | None] = mapped_column(Text)
    dst_runway: Mapped[str | None] = mapped_column(Text)
    org_stand: Mapped[str | None] = mapped_column(Text)
    dst_stand: Mapped[str | None] = mapped_column(Text)
    runway: Mapped[str | None] = mapped_column(Text)
    stand: Mapped[str | None] = mapped_column(Text)
    sche_dep: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sche_arr: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_dep: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_arr: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    point_count: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_point_count: Mapped[int] = mapped_column(Integer, nullable=False)
    conflict_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source_month: Mapped[str | None] = mapped_column(Text)
    od_review: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# Observation identities are stable across order edits; queried via Core select().
adsb_observations_table = Table(
    "adsb_observations",
    Base.metadata,
    Column("observation_id", BigInteger, primary_key=True),
    Column("flight_pk", BigInteger, nullable=False),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("rk", BigInteger),
    Column("longitude", Double, nullable=False),
    Column("latitude", Double, nullable=False),
    Column("altitude", Float),
    Column("groundspeed", Float),
    Column("vertical_rate", Float),
    Column("track", Float),
    Column("source_month", Text),
    Column("deleted", Boolean, nullable=False, server_default=false()),
    schema="public",
)


class MatchIssueRow(Base):
    __tablename__ = "issues"
    __table_args__ = {"schema": "public"}

    issue_id: Mapped[str] = mapped_column(Text, primary_key=True)
    movement: Mapped[str] = mapped_column(Text, nullable=False)
    flight_id: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    graph_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FlightMatchResultRow(Base):
    __tablename__ = "flight_match_results"
    __table_args__ = {"schema": "public"}

    graph_id: Mapped[str] = mapped_column(Text, primary_key=True)
    movement: Mapped[str] = mapped_column(Text, primary_key=True)
    flight_id: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    phase1_succeeded: Mapped[bool | None] = mapped_column(Boolean)
    phase2_succeeded: Mapped[bool | None] = mapped_column(Boolean)
    diagnostics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    failure_type: Mapped[str | None] = mapped_column(Text)
    error_kind: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    stand_ref: Mapped[str | None] = mapped_column(Text)
    runway_ref: Mapped[str | None] = mapped_column(Text)
    observation_count: Mapped[int | None] = mapped_column(Integer)
    elapsed_seconds: Mapped[float] = mapped_column(Double, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    coverage_ratio: Mapped[float | None] = mapped_column(Double)
    max_gap_m: Mapped[float | None] = mapped_column(Double)
    route_id: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    @classmethod
    def is_standard(cls) -> ColumnElement[bool]:
        """Exclude historical decode-only rows from formal match projections."""
        return ~cls.config_json.contains({"trajectory_only": True})


# Cross-domain read-only projection kept on a private MetaData so import order
# never merges or mutates columns with route_library's full ORM mapping.
_EXTERNAL_METADATA = MetaData()

route_library_status_table = Table(
    "route_library",
    _EXTERNAL_METADATA,
    Column("route_id", Text, primary_key=True),
    Column("status", Text, nullable=False),
    Column("edges_json", Text, nullable=False),
    Column("edge_count", Integer, nullable=False),
    Column("total_length_m", Double, nullable=False),
    Column("support_count", Integer, nullable=False),
    schema="public",
)
