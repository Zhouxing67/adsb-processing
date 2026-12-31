"""Streaming inputs for read-only event-time diagnostics."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.flight.header import RUNWAY_SQL, STAND_SQL
from adsb_processing.flight.turnaround.pairing import Event

from .models import TimeFlight as TimeFlight


def time_flights(session: Session, airport: str) -> dict[int, TimeFlight]:
    rows = session.execute(
        text(f"""
        SELECT f.flight_pk,coalesce(f.a_num,''),f.movement,
               CASE WHEN f.movement='arrival' THEN f.actual_arr ELSE f.actual_dep END,
               CASE WHEN NOT (f.conflict_fields ? 'stand') THEN {STAND_SQL} END,
               coalesce(f.source_month,'unknown'),{RUNWAY_SQL},
               f.conflict_fields ? 'runway',f.updated_at,
               coalesce(f.number,''),coalesce(f.r_type,''),
               coalesce(CASE WHEN f.movement='arrival' THEN f.org_name ELSE f.dst_name END,''),
               CASE WHEN f.movement='arrival' THEN f.sche_arr ELSE f.sche_dep END,
               f.od_review->'stand',
               f.conflict_fields ? 'stand'
        FROM public.flights f
        WHERE CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END=:airport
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
