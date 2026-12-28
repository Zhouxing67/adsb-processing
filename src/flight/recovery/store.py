"""Transactional write boundary for explicit, reviewed OD corrections."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select, text

from db import ConnectionProvider
from db.connection import TransactionConnection
from flight.database import write_od_updates
from flight.od_mutation import build_od_update
from flight.surface_builds import mark_surface_stale
from flight.tables import FlightRow
from flight.turnaround.store import stand_reviews


@dataclass(frozen=True, slots=True)
class Approval:
    pk: int
    field: Literal["stand", "runway"]
    value: str
    updated: datetime
    graph_id: str
    airport: str


@contextmanager
def reviewed_change(
    database: ConnectionProvider, request: Approval, *, write: bool
) -> Generator[tuple[TransactionConnection, FlightRow]]:
    if request.field not in ("stand", "runway") or not request.value.strip():
        raise ValueError("invalid requested OD")
    with database.session(write=True) as session:
        checkpoint = session.begin_nested()
        try:
            # Serialize concurrent matcher inserts, including absent keys.
            session.execute(
                text("LOCK TABLE public.flight_match_results IN SHARE ROW EXCLUSIVE MODE NOWAIT")
            )
            tx = TransactionConnection(session)
            pk = request.pk
            ids = {pk}
            for a, b in session.execute(
                text("""
                SELECT arrival_flight_pk,departure_flight_pk FROM public.flight_turnarounds
                WHERE arrival_flight_pk=:pk OR departure_flight_pk=:pk FOR UPDATE
            """),
                dict(pk=pk),
            ):
                ids.update((a, b))
            rows = session.scalars(
                select(FlightRow)
                .where(FlightRow.flight_pk.in_(ids))
                .order_by(FlightRow.flight_pk)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            item = {r.flight_pk: r for r in rows}.get(pk)
            if (
                not item
                or item.updated_at != request.updated
                or item.od_review is not None
                or item.conflict_fields
                or (getattr(item, request.field) or "").strip()
                or (item.dst_name if item.movement == "arrival" else item.org_name)
                != request.airport
            ):
                raise ValueError("stale or protected OD")
            params = dict(
                pk=pk,
                graph=request.graph_id,
                updated=request.updated,
                movement=item.movement,
                key=item.flight_id,
                airport=request.airport,
            )
            ok = session.scalar(
                text("""
                SELECT EXISTS (SELECT 1 FROM public.flight_surface_profiles
                WHERE flight_pk=:pk AND screening_graph_id=:graph AND screening_updated_at=:updated
                  AND airport=:airport AND track_role='single')
                AND EXISTS (SELECT 1 FROM public.flight_match_results WHERE movement=:movement
                  AND flight_id=:key AND graph_id=:graph AND status='failed'
                  AND failure_type='missing_od'
                  AND NOT(config_json @> '{"trajectory_only": true}'::jsonb))
                AND NOT EXISTS (SELECT 1 FROM public.flight_match_results WHERE movement=:movement
                  AND flight_id=:key AND status='success')
            """),
                params,
            )
            if not ok:
                raise ValueError("missing screening or protected match")
            if request.field == "stand":
                candidate = stand_reviews(
                    tx, airport=request.airport, graph_id=request.graph_id
                ).get(pk)
                if not candidate or candidate.stand != request.value:
                    raise ValueError("not a reviewable stand")
            yield tx, item
            if write:
                now = datetime.now(UTC)
                change = (
                    build_od_update(item, stand=request.value, source="backfill", now=now)
                    if request.field == "stand"
                    else build_od_update(item, runway=request.value, source="backfill", now=now)
                )
                if not change:
                    raise ValueError("unchanged OD")
                write_od_updates(session, [change])
                session.execute(
                    text("""DELETE FROM public.flight_match_results WHERE movement=:movement
                  AND flight_id=:key AND status='failed'"""),
                    params,
                )
                session.execute(
                    text("DELETE FROM public.flight_surface_profiles WHERE flight_pk=ANY(:ids)"),
                    dict(ids=sorted(ids)),
                )
                mark_surface_stale(session, airport=request.airport, reason="od_backfill")
                checkpoint.commit()
            else:
                checkpoint.rollback()
        except BaseException:
            if checkpoint.is_active:
                checkpoint.rollback()
            raise
