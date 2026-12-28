"""PEK block_durations, block_sparse, block_remaining and final_model, in memory.

Projected metres replace PEK's approximate lon/lat scales. Inputs share a dense row index.
"""

from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd


def duration(d: Any) -> tuple[Any, Any]:
    ar = d.operation.eq("arrival")
    sign = np.where(ar, 1, -1)
    ev = d.event_epoch
    utc8 = pd.to_datetime(ev + 28800, unit="s")
    day = (ev + 28800) // 86400
    t = utc8.dt.hour + utc8.dt.minute / 60

    def demand(pool, begin, end):
        a = np.sort(ev[pool])
        return a.searchsorted(ev + end * 60) - a.searchsorted(ev + begin * 60)

    features = pd.DataFrame(
        dict(
            sin=np.sin(t * np.pi / 12),
            cos=np.cos(t * np.pi / 12),
            weekday=utc8.dt.weekday,
            month=utc8.dt.month,
            stand_x=d.sx.astype(float),
            stand_y=d.sy.astype(float),
        )
    )
    for name, lab in [
        ("rwy", d.runway),
        ("stand", d.stand),
        ("carrier", d.flight_id.str[:2]),
        ("type", d.aircraft_type.str.slice(0, 12)),
        ("zone", d.stand.str[:1]),
    ]:
        features[name] = lab.mask(lab.eq("")).astype("category")
    for op, sel in [("a", ar), ("d", ~ar)]:
        for m, n in [(-45, -15), (-15, 0), (0, 15), (15, 45)]:
            features[op + str(m).replace("-", "m")] = demand(sel & d.physical_primary, m, n)
    target = (d.block_supported - ev) * sign
    fit = (
        d.has_transition
        & d.physical_primary
        & target.between(100, 3600)
        & d.assigned_distance.fillna(0).lt(55)
        & d.near_m.le(50)
    )
    # time_model.py:20-28 sorts the three quantiles before taking the median.
    new = features.copy()
    sch = pd.to_datetime(d.scheduled_arrival.where(ar, d.scheduled_departure), errors="coerce")
    new["schedule_gap"] = (utc8 - sch).dt.total_seconds().div(60).clip(-130, 180)
    new["rounded"] = (utc8.dt.second == 0).astype(int)
    new["scheduled_minute"] = sch.dt.minute
    new["scheduled_hour"] = sch.dt.hour
    # Only non-transition observations from other operations are references.
    pool = (
        d.segment_class.isin(["short_extrapolation", "slow_endpoint"])
        & d.physical_primary
        & target.between(100, 3600)
    )
    for op, sel in [("a", ar), ("d", ~ar)]:
        ids = ev[sel & pool].sort_values().index
        tt = ev[ids].to_numpy()
        acc = np.r_[0, target[ids].cumsum()]
        for m in [15, 40]:
            left = tt.searchsorted(ev - m * 60)
            r = tt.searchsorted(ev + m * 60)
            new[op + "ref" + str(m)] = np.divide(
                (acc[r] - acc[left]), r - left, out=np.full(len(d), np.nan), where=(r - left) > 0
            )
            new[op + "num" + str(m)] = r - left
    pred = pd.DataFrame({"fit": fit, "target": target, "fold": day % 4})
    for op, sel in [("arrival", ar), ("departure", ~ar)]:
        for fold in range(4):
            train = sel & fit & (day % 4 != fold)
            test = sel & (day % 4 == fold)
            if not train.any() or not test.any():
                continue
            for key, f, alpha in [
                ("q10", features, 0.1),
                ("base", features, 0.5),
                ("q90", features, 0.9),
                ("new", new, 0.5),
            ]:
                reg = lgb.LGBMRegressor(
                    objective="quantile",
                    alpha=alpha,
                    n_estimators=95,
                    learning_rate=0.055,
                    num_leaves=20,
                    min_child_samples=35,
                    random_state=24,
                    n_jobs=3,
                    verbosity=-1,
                    deterministic=True,
                    force_col_wise=True,
                )
                reg.fit(f[train], target[train])
                pred.loc[test, key] = reg.predict(f[test])
    pred = pred.reindex(columns=["fit", "target", "fold", "base", "new", "q10", "q90"])
    pred["median"] = pred[["q10", "base", "q90"]].median(axis=1, skipna=False)
    return pred, new


def sparse(d: Any, base: Any, f: Any) -> Any:
    x = f.drop(columns=["dref15", "dnum15", "dref40", "dnum40"])
    ev = d.event_epoch
    sel = d.operation.eq("departure")
    idx = ev[sel & d.physical_primary].sort_values().index
    tt = ev[idx].to_numpy()
    base["sparse"] = np.nan
    sch = pd.to_datetime(d.scheduled_departure, errors="coerce")
    ts = (sch - pd.Timestamp("1970-01-01")).dt.total_seconds() - 28800
    scheduled = ts[sel & d.physical_primary].dropna().sort_values().to_numpy()
    delay = f.schedule_gap[idx].fillna(0).clip(-15, 60)
    for i, j in [(-60, -20), (-20, 0), (0, 20), (20, 60)]:
        left = tt.searchsorted(ev + i * 60)
        r = tt.searchsorted(ev + j * 60)
        x["sch" + str(i).replace("-", "m")] = scheduled.searchsorted(
            ev + j * 60
        ) - scheduled.searchsorted(ev + i * 60)
        for name, v in [("late", delay), ("nlate", delay.gt(25).astype(float))]:
            acc = np.r_[0, v.cumsum()]
            x[name + str(i).replace("-", "m")] = np.divide(
                (acc[r] - acc[left]), r - left, out=np.full(len(d), np.nan), where=(r - left) > 0
            )
    for k in range(4):
        train = sel & base.fit & base.fold.ne(k)
        test = sel & base.fold.eq(k)
        if not train.any() or not test.any():
            continue
        for name, f0 in [("sparse", x), ("peer", f.join(x[[c for c in x.columns if c not in f]]))]:
            reg = lgb.LGBMRegressor(
                objective="quantile",
                alpha=0.5,
                n_estimators=120,
                learning_rate=0.05,
                num_leaves=20,
                min_child_samples=35,
                random_state=24,
                n_jobs=3,
                verbosity=-1,
                deterministic=True,
                force_col_wise=True,
            )
            reg.fit(f0[train], base.target[train])
            base.loc[test, name] = reg.predict(f0[test])
    return base


def remaining(d: Any, base: Any, fe: Any, z: Any) -> Any:
    ar = d.operation.eq("arrival")
    ids = z.ix.to_numpy()
    X = fe.iloc[ids].reset_index(drop=True)
    X["duration"] = np.abs(z.t - d.event_epoch.to_numpy()[ids])
    X["spd"] = z.v
    X["cx"] = z.x
    X["cy"] = z.y
    X["dx"] = z.qx - z.x
    X["dy"] = z.qy - z.y
    X["step"] = np.hypot(X.dx, X.dy)
    X["dt"] = abs(z.t - z.qt)
    X["v2"] = X.step / X.dt
    X["rx"] = z.x - X.stand_x
    X["ry"] = z.y - X.stand_y
    X["dist"] = np.hypot(X.rx, X.ry)
    X["progress"] = np.hypot(X.rx + X.dx, X.ry + X.dy) - X.dist
    X["radial"] = X.progress / X.step.clip(lower=1)
    z["dist"] = X.dist
    z["duration"] = X.duration
    z["step"] = X.step
    z["v2"] = X.v2
    z["fold"] = base.fold.to_numpy()[ids]
    z["base"] = np.maximum(0, base.base.to_numpy()[ids] - X.duration)
    z["arrival"] = ar.to_numpy()[ids]
    z["masked_base"] = np.nan
    for mode in ["known", "masked"]:
        f = (
            X
            if mode == "known"
            else X.drop(
                columns=[
                    "stand_x",
                    "stand_y",
                    "stand",
                    "zone",
                    "rx",
                    "ry",
                    "dist",
                    "progress",
                    "radial",
                ]
            )
        )
        for arr in [False, True]:
            use = z.arrival.eq(arr) & z.v.between(1, 70) & X.step.ge(20) & X.v2.between(0.15, 22)
            for k in range(4):
                tr = use & z.gap.notna() & z.fold.ne(k)
                te = (
                    use
                    & z.fold.eq(k)
                    & (z.gap.notna() | (z.dist.notna() if mode == "known" else z.dist.isna()))
                )
                # Validate one-sided estimates on complete dates excluded from each fit.
                if not tr.any() or not te.any():
                    continue
                reg = lgb.LGBMRegressor(
                    objective="regression_l1",
                    n_estimators=95,
                    learning_rate=0.080,
                    num_leaves=28,
                    min_child_samples=50,
                    random_state=24,
                    n_jobs=3,
                    verbosity=-1,
                    deterministic=True,
                    force_col_wise=True,
                )
                reg.fit(f[tr], z.gap[tr])
                z.loc[te, mode] = np.clip(reg.predict(f[te]), 3, 900 if arr else 1800)
                if mode == "masked":
                    # Fair baseline: remove the same stand inputs before predicting total duration.
                    sel = ar.eq(arr)
                    train = sel & base.fit & base.fold.ne(k)
                    b = fe.iloc[:, :19].copy()
                    assert b.columns[-1] == "d15"
                    old = lgb.LGBMRegressor(
                        objective="quantile",
                        alpha=0.5,
                        n_estimators=95,
                        learning_rate=0.055,
                        num_leaves=20,
                        min_child_samples=35,
                        random_state=24,
                        n_jobs=3,
                        verbosity=-1,
                        deterministic=True,
                        force_col_wise=True,
                    )
                    if not train.any():
                        continue
                    old.fit(b[train], base.target[train])
                    test = sel & base.fit & base.fold.eq(k)
                    if not test.any():
                        continue
                    bx = b.loc[test].copy()
                    bx.loc[:, ["stand_x", "stand_y", "stand", "zone"]] = np.nan
                    dt = pd.Series(old.predict(bx), index=bx.index)
                    z.loc[te, "masked_base"] = np.maximum(0, z.ix[te].map(dt) - z.duration[te])
    return z


def runway_duration(d: Any) -> Any:
    ev = d.event_epoch
    actual = d.wheel_epoch
    ar = d.operation.eq("arrival")
    sg = np.where(ar, 1, -1)
    train = d.quality.ne("raw") & d.physical_primary
    hour = ((ev + 28800) % 86400) / 3600
    d["op"] = d.operation
    # PEK final_model: apply a clock shift only if the held-out residuals improve.
    for _, group in d.groupby(["month", "op", ev % 60 == 0]):
        ix = group.index[train[group.index]]
        if d.fold[ix].nunique() < 2:
            continue
        delta = d.delta_s[ix]
        held = delta.copy()
        for k in range(4):
            mask = d.fold[ix] == k
            held.loc[ix[mask]] -= round(delta[~mask].median())
        if (
            held.abs().median() <= delta.abs().median() - 3
            and held.abs().quantile(0.9) <= delta.abs().quantile(0.9) + 1
        ):
            d.loc[group.index, "correction"] = round(delta.median())
    correction = d.correction
    for col in ["p10", "p50", "p90", "baseline"]:
        d[col] = np.nan
    # Use the in-runway or out-of-runway samples only as bounds at application time.
    X = pd.DataFrame(
        dict(
            month=ev.add(28800).floordiv(86400) // 30,
            hour=hour,
            minute=(ev % 60 == 0).astype(int),
            weekday=((ev + 28800) // 86400 + 4) % 7,
        )
    )
    for name, col in [
        ("rwy", d.runway),
        ("area", d.stand.str[0]),
        ("type", d.aircraft_type.str.slice(0, 14)),
        ("carrier", d.flight_id.str[:2]),
        ("stand", d.stand),
        ("route", d.origin.where(ar, d.destination)),
    ]:
        X[name] = col.mask(col.eq("")).astype("category")
    # Neighbours are other movement times on the same runway. No actual edge times are predictors.
    ee = actual.where(d.quality.ne("raw"), ev + correction)
    for name, sel in [("a", ar), ("d", ~ar)]:
        flts = np.sort(ee[sel & d.physical_primary])
        X[name + "30"] = flts.searchsorted(ee + 900) - flts.searchsorted(ee - 900)
        for rw in d.runway.unique():
            if not rw:
                continue
            use = d.runway == rw
            pool = np.sort(ee[use & sel & d.physical_primary])
            now = ee[use]
            X.loc[use, name + "rw"] = pool.searchsorted(now + 900) - pool.searchsorted(now - 900)
            if not len(pool):
                continue
            px = pool.searchsorted(now - 3)
            nx = pool.searchsorted(now + 3)
            X.loc[use, name + "prev"] = np.where(px > 0, np.minimum(now - pool[px - 1], 600), 600)
            X.loc[use, name + "next"] = np.where(
                nx < len(pool), np.minimum(pool[np.minimum(nx, len(pool) - 1)] - now, 600), 600
            )
    X["wheel_m"] = d.wheel_m
    X["wheel_shift"] = (actual - ev).where(d.quality.ne("raw"))
    X["alt_base"] = d.baseline_m
    X["threshold_gap"] = actual - d.threshold_epoch
    X["foot_to_air"] = d.after_epoch - actual
    X["foot_to_roll"] = actual - d.before_epoch
    dur = (d.edge_cal_epoch - actual) * sg
    mask = (
        train
        & dur.between(np.where(ar, 17, 30), np.where(ar, 160, 300))
        & d.confirmed.eq("roll")
        & d.gap_s.le(25)
        & d.edge_method.eq("crossing")
    )

    for op in ("arrival", "departure"):
        a = d.op == op
        for k in range(4):
            tr = a & mask & d.fold.ne(k)
            te = a & d.fold.eq(k)
            if not tr.any() or not te.any():
                continue
            d.loc[te, "baseline"] = (
                d.loc[te, "runway"]
                .map(dur[tr].groupby(d.runway[tr]).median())
                .fillna(dur[tr].median())
            )
            for q, n in [(0.1, "p10"), (0.5, "p50"), (0.9, "p90")]:
                reg = lgb.LGBMRegressor(
                    objective="quantile",
                    alpha=q,
                    n_estimators=110,
                    learning_rate=0.06,
                    num_leaves=22,
                    min_child_samples=55,
                    random_state=34,
                    n_jobs=4,
                    verbosity=-1,
                    deterministic=True,
                    force_col_wise=True,
                )
                reg.fit(X[tr], dur[tr])
                d.loc[te, n] = reg.predict(X[te])
        d.loc[a, ["p10", "p50", "p90"]] = np.sort(d.loc[a, ["p10", "p50", "p90"]].values, axis=1)
    return d
