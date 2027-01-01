"""Static taxi time baselines."""

from math import isfinite

import lightgbm as lgb
import pandas as pd

from .experiment.assembly import PredictionInput, Predictions, TrainingInput


class GlobalMedian:
    """M0: one unweighted training median, in seconds."""

    supports_weights = False
    supports_missing = True

    def __init__(self) -> None:
        self.median_s: float | None = None

    def fit(self, data: TrainingInput) -> None:
        if data.y.empty or not data.y.map(isfinite).all():
            raise ValueError("M0 requires finite training labels")
        if not data.sample_weight.eq(1).all():
            raise ValueError("M0 requires unit weights")
        self.median_s = float(data.y.median())

    def predict(self, data: PredictionInput) -> Predictions:
        if self.median_s is None:
            raise RuntimeError("Fit M0 before prediction")
        return Predictions(
            pd.DataFrame(
                {"prediction_s": self.median_s, "status": "predicted", "reason": ""},
                index=data.flight_keys,
            )
        )


class ODMedian:
    """M1: median of complete original OD pairs, with an all-training fallback."""

    supports_weights = False
    supports_missing = True

    required_columns = ("runway", "stand")

    def __init__(self, fallback: str = "global_median") -> None:
        if fallback != "global_median":
            raise ValueError("Only global_median fallback is supported")
        self.global_model = GlobalMedian()
        self.medians: pd.Series | None = None

    def fit(self, data: TrainingInput) -> None:
        self.global_model.fit(data)
        self.medians = data.y.groupby(
            [data.X["runway"], data.X["stand"]], observed=True, dropna=True
        ).median()

    def predict(self, data: PredictionInput) -> Predictions:
        if self.medians is None:
            raise RuntimeError("Fit M1 before prediction")
        od = data.X[["runway", "stand"]]
        values = self.medians.reindex(pd.MultiIndex.from_frame(od))
        values.index = data.flight_keys
        missing = od.isna().any(axis=1)
        result = self.global_model.predict(data).table
        result["prediction_s"] = values.fillna(result["prediction_s"])
        result.loc[values.isna(), ["status", "reason"]] = ["fallback", "unseen_od"]
        result.loc[missing, "reason"] = "missing_od"
        return Predictions(result)


class LightGBMPredictor:
    """M2: native LightGBM with training-only category dictionaries."""

    requires_features = True
    supports_weights = True
    supports_missing = True

    def __init__(
        self,
        seed: int,
        rounds: int = 150,
        learning_rate: float = 0.05,
        num_leaves: int = 31,
        objective: str = "regression_l1",
    ) -> None:
        if objective not in ("regression_l1", "regression"):
            raise ValueError("Expected a regression objective")
        if rounds < 1 or num_leaves < 2 or not 0 < learning_rate <= 1:
            raise ValueError("Invalid LightGBM parameters")
        self.rounds = rounds
        self.params = dict(
            objective=objective,
            learning_rate=learning_rate,
            num_leaves=num_leaves,
            seed=seed,
            deterministic=True,
            force_col_wise=True,
            num_threads=1,
            verbosity=-1,
        )
        self.categories: dict[str, pd.CategoricalDtype] = {}
        self.booster: lgb.Booster | None = None

    def _encode(self, frame: pd.DataFrame) -> pd.DataFrame:
        encoded = frame.copy()
        for column, dtype in self.categories.items():
            encoded[column] = pd.Categorical(frame[column], dtype=dtype)
        return encoded

    def fit(self, data: TrainingInput) -> None:
        if data.X.shape[1] == 0:
            raise ValueError("LightGBM requires at least one feature")
        self.categories = {
            col: pd.CategoricalDtype(categories=data.X[col].dropna().unique())
            for col in data.categorical_columns
        }
        training = lgb.Dataset(
            self._encode(data.X),
            label=data.y,
            weight=data.sample_weight,
            categorical_feature=list(data.categorical_columns),
        )
        self.booster = lgb.train(self.params, training, num_boost_round=self.rounds)

    def predict(self, data: PredictionInput) -> Predictions:
        if self.booster is None:
            raise RuntimeError("Fit M2 before prediction")
        values = self.booster.predict(self._encode(data.X), validate_features=True, num_threads=1)
        return Predictions(
            pd.DataFrame(
                {"prediction_s": values, "status": "predicted", "reason": ""},
                index=data.flight_keys,
            )
        )
