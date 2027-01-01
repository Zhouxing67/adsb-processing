"""Explicit key alignment at the method boundaries."""

from dataclasses import dataclass
from math import inf

import pandas as pd
from pandas.api.types import is_bool_dtype, is_numeric_dtype

from ..sampling import SampleSelection, TrainingCandidates


@dataclass(frozen=True, slots=True)
class FeatureMatrix:
    table: pd.DataFrame
    categorical_columns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PredictionInput:
    X: pd.DataFrame
    categorical_columns: tuple[str, ...]

    @property
    def flight_keys(self) -> pd.Index:
        return self.X.index.copy(deep=True)


@dataclass(frozen=True, slots=True)
class TrainingInput(PredictionInput):
    y: pd.Series
    sample_weight: pd.Series


@dataclass(frozen=True, slots=True)
class Predictions:
    table: pd.DataFrame


def align(table: pd.DataFrame, keys: pd.Index) -> pd.DataFrame:
    if (
        not keys.is_unique
        or keys.hasnans
        or not table.index.is_unique
        or len(table) != len(keys)
        or not table.index.isin(keys).all()
    ):
        raise ValueError("Expected exact, unique flight_key coverage")
    if not table.columns.is_unique:
        raise ValueError("Duplicate column names")
    return table.reindex(keys).copy()


def decisions_for(candidates: TrainingCandidates, selection: SampleSelection) -> pd.DataFrame:
    table = align(selection.table, candidates.flight_keys)
    selected = table["selected"]
    if not is_bool_dtype(selected) or selected.isna().any() or not selected.any():
        raise ValueError("Expected a nonempty boolean selection")
    if not table["reason"].map(lambda r: isinstance(r, str) and bool(r.strip())).all():
        raise ValueError("Expected selection reasons")
    weights = table.loc[selected, "weight"]
    if (
        not is_numeric_dtype(weights)
        or is_bool_dtype(weights)
        or weights.isna().any()
        or not weights.ge(0).all()
        or not weights.gt(0).any()
        or not weights.lt(inf).all()
    ):
        raise ValueError("Invalid sample weights")
    return table[["selected", "weight", "reason"]]


def combine(keys: pd.Index, matrices: list[FeatureMatrix]) -> PredictionInput:
    parts = [pd.DataFrame(index=keys)]
    categorical = []
    reserved = {"flight_key", "target_s", "target_end_at", "taxi_in_s", "aibt", "sample_weight"}
    for matrix in matrices:
        part = align(matrix.table, keys)
        if reserved.intersection(part.columns) or not all(
            isinstance(c, str) and c.strip() for c in part.columns
        ):
            raise ValueError("Reserved or invalid feature name")
        if not set(matrix.categorical_columns).issubset(part.columns):
            raise ValueError("Unknown categorical column")
        categorical.extend(matrix.categorical_columns)
        parts.append(part)
    if len(set(categorical)) != len(categorical):
        raise ValueError("Duplicate categorical column")
    return PredictionInput(pd.concat(parts, axis=1, verify_integrity=True), tuple(categorical))


def assemble_training(
    candidates: TrainingCandidates,
    decisions: pd.DataFrame,
    inputs: PredictionInput,
    supports_weights: bool,
) -> TrainingInput:
    keys = decisions.index[decisions["selected"]]
    weights = decisions.loc[keys, "weight"]
    if not supports_weights and not weights.eq(1).all():
        raise ValueError("Model does not support sample weights")
    return TrainingInput(
        align(inputs.X, keys),
        inputs.categorical_columns,
        candidates.table.loc[keys, "target_s"],
        weights.copy(),
    )


def score_rows(reference: pd.DataFrame, predictions: Predictions) -> pd.DataFrame:
    table = align(predictions.table, reference.index)[["prediction_s", "status", "reason"]]
    status = table["status"]
    values = table["prediction_s"]
    if not status.isin(["predicted", "fallback", "unpredicted"]).all():
        raise ValueError("Invalid prediction status")
    missing = status.eq("unpredicted")
    if not (missing == values.isna()).all():
        raise ValueError("Missing prediction must match status")
    if not missing.all() and (
        not is_numeric_dtype(values)
        or is_bool_dtype(values)
        or not values.dropna().abs().lt(inf).all()
    ):
        raise ValueError("Invalid prediction values")
    if not table.loc[missing, "reason"].map(lambda r: isinstance(r, str) and bool(r.strip())).all():
        raise ValueError("Missing prediction reason")
    if missing.all():
        table["prediction_s"] = float("nan")
    result = reference.join(table)
    result["error_s"] = result["prediction_s"].astype(float) - result["target_s"]
    return result
