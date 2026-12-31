"""Units, time normalization and validation shared by surface event estimators."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from math import isfinite

KNOT_TO_MPS = 1852.0 / 3600.0
KMH_TO_MPS = 1.0 / 3.6


def _is_finite_number(value: float) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


def _require_utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


def _require_positive_finite(name: str, value: float) -> None:
    if not _is_finite_number(value) or value <= 0.0:
        raise ValueError(f"{name} must be positive and finite")


def _require_non_negative_finite(name: str, value: float) -> None:
    if not _is_finite_number(value) or value < 0.0:
        raise ValueError(f"{name} must be non-negative and finite")


def _require_positive_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _dedupe_reasons(items: Sequence[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in items:
        seen[item] = None
    return tuple(seen)


def _trim(value: float, low: float, high: float) -> float:
    return max(low, min(value, high))
