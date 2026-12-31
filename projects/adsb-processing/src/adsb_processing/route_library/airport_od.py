"""PostgreSQL persistence for public.airports_od (stand/runway OD dictionary)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import BigInteger, any_, cast, delete, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert

from adsb_processing.airport_surface import (
    AirportGraph,
    AirportOdRecord,
    OdType,
    extract_airport_od,
)
from adsb_processing.db import PostgresConnection

from .tables import AirportOdTableRow

BATCH_INSERT_SIZE = 1000


@dataclass(frozen=True, slots=True)
class AirportOdRow:
    """One persisted row from public.airports_od."""

    odid: int
    ref: str
    type: OdType


@dataclass(frozen=True, slots=True)
class AirportOdExportSummary:
    """Counts returned after syncing AirportGraph OD endpoints to PostgreSQL."""

    stands: int
    runways: int
    total: int
    inserted: int
    existing: int
    deleted: int


class AirportOdRepository:
    """Manage idempotent sync and queries for public.airports_od."""

    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def sync_records(
        self,
        records: Sequence[AirportOdRecord],
        *,
        replace: bool = True,
    ) -> AirportOdExportSummary:
        """Sync stand/runway records into public.airports_od.

        When ``replace`` is True (default), rows no longer present in ``records``
        are removed while preserving existing ``odid`` values for retained rows.
        When ``replace`` is False, new rows are appended without deleting existing ones.
        """
        deduped = list({(record.type, record.ref): record for record in records}.values())
        keep_keys = {(record.type, record.ref) for record in deduped}
        stands = sum(1 for record in deduped if record.type == "stand")
        runways = sum(1 for record in deduped if record.type == "runway")

        deleted = 0
        inserted = 0
        with self._database.session(write=True) as session:
            if replace:
                if keep_keys:
                    existing_rows = session.execute(
                        select(
                            AirportOdTableRow.odid,
                            AirportOdTableRow.type,
                            AirportOdTableRow.ref,
                        )
                    ).all()
                    stale_odids = [
                        int(odid)
                        for odid, od_type, ref in existing_rows
                        if (str(od_type), str(ref)) not in keep_keys
                    ]
                    if stale_odids:
                        deleted = len(
                            session.scalars(
                                delete(AirportOdTableRow)
                                .where(
                                    AirportOdTableRow.odid
                                    == any_(cast(stale_odids, ARRAY(BigInteger)))
                                )
                                .returning(AirportOdTableRow.odid)
                            ).all()
                        )
                else:
                    deleted = len(
                        session.scalars(
                            delete(AirportOdTableRow).returning(AirportOdTableRow.odid)
                        ).all()
                    )

            for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
                payload = [{"ref": record.ref, "type": record.type} for record in chunk]
                stmt = (
                    pg_insert(AirportOdTableRow)
                    .values(payload)
                    .on_conflict_do_nothing(index_elements=["type", "ref"])
                    .returning(AirportOdTableRow.odid)
                )
                inserted += len(session.scalars(stmt).all())

        total = len(deduped)
        return AirportOdExportSummary(
            stands=stands,
            runways=runways,
            total=total,
            inserted=inserted,
            existing=total - inserted,
            deleted=deleted,
        )

    def sync_graph(
        self,
        graph: AirportGraph,
        *,
        replace: bool = True,
    ) -> AirportOdExportSummary:
        """Extract stands and runways from ``graph`` and sync them to public.airports_od."""
        return self.sync_records(extract_airport_od(graph), replace=replace)

    def list_all(self, *, od_type: OdType | None = None) -> list[AirportOdRow]:
        """List rows from public.airports_od ordered by type and ref."""
        stmt = select(AirportOdTableRow)
        if od_type is None:
            stmt = stmt.order_by(AirportOdTableRow.type, AirportOdTableRow.ref)
        else:
            stmt = stmt.where(AirportOdTableRow.type == od_type).order_by(AirportOdTableRow.ref)
        with self._database.session() as session:
            rows = session.scalars(stmt).all()
        return [
            AirportOdRow(
                odid=row.odid,
                ref=row.ref,
                type="stand" if row.type == "stand" else "runway",
            )
            for row in rows
        ]
