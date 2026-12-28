"""Flight-to-flight comparison. July route_dist.c, newfit.py."""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np

type Row = dict[str, Any]
type Track = list[list[float]]


@dataclass(frozen=True, slots=True)
class PreparedTrack:
    """Precomputed planar coordinates and segment geometry for fast distance queries."""

    xy: Any
    vx: Any
    vy: Any
    dd: Any
    inv_dd: Any
    seg_ok: Any


def prepare_track(track: Track) -> PreparedTrack:
    arr = np.asarray(track, dtype=np.float64)
    xy = np.ascontiguousarray(arr[:, 1:3])
    if len(arr) >= 2:
        diff = np.diff(xy, axis=0)
        vx = np.ascontiguousarray(diff[:, 0])
        vy = np.ascontiguousarray(diff[:, 1])
        dd = vx * vx + vy * vy
        inv_dd = np.where(dd > 0, 1.0 / np.where(dd > 0, dd, 1.0), 0.0)
        seg_ok = (dd <= 480**2) & (dd >= 25) & (np.abs(np.diff(arr[:, 0])) <= 135)
    else:
        empty = np.empty(0, dtype=np.float64)
        vx = vy = dd = inv_dd = empty
        seg_ok = np.empty(0, dtype=bool)
    return PreparedTrack(xy, vx, vy, dd, inv_dd, seg_ok)


def directed_prepared(a: PreparedTrack, b: PreparedTrack) -> list[float]:
    """route_dist.c:4–31. Exact tie-breaking without allocating an interleaved (n, 2m) matrix."""
    n, m = len(a.xy), len(b.xy)
    dx = a.xy[:, 0:1] - b.xy[:, 0]
    dy = a.xy[:, 1:2] - b.xy[:, 1]
    pt_d2 = dx * dx + dy * dy
    pt_idx = pt_d2.argmin(axis=1)
    rows = np.arange(n)
    pt_min = pt_d2[rows, pt_idx]

    if m >= 2:
        x, y = dx[:, :-1], dy[:, :-1]
        proj = x * b.vx + y * b.vy
        valid = b.seg_ok & (proj > 0) & (proj < b.dd)
        h = proj * b.inv_dd
        ux = x - h * b.vx
        uy = y - h * b.vy
        seg_d2 = np.where(valid, ux * ux + uy * uy + 0.008 * b.dd * h * (1.0 - h), np.inf)
        seg_idx = seg_d2.argmin(axis=1)
        seg_min = seg_d2[rows, seg_idx]
        use_seg = (seg_min < pt_min) | ((seg_min == pt_min) & (seg_idx < pt_idx))
        best_d2 = np.where(use_seg, seg_min, pt_min)
        e = np.sqrt(best_d2)
        covered = e <= 100.0
        cov_rows = np.flatnonzero(covered)
        cov_seg = use_seg[cov_rows]
        pos = np.where(cov_seg, seg_idx[cov_rows], pt_idx[cov_rows]).astype(np.float64)
        if np.any(cov_seg):
            seg_rows = cov_rows[cov_seg]
            pos[cov_seg] += h[seg_rows, seg_idx[seg_rows]]
    else:
        e = np.sqrt(pt_min)
        covered = e <= 100.0
        pos = pt_idx[covered].astype(np.float64)

    denom = max(1, m - 1)
    if len(pos) >= 2:
        span = float(pos.max() - pos.min()) / denom
        back = float(np.maximum(0.0, pos[:-1] - pos[1:] - 1.0).sum()) / denom
    else:
        span = 0.0
        back = 0.0
    return [
        float(np.minimum(e, 320.0).sum()) / n,
        len(pos) / n,
        span,
        back,
        float(e.max()),
    ]


def distance_prepared(a: PreparedTrack, b: PreparedTrack) -> list[float]:
    return directed_prepared(a, b) + directed_prepared(b, a)


def directed(a: Any, b: Any) -> list[float]:
    """route_dist.c:4–31. Interleave points and projections for strict-first ties."""
    return directed_prepared(prepare_track(a), prepare_track(b))


def distance(a: Track, b: Track) -> list[float]:
    return distance_prepared(prepare_track(a), prepare_track(b))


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
