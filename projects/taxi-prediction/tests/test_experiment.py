import json
import tomllib
from datetime import timedelta

import pandas as pd
import pytest
from research_data import open_experiment
from test_taxi_in import NOW, publish

from taxi_prediction.experiment import (
    ExperimentRunner,
    ExperimentSpec,
    FeatureMatrix,
    Predictions,
    Registry,
)
from taxi_prediction.experiment.assembly import (
    assemble_training,
    combine,
    decisions_for,
    score_rows,
)
from taxi_prediction.experiment.strategy import StaticStrategy
from taxi_prediction.sampling import SampleSelection, TrainingCandidates

CONFIG = """
[experiment]
name="smoke"
[dataset]
id="test"
[task]
name="taxi_in_at_aldt"
information_scenario="original_od_assumed_available"
label_availability="aibt_proxy"
[split]
timezone="Asia/Shanghai"
train=["2024-06-01","2024-11-01"]
validation=["2024-11-01","2024-12-01"]
test=["2024-12-01","2025-01-01"]
[evaluation]
metrics=["mae","rmse","bias","coverage"]
population={name="all_available"}
[defaults]
seed=7
model={name="constant",value=100}
[[runs]]
name="bad"
model="broken"
[[runs]]
name="zero"
[[runs]]
name="time"
features=["time"]
model="constant"
"""


class TimeFeature:
    columns = ("prediction_at",)

    def fit(self, data):
        assert list(data) == ["prediction_at"]
        assert len(data) == 2
        self.fitted = True
        data["leak"] = 1

    def transform(self, data):
        assert self.fitted and list(data) == ["prediction_at"]
        return FeatureMatrix(data.rename(columns={"prediction_at": "time"}).iloc[::-1])


class Constant:
    supports_weights = False
    supports_missing = False

    def __init__(self, seed, value=91):
        assert seed == 7
        self.value = value
        self.fitted = False

    def fit(self, data):
        assert not self.fitted
        assert data.X.index.equals(data.y.index)
        assert data.sample_weight.eq(1).all()
        self.fitted = True

    def predict(self, data):
        assert self.fitted and not hasattr(data, "y") and not hasattr(data, "sample_weight")
        return Predictions(
            pd.DataFrame(
                {"prediction_s": self.value, "status": "predicted", "reason": ""},
                index=data.flight_keys[::-1],
            )
        )


class Broken(Constant):
    def fit(self, data):
        raise RuntimeError("expected failure")


@pytest.fixture
def dataset(tmp_path):
    return publish(
        tmp_path / "data",
        extra_dates={
            "early": NOW - timedelta(days=3),
            "later": NOW - timedelta(days=1),
            "val": NOW + timedelta(days=1),
            "test": NOW + timedelta(days=31),
        },
    )


def runner():
    return ExperimentRunner(
        Registry(models={"constant": Constant, "broken": Broken}, features={"time": TimeFeature})
    )


def read(path):
    return json.loads(path.read_text("utf-8"))


def test_shared_entry_points_failure_isolation_and_replay(tmp_path, dataset):
    config = tmp_path / "config.toml"
    config.write_text(CONFIG, "utf-8")
    spec = ExperimentSpec.from_toml(config)
    assert spec == ExperimentSpec.from_dict(tomllib.loads(CONFIG))
    directory = runner().run(spec, dataset, tmp_path)
    assert (directory / "config.toml").read_text("utf-8") == CONFIG
    info = read(directory / "experiment.json")
    assert info["status"] == "partial", info["runs"]
    assert "expected failure" in info["runs"][0]["error"]
    summary = read(directory / "summary.json")
    assert set(summary) == {"R002", "R003"}
    assert summary["R002"]["validation"]["mae"] == 9.875
    assert summary["R003"]["validation"] == {
        "mae": 0.875,
        "bias": 0.875,
        "rmse": 0.875,
        "coverage": 1.0,
        "fallback": 0,
        "requested": 2,
        "paired": 2,
    }
    assert info["runs"][1]["columns"] == []
    assert info["runs"][2]["columns"] == ["time"]
    location = directory / "runs" / "R003"
    predictions = pd.read_parquet(location / "predictions.parquet")
    assert predictions["split"].tolist() == ["validation", "validation"]
    assert predictions.index.name == "flight_key"
    assert pd.read_parquet(location / "samples.parquet")["selected"].sum() == 2
    saved = read(location / "config.json")
    assert saved["runs"][0]["model"] == {"name": "constant", "value": 91}
    replay = runner().run(ExperimentSpec.from_dict(saved), dataset, tmp_path, include_test=True)
    assert replay != directory
    assert read(replay / "experiment.json")["status"] == "completed"
    scores = read(replay / "summary.json")["R001"]
    assert scores["validation"] == summary["R003"]["validation"]
    assert scores["test"]["requested"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"sampler": "unknown"},
        {"model": {"name": "constant", "typo": 1}},
        {"features": ["missing"]},
        {"name": "bad"},
        {"split": "custom"},
        {"seed": -1},
        {"strategy": "rolling"},
    ],
)
def test_bad_config_rejected_before_opening_data(tmp_path, change):
    raw = tomllib.loads(CONFIG)
    raw["runs"][1].update(change)
    with pytest.raises((ValueError, TypeError)):
        runner().run(ExperimentSpec.from_dict(raw), tmp_path / "absent", tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("field,value", [("dataset", "other"), ("timezone", "UTC")])
def test_snapshot_identity(tmp_path, dataset, field, value):
    raw = tomllib.loads(CONFIG)
    if field == "timezone":
        raw["split"]["timezone"] = value
    else:
        raw["dataset"]["id"] = value
    with pytest.raises(ValueError, match="timezone"):
        runner().run(ExperimentSpec.from_dict(raw), dataset, tmp_path)


def test_forbidden_feature_inputs():
    class Leaky(TimeFeature):
        columns = ("target_s",)

    r = runner()
    r.registry.features["time"] = Leaky
    spec = ExperimentSpec.from_dict(tomllib.loads(CONFIG))
    with pytest.raises(ValueError, match="Unsupported feature"):
        r.registry.prepare(spec.runs[-1], spec.metrics)


def test_alignment_and_weights():
    keys = pd.Index(["b", "a"], name="flight_key")
    candidates = TrainingCandidates(
        pd.Timestamp(NOW), pd.DataFrame({"target_s": [5, 2]}, index=keys)
    )
    selection = pd.DataFrame(
        {"selected": True, "reason": "ok", "weight": [0.25, 1]}, index=keys[::-1]
    )
    decisions = decisions_for(candidates, SampleSelection(selection))
    features = FeatureMatrix(pd.DataFrame({"f": [1, 2]}, index=keys[::-1]), ("f",))
    x = combine(keys, [features])
    inputs = assemble_training(candidates, decisions, x, True)
    assert inputs.X.f.tolist() == [2, 1]
    assert inputs.y.tolist() == [5, 2]
    assert inputs.sample_weight.tolist() == [1, 0.25]
    with pytest.raises(ValueError, match="weights"):
        assemble_training(candidates, decisions, x, False)
    for weight in [-1, float("inf"), float("nan")]:
        with pytest.raises(ValueError, match="weights"):
            decisions_for(candidates, SampleSelection(selection.assign(weight=weight)))
    with pytest.raises(ValueError):
        combine(keys, [features, features])
    for bad in [["a"], ["a", "a"], ["a", "x"]]:
        with pytest.raises(ValueError, match="flight_key"):
            combine(keys, [FeatureMatrix(pd.DataFrame(index=bad))])


def test_prediction_fallback_and_no_prediction():
    reference = pd.DataFrame({"target_s": [2, 4]}, index=["a", "b"])
    table = pd.DataFrame(
        {
            "prediction_s": [None, 1],
            "status": ["unpredicted", "fallback"],
            "reason": ["missing", "unseen"],
        },
        index=["b", "a"],
    )
    rows = score_rows(reference, Predictions(table))
    assert rows.at["a", "error_s"] == -1
    assert pd.isna(rows.at["b", "error_s"])
    with pytest.raises(ValueError):
        score_rows(reference, Predictions(table.assign(reason="")))


def test_no_predictions_preserves_denominator(tmp_path, dataset):
    class Abstain(Constant):
        def predict(self, data):
            return Predictions(
                pd.DataFrame(
                    {"prediction_s": pd.NA, "status": "unpredicted", "reason": "missing"},
                    index=data.flight_keys,
                )
            )

    raw = tomllib.loads(CONFIG)
    raw["runs"] = [{"name": "empty", "model": "abstain"}]
    reg = Registry(models={"abstain": Abstain})
    directory = ExperimentRunner(reg).run(ExperimentSpec.from_dict(raw), dataset, tmp_path)
    scores = read(directory / "summary.json")["R001"]["validation"]
    assert scores["coverage"] == scores["paired"] == 0
    assert scores["requested"] == 2
    assert scores["mae"] is None


def test_replace_selector_without_changing_population(tmp_path, dataset):
    class First:
        def select(self, candidates):
            return SampleSelection(
                pd.DataFrame(
                    {
                        "selected": [True, False],
                        "weight": [1.0, None],
                        "reason": ["first", "excluded"],
                    },
                    index=candidates.flight_keys[::-1],
                )
            )

    class Single(Constant):
        def fit(self, data):
            assert len(data.y) == 1
            super().fit(data)

    raw = tomllib.loads(CONFIG)
    raw["runs"] = [{"name": "one", "sampler": "first", "model": "single"}, {"name": "both"}]
    r = runner()
    r.registry.models["single"] = Single
    r.registry.samplers["first"] = First
    directory = r.run(ExperimentSpec.from_dict(raw), dataset, tmp_path)
    results = read(directory / "summary.json")
    assert (
        results["R001"]["validation"]["requested"]
        == results["R002"]["validation"]["requested"]
        == 2
    )


@pytest.mark.parametrize("fault", ["extra_period", "lost_row", "wrong_key"])
def test_runner_controls_scope_and_scoring(tmp_path, dataset, fault):
    class InvalidStrategy(StaticStrategy):
        def execute(self, candidates, attributes, requests, methods):
            assert set(requests) == {"validation"}
            assert set(attributes.index) == set(candidates.flight_keys) | set(
                requests["validation"]
            )
            assert "target_s" not in attributes
            result = super().execute(candidates, attributes, requests, methods)
            values = result.predictions["validation"].table
            if fault == "extra_period":
                result.predictions["test"] = Predictions(values)
            elif fault == "wrong_key":
                result.predictions["validation"] = Predictions(values.reset_index(drop=True))
            else:
                result.predictions["validation"] = Predictions(values.iloc[1:])
            return result

    raw = tomllib.loads(CONFIG)
    raw["runs"] = [{"name": "bad", "strategy": "invalid"}, {"name": "good"}]
    r = runner()
    r.registry.strategies["invalid"] = InvalidStrategy
    result = open_experiment(r.run(ExperimentSpec.from_dict(raw), dataset, tmp_path))
    assert result.metadata["status"] == "partial"
    assert set(result.summary()) == {"R002"}
    message = result.run("R001").metadata["error"]
    assert ("periods" if fault == "extra_period" else "flight_key") in message
    result.validate()


def test_reject_mismatched_labels_before_output(tmp_path):
    path = publish(tmp_path / "bad", seconds=999, extra_dates={"train": NOW - timedelta(days=1)})
    with pytest.raises(ValueError, match="taxi_in_s.*2 flights.*ZBAA"):
        runner().run(ExperimentSpec.from_dict(tomllib.loads(CONFIG)), path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_replay_requires_original_input_and_scope(tmp_path, dataset):
    raw = tomllib.loads(CONFIG)
    raw["runs"] = [{"name": "valid"}]
    r = runner()
    for test in [False, True]:
        path = r.run(ExperimentSpec.from_dict(raw), dataset, tmp_path, include_test=test)
        with pytest.raises(ValueError, match="scope"):
            r.replay(path, dataset, tmp_path, include_test=not test)
        repeated = open_experiment(r.replay(path, dataset, tmp_path, include_test=test))
        repeated.validate()
        assert repeated.metadata["replay_of"] == path.name
        assert repeated.summary() == open_experiment(path).summary()
    alternate = publish(tmp_path / "same-id", extra_dates={"train": NOW - timedelta(days=1)})
    with pytest.raises(ValueError, match="snapshot"):
        r.replay(path, alternate, tmp_path, include_test=True)


@pytest.mark.parametrize(
    "model,features", [("od_median", []), ("od_median", ["aircraft"]), ("lightgbm", [])]
)
def test_model_input_preflight(tmp_path, model, features):
    raw = tomllib.loads(CONFIG)
    raw["runs"] = [dict(name="bad", model=model, features=features)]
    with pytest.raises(ValueError, match="feature"):
        ExperimentRunner(Registry()).run(
            ExperimentSpec.from_dict(raw), tmp_path / "absent", tmp_path
        )


def test_zero_weight_requires_positive_peer():
    keys = pd.Index(["a", "b"])
    candidates = TrainingCandidates(pd.Timestamp(NOW), pd.DataFrame(index=keys))
    table = pd.DataFrame({"selected": True, "weight": [0.0, 1.0], "reason": "example"}, index=keys)
    assert decisions_for(candidates, SampleSelection(table)).weight.tolist() == [0.0, 1.0]
    with pytest.raises(ValueError, match="weight"):
        decisions_for(candidates, SampleSelection(table.assign(weight=0.0)))


def test_custom_metric_cannot_override_pair_counts():
    raw = tomllib.loads(CONFIG)
    raw["evaluation"]["metrics"] = ["paired"]
    spec = ExperimentSpec.from_dict(raw)
    registry = runner().registry
    registry.metrics["paired"] = lambda errors: 0
    with pytest.raises(ValueError, match="reserved"):
        registry.prepare(spec.runs[0], spec.metrics)
