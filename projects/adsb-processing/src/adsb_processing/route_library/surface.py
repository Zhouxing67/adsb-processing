"""Read only current, graph-scoped route parts and released flight candidates."""

from typing import Any

from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph, EdgeId
from adsb_processing.db import ConnectionProvider
from adsb_processing.path_map.path import Path, path_total_length

from .models import deserialize_edges


def counts_for_routes(db: ConnectionProvider, graph: str, ids: list[str]) -> dict[str, int]:
    if not ids:
        return {}
    with db.session() as s:
        return {
            r: n
            for r, n in s.execute(
                text("""
            SELECT i.id, coalesce(d.reference_count,0)
            FROM public.surface_builds b CROSS JOIN unnest(cast(:ids as text[])) AS i(id)
            LEFT JOIN public.route_decompositions d ON d.graph_id=:g AND d.route_id=i.id
            WHERE b.graph_id=:g AND b.reference_built_at IS NOT NULL
        """),
                dict(g=graph, ids=ids),
            )
        }


def path_parts(
    db: ConnectionProvider,
    graph: AirportGraph,
    identity: str,
    route_id: str | None,
    flight: tuple[str, str] | None,
) -> dict[str, Any]:
    result: dict[str, Any] = dict(
        graph_id=identity,
        stale=False,
        stem_id=None,
        junction_node=None,
        junction=None,
        stem=[],
        links={},
        link_id=None,
    )

    def line(edges: str) -> list[tuple[float, float]]:
        return list(Path(graph, deserialize_edges(edges)).geometry.coords)

    with db.session() as s:
        s.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        stale = s.scalar(
            text("SELECT stale FROM public.surface_builds WHERE graph_id=:g"),
            dict(g=identity),
        )
        result["stale"] = bool(stale)
        if flight:
            selected = s.execute(
                text("""
                SELECT inferred_stem_id,inferred_link_id FROM public.flight_surface_routes
                WHERE graph_id=:g AND movement=:m AND flight_id=:f AND is_released_candidate
            """),
                dict(g=identity, m=flight[0], f=flight[1]),
            ).first()
        else:
            selected = s.execute(
                text("""
                SELECT stem_id,link_id FROM public.route_decompositions
                WHERE graph_id=:g AND route_id=:r
            """),
                dict(g=identity, r=route_id),
            ).first()
        if not selected:
            return result
        stem, link = selected
        params = dict(g=identity, stem=stem)
        edges, node = s.execute(
            text("""
            SELECT s.edges_json,d.junction_node FROM public.route_stems s
            JOIN public.route_decompositions d USING(graph_id,stem_id)
            WHERE s.graph_id=:g AND s.stem_id=:stem LIMIT 1
        """),
            params,
        ).one()
        result.update(stem_id=stem, stem=line(edges), link_id=link, junction_node=node)
        if node is not None:
            result["junction"] = tuple(graph.graph.nodes[node]["pos"][:2])
        if not flight or link:
            result["links"] = {
                k: line(e)
                for k, e in s.execute(
                    text("""
                SELECT DISTINCT l.link_id,l.edges_json FROM public.route_decompositions d
                JOIN public.route_links l USING(graph_id,link_id)
                WHERE d.graph_id=:g AND d.stem_id=:stem ORDER BY l.link_id
            """),
                    params,
                )
                if not flight or k == link
            }
    return result


def stem_catalogue(db: ConnectionProvider, graph: AirportGraph, identity: str) -> dict[str, Any]:
    """Read the reference catalogue in one snapshot, preserving stale snapshots with a flag."""
    params = {"g": identity}
    with db.session() as session:
        session.connection(
            execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
        )
        build = session.execute(
            text("""
            SELECT stale FROM public.surface_builds
            WHERE graph_id=:g AND reference_built_at IS NOT NULL
        """),
            params,
        ).first()
        if build is None:
            return dict(graph_id=identity, available=False, stale=False, items=[], links={})
        is_stale = bool(build[0])
        stems = session.execute(
            text("""
            SELECT stem_id,movement,runway_ref,edges_json FROM public.route_stems
            WHERE graph_id=:g ORDER BY stem_id
        """),
            params,
        ).all()
        routes = session.execute(
            text("""
            SELECT d.stem_id,d.route_id,d.link_id,d.reference_count,r.stand_ref,r.total_length_m
            FROM public.route_decompositions d JOIN public.route_library r USING(graph_id,route_id)
            WHERE d.graph_id=:g ORDER BY d.reference_count DESC,d.route_id
        """),
            params,
        ).all()
        links = session.execute(
            text("""
            SELECT link_id,edges_json FROM public.route_links WHERE graph_id=:g
        """),
            params,
        ).all()

    lengths: dict[EdgeId, float] = {}
    items: dict[str, dict[str, Any]] = {}
    for stem, movement, runway, encoded in stems:
        edges = deserialize_edges(encoded)
        items[stem] = dict(
            stem_id=stem,
            movement=movement,
            runway_ref=runway,
            edges=[(edge.from_, edge.to_, edge.key_) for edge in edges],
            total_length_m=path_total_length(graph, edges, lengths),
            reference_count=0,
            routes=[],
        )
    for stem, route, link, count, stand, length in routes:
        items[stem]["reference_count"] += count
        items[stem]["routes"].append(
            dict(
                route_id=route,
                link_id=link,
                stand_ref=stand,
                total_length_m=length,
                reference_count=count,
            )
        )
    return dict(
        graph_id=identity,
        available=True,
        stale=is_stale,
        items=list(items.values()),
        links={
            key: [(edge.from_, edge.to_, edge.key_) for edge in deserialize_edges(encoded)]
            for key, encoded in links
        },
    )
