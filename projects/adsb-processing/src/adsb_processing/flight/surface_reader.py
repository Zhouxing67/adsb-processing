"""Read one flight's current timing, relationships and published path evidence."""

from collections.abc import Container
from typing import Any

from sqlalchemy import text

from adsb_processing.db import ConnectionProvider

from .keys import database_flight_key


def support_reasons(
    db: ConnectionProvider, graph: str, route: str, ids: list[str]
) -> dict[tuple[str, str], list[str]]:
    with db.session() as s:
        return {
            (m, f): reasons
            for m, f, reasons in s.execute(
                text("""
            SELECT movement,flight_id,reject_reasons FROM public.flight_surface_routes
            WHERE graph_id=:g AND physical_route_id=:r AND flight_id=ANY(:ids)
        """),
                dict(g=graph, r=route, ids=ids),
            )
        }


# Only expose a relationship when both ends still match the screening snapshot.
_RELATIONS = text("""
    SELECT e.track_role,
           CASE WHEN e.track_role <> 'single' THEN coalesce(nullif(p.number,''),p.flight_id)
           END AS shared_flight,
           CASE WHEN t.arrival_flight_pk IS NOT NULL THEN coalesce(nullif(p.number,''),p.flight_id)
           END AS paired_flight,
           p.movement AS peer_movement,
           p.flight_id AS peer_flight_id,
           CASE WHEN t.arrival_flight_pk=f.flight_pk THEN f.stand
                WHEN t.departure_flight_pk=f.flight_pk THEN p.stand END AS arrival_stand,
           CASE WHEN t.departure_flight_pk=f.flight_pk THEN f.stand
                WHEN t.arrival_flight_pk=f.flight_pk THEN p.stand END AS departure_stand,
           t.dwell_min,t.event_gap_min,t.tow_status,t.tow_confidence,
           t.reason AS turnaround_reason,
           e.unpaired_reason,e.stand_candidate,e.stand_source
    FROM public.flights f
    JOIN public.flight_surface_profiles e ON e.flight_pk=f.flight_pk
      AND e.screening_graph_id=:g AND e.screening_updated_at=f.updated_at
      AND e.track_role IS NOT NULL
      AND e.airport=CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END
    LEFT JOIN public.flight_turnarounds t ON
      (f.movement='arrival' AND t.arrival_flight_pk=f.flight_pk) OR
      (f.movement='departure' AND t.departure_flight_pk=f.flight_pk)
    LEFT JOIN public.flight_surface_profiles peer ON peer.screening_graph_id=e.screening_graph_id
      AND peer.airport=e.airport
      AND peer.flight_pk=coalesce(e.shared_with_flight_pk,
          CASE WHEN f.movement='arrival' THEN t.departure_flight_pk ELSE t.arrival_flight_pk END)
    LEFT JOIN public.flights p ON p.flight_pk=peer.flight_pk
      AND p.updated_at=peer.screening_updated_at
      AND peer.airport=CASE WHEN p.movement='arrival' THEN p.dst_name ELSE p.org_name END
    WHERE f.movement=:m AND f.flight_id=:f
      AND (p.flight_pk IS NOT NULL OR (e.track_role='single' AND e.unpaired_reason IS NOT NULL))
""")


_STAND_CANDIDATE = text("""
    SELECT e.stand_candidate AS stand,
           e.stand_source AS source,
           coalesce(nullif(p.number,''),p.flight_id) AS paired_flight,
           t.dwell_min,
           t.event_gap_min
    FROM public.flights f
    JOIN public.flight_surface_profiles e ON e.flight_pk=f.flight_pk
      AND e.screening_graph_id=:g AND e.screening_updated_at=f.updated_at
      AND e.stand_candidate IS NOT NULL AND e.stand_source IS NOT NULL
      AND e.airport=CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END
    LEFT JOIN public.flight_turnarounds t ON
      (f.movement='arrival' AND t.arrival_flight_pk=f.flight_pk) OR
      (f.movement='departure' AND t.departure_flight_pk=f.flight_pk)
    LEFT JOIN public.flight_surface_profiles peer ON peer.screening_graph_id=e.screening_graph_id
      AND peer.airport=e.airport
      AND peer.flight_pk=CASE WHEN f.movement='arrival'
          THEN t.departure_flight_pk ELSE t.arrival_flight_pk END
    LEFT JOIN public.flights p ON p.flight_pk=peer.flight_pk
      AND p.updated_at=peer.screening_updated_at
      AND peer.airport=CASE WHEN p.movement='arrival' THEN p.dst_name ELSE p.org_name END
    WHERE f.movement=:m AND f.flight_id=:f
      AND (e.stand_source <> 'paired_turnaround' OR p.flight_pk IS NOT NULL)
""")


def read_stand_candidate(
    db: ConnectionProvider,
    graph: str,
    movement: str,
    flight_id: str,
    valid_stands: Container[str],
) -> dict[str, Any] | None:
    with db.session() as session:
        row = (
            session.execute(_STAND_CANDIDATE, dict(g=graph, m=movement, f=flight_id))
            .mappings()
            .one_or_none()
        )
    if row is None or row["stand"] not in valid_stands:
        return None
    return dict(row)


def read_surface(
    db: ConnectionProvider,
    graph: str,
    movement: str,
    flight_id: str,
) -> dict[str, Any]:
    scope = dict(g=graph, m=movement, f=flight_id)
    result: dict[str, Any] = dict(
        graph_id=graph,
        stale=False,
        timing=None,
        physical=None,
        candidate=None,
        relations=None,
        reference_reasons=None,
        inference_reason=None,
    )
    with db.session() as session:
        session.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        stale = session.scalar(
            text("SELECT stale FROM public.surface_builds WHERE graph_id=:g"),
            {"g": graph},
        )
        result["stale"] = bool(stale)
        row = (
            session.execute(
                text("""
            SELECT t.aldt,t.runway_exit,t.aibt,t.aobt,t.runway_entry,t.atot,
                   t.runway_occupancy_s,t.surface_taxi_s,t.sample_tier,t.timing_evidence,
                   m.route_id,d.stem_id,d.link_id
            FROM public.flights f LEFT JOIN public.flight_surface_profiles t
              ON t.flight_pk=f.flight_pk AND t.timing_graph_id=:g AND t.movement=f.movement
             AND t.timing_updated_at=f.updated_at AND t.sample_tier IS NOT NULL
             AND t.airport=CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END
            LEFT JOIN public.flight_match_results m ON m.graph_id=:g AND m.movement=f.movement
             AND m.flight_id=f.flight_id AND m.status='success'
            LEFT JOIN public.route_decompositions d
              ON d.graph_id=m.graph_id AND d.route_id=m.route_id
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
            evidence = row["timing_evidence"]
            result["timing"] = dict(
                events=[dict(time=row[k], source=evidence.get(k, {}).get("source")) for k in names],
                runway_seconds=row["runway_occupancy_s"],
                taxi_seconds=row["surface_taxi_s"],
                tier=row["sample_tier"],
            )
        relations = session.execute(_RELATIONS, scope).mappings().one_or_none()
        if relations:
            rel = dict(relations)
            peer_movement = rel.pop("peer_movement")
            peer_flight_id = rel.pop("peer_flight_id")
            peer_key = (
                database_flight_key(peer_movement, peer_flight_id)
                if peer_movement and peer_flight_id
                else None
            )
            rel["shared_flight_key"] = peer_key if rel["shared_flight"] else None
            rel["paired_flight_key"] = peer_key if rel["paired_flight"] else None
            result["relations"] = rel
        if row["route_id"]:
            result["physical"] = dict(
                route_id=row["route_id"], stem_id=row["stem_id"], link_id=row["link_id"]
            )
        surface_route = (
            session.execute(
                text("""
                SELECT reject_reasons,
                       inference_reason,
                       is_released_candidate,
                       inferred_route_id AS route_id,
                       inferred_stem_id AS stem_id,
                       inferred_link_id AS link_id,
                       inference_method,
                       confidence_grade
                FROM public.flight_surface_routes
                WHERE graph_id=:g AND movement=:m AND flight_id=:f
            """),
                scope,
            )
            .mappings()
            .one_or_none()
        )
        if surface_route:
            result["reference_reasons"] = list(surface_route["reject_reasons"])
            if row["route_id"] and surface_route["is_released_candidate"]:
                result["candidate"] = dict(
                    route_id=surface_route["route_id"],
                    stem_id=surface_route["stem_id"],
                    link_id=surface_route["link_id"],
                    inference_method=surface_route["inference_method"],
                    confidence_grade=surface_route["confidence_grade"],
                )
            elif surface_route["inference_reason"]:
                result["inference_reason"] = surface_route["inference_reason"]
    return result
