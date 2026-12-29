"""Streaming inputs for read-only event-time diagnostics."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from flight.turnaround.pairing import Event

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
