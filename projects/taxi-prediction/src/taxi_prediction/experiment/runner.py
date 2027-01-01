"""Serial orchestration and local run records. Only completed runs enter the summary."""

import hashlib
import json
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from research_data import RESULT_VERSION, open_experiment

from ..audit import duration_mismatches
from ..sampling import build_populations
from ..tasks import load_taxi_in
from .config import TASK, ExperimentSpec, Settings
from .registry import Registry
from .strategy import RunResult, execute_run


def write_json(path: Path, data: object) -> None:
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


def source_digest() -> str:
    """Identify local source even when the checkout has uncommitted edits."""
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def save_result(directory: Path, result: RunResult) -> None:
    result.samples.to_parquet(directory / "samples.parquet", engine="pyarrow", index=True)
    result.predictions.to_parquet(directory / "predictions.parquet", engine="pyarrow", index=True)
    write_json(directory / "metrics.json", result.metrics)


class ExperimentRunner:
    def __init__(self, registry: Registry):
        self.registry = registry

    def run(
        self, spec: ExperimentSpec, dataset: Path, output: Path, *, include_test: bool = False
    ) -> Path:
        return self._run(spec, dataset, output, include_test, None)

    def replay(
        self, original: Path, dataset: Path, output: Path, *, include_test: bool = False
    ) -> Path:
        experiment = open_experiment(original)
        info = experiment.metadata
        if info["include_test"] != include_test:
            raise ValueError(
                "Replay must match original scope; test requires explicit --include-test"
            )
        experiment.validate()
        spec = ExperimentSpec.from_dict(info["definition"])
        return self._run(spec, dataset, output, include_test, info)

    def _run(
        self,
        spec: ExperimentSpec,
        dataset: Path,
        output: Path,
        include_test: bool,
        original: Settings | None,
    ) -> Path:
        prepared = [self.registry.prepare(run, spec.metrics) for run in spec.runs]
        task = load_taxi_in(dataset)
        if (
            spec.dataset_id != task.dataset_id
            or task.metadata["airport"]["timezone"] != spec.timezone
        ):
            raise ValueError("Dataset ID or airport timezone differs from experiment")
        if original and task.metadata != original["snapshot"]:
            raise ValueError("Replay snapshot differs from original, including table checksums")
        mismatches = duration_mismatches(task.targets)
        if len(mismatches):
            raise ValueError(
                f"taxi_in_s differs from AIBT - ALDT: {len(mismatches)} flights; "
                f"examples: {mismatches[:10].tolist()}"
            )
        populations = build_populations(task, spec.split)
        split = spec.split
        common: Settings = {
            "experiment": {"name": spec.name},
            "dataset": {"id": spec.dataset_id},
            "task": TASK,
            "split": {
                "timezone": spec.timezone,
                "train": [split.train_start.isoformat(), split.validation_start.isoformat()],
                "validation": [split.validation_start.isoformat(), split.test_start.isoformat()],
                "test": [split.test_start.isoformat(), split.test_end.isoformat()],
            },
            "evaluation": {"population": {"name": "all_available"}, "metrics": spec.metrics},
        }
        experiment_id = uuid4().hex
        directory = output / experiment_id
        info: Settings = {
            "result_version": RESULT_VERSION,
            "taxi_prediction_sha256": source_digest(),
            "experiment_id": experiment_id,
            "include_test": include_test,
            "created_at": datetime.now(UTC).isoformat(),
            "snapshot": task.metadata,
            "python": sys.version,
            "versions": {
                p: version(p)
                for p in (
                    "taxi-prediction",
                    "research-data",
                    "pandas",
                    "pyarrow",
                    "numpy",
                    "scipy",
                    "lightgbm",
                )
            },
            "definition": common | {"runs": [config for _, _, config in prepared]},
            "runs": [],
            "status": "running",
        }
        if original:
            info["replay_of"] = original["experiment_id"]
        json.dumps(info, allow_nan=False)
        directory.mkdir(parents=True)
        if spec.source_toml is not None:
            (directory / "config.toml").write_text(spec.source_toml, encoding="utf-8")
        write_json(directory / "experiment.json", info)
        summary = {}
        for number, (strategy, methods, config) in enumerate(prepared, 1):
            run_id = f"R{number:03}"
            location = directory / "runs" / run_id
            location.mkdir(parents=True)
            record: Settings = {
                "result_version": RESULT_VERSION,
                "experiment_id": experiment_id,
                "run_id": run_id,
                "name": config["name"],
                "dataset_id": task.dataset_id,
                "status": "running",
                "started_at": datetime.now(UTC).isoformat(),
            }
            write_json(location / "manifest.json", record)
            write_json(location / "config.json", common | {"runs": [config]})
            checksums = {
                "config.json": hashlib.sha256((location / "config.json").read_bytes()).hexdigest()
            }
            try:
                result = execute_run(strategy, task, populations, methods, include_test)
                save_result(location, result)
                for name in ("samples.parquet", "predictions.parquet", "metrics.json"):
                    with (location / name).open("rb") as stream:
                        checksums[name] = hashlib.file_digest(stream, "sha256").hexdigest()
            except Exception as error:
                record.update(status="failed", error=f"{type(error).__name__}: {error}")
            else:
                record.update(
                    status="completed",
                    columns=result.columns,
                    dtypes=result.dtypes,
                    categorical_columns=result.categorical,
                )
                summary[run_id] = result.metrics
            record["sha256"] = checksums
            record["finished_at"] = datetime.now(UTC).isoformat()
            write_json(location / "manifest.json", record)
            info["runs"].append(record)
        info["status"] = (
            "completed" if len(summary) == len(prepared) else ("partial" if summary else "failed")
        )
        write_json(directory / "summary.json", summary)
        write_json(directory / "experiment.json", info)
        return directory
