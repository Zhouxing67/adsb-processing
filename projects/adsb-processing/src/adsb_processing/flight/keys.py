"""Shared flight_key formatting, parsing, and deduplicated splitting helpers."""

from __future__ import annotations

from collections.abc import Sequence

VALID_MOVEMENTS = frozenset({"arrival", "departure"})


def database_flight_key(movement: str, flight_id: str) -> str:
    """Return the canonical ``movement:flight_id`` key for a database flight."""
    return f"{movement}:{flight_id}"


def parse_flight_key(flight_key: str) -> tuple[str, str] | None:
    """Parse ``movement:flight_id`` into ``(movement, flight_id)`` or ``None`` if invalid."""
    movement, sep, flight_id = flight_key.partition(":")
    if not sep or movement not in VALID_MOVEMENTS or not flight_id:
        return None
    return movement, flight_id


def split_flight_keys(flight_keys: Sequence[str]) -> tuple[list[str], list[str]]:
    """Parse and deduplicate valid flight_keys into parallel ``(movements, flight_ids)`` lists."""
    movements: list[str] = []
    flight_ids: list[str] = []
    seen: set[tuple[str, str]] = set()
    for key in flight_keys:
        parsed = parse_flight_key(key)
        if parsed is None or parsed in seen:
            continue
        seen.add(parsed)
        movements.append(parsed[0])
        flight_ids.append(parsed[1])
    return movements, flight_ids
