"""Map local timing evidence to PEK training frames, indexed by flight_pk at both boundaries."""

from bisect import bisect_right
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from math import dist, nan
from typing import Any, NamedTuple

import pandas as pd

from flight.timing.models import GroundPoint, RunwayTimePoint, TimeFlight
from flight.timing.resolution import Estimates
from flight.turnaround import XY

from .edge import Calibration
from .models import duration, remaining, runway_duration, sparse
from .validation import select_remaining, single_fix

CUTS = (25, 55, 85, 125, 170, 230, 310, 420, 560, 750, 1000, 1350, 1750, 2300, 2900, 3600, 4500)
type Sample = tuple[float, float, float, float]
type TrackCut = tuple[int, float, float, float, float, float, float, float, float]


def stamp(t: datetime | None) -> float:
    return t.timestamp() if t else nan


class PredictionRow(NamedTuple):
    """Raw model output. Missing numeric predictions may be NaN."""

    pk: int
    shift: float | None
    baseline: float
    p10: float
    p50: float
    p90: float
    correction: float
    method: str
    total: float
    end_elapsed: float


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

    def calibrate_edges(self) -> dict[int, float]:
        return self._calibration.predict() if self.rows else {}

    def predict_batch(self, results: Mapping[int, Estimates]) -> Iterator[PredictionRow]:
        if not self.rows:
            return
        d: Any = pd.DataFrame(self.rows)
        self.rows.clear()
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
            ar = row.operation == "arrival"
            if row.Index in extra:
                method, total = extra[row.Index]
            elif not ar and not pred.peers and pred.schedule:
                method, total = "departure_schedule_sparse", pred.sparse
            else:
                method, total = (
                    "duration_model" if ar or not pred.schedule else "departure_schedule_peers",
                    pred.new if ar or pred.schedule else pred.base,
                )
            yield PredictionRow(
                row.movement_id,
                shifts.get(row.Index),
                row.baseline,
                row.p10,
                row.p50,
                row.p90,
                row.correction,
                method,
                total,
                row.end_elapsed,
            )
