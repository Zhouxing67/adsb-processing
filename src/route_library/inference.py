"""Load current physical reference paths once per repeatable-read session."""

from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.orm import Session

from airport_surface import AirportGraph
from path_map.inference.geometry import Candidate
from path_map.path import Path

from .models import deserialize_edges

type OD = tuple[str, str, str]
type Library = dict[OD, list[Candidate]]


def load_candidates(session: Session, graph: AirportGraph, identity: str, airport: str) -> Library:
    scope = dict(g=identity, airport=airport)
    if not session.scalar(
        text("""
        SELECT 1 FROM public.current_reference_graphs WHERE graph_id=:g AND airport=:airport
    """),
        scope,
    ):
        raise ValueError("missing or stale reference build for this graph and airport")
    rows = session.execute(
        text("""
        SELECT r.movement,r.stand_ref,r.runway_ref,d.stem_id,d.route_id,d.link_id,
               d.reference_count,r.edges_json
        FROM public._route_decompositions d JOIN public.route_library r USING(graph_id,route_id)
        WHERE d.graph_id=:g
    """),
        scope,
    )
    library: Library = defaultdict(list)
    for movement, stand, runway, stem, route, link, count, edges in rows:
        path = Path(graph, deserialize_edges(edges))
        library[movement, stand, runway].append(Candidate.from_path(stem, route, link, count, path))
    return dict(library)
