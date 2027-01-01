"""Fixed experiment populations and the first interchangeable training selector."""

from dataclasses import dataclass
from math import inf
from typing import Literal

import pandas as pd

from .contracts import TaskData
from .splits import TimeSplit


@dataclass(frozen=True, slots=True)
class TrainingCandidates:
    cutoff_at: pd.Timestamp
    _table: pd.DataFrame

    @property
    def flight_keys(self) -> pd.Index:
        return self._table.index.copy(deep=True)

    @property
    def table(self) -> pd.DataFrame:
        return self._table.copy()


@dataclass(frozen=True, slots=True)
class SampleSelection:
    _table: pd.DataFrame

    @property
    def table(self) -> pd.DataFrame:
        return self._table.copy()


class AllAvailableSampler:
    def select(self, candidates: TrainingCandidates) -> SampleSelection:
        decisions = pd.DataFrame(
            {"selected": True, "weight": 1.0, "reason": "all_available"},
            index=candidates.flight_keys,
        )
        return SampleSelection(decisions)


@dataclass(frozen=True, slots=True)
class Populations:
    dataset_id: str
    split: TimeSplit
    timezone: str
    _rows: pd.DataFrame

    @property
    def assignments(self) -> pd.DataFrame:
        return self._rows[["split", "eligible", "reason"]].copy()

    @property
    def training(self) -> TrainingCandidates:
        rows = self._rows
        training = rows.loc[rows["eligible"] & rows["split"].eq("train")]
        return TrainingCandidates(
            self.split.cutoff(self.timezone),
            training.drop(columns=["split", "eligible", "reason"]),
        )

    def evaluation(self, period: Literal["validation", "test"]) -> pd.DataFrame:
        if period not in ("validation", "test"):
            raise ValueError("Expected validation or test")
        rows = self._rows
        return rows.loc[
            rows["eligible"] & rows["split"].eq(period), ["prediction_at", "target_s"]
        ].copy()


def build_populations(task: TaskData, split: TimeSplit) -> Populations:
    """Use AIBT as a zero-delay proxy only for training label availability."""
    timezone = task.metadata["airport"]["timezone"]
    rows = task.targets
    rows["split"] = split.assign(rows["prediction_at"], timezone)
    train = rows["split"].eq("train")
    active = train | rows["split"].isin(["validation", "test"])
    finite = rows["target_s"].notna() & rows["target_s"].abs().lt(inf)
    available = rows["target_end_at"]
    rows["label_available_at"] = available.where(train)
    reason = rows["split"].mask(active, "available")
    reason.loc[active & ~finite] = "invalid_target"
    reason.loc[active & rows["target_s"].isna()] = "missing_target"
    reason.loc[train & finite & available.isna()] = "unknown_label_time"
    reason.loc[train & finite & available.gt(split.cutoff(timezone))] = "label_after_cutoff"
    rows["eligible"] = reason.eq("available")
    rows["reason"] = reason
    return Populations(task.dataset_id, split, timezone, rows)
