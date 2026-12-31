"""Combine directional events into surface times and durations."""

from __future__ import annotations

from datetime import datetime

from .common import _dedupe_reasons
from .models import EventEstimate, Movement, SurfaceTimes


def _pair_seconds(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start).total_seconds()


def assemble_times(
    *,
    movement: Movement,
    wheel: EventEstimate | None,
    edge: EventEstimate | None,
    block: EventEstimate | None,
) -> SurfaceTimes:
    """Assemble direction-specific surface events and validate full pairwise ordering.

    Compares every known pair including across a missing middle event. Equal timestamps
    are retained and flagged. Any inversion preserves the original estimates unchanged and
    clears all duration fields to ``None`` without clipping, sorting, or taking abs().
    """
    if movement not in ("arrival", "departure"):
        raise ValueError("movement must be 'arrival' or 'departure'")

    reasons: list[str] = []
    if wheel is None or wheel.time is None:
        reasons.append("missing_wheel")
    if edge is None or edge.time is None:
        reasons.append("missing_edge")
    if block is None or block.time is None:
        reasons.append("missing_block")

    if movement == "arrival":
        aldt, runway_exit, aibt = wheel, edge, block
        aobt = runway_entry = atot = None
        ordered_events: tuple[tuple[str, datetime | None], ...] = (
            ("aldt", aldt.time if aldt is not None else None),
            ("exit", runway_exit.time if runway_exit is not None else None),
            ("aibt", aibt.time if aibt is not None else None),
        )
    else:
        aldt = runway_exit = aibt = None
        aobt, runway_entry, atot = block, edge, wheel
        ordered_events = (
            ("aobt", aobt.time if aobt is not None else None),
            ("entry", runway_entry.time if runway_entry is not None else None),
            ("atot", atot.time if atot is not None else None),
        )

    inverted = False
    equal_found = False
    for idx in range(len(ordered_events)):
        name_a, time_a = ordered_events[idx]
        if time_a is None:
            continue
        for jdx in range(idx + 1, len(ordered_events)):
            name_b, time_b = ordered_events[jdx]
            if time_b is None:
                continue
            if time_b < time_a:
                inverted = True
                reasons.append(f"{name_a}_after_{name_b}")
            elif time_b == time_a:
                equal_found = True
                reasons.append(f"{name_a}_equals_{name_b}")

    if inverted:
        reasons.append("time_inversion")
    if equal_found:
        reasons.append("equal_event_times")

    if inverted:
        return SurfaceTimes(
            movement=movement,
            aldt=aldt,
            runway_exit=runway_exit,
            aibt=aibt,
            aobt=aobt,
            runway_entry=runway_entry,
            atot=atot,
            runway_occupancy_s=None,
            taxi_in_s=None,
            taxi_out_s=None,
            surface_taxi_s=None,
            reasons=_dedupe_reasons(reasons),
        )

    if movement == "arrival":
        t_aldt = aldt.time if aldt is not None else None
        t_exit = runway_exit.time if runway_exit is not None else None
        t_aibt = aibt.time if aibt is not None else None
        runway_occupancy_s = _pair_seconds(t_aldt, t_exit)
        taxi_in_s = _pair_seconds(t_aldt, t_aibt)
        taxi_out_s = None
        surface_taxi_s = _pair_seconds(t_exit, t_aibt)
    else:
        t_aobt = aobt.time if aobt is not None else None
        t_entry = runway_entry.time if runway_entry is not None else None
        t_atot = atot.time if atot is not None else None
        runway_occupancy_s = _pair_seconds(t_entry, t_atot)
        taxi_in_s = None
        taxi_out_s = _pair_seconds(t_aobt, t_atot)
        surface_taxi_s = _pair_seconds(t_aobt, t_entry)

    return SurfaceTimes(
        movement=movement,
        aldt=aldt,
        runway_exit=runway_exit,
        aibt=aibt,
        aobt=aobt,
        runway_entry=runway_entry,
        atot=atot,
        runway_occupancy_s=runway_occupancy_s,
        taxi_in_s=taxi_in_s,
        taxi_out_s=taxi_out_s,
        surface_taxi_s=surface_taxi_s,
        reasons=_dedupe_reasons(reasons),
    )
