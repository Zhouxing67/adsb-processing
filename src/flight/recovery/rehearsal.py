"""Exercise one stand correction in a savepoint. No commit path or CLI."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import select, text

from db import ConnectionProvider
from db.connection import TransactionConnection
from flight.database import write_od_updates
from flight.od_mutation import build_od_update
from flight.tables import FlightRow
from flight.turnaround.store import StandReview, stand_reviews


@contextmanager
def rehearse_stand(
    database: ConnectionProvider, review: StandReview
) -> Generator[TransactionConnection]:
    """Expose the provisional change for rematching only inside a rollback-only transaction."""
    with database.session(write=True) as session:
        checkpoint = session.begin_nested()
        try:
            ids = [review.arrival_pk, review.departure_pk]
            rows = session.scalars(
                select(FlightRow)
                .where(FlightRow.flight_pk.in_(ids))
                .order_by(FlightRow.flight_pk)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            flights = {row.flight_pk: row for row in rows}
            arrival = flights.get(review.arrival_pk)
            if arrival is None or review.departure_pk not in flights:
                raise ValueError("stale stand review")
            params = {"identifier": arrival.flight_id}
            matches = (
                session.execute(
                    text("""
                SELECT status FROM public.flight_match_results
                WHERE movement='arrival' AND flight_id=:identifier ORDER BY graph_id FOR UPDATE
            """),
                    params,
                )
                .scalars()
                .all()
            )
            tx = TransactionConnection(session)
            current = stand_reviews(tx, airport=review.airport, graph_id=review.graph_id)
            if "success" in matches or current.get(review.arrival_pk) != review:
                raise ValueError("stale stand review")
            values = build_od_update(
                arrival, stand=review.stand, source="backfill", now=datetime.now(UTC)
            )
            if not values:
                raise ValueError("no stand change")
            write_od_updates(session, [(arrival, values)])
            session.expire(arrival)
            session.execute(
                text("""
                DELETE FROM public.flight_match_results
                WHERE movement='arrival' AND flight_id=:identifier AND status='failed'
            """),
                params,
            )
            session.execute(
                text("""
                DELETE FROM public.flight_surface_profiles WHERE flight_pk=ANY(:ids)
            """),
                {"ids": ids},
            )
            yield tx
        finally:
            checkpoint.rollback()
            session.expire_all()
