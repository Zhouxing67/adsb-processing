"""July splice_ext, nearap, poolfit, newcompare."""

import math
from collections import ChainMap, defaultdict
from typing import Any

import numpy as np

from .comparison import (
    PreparedTrack,
    Row,
    Track,
    distance_prepared,
    july_fit,
    pooled,
    prepare_track,
    slim,
)
from .decisions import july


def cut(g: Track, stand: Any) -> Track:
    if not g:
        return []
    bb = stand if stand is not None else g[-1][1:3]
    for k in range(len(g) - 1, -1, -1):
        if math.dist(g[k][1:3], bb) >= 335:
            return g[: k + 1]
    return []


def nearby(js: list[int], ref_prep: dict[int, PreparedTrack], track: PreparedTrack):
    if not js:
        return []
    d = np.array([distance_prepared(track, ref_prep[j]) for j in js]).T
    score = (
        0.6 * d[0]
        + 0.4 * d[5]
        + np.minimum(1, d[3]) * 28
        + np.minimum(1, d[8]) * 12
        + (1 - d[1]) * 25
        + (1 - d[6]) * 10
    )
    ii = np.argsort(score)
    rr = []
    for k in ii:
        j = js[k]
        if score[k] > 85:
            continue
        rr.append([j, round(score[k], 2), *[round(r, 3) for r in d[:, k]]])
    return rr[:50]


class Bank:
    def __init__(self):
        self.ref: dict[int, Any] = {}
        self.od: dict[tuple, list[int]] = defaultdict(list)
        self.near: dict[tuple, list[int]] = defaultdict(list)
        self.main: dict[str, list[int]] = defaultdict(list)
        self.cuts: dict[int, Track] = {}
        self._ref_prep: dict[int, PreparedTrack] = {}
        self._cut_prep: dict[int, PreparedTrack] = {}
        self.exact: dict[str, Any] = {}
        self.splices: dict[tuple, list[Row]] = {}
        self.rows: dict[int, Any] = {}

    def add(
        self,
        pk: int,
        key: tuple,
        stem: str,
        route: str,
        link: str | None,
        shared: bool,
        window: Row,
    ):
        ps = slim(window["ps"])
        if not ps:
            raise ValueError(f"Empty PEK donor flight_pk={pk}")
        self.ref[pk] = [pk, *key, stem, route, ps]
        self._ref_prep[pk] = prepare_track(ps)
        self.rows[pk] = {0: pk, 5: stem, 6: route}
        self.exact[route] = (route, stem, link)
        self.od[key[:3]].append(pk)
        self.main[stem].append(pk)
        clipped = cut(ps, window["s"])
        self.cuts[pk] = clipped
        if len(clipped) >= 4:
            self._cut_prep[pk] = prepare_track(clipped)
        if shared and len(ps) >= 5:
            self.near[key[0], key[2], key[3]].append(pk)

    def predict(self, i: int, key: tuple, q: Row, context: Row) -> Row:
        ref = self.ref
        js = self.od.get(key[:3], [])
        near = self.near.get((key[0], key[2], key[3]), [])
        g = slim(q["ps"])
        g_prep = prepare_track(g) if g else None
        z = p2 = None
        choices = self.splices.get(key, []) if not js else []
        joins = js or list(set(j for c in choices for j in self.main[c["main"]]))
        if g_prep is not None and joins:
            z = july_fit(
                ref, joins, [distance_prepared(g_prep, self._ref_prep[j]) for j in joins]
            )
        candidates = []
        if (
            not js
            and g_prep is not None
            and len(g) >= 6
            and q["rad"] >= 500
            and key[3]
            and (q["d"] is None or q["d"] <= 95)
        ):
            candidates = nearby(
                [
                    j
                    for j in near
                    if ref[j][2] != key[1] and math.dist(g[-1][1:3], ref[j][7][-1][1:3]) <= 360
                ],
                self._ref_prep,
                g_prep,
            )
        clip = cut(g, q["s"])
        if js and len(clip) >= 4 and q["rad"] >= 550:
            pool = [
                j
                for stem in sorted({ref[j][5] for j in js})
                for j in self.main[stem]
                if j in self._cut_prep
            ]
            if pool:
                clip_prep = prepare_track(clip)
                p2 = pooled(
                    ref, pool, [distance_prepared(clip_prep, self._cut_prep[j]) for j in pool]
                )
        # finish.assign:130–147, towrun:88–92, flight15:86–102.
        previous = context["previous"]
        if "路径端点待核" in q["tags"]:
            previous = "原路径端点冲突"
        elif not context["original_class"] and not previous and js and not q["bad"]:
            previous = "仅参考路线"
        row = {
            0: i,
            3: key[0],
            9: key[1],
            10: key[2],
            11: key[3],
            12: context["tow"],
            14: context["seconds"],
            17: previous,
        }
        old = {i: {7: context["original_class"], 9: context["original_route"]}}
        bad = {i: context["guard"]} if context["guard"] else {}

        result = july(
            i,
            ChainMap({i: row}, self.rows),
            {i: g},
            {i: q},
            old,
            self.od,
            self.exact,
            bad,
            {i: choices} if choices else {},
            {i: candidates},
            {i: z} if z else {},
            {i: p2} if p2 else {},
        )
        # newout.py:30–50 checks the selected donor against the original decomposition.
        if result["main"] and result["source"] != "频次推断":
            donor = ref[result["donor"]]
            assert donor[0] != i and donor[5] == result["main"]
            assert (donor[1], donor[3], donor[4]) == (key[0], key[2], key[3])
            if result["source"] == "同机跑轨迹推断":
                assert donor[2] == key[1]
            if result["full"]:
                assert donor[6] == result["full"]
        result.update(nearest=candidates[:1], pooled=p2)
        result.update(
            fit=z,
            stand_m=q["d"],
            runway_m=q["r"],
        )
        return result
