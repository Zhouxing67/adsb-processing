"""Pure runway designator parsing utilities shared across domain packages."""

from __future__ import annotations


def parse_runway_refs(raw_ref: object) -> tuple[str, ...]:
    """Split a runway ref into its ordered uppercase designators."""
    return tuple(part.strip() for part in str(raw_ref or "").upper().split("/") if part.strip())
