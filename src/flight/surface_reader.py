"""Read one flight's current timing and optionally its published path evidence."""

from typing import Any

from sqlalchemy import text

from db import ConnectionProvider


def support_reasons(
    db: ConnectionProvider, graph: str, route: str, ids: list[str]
) -> dict[tuple[str, str], list[str]]:
    with db.session() as s:
        return {
            (m, f): reasons
            for m, f, reasons in s.execute(
                text("""
            SELECT movement,flight_id,reasons FROM flight_match_quality
            WHERE graph_id=:g AND route_id=:r AND flight_id=ANY(:ids)
        """),
                dict(g=graph, r=route, ids=ids),
            )
        }


def read_surface(
    db: ConnectionProvider,
    graph: str,
    movement: str,
    flight_id: str,
    *,
    paths: bool,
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
                parts = (
                    session.execute(
                        text("""
                    SELECT stem_id,link_id FROM route_decompositions
                    WHERE graph_id=:g AND route_id=:r
                """),
                        dict(g=graph, r=row["route_id"]),
                    )
                    .mappings()
                    .one_or_none()
                )
                if parts:
                    result["physical"].update(parts)
                candidate = (
                    session.execute(
                        text("""
                    SELECT route_id,stem_id,link_id,inference_method,confidence_grade
                    FROM flight_route_inference_candidates
                    WHERE graph_id=:g AND movement=:m AND flight_id=:f
                """),
                        scope,
                    )
                    .mappings()
                    .one_or_none()
                )
                if candidate:
                    result["candidate"] = dict(candidate)
    return result
