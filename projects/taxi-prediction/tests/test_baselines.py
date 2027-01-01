"""Baseline features, category isolation and fallback semantics."""

import pandas as pd
import pytest

from taxi_prediction import ZBAA_2024, TaskData, build_populations
from taxi_prediction.experiment import PredictionInput, TrainingInput
from taxi_prediction.experiment.strategy import Methods, StaticStrategy, execute_run
from taxi_prediction.features import AircraftFeatures, ODFeatures, TemporalFeatures
from taxi_prediction.models import LightGBMPredictor, ODMedian
from taxi_prediction.sampling import AllAvailableSampler


def training(frame, y, categorical=()):
    return TrainingInput(
        frame, categorical, pd.Series(y, index=frame.index), pd.Series(1.0, index=frame.index)
    )


@pytest.mark.parametrize("complete", [True, False])
def test_od_median_uses_complete_pairs_and_global_fallback(complete):
    frame = pd.DataFrame({"runway": ["18L", "18L", "18L", None], "stand": ["01", "01", None, "02"]})
    if not complete:
        frame["stand"] = None
    model = ODMedian()
    model.fit(training(frame, [100.0, 200.0, 500.0, 600.0]))
    requests = pd.DataFrame(
        {"runway": ["18L", "18L", None, "18L", "18L"], "stand": ["01", "02", "02", None, "01"]},
        index=list("edabc"),
    )
    result = model.predict(PredictionInput(requests, ())).table
    assert result.index.equals(requests.index)
    expected = 150 if complete else 350
    assert result.prediction_s.tolist() == [expected, 350, 350, 350, expected]
    assert result.reason.tolist()[1:4] == ["unseen_od", "missing_od", "missing_od"]
    assert (result.status == "fallback").sum() == (3 if complete else 5)


def test_original_fields_only_and_local_calendar():
    keys = pd.Index(["train", "val"], name="flight_key")
    flights = pd.DataFrame(
        {
            "original_runway": ["18L", None],
            "original_stand": ["001", None],
            "stand": ["changed", "changed"],
            "aircraft_type": ["A", "B"],
        },
        index=keys,
    )
    times = pd.to_datetime(["2024-10-20 16:00", "2024-11-03 16:01"], utc=True)
    targets = pd.DataFrame(
        {
            "prediction_at": times,
            "target_s": 5.0,
            "target_end_at": pd.to_datetime(
                ["2024-10-20 16:00:05", "2024-11-03 16:01:05"], utc=True
            ),
        },
        index=keys,
    )
    task = TaskData(
        "taxi_in_at_aldt",
        {"dataset_id": "v", "airport": {"timezone": "Asia/Shanghai"}},
        flights,
        targets,
        pd.DataFrame(),
    )

    class Inspect(ODMedian):
        def fit(self, data):
            assert data.X.iloc[0].tolist() == ["18L", "001", 0, 0, "A"]
            assert data.categorical_columns == ("runway", "stand", "aircraft_type")
            super().fit(data)

        def predict(self, data):
            assert not hasattr(data, "y")
            assert data.X.stand.isna().all()
            assert data.X.iloc[0, 2:].tolist() == [0, 0, "B"]
            return super().predict(data)

    methods = Methods(
        AllAvailableSampler(), [ODFeatures(), TemporalFeatures(), AircraftFeatures()], Inspect(), {}
    )
    result = execute_run(StaticStrategy(), task, build_populations(task, ZBAA_2024), methods, False)
    assert result.metrics["validation"]["fallback"] == 1


def test_lightgbm_unseen_category_and_deterministic_refit():
    x = pd.DataFrame({"stand": ["001", "002", None] * 40, "hour": list(range(24)) * 5})
    fit = training(x, [1.0, 9.0, 4.0] * 40, ("stand",))
    fit.sample_weight.iloc[0] = 0.5
    test = pd.DataFrame({"stand": ["003", None, "001"], "hour": [5, 5, 5]}, index=["c", "a", "b"])
    request = PredictionInput(test, ("stand",))
    model = LightGBMPredictor(seed=42, rounds=10)
    model.fit(fit)
    result = model.predict(request).table
    assert result.index.equals(test.index)
    assert result.prediction_s.notna().all()
    assert result.prediction_s.iloc[0] == result.prediction_s.iloc[1]
    assert test.stand.iloc[0] == "003"
    assert list(model.categories["stand"].categories) == ["001", "002"]
    model.fit(fit)
    pd.testing.assert_frame_equal(result, model.predict(request).table, check_exact=True)
