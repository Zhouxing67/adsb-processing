"""PEK window filters and grading adapted to directed route candidates."""

from collections.abc import Sequence
from math import dist

type Fix = tuple[float, float, float]


def connected(points: Sequence[Fix]) -> list[int]:
    """Longest chronological chain within the PEK 40 m/s + 45 m jump envelope."""
    if not points:
        return []

    def valid(i: int, j: int) -> bool:
        dt = points[j][0] - points[i][0]
        return dt > 0 and dist(points[i][1:], points[j][1:]) <= 40 * dt + 45

    if all(valid(i - 1, i) for i in range(1, len(points))):
        return list(range(len(points)))
    lengths = [1] * len(points)
    prev = [-1] * len(points)
    for j in range(1, len(points)):
        for i in range(j - 1, -1, -1):
            if lengths[i] + 1 > lengths[j] and valid(i, j):
                lengths[j] = lengths[i] + 1
                prev[j] = i
                if lengths[j] == j + 1:
                    break
    k = lengths.index(max(lengths))
    chain = []
    while k >= 0:
        chain.append(k)
        k = prev[k]
    return chain[::-1]


def slim(points: Sequence[Fix]) -> list[int]:
    kept: list[int] = []
    for i, p in enumerate(points):
        if not kept or dist(p[1:], points[kept[-1]][1:]) >= 25:
            kept.append(i)
    if len(kept) > 1 and dist(points[kept[-1]][1:], points[-1][1:]) > 5:
        kept[-1] = len(points) - 1
    return kept


def cost(md: float, hit: float, rev: float, rhit: float, back: float) -> float:
    # Drop the donor-only penalty. These are route lines, not donor flights.
    return 0.82 * md + 0.18 * rev + 35 * back + 32 * (1 - hit) + 8 * (1 - rhit)


def grade(
    n: int,
    rad: float,
    md: float,
    hit: float,
    rev: float,
    rhit: float,
    back: float,
    span: float,
    support: int,
    gap: float | None,
) -> str | None:
    """Keep PEK geometric gates. Use independent Stem cost separation instead of votes."""
    if n < 3 or rad < 240 or back > 0.28 or span < 0.12 or (gap is not None and gap < 4):
        return None
    if (
        n >= 6
        and rad >= 500
        and md <= 15
        and hit >= 0.87
        and rev <= 50
        and rhit >= 0.80
        and back < 0.12
        and support >= 3
        and (gap is None or gap >= 12)
    ):
        return "high"
    if (
        n >= 4
        and rad >= 300
        and md <= 25
        and hit >= 0.80
        and rev <= 85
        and rhit >= 0.68
        and back <= 0.2
        and (support >= 2 or md <= 12)
    ):
        return "medium"
    if n >= 4 and rad >= 280 and md <= 36 and hit >= 0.74 and rev <= 125 and rhit >= 0.55:
        return "low"
    if n >= 3 and rad >= 280 and md <= 18 and hit >= 0.85 and rev <= 155 and support >= 2:
        return "low"
    return None
