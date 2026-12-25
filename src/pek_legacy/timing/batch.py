"""Map local timing evidence to PEK training frames, indexed by flight_pk at both boundaries."""

from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import dist, isfinite, nan
from typing import Any

import pandas as pd

from flight.timing.models import GroundPoint, TimeFlight
from flight.timing.resolution import Estimates, model_time
from flight.timing.runway import RunwayTimePoint
from flight.turnaround import XY

from .edge import Calibration
from .models import duration, remaining, runway_duration, sparse
from .validation import select_remaining, single_fix

CUTS = (25, 55, 85, 125, 170, 230, 310, 420, 560, 750, 1000, 1350, 1750, 2300, 2900, 3600, 4500)
type Sample = tuple[float, float, float, float]
type TrackCut = tuple[int, float, float, float, float, float, float, float, float]


def stamp(t: datetime | None) -> float:
    return t.timestamp() if t else nan


class Training:
    def __init__(self, anchors: Mapping[str, XY]) -> None:
        self.anchors = anchors
        self._calibration = Calibration()
        self.rows: list[dict[str, Any]] = []
        self.cuts: list[TrackCut] = []
        self.points: dict[int, list[Sample]] = {}

    def collect(
        self,
        f: TimeFlight,
        r: Estimates,
        ground: list[GroundPoint],
        track: list[RunwayTimePoint],
        height: float | None,
        *,
        runway: tuple[float, float] | None = None,
    ) -> None:
        if runway is not None:
            self._calibration.collect(f, r.edge, track, *runway)
        e = f.event
        if not e.time or r.shared:
            return
        ix = len(self.rows)
        ar = e.movement == "arrival"
        s = 1 if ar else -1
        ev = e.time.timestamp()
        stand = self.anchors.get(e.stand or "")
        g = [
            p
            for p in ground
            if 0 < (p.time.timestamp() - ev) * s < (5400 if ar else 7200) and 0 <= p.kmh <= 120
        ]
        if ar:
            g.reverse()
        assigned = dist(g[0].xy, stand) if g and stand else nan
        near = min((dist(g[0].xy, v) for v in self.anchors.values()), default=nan) if g else nan
        target = (stamp(r.block.time) - ev) * s
        fit = (
            r.block.method in ("transition", "stop_near_stand")
            and 100 <= target <= 3600
            and assigned < 55
            and near <= 50
        )
        seen = set()
        if fit or not r.block.time:
            for j, p in enumerate(g[:-1]):
                if not fit and j:
                    break
                gap = (stamp(r.block.time) - p.time.timestamp()) * s
                elapsed = (p.time.timestamp() - ev) * s
                if elapsed < 45 or gap < 1 or p.kmh < 1:
                    continue
                if not fit and elapsed > (3600 if ar else 5400):
                    continue
                band = bisect_right(CUTS, dist(p.xy, stand)) if stand else 0
                if band in seen:
                    continue
                q = next((v for v in g[j + 1 :] if dist(v.xy, p.xy) > 40), g[-1])
                if not 0 < abs((q.time - p.time).total_seconds()) <= 180:
                    continue
                seen.add(band)
                self.cuts.append(
                    (ix, gap, p.time.timestamp(), *p.xy, p.kmh, q.time.timestamp(), *q.xy)
                )
        axis = [
            p
            for p in track
            if p.speed_kt is not None
            and p.altitude_m is not None
            and abs(p.timestamp.timestamp() - ev) <= 420
            and abs(p.lateral_m) <= 105
        ]
        self.points[e.pk] = [
            (
                p.timestamp.timestamp() - ev,
                p.along_m,
                float(p.altitude_m or 0),
                (p.speed_kt or 0) * 1.852,
            )
            for p in axis
            if (p.speed_kt or 0) * 1.852 > 85
        ]
        wh = stamp(r.wheel.time)
        prior = [p for p in axis if p.timestamp.timestamp() <= wh]
        after = [p for p in axis if p.timestamp.timestamp() >= wh]
        scheduled = (
            f.scheduled.astimezone(UTC).replace(tzinfo=None) + timedelta(hours=8)
            if f.scheduled
            else None
        )
        self.rows.append(
            dict(
                movement_id=e.pk,
                operation=e.movement,
                event_epoch=ev,
                flight_id=f.number,
                aircraft_type=f.aircraft,
                stand=e.stand or "",
                runway="" if f.runway_conflict else f.runway or "",
                origin=f.route,
                destination=f.route,
                physical_primary=True,
                scheduled_departure=scheduled if not ar else None,
                scheduled_arrival=scheduled if ar else None,
                sx=stand[0] if stand else nan,
                sy=stand[1] if stand else nan,
                assigned_distance=assigned,
                near_m=near,
                has_transition=fit,
                month=f.month,
                end_elapsed=(g[0].time.timestamp() - ev) * s if g else nan,
                block_supported=stamp(r.block.time),
                segment_class="slow_endpoint"
                if r.block.method == "slow_near_stand"
                else r.block.method,
                wheel_epoch=wh,
                quality=r.wheel.confidence or "raw",
                delta_s=wh - ev,
                fold=int((ev + 28800) // 86400) % 4,
                baseline_m=height if height is not None else nan,
                wheel_m=prior[-1].along_m if prior else nan,
                before_epoch=stamp(prior[-1].timestamp) if prior else nan,
                after_epoch=stamp(after[0].timestamp) if after else nan,
                threshold_epoch=next((p.timestamp.timestamp() for p in axis if p.along_m >= 0), nan)
                if ar
                else nan,
                edge_cal_epoch=stamp(r.edge.time),
                edge_method=r.edge.method,
                confirmed="roll" if "support_roll" in r.edge.reasons else "",
                gap_s=stamp(r.edge.upper) - stamp(r.edge.lower),
                correction=0.0,
            )
        )

    def apply(self, results: dict[int, Estimates], *, provider: bool = False) -> None:
        if not self.rows:
            return
        d: Any = pd.DataFrame(self.rows)
        self.rows.clear()
        self._calibration.apply(results)
        d["edge_cal_epoch"] = [stamp(results[pk].edge.time) for pk in d.movement_id]
        for col in ("scheduled_arrival", "scheduled_departure"):
            d[col] = pd.to_datetime(d[col])
        for ix, pk in enumerate(d.movement_id):
            b = results[pk].block
            if b.method == "short_extrapolation":
                d.at[ix, "block_supported"] = stamp(b.time)
                d.at[ix, "segment_class"] = b.method
        base, fe = duration(d)
        sparse(d, base, fe)
        extra = {}
        if self.cuts:
            z = pd.DataFrame(self.cuts, columns=pd.Index("ix gap t x y v qt qx qy".split()))
            self.cuts.clear()
            z = z[z.gap.notna() | z.ix.map(d.block_supported).isna()].reset_index(drop=True)
            if not z.empty:
                extra = select_remaining(remaining(d, base, fe, z))
        runway_duration(d)
        shifts = single_fix(d, self.points)
        self.points.clear()
        base["schedule"] = fe.schedule_gap.notna()
        base["peers"] = fe.dnum40.ge(3)
        for row, pred in zip(d.itertuples(), base.itertuples(), strict=True):
            r = results[row.movement_id]
            ar = row.operation == "arrival"
            s = 1 if ar else -1
            hint = datetime.fromtimestamp(row.event_epoch, UTC)
            if row.Index in shifts and not r.wheel.time:
                r.wheel = model_time(
                    hint + timedelta(seconds=shifts[row.Index]), "sparse_fix_model", r.wheel
                )
            if not r.wheel.time and r.edge.time and isfinite(row.baseline):
                r.wheel = model_time(
                    r.edge.time - timedelta(seconds=s * round(row.baseline)),
                    "edge_backcast",
                    r.wheel,
                )
            if provider and not r.wheel.time:
                if row.correction:
                    r.wheel = model_time(
                        hint + timedelta(seconds=row.correction), "provider_calibrated", r.wheel
                    )
                else:
                    r.wheel = replace(
                        r.wheel,
                        time=hint,
                        method="provider_only",
                        source="reported",
                        confidence="low",
                    )
            if (
                not r.edge.time
                and r.wheel.time
                and isfinite(row.p50)
                and row.runway
                and "multiple_crossings" not in r.edge.reasons
            ):
                edge = r.limits.estimate(r.wheel.time, ar, row.p50, r.edge)
                if edge.time:
                    delta = timedelta(seconds=s * row.p10), timedelta(seconds=s * row.p90)
                    r.edge = replace(
                        edge,
                        method="runway_quantile"
                        if edge.method == "runway_median"
                        else "bounded_quantile",
                        lower=min(edge.time, r.wheel.time + min(delta)),
                        upper=max(edge.time, r.wheel.time + max(delta)),
                        reasons=(*edge.reasons, "model_p10_p90"),
                    )
                else:
                    r.edge = edge
            if r.block.time or set(r.block.reasons) & {"position_jump", "time_inconsistent"}:
                continue
            if row.Index in extra:
                method, total = extra[row.Index]
            elif not ar and not pred.peers and pred.schedule:
                method, total = "departure_schedule_sparse", pred.sparse
            else:
                method, total = (
                    "duration_model" if ar or not pred.schedule else "departure_schedule_peers",
                    pred.new if ar or pred.schedule else pred.base,
                )
            if not isfinite(total) or not 100 <= total <= (
                5400 if method.startswith("taxi_remaining") and not ar else 3600
            ):
                continue
            if row.end_elapsed > round(total):
                continue
            candidate = hint + timedelta(seconds=s * round(total))
            if all(
                not t or (candidate - t).total_seconds() * s > 0
                for t in (r.wheel.time, r.edge.time)
            ):
                r.block = model_time(candidate, method, r.block)
