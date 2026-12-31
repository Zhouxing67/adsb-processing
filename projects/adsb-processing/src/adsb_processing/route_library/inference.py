"""Load current physical reference paths once per repeatable-read session."""

from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.path_map.inference.geometry import Candidate
from adsb_processing.path_map.path import Path

from .models import deserialize_edges

type OD = tuple[str, str, str]
type Library = dict[OD, list[Candidate]]


def load_candidates(session: Session, graph: AirportGraph, identity: str, airport: str) -> Library:
    scope = dict(g=identity, airport=airport)
    if not session.scalar(
        text("""
        SELECT 1 FROM public.surface_builds
        WHERE graph_id=:g AND airport=:airport AND reference_built_at IS NOT NULL AND NOT stale
    """),
        scope,
    ):
        raise ValueError("missing or stale reference build for this graph and airport")
    rows = session.execute(
        text("""
        SELECT r.movement,r.stand_ref,r.runway_ref,d.stem_id,d.route_id,d.link_id,
               d.reference_count,r.edges_json,
               CASE WHEN d.junction_node IS NOT NULL
                    THEN jsonb_array_length(s.edges_json::jsonb) ELSE 0 END
        FROM public.route_decompositions d JOIN public.route_library r USING(graph_id,route_id)
        JOIN public.route_stems s USING(graph_id,stem_id)
        WHERE d.graph_id=:g
    """),
        scope,
    )
    library: Library = defaultdict(list)
    for movement, stand, runway, stem, route, link, count, edges, shared in rows:
        path = Path(graph, deserialize_edges(edges))
        library[movement, stand, runway].append(
            Candidate.from_path(stem, route, link, count, path, shared)
        )
    return dict(library)


def require_c2(session: Session, identity: str, airport: str) -> None:
    scope = dict(g=identity, airport=airport)
    if not session.scalar(
        text("""SELECT 1 FROM public.surface_builds WHERE graph_id=:g
                AND airport=:airport AND reference_algorithm='pek-july-route15'
                AND reference_built_at IS NOT NULL AND NOT stale"""),
        scope,
    ):
        raise ValueError("missing or stale reference build for this graph and airport")


def physical_routes(session: Session, identity: str, airport: str):
    """C2 decomposition identifiers and topology, never used as track samples."""
    require_c2(session, identity, airport)
    return (
        session.execute(
            text("""
        SELECT r.movement,r.stand_ref,r.runway_ref,s.apron_group,d.stem_id,d.route_id,
               d.link_id,r.edges_json,s.edges_json AS stem_edges,
               d.junction_node IS NOT NULL AS shared
        FROM public.route_decompositions d JOIN public.route_library r USING(graph_id,route_id)
        JOIN public.route_stems s USING(graph_id,stem_id)
        WHERE d.graph_id=:g
    """),
            dict(g=identity),
        )
        .mappings()
        .all()
    )
