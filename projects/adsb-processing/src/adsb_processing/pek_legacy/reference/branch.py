"""July branch.py:9–47 and make_trunk.py:7–32, using aligned keyed edges."""

import itertools
import math
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

type Edge = tuple[str, str, int]
type Sequence = tuple[Edge, ...]
type Group = tuple[str, str, str | None]


@dataclass(frozen=True, slots=True)
class Exact:
    movement: str
    runway: str
    apron: str | None
    stand: str
    edges: Sequence
    order: int


def group(
    paths: list[Exact], ratio: float = 80, max_tail: int | None = None
) -> list[tuple[list[int], int]]:
    """Return input indices and the full common prefix length for each cluster."""
    seq = [p.edges if p.movement == "arrival" else p.edges[::-1] for p in paths]
    nedge = [len(q) for q in seq]
    bykey: dict[Group, list[int]] = defaultdict(list)
    for i, p in enumerate(paths):
        bykey[p.movement, p.runway, p.apron].append(i)
    clusters = []

    def threshold(i: int) -> int:
        m = math.ceil(nedge[i] * ratio / 100)
        if max_tail is not None:
            m = max(m, nedge[i] - max_tail)
        return m

    for ss in bykey.values():
        assigned: set[int] = set()
        ss = sorted(ss, key=lambda i: (-nedge[i], paths[i].order))
        byprefix: dict[Sequence, list[int]] = defaultdict(list)
        for i in ss:
            for v in range(threshold(i), nedge[i] + 1):
                byprefix[seq[i][:v]].append(i)
        for i in ss:
            if i in assigned:
                continue
            cand = byprefix[seq[i][: threshold(i)]]
            members = [j for j in cand if j not in assigned]
            if len({paths[z].stand for z in members}) == 1:
                members = [i]
            assigned.update(members)
            it = zip(*(seq[j] for j in members))
            shared = sum(1 for _ in itertools.takewhile(lambda x: len(set(x)) == 1, it))
            clusters.append((members, shared))
    return clusters


def apron(stand: str, groups: Mapping[str, str]) -> str:
    # finish.py:27–29. make_trunk.apr shortens display IDs only.
    if stand in groups:
        return groups[stand]
    if stand.startswith(("W", "M", "N")):
        return "Apron " + (stand[0] if stand.startswith("M") else stand[:2])
    return "unknown:" + stand
