"""PEK July towrawcheck, towrun and towprepare, isolated from CSV/pickle I/O."""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from numba import njit

from ..anchors import IndexedAnchors
from .review import ALLOWED, review

type Point = tuple[int, float, float, float]
type Anchors = Mapping[str, Point]
type Raw = tuple[int, float, float, float, float]
type Stop = tuple[int, int, int, int, str, float, float]

# bound_funcs.py:4-8 and towrun.py:4-9
axis = [
    ("01", "19", 40.058914, 116.617599, 40.092834, 116.612297),
    ("18L", "36R", 40.089359, 116.594833, 40.055527, 116.600166),
    ("18R", "36L", 40.102112, 116.569695, 40.073479, 116.574165),
]
E = 111195.0 * math.cos(math.radians(40.08))
N = 111195.0
base = np.array([((lx - 116.6) * E, (ly - 40.08) * N) for _, _, ly, lx, _, _ in axis])
v = np.array([((ox - lx) * E, (oy - ly) * N) for _, _, ly, lx, oy, ox in axis])
L = np.linalg.norm(v, axis=1)
v /= L[:, None]


@njit(cache=True, fastmath=False, boundscheck=True)
def _runway_offsets(x: float, y: float):
    x = (x - 116.6) * E
    y = (y - 40.08) * N
    offsets = []
    for i in range(len(L)):
        dx, dy = x - base[i, 0], y - base[i, 1]
        vx, vy = v[i, 0], v[i, 1]
        u = dx * vx + dy * vy
        offsets.append((max(0.0, -u, u - L[i]), dy * vx - dx * vy))
    return offsets


def rwydist(x: float, y: float) -> list[float]:
    # CPython's hypot can round differently from the platform libm used by Numba.
    return [math.hypot(a, b) for a, b in _runway_offsets(x, y)]


def run_dist(p: Point, rw: str) -> float:
    return next(d for ab, d in zip(axis, rwydist(p[1], p[2])) if rw in ab[:2])


# rawcheck.py:14
def D(p: Point, q: Point) -> float:
    return math.hypot((q[1] - p[1]) * 85200, (q[2] - p[2]) * 111200)


def ground(raw: Iterable[Raw], event: int, sign: int) -> list[Point]:
    # towrawcheck.get, ordinary monthly source
    return sorted(
        set(
            (int(t), x, y, v)
            for t, x, y, h, v in raw
            if 116.55 < x < 116.65
            and 40.033 < y < 40.128
            and h == 0
            and 0 <= v <= 110
            and -30 <= (t - event) * sign < 3600 * 36
        )
    )


class StandLocations(IndexedAnchors[Point]):
    """July towrawcheck.py:4–10 uses the same stand set for every stop."""

    def __init__(self, anchors: Anchors) -> None:
        super().__init__(
            {s: anchors[s] for s in sorted(anchors)}, lambda p: (p[1] * 85200.0, p[2] * 111200.0)
        )


def near(x: float, y: float, als: Anchors) -> tuple[str, float, float]:
    n = len(als)
    if n <= 8:
        p = (0, x, y, 0.0)
        z = sorted((D(p, q), s) for s, q in als.items())
        return z[0][1], round(z[0][0], 1), round(z[1][0] - z[0][0], 1) if n > 1 else math.inf
    index = als if isinstance(als, StandLocations) else StandLocations(als)
    names = index.names
    assert index.tree is not None
    dists, idxs = index.tree.query((x * 85200.0, y * 111200.0), k=2)
    d0, d1 = float(dists[0]), float(dists[1])
    s0, s1 = names[int(idxs[0])], names[int(idxs[1])]
    if d0 == d1 and s1 < s0:
        s0, s1 = s1, s0
    return s0, round(d0, 1), round(d1 - d0, 1)


def stops(ps: list[Point], als: Anchors, dist=20, sec=60) -> list[Stop]:
    result = []
    i = 0
    while i < len(ps):
        p = ps[i]
        i += 1
        if p[-1] > 1.852:
            continue
        j = i - 1
        while (
            i < len(ps)
            and ps[i][-1] <= 1.852
            and D(ps[i], p) <= dist
            and ps[i][0] - ps[i - 1][0] <= 90
        ):
            i += 1
        if i - j < 3 or ps[i - 1][0] - p[0] < sec:
            continue
        ss, ds, margin = near(p[1], p[2], als)
        result.append((j, i - 1, p[0], ps[i - 1][0], ss, ds, margin))
    return result


@dataclass(frozen=True, slots=True)
class Sample:
    ar: bool
    s: str
    r: str
    start: int
    end: int
    bl: int
    ed: int
    quality: float | None
    maxgap: float | None
    plen: float | None
    F: tuple[str, ...]
    same: bool

    @property
    def sg(self) -> int:
        return 1 if self.ar else -1

    @property
    def span(self) -> int:
        return self.end - self.start

    @property
    def inwin(self) -> int:
        return min(self.end, max(self.ed, self.bl)) - max(self.start, min(self.ed, self.bl))


def assess(d: Sample, points: list[Point], als: Anchors) -> tuple[list[str], dict[str, Any]]:
    flags: list[str] = []
    standdist = rwygap = maxdt = late = early = None
    ap = False
    ps = [p for p in points if d.start <= p[0] <= d.end]
    clip = [p for p in ps if min(d.bl, d.ed) <= p[0] <= max(d.bl, d.ed)]
    # Window consistency and movement beyond the stand-side boundary
    if d.inwin <= 0:
        flags.append("时窗不相交")
    beyond = [p for p in ps if d.sg * (p[0] - d.bl) > 60]
    outdist = max((D(p, beyond[0]) for p in beyond), default=0)
    if len(set(p[1:3] for p in beyond)) >= 3 and outdist >= 100:
        flags.append("轮挡外移动")
    st = stops(ps, als) if d.s in als else []
    alt = [
        v for v in st if v[5] <= 30 and v[4] != d.s and d.s in als and D(als[d.s], ps[v[0]]) > 100
    ]
    if alt:
        flags.append("停点靠近" + alt[0][4])
    if d.s in als and len(ps) >= 5 and len(set(p[1:3] for p in ps)) >= 4:
        radius = max(D(p, als[d.s]) for p in ps)
        far = max(D(p, ps[0]) for p in ps)
        speed = max(p[3] for p in ps)
        rnear = min(min(rwydist(*p[1:3])) for p in ps)
        ap = radius <= 350 and far >= 100 and speed <= 25 and rnear >= 180 and d.span >= 90
        if ap:
            flags.append("机坪局部观测")
    if not ps:
        flags.append("原始点不足")
    if any(
        w in d.F
        for w in [
            "机位轨迹分歧",
            "跑道轨迹分歧",
            "定时轴线分歧",
            "共轨主记录",
            "跨月轴线分歧",
            "跑道轴线分歧",
            "共轨待核",
            "跑道轨迹分歧",
            "机位分歧",
            "跑道分歧",
            "机位候选分歧",
            "机位或跑道分歧",
        ]
    ):
        flags.append("来源或轨迹分歧")
    if clip:
        g, h = (clip[-1], clip[0]) if d.ar else (clip[0], clip[-1])
        standdist = D(g, als[d.s]) if d.s in als else None
        rwygap = run_dist(h, d.r)
        maxdt = max((q[0] - p[0] for p, q in zip(clip, clip[1:])), default=None)
        late = abs(g[0] - d.bl)
        early = abs(h[0] - d.ed)
    if ap:
        res = "机坪局部观测"
    elif d.inwin <= 0:
        res = "时窗不相交"
    elif "轮挡外移动" in flags or alt:
        res = "轮挡附近待核"
    elif "来源或轨迹分歧" in flags:
        res = "其他分歧"
    elif len(clip) < 5 or len(set(p[1:3] for p in clip)) < 4:
        res = "时窗内点不足"
    elif standdist is None:
        res = "无机位坐标"
    elif rwygap is None or late is None or early is None or maxdt is None:
        raise ValueError("incomplete clipped evidence")
    elif standdist > 80 or rwygap > 150 or late > 90 or early > 90:
        res = "端点观测不足"
    elif d.quality is None or d.maxgap is None:
        res = "覆盖或间隔未达标"
    elif d.quality < 0.8 or d.maxgap > 500 or maxdt > 90:
        res = "两端有点但中间稀疏"
    else:
        res = "优先样本"
    if res == "优先样本":
        res = "同位样本" if d.same else "其他双端样本"
    if res == "两端有点但中间稀疏":
        res = "覆盖或间隔未达标"
    metrics: dict[str, Any] = dict(
        first_round=res,
        flags=flags,
        raw_count=len(ps),
        points=len(clip),
        positions=len(set(p[1:3] for p in clip)),
        stand_m=standdist,
        runway_m=rwygap,
        stand_gap_s=late,
        runway_gap_s=early,
        max_interval_s=maxdt,
        second_round=res in ALLOWED,
    )
    if res not in ALLOWED:
        return [res], metrics
    # extras/freeze_july.py:32-36. Both motion statistics use the clipped points.
    jump = max(D(y, x) - 40 * (y[0] - x[0]) for x, y in zip(clip, clip[1:]))
    move = max(D(x, clip[0]) for x in clip)
    metrics.update(jump_m=jump, move_m=move)
    assert rwygap is not None and late is not None and early is not None
    reasons = review(res, d.F, standdist, rwygap, late, early, jump, move, d.bl - d.ed, d.plen)
    metrics["review_reasons"] = reasons
    return reasons, metrics
