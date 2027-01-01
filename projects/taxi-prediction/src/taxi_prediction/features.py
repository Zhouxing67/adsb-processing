"""Stateless baseline features from the prediction-time view only."""

import pandas as pd

from .experiment.assembly import FeatureMatrix


class ODFeatures:
    output_columns = ("runway", "stand")
    columns: tuple[str, ...] = ("original_runway", "original_stand")

    def fit(self, data: pd.DataFrame) -> None:
        pass

    def transform(self, data: pd.DataFrame) -> FeatureMatrix:
        return FeatureMatrix(
            data.rename(columns={"original_runway": "runway", "original_stand": "stand"}),
            ("runway", "stand"),
        )


class AircraftFeatures:
    output_columns = ("aircraft_type",)
    columns: tuple[str, ...] = ("aircraft_type",)

    def fit(self, data: pd.DataFrame) -> None:
        pass

    def transform(self, data: pd.DataFrame) -> FeatureMatrix:
        return FeatureMatrix(data.copy(), self.columns)


class TemporalFeatures:
    output_columns = ("hour", "weekday")
    columns: tuple[str, ...] = ("prediction_at",)

    def fit(self, data: pd.DataFrame) -> None:
        pass

    def transform(self, data: pd.DataFrame) -> FeatureMatrix:
        local = data["prediction_at"].dt
        return FeatureMatrix(pd.DataFrame({"hour": local.hour, "weekday": local.dayofweek}))
