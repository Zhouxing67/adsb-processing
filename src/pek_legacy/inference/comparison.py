"""Flight-to-flight comparison. July route_dist.c, newfit.py."""

import math
from collections import Counter, defaultdict
from typing import Any

import numpy as np

type Row = dict[str, Any]
type Track = list[list[float]]


def directed(a: Any, b: Any) -> list[float]:
    """route_dist.c:4–31. Interleave points and projections for strict-first ties."""
    n, m = len(a), len(b)
    delta = a[:, None, 1:3] - b[None, :, 1:3]
    dx, dy = delta[:, :, 0], delta[:, :, 1]
    scores = np.full((n, 2 * m), np.inf)
    scores[:, ::2] = dx * dx + dy * dy
    vx, vy = np.diff(b[:, 1:3], axis=0).T
    dd = vx * vx + vy * vy
    x, y = dx[:, :-1], dy[:, :-1]
    proj = x * vx + y * vy
    valid = (dd <= 480**2) & (dd >= 25) & (abs(np.diff(b[:, 0])) <= 135) & (proj > 0) & (proj < dd)
    h = proj / np.where(dd > 0, dd, 1.0)
    ux, uy = x - h * vx, y - h * vy
    scores[:, 1:-1:2] = np.where(valid, ux * ux + uy * uy + 0.008 * dd * h * (1 - h), np.inf)
    choices = scores.argmin(axis=1)
    e = np.sqrt(scores[np.arange(n), choices])
    covered = e <= 100
    c = choices[covered]
    pos = (c // 2).astype(float)
    mask = c % 2 == 1
    pos[mask] += h[np.flatnonzero(covered)[mask], c[mask] // 2]
    denom = max(1, m - 1)
    span = float(np.ptp(pos)) / denom if len(pos) >= 2 else 0.0
    back = sum(max(0.0, lft - right - 1) for lft, right in zip(pos, pos[1:]))
    return [
        sum(np.minimum(e, 320).tolist()) / n,
        len(pos) / n,
        span,
        float(back) / denom,
        float(e.max()),
    ]


def distance(a: Track, b: Track) -> list[float]:
    x, y = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return directed(x, y) + directed(y, x)


def slim(ps):
    t = []
    for p in ps:
        if not t or (p[1] - t[-1][1]) ** 2 + (p[2] - t[-1][2]) ** 2 >= 625:
            t.append(p)
    if len(t) > 1 and math.dist(t[-1][1:3], ps[-1][1:3]) > 5:
        t[-1] = ps[-1]
    return t


def july_fit(ref: Any, joins: list[int], dists: list[list[float]]) -> Row:
    mat: Any = np.array(dists)
    q = mat.T
    s1 = (
        q[0] * 0.82
        + q[5] * 0.18
        + np.minimum(1, q[3]) * 35
        + np.minimum(1, q[8]) * 8
        + (1 - q[1]) * 32
        + (1 - q[6]) * 8
    )
    m0 = s1
    tmp = 15
    decay = 0.55
    tag = {j: ref[j][5] for j in joins}
    pid = {j: ref[j][6] for j in joins}
    m = min(m0)

    def rank(arr):
        z = defaultdict(float)
        stats = Counter()
        for j, val in zip(joins, m0):
            x = arr[j]
            z[x] += math.exp((m - val) / tmp)
            stats[x] += 1
        z = {
            k: v ** (1 - decay) * max(0.0001, v / stats[k]) ** decay * stats[k] ** (0.55 * decay)
            for k, v in z.items()
        }
        z = sorted(z.items(), key=lambda r: -r[1])
        route, top = z[0]
        return route, top / sum(v for k, v in z), stats[route], len(stats)

    main, ratio, n, nr = rank(tag)
    cand = [j for j, u in enumerate(joins) if tag[u] == main]
    other = [m0[j] for j, u in enumerate(joins) if tag[u] != main]
    z = cand[np.argmin(m0[cand])]
    j = joins[z]
    d = mat[z]
    cnt = Counter(pid[u] for u in joins if tag[u] == main)
    gap = round(min(other) - m0[z], 1) if other else None
    mp: Any = Counter()
    for u in cand:
        mp[pid[joins[u]]] += math.exp((m0[z] - m0[u]) / tmp)
    fp, sp = mp.most_common(1)[0]
    if fp != pid[j]:
        z = min((v for v in cand if pid[joins[v]] == fp), key=lambda k: m0[k])
        j = joins[z]
        d = mat[z]
    return dict(
        main=main,
        n=n,
        nt=len(joins),
        ratio=round(ratio, 5),
        nc=nr,
        j=int(j),
        full=pid[j],
        pn=cnt[fp],
        pr=round(sp / sum(mp.values()), 4),
        pc=len(mp),
        gap=gap,
        md=round(d[0], 2),
        hit=round(d[1], 4),
        span=round(d[2], 4),
        back=round(d[3], 4),
        rev=round(d[5], 2),
        rhit=round(d[6], 4),
        rsp=round(d[7], 4),
        cost=round(m0[z], 1),
    )


def pooled(ref: Any, js: list[int], distances: list[list[float]]) -> Row:
    t: Any = np.array(distances)
    d = t.T
    jj = np.array(js)
    ss = (
        0.65 * d[0]
        + 0.35 * d[5]
        + np.minimum(1, d[3]) * 28
        + np.minimum(1, d[8]) * 12
        + (1 - d[1]) * 25
        + (1 - d[6]) * 10
    )
    ranks = ss.argsort()
    mass: Any = Counter()
    support = Counter()
    for k in ranks:
        u = int(jj[k])
        m = ref[u][5]
        den = math.exp((ss[ranks[0]] - ss[k]) / 11)
        mass[m] += den
        if ss[k] < ss[ranks[0]] + 18:
            support[m] += 1
    main = mass.most_common(1)[0][0]
    ratio = mass[main] / sum(mass.values())
    n = next(z for z in ranks if ref[int(jj[z])][5] == main)
    gap = next((ss[z] - ss[n] for z in ranks if ref[int(jj[z])][5] != main), None)
    return dict(
        main=main,
        ratio=round(ratio, 4),
        support=support[main],
        j=int(jj[n]),
        md=round(d[0][n], 2),
        hit=round(d[1][n], 4),
        rev=round(d[5][n], 2),
        rhit=round(d[6][n], 4),
        back=round(d[3][n], 3),
        span=round(d[2][n], 3),
        gap=gap,
        nt=len(js),
    )
