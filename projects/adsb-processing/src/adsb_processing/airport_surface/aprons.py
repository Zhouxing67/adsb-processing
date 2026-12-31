"""Load and import stand-to-apron mappings into AirportGraph stand clusters."""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .identifiers import EdgeId
from .models import AirportGraph, StandCluster


@dataclass(frozen=True, slots=True)
class StandApronImportSummary:
    """Outcome summary of importing a stand-to-apron mapping into an AirportGraph."""

    aprons: int
    stands_matched: int
    edges_assigned: int
    unmapped_graph_stands: tuple[str, ...]
    unknown_csv_stands: tuple[str, ...]
    previous_clusters: int


def load_stand_aprons_csv(path: Path) -> dict[str, str]:
    """Read a strict UTF-8 two-column CSV with header ``stand_ref,apron_group``."""
    result: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != ["stand_ref", "apron_group"]:
            raise ValueError("expected stand_ref,apron_group")
        for row in rows:
            if len(row) != 2 or any(not v or v.strip() != v for v in row) or row[0] in result:
                raise ValueError(f"invalid or duplicate mapping at {path}:{rows.line_num}")
            result[row[0]] = row[1]
    if not result:
        raise ValueError("empty stand mapping")
    return result


def apply_stand_aprons(
    airport_graph: AirportGraph,
    mapping: Mapping[str, str],
    *,
    strict: bool = False,
) -> StandApronImportSummary:
    """Replace ``airport_graph.stand_clusters`` using a ``stand_ref -> apron_group`` mapping."""
    if not mapping:
        raise ValueError("empty stand mapping")

    cleaned: dict[str, str] = {}
    for stand_ref, apron_group in mapping.items():
        if not stand_ref or stand_ref.strip() != stand_ref:
            raise ValueError(f"invalid stand_ref: {stand_ref!r}")
        if not apron_group or apron_group.strip() != apron_group:
            raise ValueError(f"invalid apron_group for {stand_ref!r}: {apron_group!r}")
        cleaned[stand_ref] = apron_group

    graph_stands = set(airport_graph.stand_to_edges)
    unmapped_graph_stands = tuple(sorted(graph_stands - set(cleaned)))
    unknown_csv_stands = tuple(sorted(set(cleaned) - graph_stands))

    if strict and (unmapped_graph_stands or unknown_csv_stands):
        parts: list[str] = []
        if unmapped_graph_stands:
            sample = ", ".join(unmapped_graph_stands[:5])
            parts.append(f"{len(unmapped_graph_stands)} unmapped graph stands ({sample})")
        if unknown_csv_stands:
            sample = ", ".join(unknown_csv_stands[:5])
            parts.append(f"{len(unknown_csv_stands)} unknown mapping stands ({sample})")
        raise ValueError("strict stand-apron import failed: " + "; ".join(parts))

    grouped_edges: dict[str, list[EdgeId]] = {}
    stands_matched = 0
    for stand_ref, apron_group in cleaned.items():
        edges = airport_graph.stand_to_edges.get(stand_ref)
        if not edges:
            continue
        stands_matched += 1
        grouped_edges.setdefault(apron_group, []).extend(edges)

    if stands_matched == 0:
        raise ValueError("stand-apron mapping did not match any stand in the airport graph")

    previous_clusters = len(airport_graph.stand_clusters)
    new_clusters: dict[int, StandCluster] = {}
    edges_assigned = 0
    for c_id, (apron_name, edges) in enumerate(grouped_edges.items(), start=1):
        cluster = StandCluster(c_id=c_id, stands=tuple(edges), name=apron_name)
        new_clusters[c_id] = cluster
        edges_assigned += len(cluster.stands)

    airport_graph.stand_clusters = new_clusters
    airport_graph.rebuild_cluster_index()
    return StandApronImportSummary(
        aprons=len(new_clusters),
        stands_matched=stands_matched,
        edges_assigned=edges_assigned,
        unmapped_graph_stands=unmapped_graph_stands,
        unknown_csv_stands=unknown_csv_stands,
        previous_clusters=previous_clusters,
    )
