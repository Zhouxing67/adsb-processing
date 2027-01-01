"""Local, explicit factories. Each run gets fresh instances."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from inspect import Parameter, signature
from math import sqrt
from typing import Any

from ..sampling import AllAvailableSampler
from .config import RunSpec, Settings
from .strategy import (
    Feature,
    Methods,
    Metric,
    Predictor,
    Selector,
    StaticStrategy,
    Strategy,
    check_features,
)


def create[T](
    registry: dict[str, Callable[..., T]], config: Settings, *, seed: int
) -> tuple[T, Settings]:
    params = deepcopy(config)
    name = params.pop("name")
    if name not in registry:
        raise ValueError(f"Unknown method: {name}")
    factory = registry[name]
    sig = signature(factory)
    if any(
        p.kind in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD) for p in sig.parameters.values()
    ):
        raise ValueError(f"Declare explicit parameters for {name}")
    if "seed" in sig.parameters:
        if "seed" in params:
            raise ValueError("Set seed on the run")
        params["seed"] = seed
    bound = sig.bind(**params)
    bound.apply_defaults()
    resolved = {"name": name, **deepcopy(bound.arguments)}
    resolved.pop("seed", None)  # Recorded once at Run level, including on replay.
    return factory(**deepcopy(bound.arguments)), resolved


def _models() -> dict[str, Callable[..., Predictor]]:
    from ..models import GlobalMedian, LightGBMPredictor, ODMedian

    return {"global_median": GlobalMedian, "od_median": ODMedian, "lightgbm": LightGBMPredictor}


def _features() -> dict[str, Callable[..., Feature]]:
    from ..features import AircraftFeatures, ODFeatures, TemporalFeatures

    return {"od": ODFeatures, "temporal": TemporalFeatures, "aircraft": AircraftFeatures}


@dataclass
class Registry:
    models: dict[str, Callable[..., Predictor]] = field(default_factory=_models)
    features: dict[str, Callable[..., Feature]] = field(default_factory=_features)
    samplers: dict[str, Callable[..., Selector]] = field(
        default_factory=lambda: {"all_available": AllAvailableSampler}
    )
    strategies: dict[str, Callable[..., Strategy]] = field(
        default_factory=lambda: {"static": StaticStrategy}
    )
    metrics: dict[str, Metric] = field(
        default_factory=lambda: {
            "mae": lambda errors: errors.abs().mean(),
            "rmse": lambda errors: sqrt((errors**2).mean()),
            "bias": lambda errors: errors.mean(),
        }
    )

    def prepare(self, run: RunSpec, metrics: tuple[str, ...]) -> tuple[Strategy, Methods, Settings]:
        if {"requested", "paired", "fallback"}.intersection(metrics):
            raise ValueError("Evaluation counts are reserved by the runner")
        unknown = set(metrics) - self.metrics.keys() - {"coverage"}
        if unknown:
            raise ValueError(f"Unknown metrics: {sorted(unknown)}")
        strategy, strategy_config = create(self.strategies, run.strategy, seed=run.seed)
        sampler, sampler_config = create(self.samplers, run.sampler, seed=run.seed)
        model, model_config = create(self.models, run.model, seed=run.seed)
        if type(model.supports_missing) is not bool or type(model.supports_weights) is not bool:
            raise ValueError("Expected boolean model capabilities")
        features = []
        configs = []
        allowed = {"prediction_at", "original_runway", "original_stand", "aircraft_type"}
        for config in run.features:
            feature, resolved = create(self.features, config, seed=run.seed)
            if set(feature.columns) - allowed or len(set(feature.columns)) != len(feature.columns):
                raise ValueError(f"Unsupported feature inputs: {feature.columns}")
            features.append(feature)
            configs.append(resolved)
        if all(hasattr(f, "output_columns") for f in features):
            check_features(model, [c for f in features for c in getattr(f, "output_columns")])
        methods = Methods(
            sampler, features, model, {m: self.metrics[m] for m in metrics if m != "coverage"}
        )
        effective: dict[str, Any] = dict(
            name=run.name,
            seed=run.seed,
            strategy=strategy_config,
            sampler=sampler_config,
            model=model_config,
            features=configs,
        )
        return strategy, methods, effective
