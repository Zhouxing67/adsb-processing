"""Atomic replacement of derived, per-airport screening results."""

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import batched
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from db import ConnectionProvider
from flight.surface_builds import mark_surface_stale

from .pairing import Turnaround
from .refresh import refresh_turnarounds
from .shared import TrackRole


@dataclass(frozen=True, slots=True)
class Enrichment:
    flight_pk: int
    track: TrackRole | None
    unpaired_reason: str | None
    stand_candidate: str | None
    stand_source: str | None
    evidence: dict[str, Any]


_UPSERT_SCREENING = text("""
    INSERT INTO public.flight_surface_profiles
        (flight_pk, airport, movement, screening_graph_id, screening_updated_at,
         track_role, shared_with_flight_pk, unpaired_reason,
         stand_candidate, stand_source, screening_evidence, screening_computed_at)
    VALUES (:pk, :airport, :movement, :graph, :updated,
            :role, :peer, :reason, :stand, :source, :evidence, now())
    ON CONFLICT (flight_pk) DO UPDATE SET
        airport = EXCLUDED.airport,
        movement = EXCLUDED.movement,
        screening_graph_id = EXCLUDED.screening_graph_id,
        screening_updated_at = EXCLUDED.screening_updated_at,
        track_role = EXCLUDED.track_role,
        shared_with_flight_pk = EXCLUDED.shared_with_flight_pk,
        unpaired_reason = EXCLUDED.unpaired_reason,
        stand_candidate = EXCLUDED.stand_candidate,
        stand_source = EXCLUDED.stand_source,
        screening_evidence = EXCLUDED.screening_evidence,
        screening_computed_at = now()
""").bindparams(bindparam("evidence", type_=JSONB))

_PAIR = text("""
    INSERT INTO public.flight_turnarounds
        (arrival_flight_pk, departure_flight_pk, event_gap_min, tow_status, tow_confidence, reason)
    VALUES (:arrival_pk, :departure_pk, :event_gap_min, :tow_status, :confidence, :reason)
""")


def replace_screening(
    database: ConnectionProvider,
    *,
    airport: str,
    graph_id: str,
    source_times: Mapping[int, datetime],
    records: Iterable[Enrichment],
    pairs: Iterable[Turnaround],
) -> None:
    """Reject incomplete or outdated previews. Never update flights or matches."""
    if not airport.strip() or not graph_id.strip() or not source_times:
        raise ValueError("expected a complete airport screening")
    with database.session(write=True) as session:
        rows = session.execute(
            text("""
            SELECT flight_pk, updated_at, movement FROM public.flights
            WHERE CASE WHEN movement='arrival' THEN dst_name ELSE org_name END = :airport
            ORDER BY flight_pk FOR UPDATE
        """),
            {"airport": airport},
        )
        movements: dict[int, str] = {}
        for pk, updated, movement in rows:
            if source_times.get(pk) != updated:
                raise ValueError("stale screening")
            movements[pk] = movement
        if movements.keys() != source_times.keys():
            raise ValueError("incomplete screening")
        session.execute(
            text("""
            DELETE FROM public.flight_turnarounds t
            USING public.flight_surface_profiles p
            WHERE t.arrival_flight_pk = p.flight_pk AND p.airport = :airport
        """),
            {"airport": airport},
        )
        seen: set[int] = set()
        paired: set[int] = set()
        for batch in batched(records, 1000):
            values = []
            for r in batch:
                pk = r.flight_pk
                if pk in seen or pk not in movements or (r.track and r.track.peer not in movements):
                    raise ValueError("invalid screening membership")
                seen.add(pk)
                if r.unpaired_reason is None:
                    if r.track:
                        raise ValueError("shared track cannot be paired")
                    paired.add(pk)
                values.append(
                    dict(
                        pk=pk,
                        airport=airport,
                        movement=movements[pk],
                        graph=graph_id,
                        updated=source_times[pk],
                        role=r.track.role if r.track else "single",
                        peer=r.track.peer if r.track else None,
                        reason=r.unpaired_reason,
                        stand=r.stand_candidate,
                        source=r.stand_source,
                        evidence=r.evidence,
                    )
                )
            session.execute(_UPSERT_SCREENING, values)
        if seen != movements.keys():
            raise ValueError("missing enrichment records")
        for group in batched(pairs, 1000):
            for p in group:
                if (
                    p.arrival_pk not in paired
                    or p.departure_pk not in paired
                    or movements[p.arrival_pk] != "arrival"
                    or movements[p.departure_pk] != "departure"
                ):
                    raise ValueError("invalid turnaround membership")
                paired.remove(p.arrival_pk)
                paired.remove(p.departure_pk)
            session.execute(_PAIR, [asdict(p) for p in group])
        if paired:
            raise ValueError("missing turnaround records")
        if airport == "北京首都":
            refresh_turnarounds(session, airport, graph_id, seen)
        mark_surface_stale(session, graph_id=graph_id, reason="screening_updated")


@dataclass(frozen=True, slots=True)
class StandReview:
    airport: str
    graph_id: str
    arrival_pk: int
    departure_pk: int
    stand: str
    arrival_updated: datetime
    departure_updated: datetime
    computed: datetime
    match_updated: datetime
    flight_id: str


def stand_reviews(
    database: ConnectionProvider, *, airport: str, graph_id: str
) -> dict[int, StandReview]:
    """Return arrival candidates for review only. Never authorize an OD update."""
    query = text("""
        SELECT a.flight_pk, d.flight_pk, ea.stand_candidate,
               a.updated_at, d.updated_at, ea.screening_computed_at, m.updated_at, a.flight_id
        FROM public.flight_turnarounds t
        JOIN public.flight_surface_profiles ea ON ea.flight_pk=t.arrival_flight_pk
        JOIN public.flight_surface_profiles ed ON ed.flight_pk=t.departure_flight_pk
        JOIN public.flights a ON a.flight_pk=ea.flight_pk AND a.updated_at=ea.screening_updated_at
        JOIN public.flights d ON d.flight_pk=ed.flight_pk AND d.updated_at=ed.screening_updated_at
        JOIN public.flight_match_results m ON m.movement=a.movement AND m.flight_id=a.flight_id
            AND m.graph_id=ea.screening_graph_id
        WHERE ea.airport=:airport AND ed.airport=:airport AND ea.screening_graph_id=:graph
            AND ed.screening_graph_id=:graph AND a.dst_name=:airport AND d.org_name=:airport
            AND a.movement='arrival' AND d.movement='departure'
            AND ea.track_role='single' AND ed.track_role='single'
            AND t.reason='target_supported' AND ea.stand_source='paired_turnaround'
            AND ea.screening_evidence->>'support'='near_transition'
            AND a.od_review IS NULL AND d.od_review IS NULL
            AND a.conflict_fields='{}'::jsonb AND d.conflict_fields='{}'::jsonb
            AND nullif(trim(a.stand),'') IS NULL AND upper(trim(d.stand))=ea.stand_candidate
            AND m.status='failed' AND m.failure_type='missing_od'
            AND NOT (m.config_json @> '{"trajectory_only": true}'::jsonb)
            AND NOT EXISTS (
                SELECT 1 FROM public.flight_match_results s
                WHERE s.movement=a.movement AND s.flight_id=a.flight_id AND s.status='success'
            )
        ORDER BY a.flight_pk
    """)
    with database.session() as session:
        return {
            row[0]: StandReview(airport, graph_id, *row)
            for row in session.execute(query, {"airport": airport, "graph": graph_id})
        }


def reviewable_stands(
    database: ConnectionProvider, *, airport: str, graph_id: str
) -> dict[int, str]:
    reviews = stand_reviews(database, airport=airport, graph_id=graph_id)
    return {pk: review.stand for pk, review in reviews.items()}
