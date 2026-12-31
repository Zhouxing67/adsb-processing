"""Replace derived timing rows inside the caller's repeatable-read transaction."""

from collections.abc import Iterable
from itertools import batched
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.db.record_batch import execute_batch
from adsb_processing.flight.surface_builds import mark_surface_stale
from adsb_processing.flight.turnaround.refresh import refresh_turnarounds

from .models import EventEstimate
from .models import TimingRow as TimingRow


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
    if row.stand_change is not None:
        evidence["stand_change"] = row.stand_change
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


_UPSERT_TIMINGS = text("""
 INSERT INTO public.flight_surface_profiles
 (flight_pk,airport,movement,timing_graph_id,timing_updated_at,aldt,runway_exit,aibt,aobt,
  runway_entry,atot,runway_occupancy_s,taxi_in_s,taxi_out_s,surface_taxi_s,
  block_source_tier,sample_tier,uses_post_hoc_track,uses_paired_turnaround,
  timing_evidence,timing_computed_at)
 SELECT r.*, now()
 FROM json_to_recordset(CAST(:rows AS json)) AS r(
    pk bigint, airport text, movement text, graph text, updated timestamptz,
    aldt timestamptz, runway_exit timestamptz, aibt timestamptz, aobt timestamptz,
    runway_entry timestamptz, atot timestamptz, occupancy double precision,
    taxi_in double precision, taxi_out double precision, surface double precision,
    source text, tier text, post boolean, paired boolean, evidence jsonb
 )
 ON CONFLICT (flight_pk) DO UPDATE SET
  airport = EXCLUDED.airport,
  movement = EXCLUDED.movement,
  timing_graph_id = EXCLUDED.timing_graph_id,
  timing_updated_at = EXCLUDED.timing_updated_at,
  aldt = EXCLUDED.aldt,
  runway_exit = EXCLUDED.runway_exit,
  aibt = EXCLUDED.aibt,
  aobt = EXCLUDED.aobt,
  runway_entry = EXCLUDED.runway_entry,
  atot = EXCLUDED.atot,
  runway_occupancy_s = EXCLUDED.runway_occupancy_s,
  taxi_in_s = EXCLUDED.taxi_in_s,
  taxi_out_s = EXCLUDED.taxi_out_s,
  surface_taxi_s = EXCLUDED.surface_taxi_s,
  block_source_tier = EXCLUDED.block_source_tier,
  sample_tier = EXCLUDED.sample_tier,
  uses_post_hoc_track = EXCLUDED.uses_post_hoc_track,
  uses_paired_turnaround = EXCLUDED.uses_paired_turnaround,
  timing_evidence = EXCLUDED.timing_evidence,
  timing_computed_at = now()
""")


def previous_peers(session: Session, airport: str) -> dict[int, int]:
    """Refresh both sides when a flight changed its turnaround partner."""
    return dict(
        session.execute(
            text("""
        SELECT flight_pk,(timing_evidence->>'peer')::bigint
        FROM public.flight_surface_profiles
        WHERE airport=:airport AND timing_evidence->>'peer' IS NOT NULL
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
        execute_batch(session, _UPSERT_TIMINGS, data)
    if seen != keys:
        raise ValueError("incomplete timing batch")
    refresh_turnarounds(session, airport, graph, keys)
    mark_surface_stale(session, airport=airport, reason="timings_updated")
