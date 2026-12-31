"""Only entry point to the ported PEK inference rules."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import dist
from types import SimpleNamespace
from typing import Any, cast

from adsb_processing.airport_surface.routing_types import DirectedEdge
from adsb_processing.flight.inference_store import Evidence
from adsb_processing.flight.models import TimedFix
from adsb_processing.path_map.inference.distance import DistanceIndex, prepare_track
from adsb_processing.path_map.inference.geometry import XY, Fit, Grade, Method, RouteInferenceResult
from adsb_processing.path_map.quality.kinematic import TimedPoint
from adsb_processing.pek_legacy.inference import rules
from adsb_processing.pek_legacy.inference.engine import Bank
from adsb_processing.pek_legacy.inference.splice import Route, splice
from adsb_processing.pek_legacy.inference.windows import axis, endpoints, july_window
from adsb_processing.surface_enrichment.reference.adapter import apron, flags_for, locations


@dataclass(frozen=True, slots=True)
class Track:
    connected: tuple[TimedPoint, ...]
    points: tuple[XY, ...]
    radius: float
    dropped: int


def prepare(points: Sequence[TimedPoint], arrival: bool) -> Track:
    raw = [(p.timestamp.timestamp(), p.x_m, p.y_m) for p in points]
    indices = rules.connected(raw)
    clean = tuple(points[i] for i in indices)
    if not arrival:
        indices.reverse()
    oriented = [raw[i] for i in indices]
    kept = rules.slim(oriented)
    if not arrival:
        kept.reverse()
    xy = tuple((oriented[i][1], oriented[i][2]) for i in kept)
    radius = max((dist(p[1:], oriented[0][1:]) for p in oriented), default=0.0)
    return Track(clean, xy, radius, len(raw) - len(clean))


def cost(f: Fit) -> float:
    return rules.cost(f.md, f.hit, f.rev, f.rhit, f.back)


def grade(track: Track, f: Fit, support: int, gap: float | None) -> Grade | None:
    value = rules.grade(
        len(track.points), track.radius, f.md, f.hit, f.rev, f.rhit, f.back, f.span, support, gap
    )
    return cast(Grade | None, value)


RUNWAYS = {r for pair in axis for r in pair[:2]}
METHODS = {
    "同机跑轨迹推断": "same_od_track",
    "主段复核推断": "stem_recheck",
    "频次推断": "frequency_prior",
    "邻位轨迹推断": "adjacent_stand_track",
    "接点与轨迹推断": "junction_splice",
}
LEVELS = {"较高": "high", "中": "medium", "低": "low"}
TOW = {"same_stand": "未见换位", "suspected_tow": "疑似拖拽", "mismatch_unconfirmed": "异位待核"}


def _raw(fixes: list[TimedFix]):
    return [
        (int(p.timestamp.timestamp()), p.longitude, p.latitude, p.altitude_m, p.speed_kt * 1.852)
        for p in fixes
        if p.altitude_m is not None and p.speed_kt is not None
    ]


def _case(row: Evidence, aprons: Mapping[str, str]):
    m = row.match
    ar = m.movement == "arrival"
    flags = list(dict.fromkeys([*flags_for(m), *row.review.get("source_flags", [])]))
    if row.stand_conflict:
        flags.append("机位分歧")
    if row.runway_conflict:
        flags.append("跑道分歧")
    actual = m.status == "success"
    bad = m.track_role in ("secondary", "unresolved")
    stand, runway = endpoints(
        m.stand_ref,
        m.runway_ref,
        m.time_axis,
        m.matched_stand,
        m.matched_runway,
        row.diagnostic_runway,
        None if row.admitted else row.candidate,
        bad,
        actual,
        flags,
    )
    if m.time_axis == runway and not m.runway_ref and "定时轴线分歧" in flags:
        flags.remove("定时轴线分歧")
    flags = list(dict.fromkeys(flags))

    def epoch(t):
        return int(t.timestamp()) if t else None

    shared = (
        m.track_role in ("primary", "secondary", "unresolved") or m.sample_tier == "shared_track"
    )
    return SimpleNamespace(
        mid=m.flight_pk,
        t=epoch(m.event_time),
        s=stand,
        r=runway,
        op="进港" if ar else "离港",
        ar=ar,
        sg=1 if ar else -1,
        ap=apron(stand, aprons) if stand else "",
        oth=SimpleNamespace(s=row.peer_stand) if row.peer_stand else None,
        bl=row.review.get("block_epoch", epoch(m.block_time)),
        ed=row.review.get("boundary_epoch", epoch(m.boundary)),
        start=epoch(m.start_time),
        end=epoch(m.end_time),
        F=flags,
        bad=bad,
        shared=shared,
        cs=m.matched_stand,
        cr=m.matched_runway,
        actual=actual,
        cls="本架次匹配" if actual and "路径端点待核" not in flags else "",
        prev="、".join(row.review.get("review_reasons") or []) or row.review.get("first_round", ""),
        es=m.edge_method,
        tow=TOW.get(m.tow_status or "", "信息不足"),
        guard="",
    )


def route_spec(
    movement: str,
    stand: str,
    runway: str,
    ap: str,
    stem: str,
    route: str,
    link: str | None,
    edges: Sequence[DirectedEdge],
    length: int,
    shared: bool,
) -> Route:
    op = "进港" if movement == "arrival" else "离港"
    return Route(
        (op, stand, runway, ap),
        stem,
        route,
        link,
        tuple((e.from_, e.to_, e.key_) for e in edges),
        length,
        shared,
    )


class FlightBank:
    """Thin adapter shared by production and isolated holdout batches."""

    def __init__(
        self, anchors: Mapping[str, XY], aprons: Mapping[str, str], routes: Mapping[str, Route]
    ):
        self.anchors = locations(anchors)
        self.aprons = aprons
        self.routes = routes
        self.bank = Bank(prepare=prepare_track, index=DistanceIndex)
        self.counts: Counter[str] = Counter()

    def collect(self, row: Evidence, fixes: list[TimedFix]):
        d = _case(row, self.aprons)
        route = self.routes[row.route or ""]
        if not d.t or d.r not in RUNWAYS or d.start is None or d.end is None:
            raise ValueError(f"Incomplete PEK donor flight_pk={d.mid}")
        q = july_window(d, _raw(fixes), self.anchors, True)
        self.bank.add(d.mid, route.key, route.stem, route.full, route.link, route.shared, q)
        self.counts[route.full] += 1

    def finish(self, order: Mapping[int, int]):
        for index in (self.bank.od, self.bank.main, self.bank.near):
            for ids in index.values():
                ids.sort(key=order.__getitem__)

        self.bank.splices = splice(list(self.routes.values()), self.counts)

    @staticmethod
    def _early_reason(row: Evidence, d: SimpleNamespace) -> str | None:
        if not row.match.fresh:
            return "stale_evidence"
        if not d.s or not d.r:
            return "od_unresolved"
        if d.r not in RUNWAYS:
            return "unknown_runway"
        if not d.t:
            return "missing_event"
        return None

    def needs_track(self, row: Evidence) -> bool:
        # Resolve candidate stand, timing axis and diagnostic runway before testing OD.
        return self._early_reason(row, _case(row, self.aprons)) is None

    def predict(
        self,
        row: Evidence,
        fixes: list[TimedFix],
        metrics: dict[str, Any],
        *,
        peer: Evidence | None = None,
    ) -> RouteInferenceResult:
        m = row.match
        d = _case(row, self.aprons)
        if peer and peer.match.fresh:
            d.oth = _case(peer, self.aprons)
        metrics.update(
            workflow="july",
            stand=d.s,
            runway=d.r,
            source_flags=d.F,
            quality=row.reasons,
            match_status=m.status,
            tow=d.tow,
            boundary_epoch=d.ed,
            block_epoch=d.bl,
        )
        if reason := self._early_reason(row, d):
            return RouteInferenceResult(reason)
        if d.mid in self.bank.ref:
            raise ValueError("target also present in donor pool")
        key = (d.op, d.s, d.r, d.ap)
        raw = _raw(fixes)
        q = july_window(d, raw, self.anchors, False)
        context = dict(
            tow=d.tow,
            previous=d.prev,
            guard=d.guard,
            seconds=(d.bl - d.t) * d.sg if d.bl else None,
            original_class=d.cls,
            original_route=row.route,
        )
        result = self.bank.predict(d.mid, key, q, context)
        metrics.update(result)
        return RouteInferenceResult(
            result["reason"],
            cast(Method | None, METHODS.get(result["source"])),
            cast(Grade | None, LEVELS.get(result["grade"])),
            result["main"],
            result["full"],
            result["link"],
        )
