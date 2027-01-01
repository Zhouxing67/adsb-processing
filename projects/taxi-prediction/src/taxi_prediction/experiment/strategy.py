"""Method interfaces and static, single-fit execution."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

import pandas as pd

from ..contracts import TaskData
from ..sampling import Populations, SampleSelection, TrainingCandidates
from .assembly import (
    FeatureMatrix,
    PredictionInput,
    Predictions,
    TrainingInput,
    assemble_training,
    combine,
    decisions_for,
    score_rows,
)


class Selector(Protocol):
    def select(self, candidates: TrainingCandidates) -> SampleSelection: ...


class Feature(Protocol):
    columns: tuple[str, ...]

    def fit(self, data: pd.DataFrame) -> None: ...
    def transform(self, data: pd.DataFrame) -> FeatureMatrix: ...


class Predictor(Protocol):
    supports_weights: bool
    supports_missing: bool

    def fit(self, data: TrainingInput) -> None: ...
    def predict(self, data: PredictionInput) -> Predictions: ...


type Metric = Callable[[pd.Series], float]
type Scores = dict[str, float | None]


@dataclass
class Methods:
    sampler: Selector
    features: list[Feature]
    model: Predictor
    metrics: dict[str, Metric]


@dataclass
class RunResult:
    samples: pd.DataFrame
    predictions: pd.DataFrame
    metrics: dict[str, Scores]
    columns: list[str]
    dtypes: list[str]
    categorical: tuple[str, ...]


def check_features(model: Predictor, columns: list[str]) -> None:
    missing = set(getattr(model, "required_columns", ())) - set(columns)
    if missing:
        raise ValueError(f"Missing required features: {sorted(missing)}")
    if not columns and getattr(model, "requires_features", False):
        raise ValueError("Model requires at least one feature")


@dataclass
class StrategyOutput:
    selection: SampleSelection
    predictions: dict[str, Predictions]
    columns: list[str]
    dtypes: list[str]
    categorical: tuple[str, ...]


class Strategy(Protocol):
    def execute(
        self,
        candidates: TrainingCandidates,
        attributes: pd.DataFrame,
        requests: dict[str, pd.Index],
        methods: Methods,
    ) -> StrategyOutput: ...


def feature_input(
    attributes: pd.DataFrame, keys: pd.Index, methods: Methods, *, fit: bool
) -> PredictionInput:
    matrices = []
    for feature in methods.features:
        data = attributes.loc[keys, list(feature.columns)].copy()
        if fit:
            feature.fit(data.copy())
        matrices.append(feature.transform(data))
    inputs = combine(keys, matrices)
    if not methods.model.supports_missing and inputs.X.isna().to_numpy().any():
        raise ValueError("Model does not support missing features")
    return inputs


class StaticStrategy:
    def execute(
        self,
        candidates: TrainingCandidates,
        attributes: pd.DataFrame,
        requests: dict[str, pd.Index],
        methods: Methods,
    ) -> StrategyOutput:
        selection = methods.sampler.select(candidates)
        decisions = decisions_for(candidates, selection)
        keys = decisions.index[decisions["selected"]]
        inputs = feature_input(attributes, keys, methods, fit=True)
        check_features(methods.model, list(inputs.X.columns))
        training = assemble_training(candidates, decisions, inputs, methods.model.supports_weights)
        columns = list(training.X.columns)
        dtypes = training.X.dtypes
        methods.model.fit(training)
        predictions = {}
        for period, request in requests.items():
            values = feature_input(attributes, request, methods, fit=False)
            if (
                not values.X.dtypes.equals(dtypes)
                or values.categorical_columns != training.categorical_columns
            ):
                raise ValueError("Feature schema changed after fitting")
            predictions[period] = methods.model.predict(values)
        return StrategyOutput(
            selection, predictions, columns, list(map(str, dtypes)), training.categorical_columns
        )


def execute_run(
    strategy: Strategy,
    task: TaskData,
    populations: Populations,
    methods: Methods,
    include_test: bool,
) -> RunResult:
    """Keep evaluation labels, request membership and scoring outside strategies."""
    candidates = populations.training
    periods: list[Literal["validation", "test"]] = ["validation"]
    if include_test:
        periods.append("test")
    references = {period: populations.evaluation(period) for period in periods}
    if any(frame.empty for frame in references.values()):
        raise ValueError("Empty evaluation population")
    requests = {str(period): ref.index.copy(deep=True) for period, ref in references.items()}
    keys = candidates.flight_keys.append(list(requests.values()))
    columns = sorted({c for f in methods.features for c in f.columns})
    attributes = task.columns([c for c in columns if c != "prediction_at"]).loc[keys].copy()
    if "prediction_at" in columns:
        attributes["prediction_at"] = task.targets.loc[keys, "prediction_at"].dt.tz_convert(
            populations.timezone
        )
    metrics = {}
    outputs = []
    scorers = methods.metrics.copy()
    result = strategy.execute(candidates, attributes, requests, methods)
    if set(result.predictions) != set(references):
        raise ValueError("Unexpected evaluation periods")
    decisions = decisions_for(candidates, result.selection)
    for period, reference in references.items():
        rows = score_rows(reference, result.predictions[period])
        rows["split"] = period
        outputs.append(rows)
        errors = rows["error_s"].dropna()
        scores: Scores = {
            "requested": len(rows),
            "paired": len(errors),
            "fallback": int(rows["status"].eq("fallback").sum()),
            "coverage": len(errors) / len(rows),
        }
        for name, metric in scorers.items():
            scores[name] = float(metric(errors.copy())) if len(errors) else None
        metrics[period] = scores
    samples = populations.assignments.join(decisions.rename(columns={"reason": "selection_reason"}))
    return RunResult(
        samples, pd.concat(outputs), metrics, result.columns, result.dtypes, result.categorical
    )
