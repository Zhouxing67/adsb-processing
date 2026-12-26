"""Only entry point to the ported PEK inference rules."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import dist
from typing import cast

from path_map.inference.geometry import XY, Fit, Grade
from path_map.quality.kinematic import TimedPoint
from pek_legacy.inference import rules


@dataclass(frozen=True, slots=True)
class Track:
    connected: tuple[TimedPoint, ...]
    points: tuple[XY, ...]
    radius: float
    dropped: int


def prepare(points: Sequence[TimedPoint], arrival: bool) -> Track:
    raw = [(p.timestamp.timestamp(), p.x_m, p.y_m) for p in points]
    indices = rules.connected(raw)
    clean = tuple(points[i] for i in indices)
    if not arrival:
        indices.reverse()
    oriented = [raw[i] for i in indices]
    kept = rules.slim(oriented)
    if not arrival:
        kept.reverse()
    xy = tuple((oriented[i][1], oriented[i][2]) for i in kept)
    radius = max((dist(p[1:], oriented[0][1:]) for p in oriented), default=0.0)
    return Track(clean, xy, radius, len(raw) - len(clean))


def cost(f: Fit) -> float:
    return rules.cost(f.md, f.hit, f.rev, f.rhit, f.back)


def grade(track: Track, f: Fit, support: int, gap: float | None) -> Grade | None:
    value = rules.grade(
        len(track.points), track.radius, f.md, f.hit, f.rev, f.rhit, f.back, f.span, support, gap
    )
    return cast(Grade | None, value)
