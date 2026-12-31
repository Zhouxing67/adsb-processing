"""SQLAlchemy 2.0 table mappings for route_library and airports_od tables.

DDL ownership remains exclusively in ``sql/schema/create_core_tables.sql``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, Double, Integer, MetaData, Table, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from adsb_processing.db import Base

from .models import AnomalyReasons


class RouteLibraryRow(Base):
    __tablename__ = "route_library"
    __table_args__ = {"schema": "public"}

    route_id: Mapped[str] = mapped_column(Text, primary_key=True)
    graph_id: Mapped[str] = mapped_column(Text, nullable=False)
    movement: Mapped[str] = mapped_column(Text, nullable=False)
    stand_ref: Mapped[str] = mapped_column(Text, nullable=False)
    runway_ref: Mapped[str] = mapped_column(Text, nullable=False)
    runway_interface_node: Mapped[str] = mapped_column(Text, nullable=False)
    edges_json: Mapped[str] = mapped_column(Text, nullable=False)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_length_m: Mapped[float] = mapped_column(Double, nullable=False)
    support_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    anomaly_status: Mapped[str] = mapped_column(Text, nullable=False)
    anomaly_reasons: Mapped[AnomalyReasons] = mapped_column(JSONB, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AirportOdTableRow(Base):
    __tablename__ = "airports_od"
    __table_args__ = {"schema": "public"}

    odid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)


# Cross-domain reference projection kept on a private MetaData so import order
# never merges or mutates columns with flight's full ORM mapping.
_EXTERNAL_METADATA = MetaData()

match_result_route_ref_table = Table(
    "flight_match_results",
    _EXTERNAL_METADATA,
    Column("graph_id", Text, primary_key=True),
    Column("movement", Text, primary_key=True),
    Column("flight_id", Text, primary_key=True),
    Column("route_id", Text),
    schema="public",
)
