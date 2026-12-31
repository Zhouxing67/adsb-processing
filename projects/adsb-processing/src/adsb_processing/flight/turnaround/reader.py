"""PostgreSQL inputs for a single-airport turnaround preview."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.flight.header import STAND_SQL

from .pairing import TurnaroundConfig


@dataclass(frozen=True, slots=True)
class EventRow:
    pk: int
    flight_id: str
    updated_at: datetime
    runway_end_time: datetime | None
    registration: str
    movement: Literal["arrival", "departure"]
    event_time: datetime | None
    stand: str | None
    protected: bool
    missing_od: bool
    ts: datetime | None
    longitude: float | None
    latitude: float | None
    speed_kt: float | None


_EVENTS = text(f"""
    SELECT f.flight_pk, f.flight_id, f.updated_at,
           CASE WHEN f.movement='arrival' THEN f.start_time ELSE f.end_time END,
           coalesce(f.a_num,''), f.movement,
           CASE WHEN f.movement='arrival' THEN f.actual_arr ELSE f.actual_dep END,
           {STAND_SQL},
           f.od_review IS NOT NULL OR f.conflict_fields <> '{{}}'::jsonb,
           coalesce(m.status='failed' AND m.failure_type='missing_od', false),
           coalesce(ea.ts, ed.ts),
           coalesce(ea.longitude, ed.longitude),
           coalesce(ea.latitude, ed.latitude),
           coalesce(ea.groundspeed, ed.groundspeed)
    FROM public.flights f
    LEFT JOIN LATERAL (
        SELECT o.ts, o.longitude, o.latitude, o.groundspeed
        FROM public.adsb_observations o
        WHERE f.movement = 'arrival' AND o.flight_pk = f.flight_pk AND NOT o.deleted
        ORDER BY o.ts DESC, o.observation_id DESC
        LIMIT 1
    ) ea ON true
    LEFT JOIN LATERAL (
        SELECT o.ts, o.longitude, o.latitude, o.groundspeed
        FROM public.adsb_observations o
        WHERE f.movement = 'departure' AND o.flight_pk = f.flight_pk AND NOT o.deleted
        ORDER BY o.ts ASC, o.observation_id ASC
        LIMIT 1
    ) ed ON true
    LEFT JOIN public.flight_match_results m
      ON m.graph_id=:graph AND m.movement=f.movement AND m.flight_id=f.flight_id
      AND NOT (m.config_json @> '{{"trajectory_only": true}}'::jsonb)
    WHERE CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END = :airport
""")


def read_events(session: Session, airport: str, graph: str) -> Iterator[EventRow]:
    rows = session.execute(
        _EVENTS.execution_options(yield_per=4096), {"airport": airport, "graph": graph}
    )
    for row in rows:
        yield EventRow(*row)


# Only expand fixes observed on more than one flight. A repeated stationary fix
# at a different instant is not evidence of shared observations.
_OVERLAP = text("""
    WITH common AS (
        SELECT array_agg(DISTINCT o.flight_pk) AS members
        FROM public.adsb_observations o JOIN public.flights f USING (flight_pk)
        WHERE NOT o.deleted AND
            CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END = :airport
        GROUP BY o.ts, o.longitude, o.latitude
        HAVING min(o.flight_pk) <> max(o.flight_pk)
    ), shared_counts AS (
        SELECT a.pk AS left_pk, b.pk AS right_pk, count(*) AS n
        FROM common CROSS JOIN LATERAL unnest(members) a(pk)
                    CROSS JOIN LATERAL unnest(members) b(pk)
        WHERE a.pk < b.pk GROUP BY a.pk, b.pk HAVING count(*) >= :minimum
    )
    SELECT left_pk, right_pk, n FROM shared_counts
    JOIN public.flights a ON a.flight_pk=left_pk
    JOIN public.flights b ON b.flight_pk=right_pk
    WHERE n >= :ratio * least(a.point_count, b.point_count)
    ORDER BY n DESC, left_pk, right_pk
""")


def shared_tracks(
    session: Session, airport: str, config: TurnaroundConfig
) -> Iterator[tuple[int, int, int]]:
    """Preserve all overlaps, including chains of three or more flights."""
    for a, b, n in session.execute(
        _OVERLAP, {"airport": airport, "minimum": config.min_shared, "ratio": config.overlap}
    ):
        yield a, b, n
