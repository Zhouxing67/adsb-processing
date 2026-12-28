"""Application-managed staleness marking for derived surface builds."""

from sqlalchemy import text
from sqlalchemy.orm import Session


def mark_surface_stale(
    session: Session,
    *,
    reason: str,
    graph_id: str | None = None,
    airport: str | None = None,
) -> None:
    """Mark affected surface_builds rows stale with a single lightweight UPDATE."""
    if graph_id is not None:
        session.execute(
            text("""
                UPDATE public.surface_builds
                SET stale = true, stale_reason = :reason, stale_at = now()
                WHERE graph_id = :graph_id
            """),
            {"graph_id": graph_id, "reason": reason},
        )
    elif airport is not None:
        session.execute(
            text("""
                UPDATE public.surface_builds
                SET stale = true, stale_reason = :reason, stale_at = now()
                WHERE airport = :airport
            """),
            {"airport": airport, "reason": reason},
        )
    else:
        session.execute(
            text("""
                UPDATE public.surface_builds
                SET stale = true, stale_reason = :reason, stale_at = now()
            """),
            {"reason": reason},
        )
