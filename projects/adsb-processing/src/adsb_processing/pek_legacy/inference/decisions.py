"""Original decision functions with per-query bindings in place of file globals."""

from collections import Counter
from typing import Any

from .comparison import Row


# source/july/decide.py:5-110. Flight keys replace spreadsheet row indices.
def july(
    i: int,
    a: Any,
    tr: Any,
    w: Any,
    old: Any,
    donors: Any,
    exact: Any,
    bad: Any,
    new: Any,
    nb: Any,
    rs: Any,
    pool2: Any,
) -> Row:
    def od(j):
        return a[j][3], a[j][9], a[j][10]

    def note(d):
        return "、".join(dict.fromkeys(y for y in d if y))

    def status(i):
        r = a[i]
        d = w[i]
        ps = d["ps"]
        cnt = len(tr[i])
        radius = d["rad"]
        gap = d["r"]
        pos = d["d"]
        flag = d["tags"]
        risk = bad.get(r[0])
        typ = r[17]
        if r[0] in bad:
            return risk
        if typ == "机坪局部观测":
            return "原观测局限机坪，时窗内证据不足"
        if d["bad"] or "共轨" in d["flags"] or not r[14]:
            return "共轨或时间缺失"
        if set(flag) & {"跑道轨迹分歧", "跑道分歧", "定时轴线分歧", "多次越界", "跨月轴线分歧"}:
            return "跑道或滑行时段存在分歧"
        if pos is not None and pos > 80 + 10 * d["o2"]:
            return "机位端距离与轮挡时差不符"
        if gap is not None and gap > 150 + 20 * d["o1"]:
            return "跑道端距离与边界时差不符"
        if "机位轨迹分歧" in flag and (pos is None or pos > 65):
            return "机位与轨迹不一致"
        if "共轨主记录" in flag:
            return "共轨待核"
        if d["raw"] > len(ps) + max(2, len(ps) * 0.15):
            return "轨迹跳变较多"
        if r[12] == "疑似拖拽" or typ == "轮挡附近待核":
            if cnt < 5 or radius < 400 or gap is None or gap > 220 or pos is None or pos > 100:
                return "轮挡或换位有疑点，滑行两端证据不足"
        if r[12] == "异位待核" and (
            not cnt
            or gap > 350
            or (pos is None and radius < 700)
            or (pos is not None and pos > 180)
        ):
            return "过站异位，滑行两端证据不足"
        if "路径端点待核" in flag and d["conflict"] and d["conflict"][1] != r[10]:
            return "原路径跑道不符"
        if "路径端点待核" in flag and pos is not None and pos > 125:
            return "原机位冲突，缺少本站停点支持"
        if not cnt:
            return ""
        sp = max(p[-1] for p in ps)
        if (
            gap > 210 and (radius < 250 or (d["maxs"] is not None and d["maxs"] <= 350) or sp <= 12)
        ) or (radius < 150 and sp <= 20):
            return "仅见局部低速活动或缺少滑行证据"
        if d["alt"] and (gap > 220 or radius < 500 or pos > 100):
            return "非零高度记录，端点支持不足"
        return ""

    def grade(i, z):
        d = w[i]
        nn = len(tr[i])
        rad = d["rad"]
        same = z["n"]
        md = z["md"]
        hit = z["hit"]
        back = z["back"]
        rat = z["ratio"]
        rev = z["rev"]
        rh = z["rhit"]
        g = z["gap"]
        if nn < 3 or rad < 240 or back > 0.28 or z["span"] < 0.12:
            return None
        if (
            nn >= 6
            and rad >= 500
            and md <= 15
            and hit >= 0.87
            and rev <= 50
            and rh >= 0.80
            and rat >= 0.75
            and back < 0.12
            and z["nt"] >= 3
            and same >= 2
            and (g is None or g >= 4)
        ):
            return "较高"
        if (
            nn >= 4
            and rad >= 300
            and md <= 25
            and hit >= 0.80
            and rev <= 85
            and rh >= 0.68
            and rat >= 0.55
            and back <= 0.2
            and (g is None or g >= -1)
            and (z["nt"] >= 2 or md <= 12)
        ):
            return "中"
        if (
            nn >= 4
            and rad >= 280
            and md <= 36
            and hit >= 0.74
            and rev <= 125
            and rh >= 0.55
            and rat >= 0.5
            and (g is None or g >= -2)
        ):
            return "低"
        if (
            nn >= 4
            and rad >= 300
            and md <= 14
            and hit >= 0.87
            and rev <= 55
            and rh >= 0.8
            and rat >= 0.36
            and g is not None
            and g >= 4
        ):
            return "低"
        if (
            nn >= 3
            and rad >= 280
            and md <= 18
            and hit >= 0.85
            and rev <= 155
            and rat >= 0.72
            and same >= 2
            and (g is None or g >= 1)
        ):
            return "低"
        return None

    def mode(D):
        c = Counter(a[j][5] for j in D)
        if not c:
            return None, 0, 0
        m, t = c.most_common(1)[0]
        return m, t, t / len(D)

    def modeline(i, z):
        r = a[i]
        d = w[i]
        grp = donors[od(i)]
        m, t, f = mode(grp)
        if (
            not m
            or t < 4
            or f < 0.8
            or len(grp) < 5
            or r[12] != "未见换位"
            or d["alt"]
            or r[17] != "仅参考路线"
        ):
            return False
        if set(d["tags"]) & {
            "机位候选分歧",
            "机位分歧",
            "近远属性冲突",
            "起降较原值偏移",
            "轮挡时序或轨迹疑点",
            "时长异常",
            "轮挡差超5分",
        }:
            return False
        if len(tr[i]) >= 4 and d["rad"] >= 300:
            return False
        if z and (z["main"] != m or z["hit"] < 0.80 or z["md"] > 35):
            return False
        if tr[i] and (d["r"] > 210 and d["rad"] < 450):
            return False
        if not tr[i] and d["alln"]:
            return False
        return True

    def poolok(i, r):
        z = rs.get(i)
        return (
            z
            and r["main"] == z["main"]
            and r["hit"] >= 0.8
            and r["md"] <= 20
            and r["rhit"] >= 0.70
            and r["rev"] <= 50
            and r["ratio"] >= 0.8
            and r["support"] >= 2
            and r["back"] < 0.15
            and z["hit"] >= 0.7
            and z["md"] <= 55
            and z["back"] < 0.25
            and (r["gap"] is None or r["gap"] > 2)
        )

    def code(i):
        r = a[i]
        d = w[i]
        group = donors[od(i)]
        md, n, pro = mode(group)
        risk = status(i)
        z = rs.get(i)
        row = dict(
            ident=r[0],
            mode=md,
            mn=n,
            pct=pro if group else None,
            nt=len(group),
            start=r[17],
            reason=None,
            grade=None,
            source=None,
            main=None,
            full=None,
            link=None,
            nn=len(d["ps"]),
            slim=len(tr[i]),
            rad=d["rad"] if d["ps"] else None,
            dist=None,
            hit=None,
            donor=None,
            alt=d["alt"],
            note=None,
        )
        flags = []
        if d["alt"]:
            flags.append("恒定非零高度低速点")
        if r[12] in ("异位待核", "疑似拖拽"):
            flags.append("仅比本次轮挡至跑道边界内的点")
        if d["raw"] > len(d["ps"]):
            flags.append("剔除跳点")
        if "轮挡差超5分" in d["tags"]:
            flags.append("轮挡时刻有分歧")
        if set(d["tags"]) & {"机位分歧", "机位轨迹分歧", "机位候选分歧", "近远属性冲突"}:
            flags.append("机位来源待核")
        if r[17] in ("轮挡附近待核", "起降较原值偏移", "时长异常"):
            flags.append("滑行边界待核")

        def ret(
            reason,
            source=None,
            lev=None,
            main=None,
            full=None,
            link=None,
            donor=None,
            dist=None,
            hit=None,
        ):
            row.update(
                reason=reason,
                source=source,
                grade=lev,
                main=main,
                full=full,
                link=link,
                donor=a[donor][0] if donor is not None else None,
                dist=dist,
                hit=hit,
                note=note(flags) or None,
            )
            return row

        if risk:
            return ret(risk)
        if group and z:
            lev = grade(i, z)
            orig = old[i][9] if old[i][7] == "本架次匹配" else None
            ok = bool(orig in exact and exact[orig][1] == z["main"])
            if (
                not lev
                and ok
                and len(tr[i]) >= 3
                and d["rad"] >= 280
                and z["hit"] >= 0.75
                and z["md"] <= 38
                and z["back"] <= 0.20
                and z["ratio"] >= 0.32
            ):
                lev = "低"
                flags.append("原节点与同机跑候选主段一致")
            if lev:
                if orig and orig in exact and not ok:
                    # Distinguish a weak alternate from a contradictory, previous observed node path
                    if lev == "低" or z["ratio"] < 0.68:
                        return ret("轨迹候选与原节点分歧")
                    flags.append("原节点分歧")
                    lev = "低"
                if (
                    d["alt"]
                    or set(d["tags"])
                    & {
                        "机位分歧",
                        "过站推断机位",
                        "起降较原值偏移",
                        "轮挡时序或轨迹疑点",
                        "机位轨迹分歧",
                        "机位候选分歧",
                        "时长异常",
                        "近远属性冲突",
                    }
                    or r[12] in ("异位待核", "疑似拖拽")
                    or r[17]
                    in (
                        "起降较原值偏移",
                        "轮挡附近待核",
                        "时长异常",
                        "点位跳变",
                        "原路径端点冲突",
                        "近远属性冲突",
                    )
                    or "轮挡差超5分" in d["tags"]
                ):
                    lev = {"较高": "中", "中": "低", "低": "低"}[lev]
                full = (
                    z["full"]
                    if z["pr"] >= 0.70
                    and z["rhit"] >= 0.60
                    and (z["pc"] == 1 or (z["pr"] >= 0.82 and d["d"] is not None and d["d"] <= 110))
                    else None
                )
                if not full:
                    flags.append("仅推主段")
                return ret(
                    "同机跑的滑行航迹支持",
                    "同机跑轨迹推断",
                    lev,
                    z["main"],
                    full,
                    exact[full][2] if full else None,
                    z["j"],
                    z["md"],
                    z["hit"],
                )
        if (
            not group
            and z
            and r[0] in new
            and len(tr[i]) >= 5
            and d["rad"] >= 350
            and z["ratio"] >= 0.5
            and z["hit"] >= 0.76
            and z["md"] <= 40
            and z["rev"] <= 100
            and z["back"] <= 0.18
            and z["rhit"] >= 0.64
            and z["span"] >= 0.35
        ):
            choices = [v for v in new[r[0]] if v["main"] == z["main"]]
            if choices:
                c = choices[0]
                if c["link"] and len(choices) == 1:
                    link = c["link"]
                    flags.append("连接段与主段为推测组合")
                else:
                    link = None
                    flags.append("连接点相容，仅推主段")
                return ret(
                    "机位侧既有走法可接入主路径",
                    "接点与轨迹推断",
                    "低",
                    z["main"],
                    None,
                    link,
                    z["j"],
                    z["md"],
                    z["hit"],
                )
        if (
            not group
            and nb.get(i)
            and len(tr[i]) >= 6
            and d["rad"] >= 500
            and d["r"] <= 240
            and (d["d"] is None or d["d"] <= 95)
        ):
            pairs = nb[i]
            v = pairs[0]
            u = v[0]
            route = a[u][5]
            same = [y for y in pairs if a[y[0]][5] == route and y[1] <= v[1] + 14]
            nxt = min([y[1] for y in pairs if a[y[0]][5] != route] + [95])
            # Validate previous directed edges if a successful source exists.
            org = old[i][9]
            matches = org in exact and exact[org][1] == route
            if (
                (len(same) >= 2 or matches)
                and (nxt - v[1] >= 6 or (matches and nxt - v[1] >= 1))
                and v[1] <= 40
                and v[2] <= 30
                and v[3] >= 0.8
                and v[5] <= 0.15
                and v[7] <= 55
                and v[8] >= 0.76
                and v[4] >= 0.58
            ):
                flags.append("无同机位参照，仅推共用主段")
                return ret(
                    "同机坪近邻走向相似", "邻位轨迹推断", "低", route, None, None, u, v[2], v[3]
                )
        if group and i in pool2 and poolok(i, pool2[i]) and r[17] != "轮挡附近待核":
            p2 = pool2[i]
            flags.append("去机位端约335米后核对，仅推主段")
            return ret(
                "同机跑候选与同主段轨迹一致",
                "主段复核推断",
                "低",
                p2["main"],
                None,
                None,
                p2["j"],
                p2["md"],
                p2["hit"],
            )
        if modeline(i, z):
            return ret("同机跑样本≥5且集中度≥80%，仅推主段", "频次推断", "低", md)
        if not d["ps"]:
            return ret("滑行时窗内无可用地面点")
        if len(tr[i]) < 3 or d["rad"] < 240:
            return ret("移动点数或移动范围不足")
        if not group:
            if r[0] in new:
                return ret("接点可拼但轨迹支持不足")
            return ret("无同机跑参照，邻位证据不足")
        if z and (z["md"] > 36 or z["hit"] < 0.74 or z["back"] > 0.28):
            return ret("轨迹与既有走法偏差较大", donor=z["j"], dist=z["md"], hit=z["hit"])
        if z and z["ratio"] < 0.5:
            return ret("候选主路径难以区分", donor=z["j"], dist=z["md"], hit=z["hit"])
        return ret(
            "时窗内轨迹支持不足",
            donor=z["j"] if z else None,
            dist=z["md"] if z else None,
            hit=z["hit"] if z else None,
        )

    return code(i)
