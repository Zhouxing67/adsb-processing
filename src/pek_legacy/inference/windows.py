"""In-memory ports of july/getwin2."""

import math
from collections import Counter
from typing import Any

from ..reference.admission import D, E, L, N, axis, base, ground, v
from .comparison import Row
from .guards import july_guard


def endpoints(s, r, vr, cs, cr, diag, candidate, bad, actual, flags):
    """combine.py:105–124 and finish.py:35,96 with available evidence."""
    if not s and candidate:
        s = candidate
        flags.append("过站推断机位")
    if len({x for x in (s, cs) if x}) > 1:
        flags.append("机位分歧")
    if len({x for x in (r, vr, cr) if x}) > 1:
        flags.append("跑道分歧")
    stand = s or (cs if not bad else "") or ""
    runway = r or vr or ((cr or diag) if not bad else "") or ""
    if actual and (stand != cs or runway != cr):
        flags.append("路径端点待核")
    return stand, runway


def seg(j, p):
    x, y = (p[1] - 116.6) * E, (p[2] - 40.08) * N
    xx, yy = base[j]
    vx, vy = v[j]
    u = (x - xx) * vx + (y - yy) * vy
    dist = math.hypot(max(0, -u, u - L[j]), (y - yy) * vx - (x - xx) * vy)
    return dist


def zone(p):
    return ((p[1] - 116.6) * E, (p[2] - 40.08) * N)


def lseq(ps):
    if all(p[0] < q[0] and D(p, q) <= 40 * (q[0] - p[0]) + 45 for p, q in zip(ps, ps[1:])):
        return ps
    partial = []
    for i, p in enumerate(ps):
        prev = max(
            (
                partial[j]
                for j in reversed(range(i))
                if ps[j][0] < p[0] and D(p, ps[j]) <= 40 * (p[0] - ps[j][0]) + 45
            ),
            key=len,
            default=[],
        )
        partial.append(prev + [p])
    return max(partial, key=len, default=[])


def july_window(d: Any, raw: Any, als: Any, donor: bool) -> Row:
    d.raw = ground(raw, d.t, d.sg)
    if not donor:
        d.guard = july_guard(d, als)
    ps = d.raw if d.ed and d.bl and not d.bad else []
    lo, hi = sorted((d.ed or 0, d.bl or 0))
    cut = [p for p in ps if lo <= p[0] <= hi]
    alt = None
    if not donor and len(cut) < 3 and d.bl and d.ed and d.t and not d.bad:
        altps = [
            p
            for p in raw
            if lo <= p[0] <= hi
            and 116.55 < p[1] < 116.65
            and 40.033 < p[2] < 40.128
            and 0 < p[3] <= 200
            and 0 <= p[4] <= 95
        ]
        if altps:
            h, n = Counter(p[3] for p in altps).most_common(1)[0]
            hpts = sorted(set((int(p[0]), p[1], p[2], p[-1]) for p in altps if p[3] == h))
            if (
                len(hpts) >= 6
                and hpts[-1][0] - hpts[0][0] >= 90
                and min(p[3] for p in hpts) <= 12
                and d.s in als
                and D(hpts[-1 if d.ar else 0], als[d.s]) <= 165
            ):
                cut = hpts
                alt = h
    t = lseq(cut)
    if donor:
        # Restrict donors to both the matching and taxi windows.
        model = [p for p in t if d.start <= p[0] <= d.end]
        if len(model) < 5:
            model = lseq([p for p in cut if d.start <= p[0] <= d.end])
        t = model
    if not d.ar:
        t = t[::-1]
    idx = next(k for k, u in enumerate(axis) if d.r in u[:2])
    s = als.get(d.s)
    dr = round(seg(idx, t[0]), 1) if t else None
    ds = round(D(t[-1], s), 1) if s and t else None
    pos = [[p[0], round(zone(p)[0], 1), round(zone(p)[1], 1), round(p[-1], 2)] for p in t]
    end = round(max((D(p, s) for p in t), default=0), 1) if s else None
    rad = round(max((D(p, t[0]) for p in t), default=0), 1)
    off1 = abs(t[0][0] - d.ed) if t else None
    off2 = abs(t[-1][0] - d.bl) if t else None
    tags = d.F
    flags = []
    if d.bad or d.shared or "共轨主记录" in tags:
        flags.append("共轨")
    if any(
        x in tags
        for x in [
            "跑道轨迹分歧",
            "跑道轴线分歧",
            "跨月轴线分歧",
            "机位轨迹分歧",
            "定时轴线分歧",
            "多次越界",
        ]
    ):
        flags.append("轨迹端点分歧")
    return dict(
        ps=pos,
        alt=alt,
        s=zone(s) if s else None,
        d=ds,
        r=dr,
        maxs=end,
        rad=rad,
        o1=off1,
        o2=off2,
        raw=len(cut),
        alln=len(ps),
        flags=flags,
        tags=tags,
        orig=d.cls,
        edge=d.es,
        arr=d.ar,
        bad=d.bad,
        conflict=(d.cs or "", d.cr or "") if d.actual else None,
    )
