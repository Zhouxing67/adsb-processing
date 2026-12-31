"""Map local timing evidence to PEK training frames, indexed by flight_pk at both boundaries."""

from bisect import bisect_right
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from math import dist, nan
from typing import Any, NamedTuple

import pandas as pd

from adsb_processing.flight.timing.models import (
    EventEstimate,
    GroundPoint,
    RunwayTimePoint,
    TimeFlight,
)
from adsb_processing.flight.timing.resolution import Estimates
from adsb_processing.flight.turnaround import XY

from .edge import Calibration
from .merge import baseline_blocks, merge_blocks
from .models import duration, remaining, runway_duration, sparse
from .proxies import ProjectedAnchors, terminal_center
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
    withdrawn: bool
    prior_epoch: float


class Training:
    def __init__(self, anchors: Mapping[str, XY]) -> None:
        self.anchors = (
            anchors if isinstance(anchors, ProjectedAnchors) else ProjectedAnchors(anchors)
        )
        self._tree = self.anchors.tree
        self._calibration = Calibration()
        self.rows: list[dict[str, Any]] = []
        self.cuts: list[TrackCut] = []
        self.points: dict[int, list[Sample]] = {}
        self.arrival_review: dict[int, tuple[datetime, datetime]] = {}
        self.departure_review: dict[int, tuple[float, float]] = {}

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
        cluster, center = terminal_center(g) if g else ([], None)
        assigned = dist(center, stand) if center and stand else nan
        near = float(self._tree.query(center)[0]) if center and self._tree is not None else nan
        if ar and "time_inconsistent" in r.block.reasons and center and assigned < 40:
            if len(cluster) >= 2 and (cluster[0].time - cluster[-1].time).total_seconds() >= 5:
                zero = next((p for p in reversed(cluster) if p.kmh <= 0.1), None)
                if zero:
                    move = next(
                        (
                            p
                            for p in g
                            if p.time < zero.time and (p.kmh > 3.705 or dist(p.xy, center) > 20)
                        ),
                        None,
                    )
                    if move and 1 <= (zero.time - move.time).total_seconds() <= 90:
                        self.arrival_review[e.pk] = move.time, zero.time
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
                dt = abs((q.time - p.time).total_seconds())
                if not 0 < dt <= 180 or (not fit and dt < 1):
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
                stand_review=f.stand_conflict,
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
                has_transition=r.block.method in ("transition", "stop_near_stand"),
                month=f.month,
                geo_method=r.geo_method,
                runway_offset=r.runway_offset_s if r.runway_offset_s is not None else nan,
                ground_n=len(g),
                jump="position_jump" in r.block.reasons,
                timing_issue=next(
                    (
                        x
                        for x in r.block.reasons
                        if x
                        in {"time_inconsistent", "turnaround_time_conflict", "runway_time_conflict"}
                    ),
                    "",
                ),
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

    def predict_batch(
        self, results: Mapping[int, Estimates], peers: Mapping[int, int]
    ) -> Iterator[PredictionRow]:
        if not self.rows:
            return
        d: Any = pd.DataFrame(self.rows)
        self.rows.clear()
        d["edge_cal_epoch"] = [stamp(results[pk].edge.time) for pk in d.movement_id]
        for col in ("scheduled_arrival", "scheduled_departure"):
            d[col] = pd.to_datetime(d[col])
        block_supported = d["block_supported"].tolist()
        segment_class = d["segment_class"].tolist()
        timing_issue = d["timing_issue"].tolist()
        has_transition = d["has_transition"].tolist()
        for ix, pk in enumerate(d.movement_id):
            b = results[pk].block
            if "turnaround_time_conflict" in b.reasons:
                block_supported[ix] = nan
                segment_class[ix] = "no_supported_time"
                timing_issue[ix] = "turnaround_time_conflict"
                has_transition[ix] = False
            elif b.method == "short_extrapolation":
                block_supported[ix] = stamp(b.time)
                segment_class[ix] = b.method
        d["block_supported"] = block_supported
        d["segment_class"] = segment_class
        d["timing_issue"] = timing_issue
        d["has_transition"] = has_transition
        base, fe = duration(d)
        sparse(d, base, fe)
        d["peer"] = d.movement_id.map(dict(peers))
        baseline_blocks(d, base)
        extra = {}
        if self.cuts:
            z = pd.DataFrame(self.cuts, columns=pd.Index("ix gap t x y v qt qx qy".split()))
            self.cuts.clear()
            # block_remaining.py:9-15 filters actual endpoints, never withheld cuts.
            eligible = d.eligible & d.bound.notna() & ~d.stand_review
            z = z[
                (z.gap.notna() & z.ix.map(base.fit))
                | (z.gap.isna() & z.ix.map(eligible) & z.v.between(1, 70))
            ].reset_index(drop=True)
            if not z.empty:
                z = remaining(d, base, fe, z)
                z["corrected"] = z.ix.map(d.model_corrected)
                extra = select_remaining(z)
        merge_blocks(d, base, fe, extra)
        runway_duration(d)
        d["merged_block"] = d.block_supported.fillna(
            d.event_epoch + d.total.where(d.operation.eq("arrival"), -d.total)
        )
        shifts = single_fix(d, self.points)
        self.points.clear()
        for row in d.itertuples():
            if (
                row.operation == "departure"
                and row.timing_issue == "time_inconsistent"
                and (pd.isna(row.assigned_distance) or row.assigned_distance > 100)
                and row.near_m > 100
                and row.review_duration - row.end_elapsed > 60
            ):
                self.departure_review[row.movement_id] = row.event_epoch, row.review_duration
            yield PredictionRow(
                row.movement_id,
                shifts.get(row.Index),
                row.baseline,
                row.p10,
                row.p50,
                row.p90,
                row.correction,
                row.method,
                row.total,
                row.bound,
                row.withdrawn,
                row.prior if row.eligible else nan,
            )

    def review_blocks(
        self, results: Mapping[int, Estimates], peers: Mapping[int, int]
    ) -> dict[int, EventEstimate]:
        """resolve.py:72-82, after edge resolution, before paired chronology checks."""
        recovered: dict[int, EventEstimate] = {}
        for pk, (move, zero) in self.arrival_review.items():
            r = results[pk]
            if (
                not r.block.time
                and r.edge.time
                and r.wheel.source in ("track_fit", "track_observed")
                and 90 <= (zero - r.edge.time).total_seconds() <= 3600
            ):
                recovered[pk] = EventEstimate(
                    zero,
                    "rechecked_transition",
                    "track_observed",
                    "medium",
                    move,
                    zero,
                    r.block.reasons,
                )
        for pk, (event, seconds) in self.departure_review.items():
            peer = peers.get(pk)
            r = results[pk]
            if peer is None or peer not in results or r.block.time or not r.edge.time:
                continue
            other = recovered.get(peer, results[peer].block).time
            aobt = datetime.fromtimestamp(event - seconds, UTC)
            if (
                other
                and (aobt - other).total_seconds() > 300
                and 180 <= (r.edge.time - aobt).total_seconds() <= 3600
            ):
                recovered[pk] = EventEstimate(
                    aobt,
                    "duration_after_review",
                    "model_estimated",
                    "low",
                    None,
                    None,
                    r.block.reasons,
                )
        return recovered
