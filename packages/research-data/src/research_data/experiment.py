"""Offline experiment results. No model imports or deserialization."""

import hashlib
import json
from copy import deepcopy
from math import isclose, isfinite
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from .manifest import DatasetError

RESULT_VERSION = "1.0.0"
type Record = dict[str, Any]


def _object(path: Path) -> Record:
    try:
        value = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise DatasetError(f"Cannot read {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise DatasetError(f"Expected object in {path.name}")
    return value


class ExperimentRun:
    def __init__(self, directory: Path, record: Record):
        self._directory = directory
        self._record = record
        if _object(directory / "manifest.json") != record:
            raise DatasetError("Run manifest differs from experiment")

    @property
    def metadata(self) -> Record:
        return deepcopy(self._record)

    def _file(self, name: str) -> Path:
        path = self._directory / name
        if path.is_symlink() or not path.is_file():
            raise DatasetError(f"Missing local result: {name}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if self._record.get("sha256", {}).get(name) != digest:
            raise DatasetError(f"Result checksum mismatch: {name}")
        return path

    def config(self) -> Record:
        config = _object(self._file("config.json"))
        if config.get("dataset") != {"id": self._record["dataset_id"]}:
            raise DatasetError("Run configuration dataset mismatch")
        return config

    def metrics(self) -> Record:
        return _object(self._file("metrics.json"))

    def _table(self, name: str, required: str) -> pa.Table:
        with pq.ParquetFile(self._file(name)) as parquet:
            table = parquet.read()
        columns = set(required.split()) | {"flight_key", "split"}
        if not columns.issubset(table.column_names):
            raise DatasetError(f"Missing result columns in {name}")
        keys = table["flight_key"]
        if keys.null_count or len(keys.unique()) != len(keys):
            raise DatasetError(f"Invalid flight keys in {name}")
        return table

    def samples(self) -> pa.Table:
        return self._table("samples.parquet", "eligible reason selected weight selection_reason")

    def predictions(self) -> pa.Table:
        return self._table(
            "predictions.parquet", "prediction_at target_s prediction_s error_s status reason"
        )


class Experiment:
    def __init__(self, directory: Path):
        self._directory = directory
        info = _object(directory / "experiment.json")
        if info.get("result_version") != RESULT_VERSION:
            raise DatasetError("Unsupported experiment result version")
        records = info.get("runs")
        if not isinstance(records, list) or not records:
            raise DatasetError("Expected experiment runs")
        self._runs: dict[str, ExperimentRun] = {}
        completed = {}
        try:
            for number, record in enumerate(records, 1):
                key = f"R{number:03}"
                if (
                    record["result_version"] != RESULT_VERSION
                    or record["run_id"] != key
                    or record["experiment_id"] != info["experiment_id"]
                    or record["dataset_id"] != info["snapshot"]["dataset_id"]
                ):
                    raise DatasetError("Experiment identity mismatch")
                run = ExperimentRun(directory / "runs" / key, record)
                self._runs[key] = run
                if record["status"] == "completed":
                    completed[key] = run.metrics()
                elif record["status"] != "failed":
                    raise DatasetError("Unfinished run")
        except (KeyError, TypeError, AttributeError) as exc:
            raise DatasetError("Malformed experiment manifest") from exc
        status = (
            "completed"
            if len(completed) == len(records)
            else ("partial" if completed else "failed")
        )
        if info.get("status") != status or _object(directory / "summary.json") != completed:
            raise DatasetError("Experiment status or summary mismatch")
        self._info = info
        self._summary = completed

    @property
    def metadata(self) -> Record:
        return deepcopy(self._info)

    def validate(self) -> None:
        """Recheck the on-disk snapshot and cross-file invariants without training dependencies."""
        current = Experiment(self._directory)
        if current.metadata != self._info or current.summary() != self._summary:
            raise DatasetError("Experiment changed after opening")
        try:
            self._validate_runs()
        except (KeyError, TypeError, AttributeError, IndexError, pa.ArrowException) as exc:
            raise DatasetError("Malformed experiment result") from exc

    def _validate_runs(self) -> None:
        definition = self._info["definition"].copy()
        configs = definition.pop("runs")
        include_test = self._info["include_test"]
        if type(include_test) is not bool or len(configs) != len(self._runs):
            raise DatasetError("Invalid evaluation scope or run count")
        periods = {"validation", "test"} if include_test else {"validation"}
        baseline = None
        for run, config in zip(self._runs.values(), configs, strict=True):
            expected = definition | {"runs": [config]}
            if config["name"] != run.metadata["name"] or run.config() != expected:
                raise DatasetError("Experiment and run configurations differ")
            if run.metadata["status"] == "failed":
                continue
            samples = run.samples().select(["flight_key", "split", "eligible"])
            metrics = run.metrics()
            required = set(definition["evaluation"]["metrics"])
            if any(not required.issubset(scores) for scores in metrics.values()):
                raise DatasetError("Missing configured evaluation metrics")
            reference = _validate_predictions(samples, run.predictions(), periods, metrics)
            if baseline is None:
                baseline = reference
            elif baseline != reference:
                raise DatasetError("Evaluation population or reference labels differ across runs")

    def runs(self) -> tuple[str, ...]:
        return tuple(self._runs)

    def run(self, run_id: str) -> ExperimentRun:
        return self._runs[run_id]

    def summary(self) -> Record:
        return deepcopy(self._summary)


def open_experiment(path: str | Path) -> Experiment:
    return Experiment(Path(path).resolve())


type Reference = dict[str, tuple[str, object, float]]


def _validate_predictions(
    samples: pa.Table, predictions: pa.Table, periods: set[str], metrics: Record
) -> Reference:
    if set(metrics) != periods:
        raise DatasetError("Metrics differ from requested evaluation periods")
    expected = {
        row["flight_key"]: row["split"]
        for row in samples.to_pylist()
        if row["eligible"] and row["split"] in periods
    }
    reference: Reference = {}
    counts = {period: {"requested": 0, "paired": 0, "fallback": 0} for period in periods}
    for row in predictions.to_pylist():
        key, period, status = row["flight_key"], row["split"], row["status"]
        if period not in periods or expected.get(key) != period:
            raise DatasetError("Unexpected prediction key or period")
        target, value, error = row["target_s"], row["prediction_s"], row["error_s"]
        if not isfinite(target) or row["prediction_at"] is None:
            raise DatasetError("Invalid reference")
        reference[key] = (period, row["prediction_at"], target)
        count = counts[period]
        count["requested"] += 1
        if status == "unpredicted":
            if value is not None or error is not None or not row["reason"]:
                raise DatasetError("Invalid missing prediction")
        elif status in ("predicted", "fallback"):
            if not isfinite(value) or not isclose(value - target, error, abs_tol=1e-9):
                raise DatasetError("Invalid prediction or signed error")
            count["paired"] += 1
            count["fallback"] += int(status == "fallback")
        else:
            raise DatasetError("Unknown prediction status")
    if reference.keys() != expected.keys():
        raise DatasetError("Missing prediction keys")
    for period, count in counts.items():
        scores = metrics[period]
        if not count["requested"] or any(scores[k] != v for k, v in count.items()):
            raise DatasetError("Evaluation counts differ from predictions")
        if not isclose(scores["coverage"], count["paired"] / count["requested"]):
            raise DatasetError("Coverage differs from predictions")
    return reference
