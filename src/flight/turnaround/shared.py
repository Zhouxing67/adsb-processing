"""Group overlapping tracks and label tentative ownership without borrowing observations."""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC
from typing import Literal

from .pairing import Event, TurnaroundConfig


@dataclass(frozen=True, slots=True)
class TrackRole:
    role: Literal["primary", "secondary", "unresolved"]
    peer: int
    shared_count: int
    offset_min: float | None


def _offset(event: Event) -> float | None:
    if event.time is None or event.runway_end_time is None:
        return None
    if event.time.utcoffset() is None or event.runway_end_time.utcoffset() is None:
        raise ValueError("track times must be timezone-aware")
    delta = event.runway_end_time.astimezone(UTC) - event.time.astimezone(UTC)
    return abs(delta.total_seconds()) / 60


type OverlapGroup = dict[int, dict[int, int]]

# overlaps：边表：fligt_pk_a, flight_pk_b, shared_count
# OverlapGroup：共轨连通分量表示:  flight_pk: {neighbor_pk: shared_count } 
def overlap_groups(overlaps: Iterable[tuple[int, int, int]]) -> Iterator[OverlapGroup]:
    neighbors: dict[int, dict[int, int]] = defaultdict(dict)
    # 边表构建邻接表
    for a, b, n in overlaps:
        if a == b or n <= 0:
            raise ValueError("invalid overlap")
        neighbors[a][b] = neighbors[b][a] = max(n, neighbors[a].get(b, 0))
    seen: set[int] = set()
    for root in neighbors:
        if root in seen:
            continue
        group = {root}
        stack = [root]
        while stack:
            unseen = neighbors[stack.pop()].keys() - group
            group.update(unseen)
            stack.extend(unseen)
        seen.update(group)
        yield {k: neighbors[k] for k in group} 


def classify_tracks(
    events: Mapping[int, Event],
    overlaps: Iterable[tuple[int, int, int]],
    config: TurnaroundConfig,
) -> dict[int, TrackRole]:
    """Require direct overlap with a unique time-aligned owner across a whole component."""
    roles: dict[int, TrackRole] = {}
    for neighbors in overlap_groups(overlaps):
        group = neighbors.keys()
        offsets = {k: _offset(events[k]) for k in group}
        near = [k for k, v in offsets.items() if v is not None and v <= config.alignment_min]
        registrations = {events[k].registration.strip().upper() for k in group}
        primary = near[0] if len(near) == 1 else None
        if (
            primary is None
            or len(registrations) != 1
            or "" in registrations
            or len(neighbors[primary]) != len(group) - 1
            or any(events[k].protected for k in group)
            or any(
                v is None or v < config.separation_min for k, v in offsets.items() if k != primary
            )
        ):
            primary = None
        for k in group:
            peers = neighbors[k]
            if primary is not None and k != primary:
                roles[k] = TrackRole("secondary", primary, peers[primary], offsets[k])
            else:
                peer = min(peers, key=lambda p: (-peers[p], p))
                roles[k] = TrackRole(
                    "unresolved" if primary is None else "primary", peer, peers[peer], offsets[k]
                )
    return roles
