"""Unpack the final event evidence, without reconstructing missing estimates."""

from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Any

from research_data import ARRIVAL_EVENTS, DEPARTURE_EVENTS


def _bound(value: str | None) -> datetime | None:
    if value is None:
        return None
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("Timing bounds must include a UTC offset")
    return timestamp


def timing_records(
    flight: Mapping[str, Any], evidence: Mapping[str, Any]
) -> Iterator[dict[str, Any]]:
    names = ARRIVAL_EVENTS if flight["movement"] == "arrival" else DEPARTURE_EVENTS
    for event in names:
        raw = evidence.get(event)
        if raw is not None and not isinstance(raw, Mapping):
            raise ValueError(f"Invalid evidence for {flight['flight_key']} {event}")
        details = raw or {}
        yield {
            "flight_key": flight["flight_key"],
            "event": event,
            "event_at": flight[event],
            "evidence_present": raw is not None,
            "source": flight[f"{event}_source"],
            "confidence": flight[f"{event}_confidence"],
            "method": details.get("method"),
            "lower_at": _bound(details.get("lower")),
            "upper_at": _bound(details.get("upper")),
            "reasons": details.get("reasons"),
        }
