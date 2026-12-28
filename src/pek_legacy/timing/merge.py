"""PEK time_model.py:34-55 and block_merge.py:9-97, indexed by batch row."""

from typing import Any

import numpy as np
import pandas as pd


def baseline_blocks(d: Any, base: Any) -> None:
    """Retain the prior estimate independently of schedule and remaining-time updates."""
    ar = d.operation.eq("arrival")
    sign = np.where(ar, 1, -1)
    conflicts = d.timing_issue.isin(
        ["time_inconsistent", "turnaround_time_conflict", "runway_time_conflict"]
    )
    good = (
        d.end_elapsed.between(45, np.where(ar, 3600, 5400))
        & d.ground_n.ge(2)
        & ~d.jump
        & ~conflicts
    )
    d["bound"] = d.end_elapsed.where(good)
    minimum = d.bound.fillna(0)
    by_id = d.set_index("movement_id")
    other = d.peer.map(by_id.block_supported)
    other_event = d.peer.map(by_id.event_epoch)
    maximum = (other.fillna(other_event) - d.event_epoch) * sign
    median = np.maximum(base["median"].round(), minimum)
    flag = (median >= maximum) | (maximum <= 0) | conflicts | ~d.physical_primary
    available = d.block_supported.isna() & ~flag
    best = d.block_supported.fillna((d.event_epoch + sign * median).where(available))
    mate = d.peer.map(pd.Series(best.to_numpy(), index=d.movement_id))
    cross = (mate - best) * sign <= 0
    d["prior"] = best.mask(cross & available)
    d["eligible"] = available & d.prior.notna()
    d["withdrawn"] = d.block_supported.isna() & median.notna() & (flag | cross)
    d["model_corrected"] = d.eligible & base["median"].lt(minimum)


def merge_blocks(d: Any, base: Any, features: Any, extra: dict[int, tuple[str, float]]) -> None:
    ar = d.operation.eq("arrival")
    sign = np.where(ar, 1, -1)
    prior = (d.prior - d.event_epoch) * sign
    original = pd.Series(
        np.where(d.model_corrected, "censored_by_track", "duration_model"), index=d.index
    )
    peers = features.dnum40.ge(3)
    duration = base.new.where(peers, base["sparse"])
    update = (
        d.eligible
        & ~ar
        & duration.between(100, 3600)
        & features.schedule_gap.notna()
        & (d.bound.isna() | duration.round().gt(d.bound))
    )
    total = prior.where(~update, duration.round())
    method = original.where(
        ~update, np.where(peers, "departure_schedule_peers", "departure_schedule_sparse")
    )
    for ix, (name, seconds) in extra.items():
        if d.at[ix, "eligible"]:
            method.at[ix], total.at[ix] = name, seconds
            update.at[ix] = True

    def revert(bad: Any) -> None:
        rejected = update & bad
        total.loc[rejected] = prior[rejected]
        method.loc[rejected] = original[rejected]
        update.loc[rejected] = False

    runway = d.runway_offset * sign
    revert(total.le(runway) | total.lt(d.bound))
    other_event = d.peer.map(d.set_index("movement_id").event_epoch)
    for _ in range(3):
        epoch = d.event_epoch + total * sign
        mate = d.peer.map(pd.Series(epoch.to_numpy(), index=d.movement_id)).fillna(other_event)
        bad = (mate - epoch) * sign <= 0
        if not bad.any():
            break
        revert(bad)
    d["method"] = method
    d["total"] = total.where(d.eligible)
    d["review_duration"] = duration.round().where(features.schedule_gap.notna())
