"""Streaming inputs for read-only event-time diagnostics."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from sqlalchemy import text
from sqlalchemy.orm import Session

from .turnaround import Event


@dataclass(frozen=True, slots=True)
class TimeFlight:
    event: Event
    month: str
    runway: str | None
    runway_conflict: bool
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RawFix:
    timestamp: datetime
    longitude: float
    latitude: float
    speed: float | None
    altitude: float | None
    deleted: bool


def time_flights(session: Session, airport: str) -> dict[int, TimeFlight]:
    rows = session.execute(
        text("""
        SELECT flight_pk,coalesce(a_num,''),movement,
               CASE WHEN movement='arrival' THEN actual_arr ELSE actual_dep END,
               CASE WHEN NOT (conflict_fields ? 'stand') THEN nullif(upper(trim(stand)),'') END,
               coalesce(source_month,'unknown'),nullif(upper(trim(runway)),''),
               conflict_fields ? 'runway',updated_at
        FROM public.flights
        WHERE CASE WHEN movement='arrival' THEN dst_name ELSE org_name END=:airport
    """),
        {"airport": airport},
    )
    return {
        pk: TimeFlight(Event(pk, reg, movement, hint, stand), month, runway, conflict, updated)
        for pk, reg, movement, hint, stand, month, runway, conflict, updated in rows
    }


def time_tracks(
    session: Session, airport: str, keys: set[int], *, calibration: bool = False
) -> Iterator[tuple[int, list[RawFix]]]:
    """Keep both sources, ordered by real time. Calibration only needs fast fixes."""
    if not keys:
        return
    query = text("""
        SELECT o.flight_pk,o.ts,o.longitude,o.latitude,o.groundspeed,o.altitude,o.deleted
        FROM public.adsb_observations o JOIN public.flights f USING (flight_pk)
        WHERE CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END=:airport
          AND (NOT :calibration OR o.groundspeed>=60)
        ORDER BY o.flight_pk,o.ts,o.observation_id
    """).execution_options(yield_per=8192)
    rows = session.execute(query, {"airport": airport, "calibration": calibration})
    for pk, group in groupby(rows, key=lambda row: row[0]):
        if pk in keys:
            yield pk, [RawFix(*row[1:]) for row in group]
