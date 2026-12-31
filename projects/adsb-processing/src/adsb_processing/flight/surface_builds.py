"""Application-managed staleness marking and status lookup for derived surface builds."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class SurfaceBuildStatus:
    """Single-graph snapshot of public.surface_builds metadata."""

    graph_id: str
    available: bool
    airport: str | None = None
    match_count: int | None = None
    reference_algorithm: str | None = None
    reference_config: dict[str, Any] | None = None
    reference_built_at: datetime | None = None
    inference_algorithm: str | None = None
    inference_built_at: datetime | None = None
    inference_released: bool | None = None
    stale: bool | None = None
    stale_reason: str | None = None
    stale_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "graph_id": self.graph_id,
            "available": self.available,
            "airport": self.airport,
            "match_count": self.match_count,
            "reference_algorithm": self.reference_algorithm,
            "reference_config": self.reference_config,
            "reference_built_at": (
                self.reference_built_at.isoformat()
                if self.reference_built_at is not None
                else None
            ),
            "inference_algorithm": self.inference_algorithm,
            "inference_built_at": (
                self.inference_built_at.isoformat()
                if self.inference_built_at is not None
                else None
            ),
            "inference_released": self.inference_released,
            "stale": self.stale,
            "stale_reason": self.stale_reason,
            "stale_at": self.stale_at.isoformat() if self.stale_at is not None else None,
        }


def read_surface_build_status(session: Session, graph_id: str) -> SurfaceBuildStatus:
    """Read the build metadata row for a single graph without scanning flights or tracks."""
    row = session.execute(
        text("""
            SELECT
                airport,
                match_count,
                reference_algorithm,
                reference_config,
                reference_built_at,
                inference_algorithm,
                inference_built_at,
                inference_released,
                stale,
                stale_reason,
                stale_at
            FROM public.surface_builds
            WHERE graph_id = :graph_id
        """),
        {"graph_id": graph_id},
    ).mappings().one_or_none()
    if row is None:
        return SurfaceBuildStatus(graph_id=graph_id, available=False)
    config = row["reference_config"]
    return SurfaceBuildStatus(
        graph_id=graph_id,
        available=True,
        airport=row["airport"],
        match_count=row["match_count"],
        reference_algorithm=row["reference_algorithm"],
        reference_config=dict(config) if config is not None else None,
        reference_built_at=row["reference_built_at"],
        inference_algorithm=row["inference_algorithm"],
        inference_built_at=row["inference_built_at"],
        inference_released=row["inference_released"],
        stale=row["stale"],
        stale_reason=row["stale_reason"],
        stale_at=row["stale_at"],
    )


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
