"""July agent_tow, agent_tow_gate, agent_tow_finish."""

from typing import Any

from ..reference.admission import D, near, run_dist, stops


def july_guard(d: Any, als: Any) -> str:
    run = run_dist
    d.left, d.right = sorted([d.bl or d.t, d.ed or d.t])
    d.this = [p for p in d.raw if d.left - 15 <= p[0] <= d.right + 15]
    d.more = [p for p in d.raw if (p[0] - (d.bl or d.t)) * d.sg > 60]
    d.xy = als.get(d.s)

    d.oxy = als.get(d.oth.s) if d.oth and d.s != d.oth.s else None
    d.ns = near(*(d.raw[-1] if d.ar else d.raw[0])[1:3], als) if d.raw and als else None
    d.unique = len(set(p[1:3] for p in d.this))
    d.diam = max([D(p, d.this[0]) for p in d.this] or [0])
    d.runnear = min([run(p, d.r) for p in d.this] or [1e9])
    d.pace = max([p[3] for p in d.this] or [0])
    d.movdist = max([D(p, d.more[0]) for p in d.more] or [0])
    d.alto = []
    d.own = []
    d.other = []
    if d.xy:
        d.own = [p for p in d.raw if p[3] <= 5.556 and D(p, d.xy) <= 35]
        d.alto = [
            s
            for s in stops(d.raw, als, sec=15)
            if s[5] <= 25 and s[6] >= 9 and s[4] != d.s and D(d.raw[s[0]], d.xy) > 100
        ]
    if d.oxy and d.xy and D(d.xy, d.oxy) >= 100:
        d.other = [p for p in d.raw if p[3] <= 5.556 and D(p, d.oxy) <= 30]
    d.strong = d.diam >= 400 and d.pace >= 18 and d.runnear <= 180 and d.unique >= 5
    d.hardoff = d.movdist >= 100 and len(set(p[1:3] for p in d.more)) >= 3
    d.othname = d.oth.s if d.oth else None
    d.sdist = round(D(d.raw[-1] if d.ar else d.raw[0], d.xy)) if d.raw and d.xy else None
    d.extra = [
        p
        for p in d.raw
        if d.sg * (p[0] - (d.ed or d.t)) >= -15 and d.sg * (p[0] - (d.bl or d.t)) <= 60
    ]
    d.local = False
    d.push = False
    d.dst = False
    d.alte = False
    d.otherside = False
    d.meaning = False
    if d.xy and d.extra:
        ps = d.extra
        d.minrun = min(run(p, d.r) for p in ps)
        d.radius = max(D(p, d.xy) for p in ps)
        d.ext = max(D(p, ps[0]) for p in ps)
        d.maxspeed = max(p[3] for p in ps)
        d.meaning = len(set(p[1:3] for p in ps)) >= 3 and d.ext >= 35
        d.nearonly = d.minrun >= 180 and max(D(p, d.xy) for p in ps) <= 350 and d.maxspeed <= 25
        d.local = d.meaning and d.nearonly
        d.push = d.meaning and d.minrun >= 180 and d.maxspeed <= 12 and d.radius <= 550
        d.dst = (
            d.actual
            and d.prev == "机坪局部观测"
            and (d.minrun <= 150 or d.radius > 500 or d.maxspeed >= 36)
        )
    if not d.xy and d.extra:
        ps = d.extra
        d.minrun = min(run(p, d.r) for p in ps)
        d.ext = max(D(p, ps[0]) for p in ps)
        d.maxspeed = max(p[3] for p in ps)
        d.meaning = len(set(p[1:3] for p in ps)) >= 3 and d.ext >= 35
        d.local = d.meaning and d.minrun >= 300 and d.ext <= 180 and d.maxspeed <= 12
    if d.raw and d.xy:
        p = d.raw[-1] if d.ar else d.raw[0]
        assert d.ns is not None and d.sdist is not None
        s, h, m = d.ns
        d.alte = h <= 25 and m >= 9 and d.sdist >= 100 and p[3] <= 5.556 and not d.own
        d.otherside = (
            d.othname
            and d.s != d.othname
            and d.oxy
            and D(d.xy, d.oxy) >= 100
            and not d.own
            and d.cs == d.othname
            and d.actual
            and D(p, d.oxy) < 100
            and D(p, d.oxy) < (D(p, d.xy) - 60)
        )
    d.lokal = d.local or d.push
    d.tag = ""
    if d.bad or not d.bl or not d.ed:
        d.tag = "共轨或滑行边界缺失，无法分离"
    elif d.shared:
        d.tag = "多架次共用轨迹，归属待核"
    elif d.otherside or d.other and not d.own:
        d.tag = "轨迹指向过站对侧机位"
    elif d.alte or d.alto:
        d.tag = "低速端点与本站机位冲突"
    elif d.prev == "时窗不相交" and not d.strong:
        d.tag = "路径与滑行时窗分离"
    elif (not d.extra and d.hardoff) or (d.hardoff and d.unique <= 2 and d.runnear >= 180):
        d.tag = "移动集中于轮挡时窗外"
    elif d.lokal or (d.prev == "机坪局部观测" and not d.dst):
        if not d.ar and (getattr(d, "maxspeed", 0) <= 12) and bool(d.xy):
            d.tag = "仅见机坪低速段，可能为推出"
        else:
            d.tag = "仅见机坪局部移动，缺可辨滑行段"
    return d.tag
