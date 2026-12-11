"""Read-only state adapter for a fixed-graph flight session."""

from pathlib import Path

from airport_surface import AirportGraph

from ..shared.surface_state import build_surface_state
from ..shared.workbench_schemas import WorkbenchStateResponse


def flight_state(
    airport_graph: AirportGraph, save_path: Path, *, graph_id: str, flight_count: int
) -> WorkbenchStateResponse:
    value = build_surface_state(airport_graph, save_path)
    value.update(
        graph_id=graph_id,
        flight_count=flight_count,
        flight_mode=True,
        capabilities={"can_edit_graph": False, "has_flights": True, "can_match": True},
    )
    return WorkbenchStateResponse.model_validate(value)
