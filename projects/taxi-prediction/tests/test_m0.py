import json
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pytest
from research_data import DatasetError, open_experiment
from test_taxi_in import NOW, publish

from taxi_prediction.cli import main
from taxi_prediction.experiment import PredictionInput, TrainingInput
from taxi_prediction.models import GlobalMedian


def test_median_uses_training_labels_only():
    model = GlobalMedian()
    request = PredictionInput(pd.DataFrame(index=["c", "a"]), ())
    with pytest.raises(RuntimeError):
        model.predict(request)
    labels = pd.Series([2.0, 3.0, 1000.0, 9.0])
    training = TrainingInput(
        pd.DataFrame(index=labels.index), (), labels, pd.Series(1.0, index=labels.index)
    )
    model.fit(training)
    predictions = model.predict(request).table
    assert predictions.index.tolist() == ["c", "a"]
    assert predictions.prediction_s.tolist() == [6.0, 6.0]
    training.sample_weight.iloc[0] = 0.5
    with pytest.raises(ValueError, match="unit"):
        model.fit(training)


@pytest.fixture
def experiment(tmp_path, monkeypatch, capsys):
    dataset = publish(
        tmp_path / "input",
        extra_dates={
            "train": NOW - timedelta(days=2),
            "test": NOW + timedelta(days=31),
        },
    )
    config = Path(__file__).parents[1] / "configs/experiments/zbaa_taxi_in_m0.toml"
    local = tmp_path / "m0.toml"
    local.write_text(
        config.read_text("utf-8").replace("ZBAA-20261231T220654Z-8fda92afcb25", "test"), "utf-8"
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "taxi",
            "experiment",
            "run",
            str(local),
            "--dataset",
            str(dataset),
            "--output",
            str(tmp_path / "results"),
        ],
    )
    assert main() == 0
    return Path(json.loads(capsys.readouterr().out)["path"])


def test_cli_to_public_reader(experiment):
    result = open_experiment(experiment)
    assert result.runs() == ("R001",)
    run = result.run("R001")
    assert run.metadata["dataset_id"] == "test"
    assert run.config()["runs"][0]["model"] == {"name": "global_median"}
    assert run.metrics() == result.summary()["R001"]
    assert run.metrics()["validation"]["paired"] == 1
    assert run.samples().num_rows == 5
    table = run.predictions()
    assert table["split"].to_pylist() == ["validation"]
    assert table["prediction_s"].to_pylist() == [90.125]
    assert table["error_s"].to_pylist() == [0.0]
    with pytest.raises(KeyError):
        result.run("../R001")


@pytest.mark.parametrize(
    "file", ["samples.parquet", "predictions.parquet", "metrics.json", "config.json"]
)
def test_reject_corrupt_run(experiment, file):
    (experiment / "runs" / "R001" / file).write_bytes(b"broken")
    with pytest.raises(DatasetError, match="checksum"):
        run = open_experiment(experiment).run("R001")
        run.config()
        run.samples()
        run.predictions()


@pytest.mark.parametrize("name", ["experiment.json", "summary.json", "runs/R001/manifest.json"])
def test_reject_invalid_metadata(experiment, name):
    (experiment / name).write_text("{}")
    with pytest.raises(DatasetError):
        open_experiment(experiment)


@pytest.mark.parametrize(
    "fault", ["config", "scope", "counts", "fallback", "coverage", "key", "error"]
)
def test_full_validation_detects_cross_file_disagreement(experiment, fault):
    import hashlib

    info_path = experiment / "experiment.json"
    info = json.loads(info_path.read_text())
    record = info["runs"][0]
    directory = experiment / "runs" / "R001"
    if fault == "config":
        info["definition"]["runs"][0]["model"]["name"] = "other"
    elif fault == "scope":
        info["include_test"] = True
    else:
        if fault in ("key", "error"):
            file = directory / "predictions.parquet"
            frame = pd.read_parquet(file)
            if fault == "key":
                frame.index = pd.Index(["other"], name="flight_key")
            else:
                frame["error_s"] = 7
            frame.to_parquet(file, index=True)
        else:
            file = directory / "metrics.json"
            metrics = json.loads(file.read_text())
            metrics["validation"]["paired" if fault == "counts" else fault] = (
                0 if fault != "fallback" else 1
            )
            file.write_text(json.dumps(metrics))
            (experiment / "summary.json").write_text(json.dumps({"R001": metrics}))
        record["sha256"][file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
        (directory / "manifest.json").write_text(json.dumps(record))
    info_path.write_text(json.dumps(info))
    result = open_experiment(experiment)
    with pytest.raises(DatasetError):
        result.validate()


def test_cli_replay_and_scope_guard(experiment, tmp_path, monkeypatch, capsys):
    args = [
        "taxi",
        "experiment",
        "replay",
        str(experiment),
        "--dataset",
        str(tmp_path / "input"),
        "--output",
        str(tmp_path / "repeat"),
    ]
    monkeypatch.setattr(sys, "argv", args + ["--include-test"])
    with pytest.raises(SystemExit) as rejected:
        main()
    assert rejected.value.code == 2
    assert "scope" in capsys.readouterr().err
    assert not (tmp_path / "repeat").exists()
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    result = open_experiment(json.loads(capsys.readouterr().out)["path"])
    result.validate()
    assert result.metadata["replay_of"] == experiment.name
