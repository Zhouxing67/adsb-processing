"""Phase 2A pre-window quality assessment for recovered surface-matching paths.

This module provides pure, stateless diagnostics shared by stand- and runway-recovery
re-matching workflows. Because no Phase 2B taxi window is supplied, results never
grant automatic database writeback or formal reference-library admission.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Literal

from flight import Flight
from path_map.batch import MatchOutcome
from path_map.path import PathOD

from .coverage import DEFAULT_COVERAGE_BUFFER_M, PathCoverage, evaluate_path_coverage
from .kinematic import KinematicConfig, KinematicSummary, summarize_flight_motion

type DirectionStatus = Literal["aligned", "axis_only", "conflict", "unknown"]
type MovementLiteral = Literal["arrival", "departure"]


def _require_positive_finite(name: str, value: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be positive and finite")


def _require_non_negative_finite(name: str, value: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{name} must be non-negative and finite")


def _require_positive_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class RecoveryConfig:
    """Configurable numeric thresholds for Phase 2A recovery path diagnostics."""

    speed_limit_mps: float = 40.0
    max_jump_excess_m: float = 45.0
    min_observations: int = 5
    min_unique_positions: int = 4
    min_move_m: float = 100.0
    coverage_buffer_m: float = DEFAULT_COVERAGE_BUFFER_M
    min_coverage_ratio: float = 0.5
    max_gap_m: float = 500.0

    def __post_init__(self) -> None:
        _require_positive_finite("speed_limit_mps", self.speed_limit_mps)
        _require_non_negative_finite("max_jump_excess_m", self.max_jump_excess_m)
        _require_positive_int("min_observations", self.min_observations)
        _require_positive_int("min_unique_positions", self.min_unique_positions)
        _require_non_negative_finite("min_move_m", self.min_move_m)
        _require_positive_finite("coverage_buffer_m", self.coverage_buffer_m)
        if (
            isinstance(self.min_coverage_ratio, bool)
            or not isinstance(self.min_coverage_ratio, (int, float))
            or not isfinite(self.min_coverage_ratio)
            or not 0.0 <= self.min_coverage_ratio <= 1.0
        ):
            raise ValueError("min_coverage_ratio must be finite and in [0, 1]")
        _require_non_negative_finite("max_gap_m", self.max_gap_m)


@dataclass(frozen=True, slots=True)
class RecoveryQuality:
    """Diagnostic summary for one recovered match without writeback or admission permission."""

    direction: DirectionStatus
    coverage: PathCoverage | None
    motion: KinematicSummary | None
    stage: str | None
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]


def _append_unique(items: list[str], code: str) -> None:
    if code not in items:
        items.append(code)


def assess_path_od(
    od: PathOD | None,
    *,
    movement: MovementLiteral,
    expected_stand: str,
    expected_runway: str | None,
    blockers: list[str],
    warnings: list[str],
) -> DirectionStatus:
    if od is None:
        _append_unique(blockers, "missing_path_od")
        return "unknown"

    movement_matches = od.movement == movement
    if not movement_matches:
        _append_unique(blockers, "movement_mismatch")

    if od.stand_ref != expected_stand:
        _append_unique(blockers, "stand_mismatch")

    if expected_runway is None:
        _append_unique(blockers, "missing_expected_runway")
        return "unknown"
    if expected_runway not in od.runway_refs:
        _append_unique(blockers, "runway_mismatch")
        return "conflict" if (movement_matches and od.runway_refs) else "unknown"

    if not movement_matches:
        return "unknown"

    if od.runway_direction is not None:
        if od.runway_direction != expected_runway:
            _append_unique(blockers, "runway_direction_conflict")
            return "conflict"
        return "aligned"

    if len(od.runway_refs) == 1:
        return "aligned"

    _append_unique(warnings, "runway_direction_axis_only")
    return "axis_only"


def assess_recovery(
    outcome: MatchOutcome,
    chronological_flight: Flight | None,
    *,
    movement: MovementLiteral,
    expected_stand: str,
    expected_runway: str | None,
    config: RecoveryConfig = RecoveryConfig(),
) -> RecoveryQuality:
    """Assess one re-matched recovery outcome using real chronological observations.

    Validates match success, path topology, and ``Path.od`` solely via ``Path``'s own
    interface (never trusting ``MatchOutcome`` echoed runway/stand fields), then
    evaluates loop/reversal topology, kinematics, and geometric coverage.
    """
    if movement not in ("arrival", "departure"):
        raise ValueError("movement must be 'arrival' or 'departure'")
    stand = expected_stand.strip()
    if not stand:
        raise ValueError("expected_stand must be non-empty")
    # A stand recovery can decode without a runway label. Never use the result
    # as its own expected direction, but still assess observation support.
    runway = expected_runway.strip().upper() if expected_runway is not None else None
    if runway == "":
        raise ValueError("expected_runway must be non-empty")

    stage = outcome.diagnostics.stage if outcome.diagnostics is not None else None
    blockers: list[str] = []
    warnings: list[str] = []

    if outcome.status != "success":
        _append_unique(blockers, "match_failed")
        return RecoveryQuality(
            direction="unknown",
            coverage=None,
            motion=None,
            stage=stage,
            blockers=tuple(blockers),
            warnings=(),
        )

    path = outcome.path
    if path is None:
        _append_unique(blockers, "missing_path")
        return RecoveryQuality(
            direction="unknown",
            coverage=None,
            motion=None,
            stage=stage,
            blockers=tuple(blockers),
            warnings=(),
        )

    if len(path) == 0:
        _append_unique(blockers, "empty_path")
        return RecoveryQuality(
            direction="unknown",
            coverage=None,
            motion=None,
            stage=stage,
            blockers=tuple(blockers),
            warnings=(),
        )

    try:
        path.base_validate()
    except ValueError:
        _append_unique(blockers, "invalid_path_topology")
        return RecoveryQuality(
            direction="unknown",
            coverage=None,
            motion=None,
            stage=stage,
            blockers=tuple(blockers),
            warnings=(),
        )

    direction = assess_path_od(
        path.od,
        movement=movement,
        expected_stand=stand,
        expected_runway=runway,
        blockers=blockers,
        warnings=warnings,
    )

    if path.has_closed_loop:
        _append_unique(blockers, "closed_loop")
    if path.reversals:
        _append_unique(warnings, "path_reversal")

    if stage is None:
        _append_unique(warnings, "missing_stage")
    elif stage == "od_bounded":
        _append_unique(warnings, "od_bounded_stage")

    if chronological_flight is None or not chronological_flight.observations:
        _append_unique(blockers, "no_observations")
        return RecoveryQuality(
            direction=direction,
            coverage=None,
            motion=None,
            stage=stage,
            blockers=tuple(blockers),
            warnings=tuple(warnings),
        )

    kinematic_config = KinematicConfig(speed_limit_mps=config.speed_limit_mps)
    motion = summarize_flight_motion(path.airport_graph, chronological_flight, kinematic_config)
    coverage = evaluate_path_coverage(
        path,
        chronological_flight,
        buffer_m=config.coverage_buffer_m,
    )

    if motion.max_jump_excess_m is not None and motion.max_jump_excess_m > config.max_jump_excess_m:
        _append_unique(blockers, "kinematic_jump")

    if "duplicate_timestamp" in motion.reason_codes:
        _append_unique(warnings, "duplicate_timestamp")
    if "time_reversal" in motion.reason_codes:
        _append_unique(warnings, "time_reversal")
    if motion.observation_count < config.min_observations:
        _append_unique(warnings, "insufficient_observations")
    if motion.unique_positions < config.min_unique_positions:
        _append_unique(warnings, "insufficient_unique_positions")
    if motion.max_move_m is None or motion.max_move_m < config.min_move_m:
        _append_unique(warnings, "insufficient_movement")

    if coverage.coverage_ratio < config.min_coverage_ratio:
        _append_unique(warnings, "low_coverage")
    if coverage.max_gap_m > config.max_gap_m:
        _append_unique(warnings, "large_coverage_gap")

    return RecoveryQuality(
        direction=direction,
        coverage=coverage,
        motion=motion,
        stage=stage,
        blockers=tuple(blockers),
        warnings=tuple(warnings),
    )
