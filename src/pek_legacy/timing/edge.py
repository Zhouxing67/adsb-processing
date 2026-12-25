"""PEK edge_b and edge_train. Learn timing offsets inside observed brackets."""

import math
from dataclasses import replace
from datetime import timedelta
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

from flight.timing.models import TimeFlight
from flight.timing.resolution import Estimates
from flight.timing.runway import EventEstimate, RunwayTimePoint


def interp(a, b, half, length):
    # a/b = oriented time, oriented along-runway coordinate, signed cross, speed, altitude
    dt = b[0] - a[0]
    f = 1.0
    side = "side"
    if abs(b[2]) > half:
        f = (math.copysign(half, b[2]) - a[2]) / (b[2] - a[2])
    if b[1] > length and b[1] > a[1]:
        frac = (length - a[1]) / (b[1] - a[1])
        if frac < f:
            f = frac
            side = "end"
    if not 0 <= f <= 1:
        return None
    rate = math.hypot(a[1] - b[1], a[2] - b[2]) / dt
    if rate > 65 or rate < 0.25:
        return None
    # Apply acceleration only for plausible endpoint speeds.
    va, vb = a[3], b[3]
    dur = f
    if va + vb > 5 and abs(va - vb) > 1 and 0.45 < rate / ((va + vb) / 7.2) < 1.85:
        dur = (math.sqrt(max(0, va * va + f * (vb * vb - va * va))) - va) / (vb - va)
        dur = 0.5 * f + 0.5 * dur
    return a[0] + dur * dt, a[1] + f * (b[1] - a[1]), a[2] + f * (b[2] - a[2]), side


def xf(g):
    f = g[["gap_s", "u0", "u1", "q0", "q1", "in_speed", "out_speed"]].copy()
    f["du"] = (g.u1 - g.u0).abs()
    f["dq"] = (g.q0 - g.q1).abs()
    f["speed"] = np.hypot(f.du, f.dq) / g.gap_s * 3.6
    f["dist0"] = g.q0.abs()
    f["dist1"] = g.q1.abs()
    f["ratio"] = g.linear / g.gap_s
    f["rw"] = pd.Categorical(g.rw, categories=["01", "19", "36L", "36R", "18L", "18R"])
    return f


type Example = tuple[
    int, str, str, int, float, float, float, float, float, float, float, float, float, float
]


class Calibration:
    def __init__(self) -> None:
        self.rows: list[Example] = []

    def collect(
        self,
        f: TimeFlight,
        event: EventEstimate,
        points: list[RunwayTimePoint],
        le: float,
        h: float,
    ) -> None:
        if not event.time or not event.lower or not event.upper or not f.event.time or not f.runway:
            return
        ar = f.event.movement == "arrival"
        sg = 1 if ar else -1
        t = f.event.time.timestamp()
        tm = (event.time.timestamp() - t) * sg
        track = [
            (
                (p.timestamp.timestamp() - t) * sg,
                p.along_m if ar else le - p.along_m,
                p.lateral_m,
                p.speed_kt * 1.852,
                p.altitude_m,
            )
            for p in points
            if p.speed_kt is not None
            and p.altitude_m is not None
            and -250 <= p.altitude_m <= 350
            and p.speed_kt * 1.852 <= 500
            and -160 < (p.timestamp.timestamp() - t) * sg < 520
        ]
        if not ar:
            track.reverse()
        start, end = (event.lower, event.upper) if ar else (event.upper, event.lower)
        for i, (a, b) in enumerate(zip(track, track[1:], strict=False)):
            if a[0] != (start.timestamp() - t) * sg or b[0] != (end.timestamp() - t) * sg:
                continue
            dt = b[0] - a[0]
            head = (f.event.pk, f.event.movement, f.runway, int((t + 28800) // 86400) % 4, dt)
            if dt >= 13:
                self.rows.append(
                    (
                        *head,
                        dt,
                        tm - a[0],
                        math.nan,
                        a[1] if ar else le - a[1],
                        b[1] if ar else le - b[1],
                        a[2],
                        b[2],
                        a[3],
                        b[3],
                    )
                )
            linked = "support_roll" in event.reasons
            if (
                dt <= 12
                and linked
                and a[3] <= (155 if ar else 110)
                and b[1] - a[1] < 350
                and abs(b[2]) < 180
            ):
                for step, step2 in [
                    (1, 0),
                    (0, 1),
                    (1, 1),
                    (2, 0),
                    (0, 2),
                    (1, 2),
                    (2, 1),
                    (2, 3),
                    (3, 2),
                    (3, 4),
                    (5, 2),
                    (2, 5),
                    (3, 6),
                    (6, 3),
                    (4, 5),
                    (3, 7),
                    (6, 5),
                    (2, 8),
                ]:
                    if i - step < 0 or i + 1 + step2 >= len(track):
                        continue
                    c = track[i - step]
                    e = track[i + 1 + step2]
                    if (
                        c[1] < 0
                        or c[1] > le
                        or abs(c[2]) > h
                        or (abs(e[2]) <= h and e[1] <= le)
                        or e[0] - c[0] > 120
                        or e[0] - c[0] < 13
                        or c[3] > 215
                        or e[3] > 98
                        or abs(e[2]) > 360
                        or e[1] - c[1] > 1450
                        or e[1] < c[1] - 50
                    ):
                        continue
                    alt = interp(c, e, h, le)
                    if alt:
                        self.rows.append(
                            (
                                *head,
                                int(e[0] - c[0]),
                                round(alt[0] - c[0], 2),
                                round(tm - c[0], 2),
                                round(c[1] if ar else le - c[1], 2),
                                round(e[1] if ar else le - e[1], 2),
                                round(c[2], 2),
                                round(e[2], 2),
                                c[3],
                                e[3],
                            )
                        )
            break

    def apply(self, results: dict[int, Estimates]) -> None:
        if not self.rows:
            return
        d: Any = pd.DataFrame(
            self.rows,
            columns=pd.Index(
                "id op rw fold dense_gap gap_s linear truth u0 u1 q0 q1 in_speed out_speed".split()
            ),
        )
        self.rows.clear()
        features = xf(d)
        for op in ("arrival", "departure"):
            for fold in range(4):
                tr = d.op.eq(op) & d.fold.ne(fold) & d.truth.notna()
                use = d.op.eq(op) & d.fold.eq(fold) & d.truth.isna()
                if tr.sum() < 90 or not use.any():
                    continue
                reg = lgb.LGBMRegressor(
                    objective="regression_l1",
                    n_estimators=125,
                    learning_rate=0.065,
                    num_leaves=30,
                    min_child_samples=45,
                    random_state=73,
                    n_jobs=4,
                    verbosity=-1,
                    deterministic=True,
                    force_col_wise=True,
                )
                reg.fit(features[tr], (d.truth - d.linear)[tr])
                offsets = (d.linear[use] + reg.predict(features[use])).clip(
                    lower=0.1, upper=d.gap_s[use] - 0.1
                )
                for pk, v in zip(d.id[use], offsets, strict=True):
                    r = results[pk]
                    start = r.edge.lower if op == "arrival" else r.edge.upper
                    assert start
                    r.edge = replace(
                        r.edge,
                        time=start + timedelta(seconds=v if op == "arrival" else -v),
                        reasons=(*r.edge.reasons, "edge_calibrated"),
                        source="model_estimated",
                        confidence="low",
                    )
