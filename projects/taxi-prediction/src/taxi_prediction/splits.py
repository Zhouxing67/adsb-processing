"""Partition all flights by airport-local prediction date, before sample selection."""

from dataclasses import dataclass
from datetime import date

import pandas as pd


@dataclass(frozen=True, slots=True)
class TimeSplit:
    train_start: date
    validation_start: date
    test_start: date
    test_end: date

    def __post_init__(self) -> None:
        if not self.train_start < self.validation_start < self.test_start < self.test_end:
            raise ValueError("Split dates must be strictly increasing")

    def assign(self, prediction_at: pd.Series, timezone: str) -> pd.Series:
        local = prediction_at.dt.tz_convert(timezone)
        days = (self.train_start, self.validation_start, self.test_start, self.test_end)
        bounds = [pd.Timestamp(day).tz_localize(timezone) for day in days]
        split = pd.Series("outside", index=local.index, dtype="string", name="split")
        split.loc[local.isna()] = "missing_prediction_at"
        for name, left, right in zip(
            ("train", "validation", "test"), bounds[:-1], bounds[1:], strict=True
        ):
            split.loc[local.between(left, right, inclusive="left")] = name
        return split

    def cutoff(self, timezone: str) -> pd.Timestamp:
        cutoff = pd.Timestamp(self.validation_start).tz_localize(timezone).tz_convert("UTC")
        assert isinstance(cutoff, pd.Timestamp)
        return cutoff


ZBAA_2024 = TimeSplit(date(2024, 6, 1), date(2024, 11, 1), date(2024, 12, 1), date(2025, 1, 1))
