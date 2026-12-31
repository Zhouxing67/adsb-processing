"""PEK boundary.py:3–28, v3_eval.py:18–41, v3raw.py:20–41,
v3export.py:18–22,63–65 and pek_confidence_v4.py:14–25.
"""

import collections
import math
import statistics as st
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from scipy import spatial

X, Y = 111195 * math.cos(math.radians(40.0799)), 111195.0
type Point = tuple[float, float, float, float, float]
type Coord = tuple[float, float]


def dist(a, b) -> float:
    return math.hypot((a[1] - b[1]) * 85000, (a[2] - b[2]) * 111195)


def endpoints(pts: list[Point], t: int, ar: bool) -> dict[str, Any]:
    sign = 1 if ar else -1
    g = sorted(
        set(
            p
            for p in pts
            if 0 < sign * (p[0] - t) < (5400 if ar else 7200)
            and -30 <= p[3] <= 65
            and 0 <= p[4] <= 120
            and 116.56 <= p[1] <= 116.63
            and 40.048 <= p[2] <= 40.112
        ),
        reverse=ar,
    )
    dup = collections.Counter(p[0] for p in g)
    g = [p for p in g if dup[p[0]] == 1]
    rec: dict[str, Any] = dict(
        ground_n=len(g),
        end_epoch="",
        end_lon="",
        end_lat="",
        end_kmh="",
        zero_epoch="",
        slow_epoch="",
        move_epoch="",
        stop_n=0,
        stop_span_s=0,
        reach_m=0,
        connected=0,
        anchor_lon="",
        anchor_lat="",
        max_speed_kmh="",
        near_epoch="",
        near_lon="",
        near_lat="",
        jump=0,
    )
    if not g:
        return rec
    a = g[0]
    rec.update(
        end_epoch=int(a[0]),
        end_lon=a[1],
        end_lat=a[2],
        end_kmh=a[4],
        max_speed_kmh=max(x[4] for x in g),
    )
    # Scan from the apron end in the direction of the runway for both operations.
    cluster = []
    for p in g:
        if p[4] > 5.56 or dist(p, a) > 24 or (cluster and abs(cluster[-1][0] - p[0]) > 90):
            break
        cluster.append(p)
    anchor = cluster or [a]
    lon = st.median(p[1] for p in anchor)
    lat = st.median(p[2] for p in anchor)
    ref = (0, lon, lat)
    z = [p for p in cluster if p[4] <= 0.1]
    slow = [p for p in cluster if p[4] <= 3.705]
    boundary = (z or slow or anchor)[-1]
    rec.update(
        anchor_lon=round(lon, 7),
        anchor_lat=round(lat, 7),
        zero_epoch=int(z[-1][0]) if z else "",
        slow_epoch=int(slow[-1][0]) if slow else "",
        stop_n=len(cluster),
        stop_span_s=int(abs(a[0] - anchor[-1][0])),
        reach_m=round(max(dist(p, ref) for p in g), 1),
    )
    moving = [
        p for p in g if sign * (boundary[0] - p[0]) > 0 and (p[4] > 3.705 or dist(p, ref) > 20)
    ]
    if moving:
        b = moving[0]
        rec["move_epoch"] = int(b[0])
        rec["jump"] = int(dist(b, boundary) > max(60, abs(b[0] - boundary[0]) * 22))
    connected = [
        p
        for p in g
        if 0 < sign * (boundary[0] - p[0]) <= 480 and p[4] >= 7.4 and dist(p, ref) >= 80
    ]
    if connected:
        rec["connected"] = 1
    return rec


def assign(r: dict[str, Any]) -> str:

    reported = r["初停机位来源"] == "reported"
    a = int(r["进港近位零速点数"]) >= 1
    d = int(r["离港近位零速点数"]) >= 1
    sep, rad_a, rad_d = [
        float(r[x]) for x in ("机位中心间距米", "进港点距初停机位米", "离港点距后续机位米")
    ]
    assert all(math.isfinite(v) and v >= 0 for v in (sep, rad_a, rad_d))
    radius = max(rad_a, rad_d)
    if reported and sep >= 100 and a and d and radius <= 15:
        return "高"
    if radius <= 20 and (a or d) and (reported or a):
        return "中"
    return "低"


@dataclass(frozen=True, slots=True)
class End:
    stand: str
    original: bool
    source: str
    epoch: int
    kmh: float
    radius: float
    connected: bool
    jump: bool
    zeros: int
    alternate: str

    @property
    def near(self) -> bool:
        return self.kmh <= 3.704 and self.radius <= 20 and self.connected and not self.jump


def distance(a: Coord, b: Coord) -> float:
    return float(np.hypot((a[0] - b[0]) * X, (a[1] - b[1]) * Y))


class StandIndex:
    def __init__(self, anchors: dict[str, Coord]):
        self.anchors = anchors
        self.names = np.array(list(anchors))
        self.tree: Any = getattr(spatial, "cKDTree")(np.array(list(anchors.values())) * [X, Y])

    def observe(
        self, pts: list[Point], t0: int, ar: bool, sta: str, original: bool, source: str
    ) -> End | None:
        rec = endpoints(pts, t0, ar)
        if not rec["ground_n"] or sta not in self.anchors:
            return None
        radius = distance((rec["end_lon"], rec["end_lat"]), self.anchors[sta])
        end = End(
            sta,
            original,
            source,
            rec["end_epoch"],
            rec["end_kmh"],
            radius,
            bool(rec["connected"]),
            bool(rec["jump"]),
            0,
            "",
        )
        if not end.near:
            return end
        seq = sorted(
            set(
                (int(ts), lon, lat, spd)
                for ts, lon, lat, h, spd in pts
                if 65 < (ts - t0) * (1 if ar else -1) < (4200 if ar else 5700)
                and 116.55 < lon < 116.65
                and 40.033 < lat < 40.128
                and -30 <= h <= 60
                and 0 <= spd <= 110
            )
        )
        if not seq:
            return end
        ds, ids = self.tree.query(np.array([[p[1] * X, p[2] * Y] for p in seq]), k=2)
        named = self.names[ids[:, 0]]
        clusters: list[list[Any]] = []
        for j, (t, lon, lat, sp) in enumerate(seq):
            if sp > 3.705 or ds[j, 0] > 20 or ds[j, 1] - ds[j, 0] < 10:
                continue
            if not clusters or clusters[-1][0] != named[j] or t - clusters[-1][2] > 75:
                clusters.append([named[j], t, t, 1, int(sp == 0)])
            else:
                clusters[-1][2] = t
                clusters[-1][3] += 1
                clusters[-1][4] += int(sp == 0)
        alternate = [g for g in clusters if g[0] != sta and g[2] - g[1] >= 10 and g[4] >= 1]
        same = [g for g in clusters if g[0] == sta]

        return replace(
            end, zeros=max([0] + [g[4] for g in same]), alternate="|".join(g[0] for g in alternate)
        )


def decide(
    a: End,
    d: End,
    separation: float,
    dwell: float | None,
    *,
    both_primary: bool,
    shared_track: bool,
) -> tuple[str, str | None]:
    """Scalar v3_eval.detail and v3export selection, followed by V4 on the exported row."""
    if not both_primary or shared_track:
        return "not_usable", None
    if a.stand == d.stand:
        return "same_stand", None
    if not (a.near and d.near):
        return "not_near", None
    if d.epoch <= a.epoch:
        return "endpoint_order", None
    if dwell is None or not 5 <= dwell <= 1440:
        return "dwell", None
    both_original = a.original and d.original
    if separation >= 100:
        category = "原始机位和两端低速位置" if both_original else "推断初停机位和两端低速位置"
    elif both_original and a.zeros > 0 and d.zeros > 0:
        category = "相邻机位两端均有零速位置"
    else:
        return "adjacent_not_supported", None
    grade = assign(
        {
            "初停机位来源": a.source,
            "进港近位零速点数": a.zeros,
            "离港近位零速点数": d.zeros,
            "机位中心间距米": np.round(separation, 1),
            "进港点距初停机位米": np.round(a.radius, 2),
            "离港点距后续机位米": np.round(d.radius, 2),
        }
    )
    return category, grade


def dwell_minutes(aibt: float | None, aobt: float | None) -> float | None:
    # export_times.dt formats to seconds before tow_export.py:136 rounds minutes.
    if aibt is None or aobt is None:
        return None
    return float(np.round((int(aobt) - int(aibt)) / 60, 2))
