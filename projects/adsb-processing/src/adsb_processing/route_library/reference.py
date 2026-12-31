"""Current reference decomposition. Public views hide invalidated results."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import batched
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from adsb_processing.db.record_batch import execute_batch
from adsb_processing.path_map.decomposition import (
    DecompositionConfig,
    DecompositionInput,
    RouteParts,
    decompose_routes,
)

from .models import make_route_id, serialize_edges


@dataclass(slots=True)
class Parts:
    stems: list[dict[str, Any]]
    links: list[dict[str, Any]]
    mappings: list[dict[str, Any]]


def split_references(
    graph: str,
    routes: Mapping[str, DecompositionInput],
    counts: Counter[str],
    cfg: DecompositionConfig,
    *,
    parts: Iterable[RouteParts] | None = None,
    share_links: bool = False,
) -> Parts:
    stems = {}
    links = {}
    mappings = []
    if parts is None:
        parts = decompose_routes([routes[k] for k in counts], cfg)
    for part in parts:
        r = routes[part.route_id]
        stem = serialize_edges(part.stem.edges)
        common = dict(graph=graph, movement=r.movement, runway=r.runway_ref, apron=r.apron_group)
        group = r.apron_group or "*"
        stem_id = "s-" + make_route_id(graph, r.movement, group, r.runway_ref, stem)[2:]
        stems[stem_id] = dict(**common, stem=stem_id, edges=stem)
        link_id = None
        full = part.stem.edges
        if part.link is not None:
            link = serialize_edges(part.link.edges)
            link_id = (
                "l-"
                + make_route_id(
                    graph,
                    r.movement,
                    group + "|" + r.stand_ref,
                    "*" if share_links else r.runway_ref,
                    link,
                )[2:]
            )
            row = dict(**common, link=link_id, stand=r.stand_ref, edges=link)
            # PEK make_trunk.py:26–38 keys links independently of the runway.
            # The owning stem retains the actual runway for every route.
            if link_id in links and links[link_id]["runway"] != r.runway_ref:
                row["runway"] = "*"
            links[link_id] = row
            full = full + part.link.edges if r.movement == "arrival" else part.link.edges + full
        if full != r.path.edges:
            raise ValueError("lossy reference decomposition")
        mappings.append(
            dict(
                graph=graph,
                route=r.route_id,
                stem=stem_id,
                link=link_id,
                junction=part.junction_node,
                n=counts[r.route_id],
            )
        )
    if len(mappings) != len(counts):
        raise ValueError("incomplete reference decomposition")
    return Parts(list(stems.values()), list(links.values()), mappings)


def mark_graph_stale(session: Session, graph_ids: Iterable[str], reason: str) -> None:
    """Mark one or more graphs' derived surface builds as stale."""
    ids = list(dict.fromkeys(g for g in graph_ids if g))
    if not ids:
        return
    session.execute(
        text("""
        UPDATE public.surface_builds
        SET stale = true, stale_reason = :reason, stale_at = now()
        WHERE graph_id = ANY(:ids)
        """),
        {"ids": ids, "reason": reason},
    )


def start_build(
    session: Session, graph: str, airport: str, config: dict[str, Any], size: int
) -> None:
    if not size:
        raise ValueError("no physical match records for this airport and graph")
    session.execute(
        text("DELETE FROM public.surface_builds WHERE graph_id=:graph"), {"graph": graph}
    )
    session.execute(
        text("""
        INSERT INTO public.surface_builds
            (graph_id, airport, reference_algorithm, reference_config, match_count,
             reference_built_at, inference_released, stale, stale_reason, stale_at)
        VALUES (:graph, :airport, :alg, :config, :size, now(), false, false, NULL, NULL)
        """).bindparams(bindparam("config", type_=JSONB)),
        dict(
            graph=graph,
            airport=airport,
            alg=config.get("algorithm"),
            config=config,
            size=size,
        ),
    )


def save_parts(session: Session, parts: Parts) -> None:
    for sql, rows in [
        (
            """INSERT INTO public.route_stems
            (graph_id,stem_id,movement,runway_ref,apron_group,edges_json)
            SELECT * FROM json_to_recordset(CAST(:rows AS json)) AS r(
                graph text, stem text, movement text, runway text, apron text, edges text
            )""",
            parts.stems,
        ),
        (
            """INSERT INTO public.route_links(graph_id,link_id,movement,stand_ref,runway_ref,
              apron_group,edges_json)
            SELECT * FROM json_to_recordset(CAST(:rows AS json)) AS r(
                graph text, link text, movement text, stand text,
                runway text, apron text, edges text
            )""",
            parts.links,
        ),
        (
            """INSERT INTO public.route_decompositions(graph_id,route_id,stem_id,link_id,
             junction_node,reference_count)
            SELECT * FROM json_to_recordset(CAST(:rows AS json)) AS r(
                graph text, route text, stem text, link text, junction text, n integer
            )""",
            parts.mappings,
        ),
    ]:
        for batch in batched(rows, 1000):
            execute_batch(session, text(sql), batch)
