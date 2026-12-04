"""Pure domain extraction of airport OD endpoints (stands and runways) from AirportGraph."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .models import AirportGraph

type OdType = Literal["stand", "runway"]


@dataclass(frozen=True, slots=True)
class AirportOdRecord:
    """One stand or runway endpoint extracted from an AirportGraph."""

    ref: str
    type: OdType

    def __post_init__(self) -> None:
        cleaned = self.ref.strip()
        if not cleaned:
            raise ValueError("AirportOdRecord.ref must be non-empty")
        if self.type not in ("stand", "runway"):
            raise ValueError(f"Unsupported AirportOdRecord.type: {self.type!r}")
        object.__setattr__(self, "ref", cleaned)


def extract_airport_od(graph: AirportGraph) -> list[AirportOdRecord]:
    """Extract deduplicated, deterministically ordered stand and runway refs from a graph."""
    runway_refs: set[str] = set()
    for edge in graph.runway_edges():
        for ref in graph.runway_edge_refs(edge):
            cleaned = ref.strip()
            if cleaned:
                runway_refs.add(cleaned)

    stand_refs: set[str] = set()
    for raw_ref in graph.stand_to_edges:
        cleaned = str(raw_ref).strip()
        if cleaned:
            stand_refs.add(cleaned)

    records = [AirportOdRecord(ref=ref, type="runway") for ref in sorted(runway_refs)]
    records.extend(AirportOdRecord(ref=ref, type="stand") for ref in sorted(stand_refs))
    return records
