"""Replace derived timing rows inside the caller's repeatable-read transaction."""

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import batched
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from .runway_times import EventEstimate
from .surface_times import SurfaceTimes
from .time_reader import TimeFlight


@dataclass(frozen=True, slots=True)
class TimingRow:
    flight: TimeFlight
    times: SurfaceTimes
    tier: str
    reasons: tuple[str, ...]
    peer: int | None
    fast_deleted: bool


def details(e: EventEstimate) -> dict[str, Any]:
    return dict(
        method=e.method,
        source=e.source,
        confidence=e.confidence,
        lower=e.lower.isoformat() if e.lower else None,
        upper=e.upper.isoformat() if e.upper else None,
        reasons=e.reasons,
    )


def values(row: TimingRow, airport: str, graph: str) -> dict[str, Any]:
    t = row.times
    event = row.flight.event
    block = t.aibt or t.aobt
    if not block or event.movement != t.movement or not row.flight.updated_at:
        raise ValueError("incomplete timing record")
    evidence: dict[str, Any] = dict(
        reasons=row.reasons,
        peer=row.peer,
        includes_deleted_fast=row.fast_deleted,
        stand=event.stand,
        runway=row.flight.runway,
    )
    data: dict[str, Any] = dict(
        pk=event.pk,
        airport=airport,
        graph=graph,
        updated=row.flight.updated_at,
        movement=t.movement,
        occupancy=t.runway_occupancy_s,
        taxi_in=t.taxi_in_s,
        taxi_out=t.taxi_out_s,
        surface=t.surface_taxi_s,
        source=block.source,
        tier=row.tier,
        paired=row.peer is not None,
        evidence=evidence,
        post=False,
    )
    for name in ("aldt", "runway_exit", "aibt", "aobt", "runway_entry", "atot"):
        estimate: EventEstimate | None = getattr(t, name)
        data[name] = estimate.time if estimate else None
        if estimate:
            evidence[name] = details(estimate)
            if estimate.time and estimate.source != "reported":
                data["post"] = True
    return data


_INSERT = text("""
 INSERT INTO public.flight_surface_timings
 (flight_pk,airport,graph_id,source_updated_at,movement,aldt,runway_exit,aibt,aobt,
  runway_entry,atot,runway_occupancy_s,taxi_in_s,taxi_out_s,surface_taxi_s,
  block_source_tier,sample_tier,uses_post_hoc_track,uses_paired_turnaround,evidence_json)
 VALUES (:pk,:airport,:graph,:updated,:movement,:aldt,:runway_exit,:aibt,:aobt,
  :runway_entry,:atot,:occupancy,:taxi_in,:taxi_out,:surface,:source,:tier,:post,:paired,:evidence)
""").bindparams(bindparam("evidence", type_=JSONB))


def previous_peers(session: Session, airport: str) -> dict[int, int]:
    """Refresh both sides when a flight changed its turnaround partner."""
    return dict(
        session.execute(
            text("""
        SELECT flight_pk,(evidence_json->>'peer')::bigint
        FROM public.flight_surface_timings
        WHERE airport=:airport AND evidence_json->>'peer' IS NOT NULL
    """),
            {"airport": airport},
        )
        .tuples()
        .all()
    )


def save_times(
    session: Session, airport: str, graph: str, keys: set[int], rows: Iterable[TimingRow]
) -> None:
    if not keys or not graph or not airport.strip():
        raise ValueError("empty timing selection")
    seen = set()
    for group in batched(rows, 500):
        data = [values(row, airport, graph) for row in group]
        ids = [r["pk"] for r in data]
        locked = dict(
            session.execute(
                text("""
            SELECT flight_pk,updated_at FROM public.flights
            WHERE flight_pk=ANY(:ids) AND
              CASE WHEN movement='arrival' THEN dst_name ELSE org_name END=:airport
            ORDER BY flight_pk FOR UPDATE
        """),
                dict(ids=ids, airport=airport),
            )
            .tuples()
            .all()
        )
        for r in data:
            pk = r["pk"]
            if pk not in keys or pk in seen or locked.get(pk) != r["updated"]:
                raise ValueError("stale or duplicate timing record")
            seen.add(pk)
        session.execute(
            text("DELETE FROM public.flight_surface_timings WHERE flight_pk=ANY(:ids)"),
            dict(ids=ids),
        )
        session.execute(_INSERT, data)
    if seen != keys:
        raise ValueError("incomplete timing batch")
    session.execute(
        text("""
        UPDATE public.flight_turnarounds t
        SET dwell_min=CASE WHEN a.aibt<=d.aobt
            AND (a.evidence_json->>'peer')::bigint=d.flight_pk
            AND (d.evidence_json->>'peer')::bigint=a.flight_pk
            AND a.graph_id=:graph AND d.graph_id=:graph
            AND a.source_updated_at=fa.updated_at AND d.source_updated_at=fd.updated_at
            THEN extract(epoch FROM d.aobt-a.aibt)/60 END
        FROM public.flight_surface_timings a JOIN public.flights fa USING(flight_pk),
             public.flight_surface_timings d JOIN public.flights fd USING(flight_pk)
        WHERE t.arrival_flight_pk=a.flight_pk AND t.departure_flight_pk=d.flight_pk
          AND (a.flight_pk=ANY(:keys) OR d.flight_pk=ANY(:keys))
    """),
        {"keys": sorted(keys), "graph": graph},
    )
