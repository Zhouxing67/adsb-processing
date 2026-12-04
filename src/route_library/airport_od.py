"""PostgreSQL persistence for public.airports_od (stand/runway OD dictionary)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from airport_surface import AirportGraph, AirportOdRecord, OdType, extract_airport_od
from db import PostgresConnection

AIRPORTS_OD_TABLE = "public.airports_od"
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
        with self._database.connection(write=True) as connection:
            if replace:
                if keep_keys:
                    existing_rows = connection.execute(
                        f"SELECT odid, type, ref FROM {AIRPORTS_OD_TABLE}"
                    ).fetchall()
                    stale_odids = [
                        int(row[0])
                        for row in existing_rows
                        if (str(row[1]), str(row[2])) not in keep_keys
                    ]
                    if stale_odids:
                        deleted_rows = connection.execute(
                            f"""
                            DELETE FROM {AIRPORTS_OD_TABLE}
                            WHERE odid = ANY(CAST(:odids AS BIGINT[]))
                            RETURNING odid
                            """,
                            {"odids": stale_odids},
                        ).fetchall()
                        deleted = len(deleted_rows)
                else:
                    deleted_rows = connection.execute(
                        f"DELETE FROM {AIRPORTS_OD_TABLE} RETURNING odid"
                    ).fetchall()
                    deleted = len(deleted_rows)

            for offset in range(0, len(deduped), BATCH_INSERT_SIZE):
                chunk = deduped[offset : offset + BATCH_INSERT_SIZE]
                rows = connection.execute(
                    f"""
                    INSERT INTO {AIRPORTS_OD_TABLE} (ref, type)
                    SELECT * FROM UNNEST(
                        CAST(:refs AS TEXT[]),
                        CAST(:types AS TEXT[])
                    )
                    ON CONFLICT (type, ref) DO NOTHING
                    RETURNING odid
                    """,
                    {
                        "refs": [record.ref for record in chunk],
                        "types": [record.type for record in chunk],
                    },
                ).fetchall()
                inserted += len(rows)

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
        with self._database.connection(write=False) as connection:
            if od_type is None:
                rows = connection.execute(
                    f"SELECT odid, ref, type FROM {AIRPORTS_OD_TABLE} ORDER BY type, ref"
                ).fetchall()
            else:
                rows = connection.execute(
                    f"""
                    SELECT odid, ref, type FROM {AIRPORTS_OD_TABLE}
                    WHERE type = :od_type
                    ORDER BY ref
                    """,
                    {"od_type": od_type},
                ).fetchall()
        return [
            AirportOdRow(
                odid=int(row[0]),
                ref=str(row[1]),
                type="stand" if str(row[2]) == "stand" else "runway",
            )
            for row in rows
        ]
