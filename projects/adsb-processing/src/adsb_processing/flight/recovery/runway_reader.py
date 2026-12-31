"""Read deleted observations in isolation for runway diagnostics only."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.flight.header import RUNWAY_SQL
from adsb_processing.flight.turnaround.pairing import Event


def failed_runway_targets(session: Session, identity: str) -> set[tuple[str, str]]:
    """Current standard missing-OD failures with a stand and no successful match elsewhere."""
    query = text("""
        SELECT f.movement, f.flight_id
        FROM public.flights f JOIN public.flight_match_results m USING (movement,flight_id)
        WHERE m.graph_id=:graph AND m.status='failed' AND m.failure_type='missing_od'
          AND NOT (m.config_json @> '{"trajectory_only": true}'::jsonb)
          AND nullif(trim(f.runway),'') IS NULL AND nullif(trim(f.stand),'') IS NOT NULL
          AND f.od_review IS NULL AND f.conflict_fields='{}'::jsonb
          AND NOT EXISTS (
              SELECT 1 FROM public.flight_match_results s
              WHERE s.movement=f.movement AND s.flight_id=f.flight_id AND s.status='success'
          )
    """)
    return {(movement, key) for movement, key in session.execute(query, {"graph": identity})}


def shared_events(session: Session, keys: set[int]) -> dict[int, Event]:
    """Load only the event fields used by the ownership test, without scanning fixes."""
    if not keys:
        return {}
    rows = session.execute(
        text("""
        SELECT flight_pk, coalesce(a_num,''), movement,
               CASE WHEN movement='arrival' THEN actual_arr ELSE actual_dep END,
               od_review IS NOT NULL OR conflict_fields <> '{}'::jsonb,
               CASE WHEN movement='arrival' THEN start_time ELSE end_time END
        FROM public.flights WHERE flight_pk=ANY(:keys)
    """),
        {"keys": sorted(keys)},
    )
    return {
        pk: Event(pk, reg, movement, time, None, protected=protected, runway_end_time=end)
        for pk, reg, movement, time, protected, end in rows
    }


@dataclass(frozen=True, slots=True)
class RunwayRow:
    pk: int
    movement: str
    runway: str | None
    event: datetime | None
    timestamp: datetime | None
    lon: float | None
    lat: float | None
    speed: float | None
    track: float | None
    identifier: str = ""
    protected: bool = False
    block: int = 0


def deleted_runway_rows(
    session: Session, airport: str, *, pk: int | None = None
) -> Iterator[RunwayRow]:
    """Keep flights without observations in the denominator. Active fixes take precedence."""
    query = text(f"""
        SELECT f.flight_pk, f.movement, {RUNWAY_SQL},
               CASE WHEN f.movement='arrival' THEN f.actual_arr ELSE f.actual_dep END,
               o.ts, o.longitude, o.latitude, o.groundspeed, o.track,
               f.flight_id, f.od_review IS NOT NULL OR f.conflict_fields <> '{{}}'::jsonb,
               coalesce(o.block_id,0)
        FROM public.flights f
        LEFT JOIN (
            SELECT flight_pk, ts, longitude, latitude, groundspeed, track, observation_id,
                   bool_and(deleted) OVER (PARTITION BY flight_pk, ts) AS only_deleted,
                   count(*) FILTER (WHERE NOT deleted)
                     OVER (PARTITION BY flight_pk ORDER BY ts) AS block_id
            FROM public.adsb_observations
            WHERE CAST(:pk AS bigint) IS NULL OR flight_pk=:pk
        ) o ON o.flight_pk=f.flight_pk AND o.only_deleted
        WHERE CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END=:airport
          AND (CAST(:pk AS bigint) IS NULL OR f.flight_pk=:pk)
        ORDER BY f.flight_pk, o.ts, o.observation_id
    """).execution_options(yield_per=8192)
    for row in session.execute(query, {"airport": airport, "pk": pk}):
        yield RunwayRow(*row)
