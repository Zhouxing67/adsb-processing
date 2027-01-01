"""Normalize Python dictionaries and TOML into the same experiment definition."""

import tomllib
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

from ..splits import TimeSplit

type Settings = dict[str, Any]

TASK = {
    "name": "taxi_in_at_aldt",
    "information_scenario": "original_od_assumed_available",
    "label_availability": "aibt_proxy",
}


def block(value: Any, required: str, optional: str = "") -> Settings:
    if not isinstance(value, dict):
        raise ValueError(f"Expected table with {required}")
    missing = set(required.split()) - value.keys()
    extra = value.keys() - set((required + " " + optional).split())
    if missing or extra:
        raise ValueError(f"Missing fields {sorted(missing)}, unexpected fields {sorted(extra)}")
    return value


def name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected nonempty name")
    return value


def method(value: Any) -> Settings:
    if isinstance(value, str):
        return {"name": name(value)}
    if not isinstance(value, dict):
        raise ValueError("Expected a method name or table")
    name(value.get("name"))
    return dict(value)


def items(value: Any) -> list:
    if not isinstance(value, list):
        raise ValueError("Expected list")
    return value


@dataclass(frozen=True, slots=True)
class RunSpec:
    name: str
    seed: int
    strategy: Settings
    sampler: Settings
    features: tuple[Settings, ...]
    model: Settings


@dataclass(frozen=True, slots=True)
class ExperimentSpec:
    name: str
    dataset_id: str
    timezone: str
    split: TimeSplit
    metrics: tuple[str, ...]
    runs: tuple[RunSpec, ...]
    source_toml: str | None = field(default=None, compare=False, repr=False)

    @classmethod
    def from_toml(cls, path: str | Path) -> "ExperimentSpec":
        source = Path(path).read_text("utf-8-sig")
        return replace(cls.from_dict(tomllib.loads(source)), source_toml=source)

    @classmethod
    def from_dict(cls, raw: Settings) -> "ExperimentSpec":
        block(raw, "experiment dataset task split evaluation runs", "defaults")
        experiment = block(raw["experiment"], "name")
        dataset = block(raw["dataset"], "id")
        if raw["task"] != TASK:
            raise ValueError(f"Supported task settings: {TASK}")
        split = block(raw["split"], "timezone train validation test")
        edges = []
        for part in ("train", "validation", "test"):
            left, right = items(split[part])
            if edges and left != edges[-1]:
                raise ValueError("Time windows must be contiguous")
            if not edges:
                edges.append(left)
            edges.append(right)
        periods = TimeSplit(*(date.fromisoformat(name(day)) for day in edges))
        evaluation = block(raw["evaluation"], "metrics population")
        if evaluation["population"] != {"name": "all_available"}:
            raise ValueError("Expected all_available evaluation population")
        metrics = tuple(name(m) for m in items(evaluation["metrics"]))
        if not metrics or len(set(metrics)) != len(metrics):
            raise ValueError("Expected distinct metrics")
        fields = "strategy seed sampler features model"
        defaults = block(raw.get("defaults", {}), "", fields)
        runs = []
        for entry in items(raw["runs"]):
            run = defaults | block(entry, "name", fields)
            seed = run.get("seed", 42)
            if type(seed) is not int or not 0 <= seed < 2**32:
                raise ValueError("Expected unsigned 32-bit seed")
            runs.append(
                RunSpec(
                    name(run["name"]),
                    seed,
                    method(run.get("strategy", "static")),
                    method(run.get("sampler", "all_available")),
                    tuple(method(f) for f in items(run.get("features", []))),
                    method(run.get("model")),
                )
            )
        if not runs or len({r.name for r in runs}) != len(runs):
            raise ValueError("Expected distinct run names")
        return cls(
            name(experiment["name"]),
            name(dataset["id"]),
            name(split["timezone"]),
            periods,
            metrics,
            tuple(runs),
        )
