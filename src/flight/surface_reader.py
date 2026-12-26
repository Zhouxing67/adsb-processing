"""Read one flight's current timing and optionally its published path evidence."""

from threading import Lock
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from db import ConnectionProvider

type Parts = dict[str, dict[str, str | None]]
type Candidates = dict[tuple[str, str], dict[str, str | None]]


class SurfacePaths:
    """One workbench, one graph and one committed visibility snapshot at a time."""

    def __init__(self) -> None:
        self.lock = Lock()
        self.key: tuple[str, str] | None = None
        self.parts: Parts = {}
        self.candidates: Candidates = {}

    def load(self, session: Session, graph: str) -> tuple[Parts, Candidates]:
        # REPEATABLE READ pins the snapshot for both views and the flight lookup.
        snapshot = session.scalar(text("SELECT pg_current_snapshot()::text"))
        assert isinstance(snapshot, str)
        with self.lock:
            if self.key != (graph, snapshot):
                scope = dict(g=graph)
                parts = {
                    r.route_id: dict(stem_id=r.stem_id, link_id=r.link_id)
                    for r in session.execute(
                        text("""
                        SELECT route_id,stem_id,link_id FROM route_decompositions WHERE graph_id=:g
                    """),
                        scope,
                    )
                }
                candidates = {
                    (r.movement, r.flight_id): dict(
                        route_id=r.route_id,
                        stem_id=r.stem_id,
                        link_id=r.link_id,
                        inference_method=r.inference_method,
                        confidence_grade=r.confidence_grade,
                    )
                    for r in session.execute(
                        text("""
                        SELECT movement,flight_id,route_id,stem_id,link_id,
                               inference_method,confidence_grade
                        FROM flight_route_inference_candidates WHERE graph_id=:g
                    """),
                        scope,
                    )
                }
                self.parts, self.candidates = parts, candidates
                self.key = graph, snapshot
            return self.parts, self.candidates


def read_surface(
    db: ConnectionProvider,
    graph: str,
    movement: str,
    flight_id: str,
    *,
    paths: bool,
    cache: SurfacePaths | None = None,
) -> dict[str, Any]:
    scope = dict(g=graph, m=movement, f=flight_id)
    result: dict[str, Any] = dict(graph_id=graph, timing=None, physical=None, candidate=None)
    with db.session() as session:
        session.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        row = (
            session.execute(
                text("""
            SELECT t.aldt,t.runway_exit,t.aibt,t.aobt,t.runway_entry,t.atot,
                   t.surface_taxi_s,t.sample_tier,t.evidence_json,m.route_id
            FROM flights f LEFT JOIN flight_surface_timings t
              ON t.flight_pk=f.flight_pk AND t.graph_id=:g AND t.movement=f.movement
             AND t.source_updated_at=f.updated_at
             AND t.airport=CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END
            LEFT JOIN flight_match_results m ON m.graph_id=:g AND m.movement=f.movement
             AND m.flight_id=f.flight_id AND m.status='success'
            WHERE f.movement=:m AND f.flight_id=:f
        """),
                scope,
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise KeyError("未知 flight_key")
        if row["sample_tier"]:
            names = (
                ("aldt", "runway_exit", "aibt")
                if movement == "arrival"
                else ("aobt", "runway_entry", "atot")
            )
            evidence = row["evidence_json"]
            result["timing"] = dict(
                events=[dict(time=row[k], source=evidence.get(k, {}).get("source")) for k in names],
                taxi_seconds=row["surface_taxi_s"],
                tier=row["sample_tier"],
            )
        if row["route_id"]:
            result["physical"] = dict(route_id=row["route_id"], stem_id=None, link_id=None)
            if paths:
                parts, candidates = (cache or SurfacePaths()).load(session, graph)
                if pair := parts.get(row["route_id"]):
                    result["physical"].update(pair)
                if candidate := candidates.get((movement, flight_id)):
                    result["candidate"] = candidate.copy()
    return result
