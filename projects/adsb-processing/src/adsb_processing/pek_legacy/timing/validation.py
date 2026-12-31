"""PEK sparse_wheel and block_merge validation gates, run on this batch only."""

from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy import spatial


def single_fix(d: Any, t: dict) -> dict[int, float]:
    out = []
    for r in d.itertuples():
        a = r.op == "arrival"
        if r.quality == "low" or not r.physical_primary or not r.runway:
            continue
        pts = t.get(r.movement_id, [])
        if not pts:
            continue
        for mode in (0, 1):

            def allowed(q):
                time, x, z, v = q
                if a:
                    if mode == 0:
                        return -4300 < x < 500 and 170 < v < 350
                    return 600 < x < 2180 and 92 < v <= 340
                if mode == 0:
                    return (
                        260 <= x < 2900
                        and 105 <= v < 365
                        and (z == 0 or abs(z - r.baseline_m) < 30)
                    )
                return 1750 < x <= 5900 and 220 < v < 410 and z != 0 and 20 < z - r.baseline_m < 409

            candidate = [p for p in pts if allowed(p)]
            if not candidate:
                continue
            tt, x, z, v = min(
                candidate, key=lambda p: abs(p[1] - ([100, 1500] if a else [1800, 2900])[mode])
            )
            out.append(
                [
                    r.Index,
                    r.op,
                    mode,
                    r.fold,
                    r.quality,
                    r.runway,
                    r.aircraft_type[:14],
                    r.flight_id[:2],
                    r.event_epoch % 60 == 0,
                    tt,
                    x,
                    v,
                    z - r.baseline_m if z else np.nan,
                    r.baseline_m,
                    tt - r.delta_s,
                ]
            )
    if not out:
        return {}
    f: Any = pd.DataFrame(
        out,
        columns=pd.Index(
            [
                "ix",
                "op",
                "mode",
                "fold",
                "quality",
                "rw",
                "type",
                "carrier",
                "minute",
                "dt",
                "x",
                "speed",
                "h",
                "alt",
                "label",
            ]
        ),
    )
    for c in ["rw", "type", "carrier"]:
        f[c] = f[c].astype("category")
    f["m"] = f.x / f.speed * 3.6
    f["pred"] = np.nan
    records = []
    for (op, mode), group in f.groupby(["op", "mode"]):
        x = group[["rw", "type", "carrier", "x", "speed", "h", "m", "alt"]]
        for k in range(4):
            te = group.fold == k
            tr = group.quality.eq("medium") & ~te & group.label.abs().le(90)
            if not tr.any() or not te.any():
                continue
            model = lgb.LGBMRegressor(
                objective="regression_l1",
                n_estimators=105,
                learning_rate=0.065,
                num_leaves=24,
                min_child_samples=45,
                random_state=63,
                n_jobs=4,
                verbosity=-1,
                deterministic=True,
                force_col_wise=True,
            )
            model.fit(x[tr], group.label[tr])
            f.loc[group.index[te], "pred"] = model.predict(x[te])
        for m in (True, False):
            sub = f.loc[group.index]
            sub = sub[sub.quality.eq("medium") & sub.minute.eq(m)]
            sub = sub.dropna(subset=["pred"])
            err = abs(sub.pred - sub.label)
            base = sub.dt - sub.label
            base = abs(base - base.median())
            records.append(
                dict(
                    op=op,
                    phase=mode,
                    whole_minute=m,
                    n=len(sub),
                    baseline_abs50_s=base.median(),
                    base_abs90_s=base.quantile(0.9),
                    medae_s=err.median(),
                    p90_s=err.quantile(0.9),
                )
            )
    cv = pd.DataFrame(records).round(2)
    q = f[f.quality.eq("raw")].merge(
        cv, left_on=["op", "mode", "minute"], right_on=["op", "phase", "whole_minute"]
    )
    q["delta"] = q.dt - q.pred
    q = q[
        q.delta.abs().lt(425)
        & q.p90_s.lt(q.base_abs90_s)
        & q.x.between(-4100, 5500)
        & ((q.op != "departure") | (q["mode"] == 0) | (q.h < 360))
    ]
    result = {}
    for ix, group in q.groupby("ix"):
        delta = group.delta
        if delta.max() - delta.min() > 18:
            continue
        r = d.iloc[int(ix)]
        ar = r.operation == "arrival"
        shift = round(delta.median())
        elapsed = (r.edge_cal_epoch - r.event_epoch - shift) * (1 if ar else -1)
        if pd.notna(elapsed) and not (18 <= elapsed <= 140 if ar else 32 <= elapsed <= 255):
            continue
        if (r.merged_block - r.event_epoch - shift) * (1 if ar else -1) <= 120:
            continue
        if (
            abs(delta.median()) <= 175
            or pd.notna(elapsed)
            or len(delta) > 1
            or r.geo_method
            in ("delayed_centerline", "centerline_roll", "approach_extension", "climb_extension")
        ):
            result[int(ix)] = shift
    return result


def select_remaining(z: Any) -> dict[int, tuple[str, float]]:
    """Only enable neighbourhoods beating prior MAE, median and p90 on withheld cuts."""
    out = {}
    for mode, old in [("known", "base"), ("masked", "masked_base")]:
        if mode not in z:
            continue
        h = z[z[mode].notna()].copy()
        for arr in (False, True):
            a = h[h.arrival.eq(arr) & h.gap.notna() & h[old].notna()].copy()
            u = h[h.arrival.eq(arr) & h.gap.isna()].copy()
            if len(a) < 45 or u.empty:
                continue
            tree: Any = getattr(spatial, "cKDTree")(a[["x", "y"]])
            u["nearby"] = tree.query(u[["x", "y"]], k=12)[0][:, -1] < 160
            for tab in (a, u):
                tab["speed"] = np.digitize(tab.v, [7.5, 20, 40])
                tab["range"] = (
                    np.digitize(tab.dist, [55, 125, 250, 500, 1000, 2000, 3000, 4000])
                    if mode == "known"
                    else np.digitize(tab.duration, [180, 420, 720, 1200])
                )
                tab["bounded"] = tab[old].eq(0) if tab is a else tab.corrected
            cols = ["range", "speed", "bounded"]
            enabled = []
            for key, r in a.groupby(cols):
                if r.ix.nunique() < 45:
                    continue
                prior = (r[old] - r.gap).abs()
                error = (r[mode] - r.gap).abs()
                if (
                    error.mean() < prior.mean()
                    and error.median() < prior.median()
                    and error.quantile(0.9) < prior.quantile(0.9)
                ):
                    enabled.append(key)
            use = (
                u.set_index(cols).index.isin(enabled)
                & u.nearby
                & u[mode].add(u.duration).between(100, 3600 if arr else 5400)
            )
            if mode == "known":
                use &= u[mode] * 22 + 35 >= u.dist
            for row in u[use].itertuples():
                out[int(row.ix)] = (
                    "taxi_remaining_stand" if mode == "known" else "taxi_remaining_location",
                    row.duration + round(getattr(row, mode)),
                )
    return out
