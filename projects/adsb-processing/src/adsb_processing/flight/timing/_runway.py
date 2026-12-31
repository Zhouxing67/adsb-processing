"""Shared runway-track normalization and direction-relative samples."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .common import _dedupe_reasons
from .models import EventEstimate, RunwayTimePoint


@dataclass(frozen=True, slots=True)
class _OrientedPoint:
    tm: float
    along: float
    lateral: float
    altitude: float | None
    speed_mps: float | None


def _normalize_points(
    points: Sequence[RunwayTimePoint],
) -> tuple[list[list[RunwayTimePoint]], tuple[str, ...]]:
    """Stably sort by UTC, dedupe exact duplicates, and split at conflicting timestamps."""
    reasons: list[str] = []
    if not points:
        return [], ()

    ordered = sorted(points, key=lambda p: p.timestamp)
    segments: list[list[RunwayTimePoint]] = []
    current: list[RunwayTimePoint] = []
    saw_duplicate = False
    saw_conflict = False

    idx = 0
    total = len(ordered)
    while idx < total:
        ts = ordered[idx].timestamp
        end = idx + 1
        while end < total and ordered[end].timestamp == ts:
            end += 1
        if end - idx == 1:
            current.append(ordered[idx])
        else:
            distinct = list(dict.fromkeys(ordered[idx:end]))
            if len(distinct) == 1:
                saw_duplicate = True
                current.append(distinct[0])
            else:
                saw_conflict = True
                if current:
                    segments.append(current)
                    current = []
        idx = end

    if current:
        segments.append(current)
    if saw_duplicate:
        reasons.append("duplicate_point")
    if saw_conflict:
        reasons.append("timestamp_conflict")
    return segments, tuple(reasons)


def _missing(method_reason: str, extra_reasons: Sequence[str] = ()) -> EventEstimate:
    return EventEstimate(
        time=None,
        method="missing",
        source="missing",
        confidence=None,
        lower=None,
        upper=None,
        reasons=_dedupe_reasons((*extra_reasons, method_reason)),
    )
