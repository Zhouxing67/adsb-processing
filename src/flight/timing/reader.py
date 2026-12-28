"""Streaming inputs for read-only event-time diagnostics."""

from collections.abc import Iterator
from itertools import batched, groupby

from sqlalchemy import text
from sqlalchemy.orm import Session

from flight.turnaround.pairing import Event

from .models import RawFix as RawFix
from .models import TimeFlight as TimeFlight


def time_flights(session: Session, airport: str) -> dict[int, TimeFlight]:
    rows = session.execute(
        text("""
        SELECT flight_pk,coalesce(a_num,''),movement,
               CASE WHEN movement='arrival' THEN actual_arr ELSE actual_dep END,
               CASE WHEN NOT (conflict_fields ? 'stand') THEN nullif(upper(trim(stand)),'') END,
               coalesce(source_month,'unknown'),nullif(upper(trim(runway)),''),
               conflict_fields ? 'runway',updated_at,coalesce(number,''),coalesce(r_type,''),
               coalesce(CASE WHEN movement='arrival' THEN org_name ELSE dst_name END,''),
               CASE WHEN movement='arrival' THEN sche_arr ELSE sche_dep END, od_review->'stand',
               conflict_fields ? 'stand'
        FROM public.flights
        WHERE CASE WHEN movement='arrival' THEN dst_name ELSE org_name END=:airport
    """),
        {"airport": airport},
    )
    return {
        pk: TimeFlight(
            Event(pk, reg, movement, hint, stand),
            month,
            runway,
            conflict,
            updated,
            number,
            aircraft,
            route,
            scheduled,
            stand_revision,
            stand_conflict,
        )
        for (
            pk,
            reg,
            movement,
            hint,
            stand,
            month,
            runway,
            conflict,
            updated,
            number,
            aircraft,
            route,
            scheduled,
            stand_revision,
            stand_conflict,
        ) in rows
    }


def time_tracks(
    session: Session,
    airport: str,
    keys: set[int],
    *,
    calibration: bool = False,
    active_only: bool = False,
) -> Iterator[tuple[int, list[RawFix]]]:
    """Keep both sources, ordered by real time. Calibration only needs fast fixes."""
    if not keys:
        return
    # Batch sorted flight_pks so PostgreSQL uses idx_adsb_observations_raw_flight_ts
    # without sorting the entire observations table.
    query = text("""
        SELECT o.flight_pk,o.ts,o.longitude,o.latitude,o.groundspeed,o.altitude,o.deleted
        FROM public.adsb_observations o JOIN public.flights f USING (flight_pk)
        WHERE o.flight_pk = ANY(:keys)
          AND CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END=:airport
          AND (NOT :calibration OR o.groundspeed>=60)
          AND (NOT :active_only OR NOT o.deleted)
        ORDER BY o.flight_pk,o.ts,o.observation_id
    """).execution_options(yield_per=8192)
    for chunk in batched(sorted(keys), 4000):
        rows = session.execute(
            query,
            {
                "keys": list(chunk),
                "airport": airport,
                "calibration": calibration,
                "active_only": active_only,
            },
        )
        for pk, group in groupby(rows, key=lambda row: row[0]):
            yield pk, [RawFix(*row[1:]) for row in group]
