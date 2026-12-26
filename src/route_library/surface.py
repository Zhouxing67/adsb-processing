"""Read only current, graph-scoped route parts and released flight candidates."""

from typing import Any

from sqlalchemy import text

from airport_surface import AirportGraph
from db import ConnectionProvider
from path_map.path import Path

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
            FROM current_reference_graphs b CROSS JOIN unnest(cast(:ids as text[])) AS i(id)
            LEFT JOIN route_decompositions d ON d.graph_id=:g AND d.route_id=i.id
            WHERE b.graph_id=:g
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
        if flight:
            selected = s.execute(
                text("""
                SELECT stem_id,link_id FROM flight_route_inference_candidates
                WHERE graph_id=:g AND movement=:m AND flight_id=:f
            """),
                dict(g=identity, m=flight[0], f=flight[1]),
            ).first()
        else:
            selected = s.execute(
                text("""
                SELECT stem_id,link_id FROM route_decompositions WHERE graph_id=:g AND route_id=:r
            """),
                dict(g=identity, r=route_id),
            ).first()
        if not selected:
            return result
        stem, link = selected
        params = dict(g=identity, stem=stem)
        edges, node = s.execute(
            text("""
            SELECT s.edges_json,d.junction_node FROM route_stems s
            JOIN route_decompositions d USING(graph_id,stem_id)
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
                SELECT DISTINCT l.link_id,l.edges_json FROM route_decompositions d
                JOIN route_links l USING(graph_id,link_id)
                WHERE d.graph_id=:g AND d.stem_id=:stem ORDER BY l.link_id
            """),
                    params,
                )
                if not flight or k == link
            }
    return result
