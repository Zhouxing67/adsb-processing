from datetime import date

import pandas as pd
import pytest

from taxi_prediction import (
    ZBAA_2024,
    AllAvailableSampler,
    TaskData,
    TimeSplit,
    build_populations,
)
from taxi_prediction.audit import audit_populations


def task_for(rows, timezone="Asia/Shanghai"):
    targets = pd.DataFrame.from_dict(
        rows, orient="index", columns=["prediction_at", "target_end_at", "target_s"]
    ).rename_axis("flight_key")
    for column in ("prediction_at", "target_end_at"):
        targets[column] = pd.to_datetime(targets[column], utc=True, format="mixed")
    targets["end_source"] = "model_estimated"
    return TaskData(
        "taxi_in_at_aldt",
        {"airport": {"timezone": timezone}, "dataset_id": "fixture"},
        pd.DataFrame(index=targets.index),
        targets,
        pd.DataFrame(),
    )


def test_local_boundaries_and_label_cutoff():
    task = task_for(
        {
            "test_end": ("2024-12-31 16:00", None, 1),
            "before": ("2024-05-31 15:59:59.999999", None, 1),
            "start": ("2024-05-31 16:00", "2024-05-31 16:01", 60),
            "on_cutoff": ("2024-10-31 15:59", "2024-10-31 16:00", 60),
            "late": ("2024-10-31 15:59", "2024-10-31 16:00:00.000001", 60.000001),
            "validation": ("2024-10-31 16:00", "2024-10-31 16:01", 60),
            "test": ("2024-11-30 16:00", "2024-11-30 16:01", 60),
            "cross_end": ("2024-12-31 15:59", "2024-12-31 16:01", 120),
            "missing": (None, None, None),
        }
    )
    original = task.targets
    populations = build_populations(task, ZBAA_2024)
    assignment = populations.assignments
    assert assignment.index.equals(task.flight_keys)
    assert assignment["split"].tolist() == [
        "outside",
        "outside",
        "train",
        "train",
        "train",
        "validation",
        "test",
        "test",
        "missing_prediction_at",
    ]
    assert assignment.at["late", "reason"] == "label_after_cutoff"
    training = populations.training
    assert training.cutoff_at == pd.Timestamp("2024-10-31 16:00Z")
    assert training.flight_keys.tolist() == ["start", "on_cutoff"]
    assert training.table["end_source"].eq("model_estimated").all()
    assert training.table.at["on_cutoff", "label_available_at"] == training.cutoff_at
    assert populations.evaluation("validation").index.tolist() == ["validation"]
    assert populations.evaluation("test").index.tolist() == ["test", "cross_end"]
    result = AllAvailableSampler().select(training).table
    assert result.index.equals(training.flight_keys)
    assert result["selected"].all() and result["weight"].eq(1).all()
    assert result["reason"].eq("all_available").all()
    assert audit_populations(populations)["excluded"] == {
        "outside": 2,
        "missing_prediction_at": 1,
        "label_after_cutoff": 1,
    }
    pd.testing.assert_frame_equal(task.targets, original)


def test_finite_labels_and_isolated_views():
    task = task_for(
        {
            "no_end": ("2024-07-01", None, 1),
            "no_target": ("2024-07-01", None, None),
            "infinite": ("2024-07-01", "2024-07-02", float("inf")),
            "missing_val": ("2024-11-03", None, float("nan")),
            "bad_test": ("2024-12-03", None, float("-inf")),
            "long": ("2024-07-01", "2024-07-02", 86400),
            "test": ("2024-12-01", None, 10),
        }
    )
    populations = build_populations(task, ZBAA_2024)
    assert populations.assignments["reason"].tolist() == [
        "unknown_label_time",
        "missing_target",
        "invalid_target",
        "missing_target",
        "invalid_target",
        "available",
        "available",
    ]
    assert populations.training.flight_keys.tolist() == ["long"]
    assert populations.evaluation("validation").empty
    test = populations.evaluation("test")
    test.loc["test", "target_s"] = 0
    assert populations.evaluation("test").at["test", "target_s"] == 10
    with pytest.raises(ValueError):
        populations.evaluation("train")


def test_custom_dates_use_manifest_timezone_and_empty_training():
    split = TimeSplit(date(2024, 1, 1), date(2024, 2, 1), date(2024, 3, 1), date(2024, 4, 1))
    task = task_for({"v": ("2024-02-29 23:30", "2024-02-29 23:31", 60)}, timezone="UTC")
    report = audit_populations(build_populations(task, split))
    assert report["validation"] == 1
    assert report["selected"] == report["test"] == 0
    with pytest.raises(ValueError, match="strictly increasing"):
        TimeSplit(split.train_start, split.validation_start, split.validation_start, split.test_end)
