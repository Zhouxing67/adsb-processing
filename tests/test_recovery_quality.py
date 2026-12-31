"""Synthetic unit tests for Phase 2A recovery path quality diagnostics."""

from __future__ import annotations

from dataclasses import fields
from datetime import timedelta
from typing import Any, Literal, cast
from unittest.mock import Mock

import networkx as nx
import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import Flight
from adsb_processing.path_map.batch import MatchOutcome
from adsb_processing.path_map.models import MapMatchingError, MapMatchingFailure, MatchDiagnostics
from adsb_processing.path_map.path import DirectedEdge, Path
from adsb_processing.path_map.quality.coverage import evaluate_path_coverage
from adsb_processing.path_map.quality.kinematic import summarize_flight_motion
from adsb_processing.path_map.quality.recovery import (
    RecoveryConfig,
    RecoveryQuality,
    assess_recovery,
)

# Canonical decimal node IDs required by AirportGraph.
RWY_S = "1"
RWY_MID = "2"
RWY_N = "3"
TWY_A = "4"
STAND_S1 = "5"
TWY_B = "6"
TWY_C = "7"
TWY_MID = "8"
TWY_01 = "9"
RWY_01 = "10"
RWY_01_N = "11"


def _build_test_airport() -> tuple[AirportGraph, Transformer]:
    """Build a real AirportGraph with directed, undirected, single-end, and loop topology.

    EPSG:32650 meters:
    - Runway 18R/36L runs north-south along x=450_000, y in [4_428_000, 4_430_000].
      - South threshold RWY_S (450_000, 4_428_000): arrival="18R", departure="36L".
      - Midpoint RWY_MID (450_000, 4_429_000): undirected (axis_only).
    - Single-direction runway 01 at x=451_200 with interface RWY_01.
    - Stand S1 edge: STAND_S1 (451_000, 4_428_000) <-> TWY_A (450_500, 4_428_000) (500 m).
    - South taxiway: TWY_A <-> RWY_S (500 m), making STAND_S1 -> RWY_S 1000 m total.
    - Loop triangle: TWY_A <-> TWY_B <-> TWY_C <-> TWY_A.
    """
    projection = Proj("EPSG:32650")
    to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)

    coords_xy = {
        RWY_S: (450_000.0, 4_428_000.0),
        RWY_MID: (450_000.0, 4_429_000.0),
        RWY_N: (450_000.0, 4_430_000.0),
        TWY_A: (450_500.0, 4_428_000.0),
        STAND_S1: (451_000.0, 4_428_000.0),
        TWY_B: (450_500.0, 4_428_500.0),
        TWY_C: (450_250.0, 4_428_250.0),
        TWY_MID: (450_500.0, 4_429_000.0),
        TWY_01: (451_000.0, 4_428_500.0),
        RWY_01: (451_200.0, 4_428_000.0),
        RWY_01_N: (451_200.0, 4_429_000.0),
    }
    coords = {name: to_wgs84.transform(x, y) for name, (x, y) in coords_xy.items()}

    graph = nx.MultiGraph()
    for name, pos in coords.items():
        graph.add_node(name, pos=pos)

    def add_edge(u: str, v: str, *, aeroway: str, ref: str | None = None) -> None:
        attrs: dict[str, object] = {
            "geometry": LineString([coords[u], coords[v]]),
            "aeroway": aeroway,
        }
        if ref is not None:
            attrs["ref"] = ref
        graph.add_edge(u, v, key=0, **attrs)

    add_edge(RWY_S, RWY_MID, aeroway="runway", ref="18R/36L")
    add_edge(RWY_MID, RWY_N, aeroway="runway", ref="18R/36L")
    add_edge(RWY_01, RWY_01_N, aeroway="runway", ref="01")

    add_edge(STAND_S1, TWY_A, aeroway="parking_position", ref="S1")
    add_edge(TWY_A, RWY_S, aeroway="taxiway")
    add_edge(TWY_A, TWY_B, aeroway="taxiway")
    add_edge(TWY_B, TWY_C, aeroway="taxiway")
    add_edge(TWY_C, TWY_A, aeroway="taxiway")
    add_edge(TWY_A, TWY_MID, aeroway="taxiway")
    add_edge(TWY_MID, RWY_MID, aeroway="taxiway")
    add_edge(TWY_A, TWY_01, aeroway="taxiway")
    add_edge(TWY_01, RWY_01, aeroway="taxiway")

    return AirportGraph(graph, projection), to_wgs84


def _flight_from_xy(
    to_wgs84: Transformer,
    xy_points: list[tuple[float, float]],
    *,
    movement: str = "departure",
    step_seconds: int = 10,
    timestamps: list[int] | None = None,
) -> Flight:
    lonlat = [to_wgs84.transform(x, y) for x, y in xy_points]
    ts = (
        [DEFAULT_START_UTC + timedelta(seconds=sec) for sec in timestamps]
        if timestamps is not None
        else None
    )
    return make_flight(
        "F-REC",
        lonlat,
        movement=movement,
        step_seconds=step_seconds,
        timestamps=ts,
    )


def _outcome(
    path: Path | None,
    *,
    stage: Literal["trajectory", "od_bounded"] | None = "trajectory",
    with_diagnostics: bool = True,
    runway_ref: str | None = None,
    stand_ref: str | None = None,
    coverage_ratio: float | None = None,
    max_gap_m: float | None = None,
) -> MatchOutcome:
    diagnostics = (
        MatchDiagnostics(
            phase1_result="accepted" if stage == "trajectory" else "incomplete_od",
            stage=stage,
        )
        if with_diagnostics
        else None
    )
    return MatchOutcome(
        key="F-REC",
        observation_count=5,
        elapsed_seconds=0.01,
        path=path,
        stand_ref=stand_ref,
        runway_ref=runway_ref,
        coverage_ratio=coverage_ratio,
        max_gap_m=max_gap_m,
        diagnostics=diagnostics,
    )


def _dense_departure_flight(to_wgs84: Transformer) -> Flight:
    # 11 points spaced 100 m apart along y=4_428_000 from STAND_S1 (451_000) to RWY_S (450_000).
    return _flight_from_xy(
        to_wgs84,
        [(451_000.0 - 100.0 * i, 4_428_000.0) for i in range(11)],
        movement="departure",
        step_seconds=10,
    )


def test_clean_aligned_departure_and_arrival_on_real_paths() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    dep_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    assert dep_path.od is not None
    assert dep_path.od.movement == "departure"
    assert dep_path.od.runway_direction == "36L"

    dep_result = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        _dense_departure_flight(to_wgs84),
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert dep_result.direction == "aligned"
    assert dep_result.stage == "trajectory"
    assert dep_result.blockers == ()
    assert dep_result.warnings == ()
    assert dep_result.coverage is not None
    assert dep_result.coverage.coverage_ratio == pytest.approx(1.0, abs=1e-3)
    assert dep_result.motion is not None
    assert dep_result.motion.observation_count == 11

    arr_path = Path(
        airport_graph,
        [DirectedEdge(RWY_S, TWY_A, 0), DirectedEdge(TWY_A, STAND_S1, 0)],
    )
    assert arr_path.od is not None
    assert arr_path.od.movement == "arrival"
    assert arr_path.od.runway_direction == "18R"

    arr_flight = _flight_from_xy(
        to_wgs84,
        [(450_000.0 + 100.0 * i, 4_428_000.0) for i in range(11)],
        movement="arrival",
        step_seconds=10,
    )
    arr_result = assess_recovery(
        _outcome(arr_path, stage="trajectory"),
        arr_flight,
        movement="arrival",
        expected_stand="S1",
        expected_runway="18R",
    )
    assert arr_result.direction == "aligned"
    assert arr_result.blockers == ()
    assert arr_result.warnings == ()


def test_missing_runway_blocks_but_retains_motion_and_coverage():
    graph, inverse = _build_test_airport()
    path = Path(graph, [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)])
    result = assess_recovery(
        _outcome(path, runway_ref="36L"),
        _dense_departure_flight(inverse),
        movement="departure",
        expected_stand="S1",
        expected_runway=None,
    )
    assert result.direction == "unknown"
    assert result.blockers == ("missing_expected_runway",)
    assert result.motion and result.coverage


def test_models_are_frozen_slots_and_omit_writeback_or_admission_flags() -> None:
    field_names = {f.name for f in fields(RecoveryQuality)}
    assert field_names == {"direction", "coverage", "motion", "stage", "blockers", "warnings"}
    assert hasattr(RecoveryQuality, "__slots__")
    assert hasattr(RecoveryConfig, "__slots__")

    quality = RecoveryQuality("aligned", None, None, "trajectory", (), ())
    with pytest.raises(AttributeError):
        setattr(quality, "direction", "conflict")


def test_same_axis_opposite_direction_conflicts_and_ignores_echoed_runway() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    dep_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    assert dep_path.od is not None
    assert dep_path.od.runway_refs == frozenset({"18R", "36L"})
    assert dep_path.od.runway_direction == "36L"

    # MatchOutcome echoes runway_ref="18R", which must never be used to prove direction.
    result = assess_recovery(
        _outcome(dep_path, stage="trajectory", runway_ref="18R", stand_ref="S1"),
        _dense_departure_flight(to_wgs84),
        movement="departure",
        expected_stand="S1",
        expected_runway="18R",
    )
    assert result.direction == "conflict"
    assert result.blockers == ("runway_direction_conflict",)
    assert result.warnings == ()


def test_undirected_bidirectional_interface_is_axis_only_and_single_ref_is_aligned() -> None:
    airport_graph, to_wgs84 = _build_test_airport()

    mid_path = Path(
        airport_graph,
        [
            DirectedEdge(STAND_S1, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_MID, 0),
            DirectedEdge(TWY_MID, RWY_MID, 0),
        ],
    )
    assert mid_path.od is not None
    assert mid_path.od.runway_direction is None
    assert mid_path.od.runway_refs == frozenset({"18R", "36L"})

    mid_points = (
        [(451_000.0 - 100.0 * i, 4_428_000.0) for i in range(6)]
        + [(450_500.0, 4_428_000.0 + 100.0 * i) for i in range(1, 11)]
        + [(450_500.0 - 100.0 * i, 4_429_000.0) for i in range(1, 6)]
    )
    mid_result = assess_recovery(
        _outcome(mid_path, stage="trajectory", runway_ref="36L"),
        _flight_from_xy(to_wgs84, mid_points, step_seconds=20),
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert mid_result.direction == "axis_only"
    assert mid_result.blockers == ()
    assert mid_result.warnings == ("runway_direction_axis_only",)

    single_path = Path(
        airport_graph,
        [
            DirectedEdge(STAND_S1, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_01, 0),
            DirectedEdge(TWY_01, RWY_01, 0),
        ],
    )
    assert single_path.od is not None
    assert single_path.od.runway_refs == frozenset({"01"})
    assert single_path.od.runway_direction == "01"

    single_points = (
        [(451_000.0 - 100.0 * i, 4_428_000.0) for i in range(6)]
        + [(450_500.0 + 50.0 * i, 4_428_000.0 + 50.0 * i) for i in range(1, 11)]
        + [(451_000.0 + 20.0 * i, 4_428_500.0 - 50.0 * i) for i in range(1, 11)]
    )
    single_result = assess_recovery(
        _outcome(single_path, stage="trajectory"),
        _flight_from_xy(to_wgs84, single_points, step_seconds=20),
        movement="departure",
        expected_stand="S1",
        expected_runway="01",
    )
    assert single_result.direction == "aligned"
    assert single_result.blockers == ()
    assert single_result.warnings == ()


def test_od_mismatch_branches_runway_stand_and_movement() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    dep_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    flight = _dense_departure_flight(to_wgs84)

    wrong_runway = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="01",
    )
    assert wrong_runway.direction == "conflict"
    assert wrong_runway.blockers == ("runway_mismatch",)

    wrong_stand = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S2",
        expected_runway="36L",
    )
    assert wrong_stand.direction == "aligned"
    assert wrong_stand.blockers == ("stand_mismatch",)

    wrong_movement = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        flight,
        movement="arrival",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert wrong_movement.direction == "unknown"
    assert wrong_movement.blockers == ("movement_mismatch",)


def test_match_failed_missing_empty_invalid_no_od_and_no_observations() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    flight = _dense_departure_flight(to_wgs84)

    failed_outcome = MatchOutcome.from_matching_error(
        "F-REC",
        MapMatchingError(MapMatchingFailure.NO_LEGAL_PATH, "no path"),
    )
    failed = assess_recovery(
        failed_outcome,
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert failed == RecoveryQuality("unknown", None, None, None, ("match_failed",), ())

    missing_path = assess_recovery(
        _outcome(None, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert missing_path == RecoveryQuality(
        "unknown", None, None, "trajectory", ("missing_path",), ()
    )

    empty_path = assess_recovery(
        _outcome(Path(airport_graph, []), stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert empty_path == RecoveryQuality("unknown", None, None, "trajectory", ("empty_path",), ())

    discontinuous = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_MID, RWY_MID, 0)],
        validate=False,
    )
    invalid_topo = assess_recovery(
        _outcome(discontinuous, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert invalid_topo == RecoveryQuality(
        "unknown", None, None, "trajectory", ("invalid_path_topology",), ()
    )

    no_od_path = Path(airport_graph, [DirectedEdge(TWY_A, TWY_B, 0)])
    assert no_od_path.od is None
    no_od = assess_recovery(
        _outcome(no_od_path, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert no_od.direction == "unknown"
    assert "missing_path_od" in no_od.blockers
    assert no_od.coverage is not None
    assert no_od.motion is not None

    valid_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    no_obs_none = assess_recovery(
        _outcome(valid_path, stage="trajectory"),
        None,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert no_obs_none.direction == "aligned"
    assert no_obs_none.coverage is None
    assert no_obs_none.motion is None
    assert no_obs_none.blockers == ("no_observations",)

    empty_obs_flight = _dense_departure_flight(to_wgs84)
    empty_obs_flight.observations = ()
    no_obs_empty = assess_recovery(
        _outcome(valid_path, stage="trajectory"),
        empty_obs_flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert no_obs_empty == no_obs_none


def test_stage_warnings_missing_and_od_bounded() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    dep_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    flight = _dense_departure_flight(to_wgs84)

    od_bounded = assess_recovery(
        _outcome(dep_path, stage="od_bounded"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert od_bounded.stage == "od_bounded"
    assert od_bounded.blockers == ()
    assert od_bounded.warnings == ("od_bounded_stage",)

    missing_stage = assess_recovery(
        _outcome(dep_path, with_diagnostics=False),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert missing_stage.stage is None
    assert missing_stage.blockers == ()
    assert missing_stage.warnings == ("missing_stage",)


def test_closed_loop_blocker_and_reversal_warning() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    flight = _dense_departure_flight(to_wgs84)

    loop_path = Path(
        airport_graph,
        [
            DirectedEdge(STAND_S1, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_B, 0),
            DirectedEdge(TWY_B, TWY_C, 0),
            DirectedEdge(TWY_C, TWY_A, 0),
            DirectedEdge(TWY_A, RWY_S, 0),
        ],
    )
    assert loop_path.has_closed_loop
    loop_res = assess_recovery(
        _outcome(loop_path, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert "closed_loop" in loop_res.blockers
    assert "path_reversal" not in loop_res.warnings

    reversal_path = Path(
        airport_graph,
        [
            DirectedEdge(STAND_S1, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_B, 0),
            DirectedEdge(TWY_B, TWY_A, 0),
            DirectedEdge(TWY_A, RWY_S, 0),
        ],
    )
    assert not reversal_path.has_closed_loop
    assert reversal_path.reversals
    rev_res = assess_recovery(
        _outcome(reversal_path, stage="trajectory"),
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert rev_res.blockers == ()
    assert "path_reversal" in rev_res.warnings


def test_threshold_equality_boundaries_and_custom_config() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    dep_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    # 1) Exact jump & movement equality boundaries (using exact projected values so
    #    WGS84 round-trip epsilon does not skew strict < / > comparisons).
    probe = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        _flight_from_xy(
            to_wgs84,
            [
                (451_000.0, 4_428_000.0),
                (450_915.0, 4_428_000.0),  # ~85 m in 1 s -> excess ~45.0 m
                (450_915.0, 4_428_000.0),  # repeated position -> 4 unique out of 5 points
                (450_905.0, 4_428_000.0),
                (450_900.0, 4_428_000.0),  # max_move ~100.0 m
            ],
            timestamps=[0, 1, 2, 3, 4],
        ),
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
        config=RecoveryConfig(min_coverage_ratio=0.0, max_gap_m=10_000.0),
    )
    assert probe.motion is not None
    assert probe.motion.max_move_m == pytest.approx(100.0, abs=1e-6)
    assert probe.motion.max_jump_excess_m == pytest.approx(45.0, abs=1e-6)
    assert probe.motion.max_move_m is not None
    assert probe.motion.max_jump_excess_m is not None

    exact_kin_cfg = RecoveryConfig(
        max_jump_excess_m=probe.motion.max_jump_excess_m,
        min_move_m=probe.motion.max_move_m,
        min_coverage_ratio=0.0,
        max_gap_m=10_000.0,
    )
    exact_ok = _flight_from_xy(
        to_wgs84,
        [
            (451_000.0, 4_428_000.0),
            (450_915.0, 4_428_000.0),
            (450_915.0, 4_428_000.0),
            (450_905.0, 4_428_000.0),
            (450_900.0, 4_428_000.0),
        ],
        timestamps=[0, 1, 2, 3, 4],
    )
    ok_res = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        exact_ok,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
        config=exact_kin_cfg,
    )
    assert ok_res.motion is not None
    assert ok_res.motion.observation_count == 5
    assert ok_res.motion.unique_positions == 4
    assert ok_res.blockers == ()
    assert ok_res.warnings == ()

    kin_cfg = RecoveryConfig(min_coverage_ratio=0.0, max_gap_m=10_000.0)

    breach_jump = _flight_from_xy(
        to_wgs84,
        [
            (451_000.0, 4_428_000.0),
            (450_914.9, 4_428_000.0),  # 85.1 m in 1 s -> excess > 45 m
            (450_910.0, 4_428_000.0),
            (450_905.0, 4_428_000.0),
            (450_900.0, 4_428_000.0),
        ],
        timestamps=[0, 1, 2, 3, 4],
    )
    jump_res = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        breach_jump,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
        config=kin_cfg,
    )
    assert jump_res.blockers == ("kinematic_jump",)

    # 4 points, 3 unique positions, 99.9 m move -> all three motion warnings.
    short_flight = _flight_from_xy(
        to_wgs84,
        [
            (451_000.0, 4_428_000.0),
            (450_950.0, 4_428_000.0),
            (450_950.0, 4_428_000.0),
            (450_900.1, 4_428_000.0),
        ],
        timestamps=[0, 10, 20, 30],
    )
    short_res = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        short_flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
        config=kin_cfg,
    )
    assert short_res.warnings == (
        "insufficient_observations",
        "insufficient_unique_positions",
        "insufficient_movement",
    )

    # 2) Exact coverage & gap equality boundaries on 1000 m path with 50 m buffer:
    #    Points at stations 100..500 -> covered [50, 550] (~0.5), tail gap (~500 m).
    cov_exact_flight = _flight_from_xy(
        to_wgs84,
        [(450_900.0 - 100.0 * i, 4_428_000.0) for i in range(5)],
        step_seconds=10,
    )
    cov_probe = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        cov_exact_flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert cov_probe.coverage is not None
    assert cov_probe.coverage.coverage_ratio == pytest.approx(0.5, abs=1e-6)
    assert cov_probe.coverage.max_gap_m == pytest.approx(500.0, abs=1e-6)

    cov_exact_res = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        cov_exact_flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
        config=RecoveryConfig(
            min_coverage_ratio=cov_probe.coverage.coverage_ratio,
            max_gap_m=cov_probe.coverage.max_gap_m,
        ),
    )
    assert cov_exact_res.blockers == ()
    assert cov_exact_res.warnings == ()

    # Shift last point by 1 m (station 499): coverage = 0.499 < 0.5, tail gap = 501 m > 500 m.
    cov_breach_flight = _flight_from_xy(
        to_wgs84,
        [
            (450_900.0, 4_428_000.0),
            (450_800.0, 4_428_000.0),
            (450_700.0, 4_428_000.0),
            (450_600.0, 4_428_000.0),
            (450_501.0, 4_428_000.0),
        ],
        step_seconds=10,
    )
    cov_breach_res = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        cov_breach_flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    assert cov_breach_res.warnings == ("low_coverage", "large_coverage_gap")

    # Custom config overrides thresholds cleanly.
    relaxed = assess_recovery(
        _outcome(dep_path, stage="trajectory"),
        cov_breach_flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
        config=RecoveryConfig(min_coverage_ratio=0.49, max_gap_m=505.0),
    )
    assert relaxed.warnings == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"speed_limit_mps": 0.0},
        {"speed_limit_mps": -5.0},
        {"speed_limit_mps": float("nan")},
        {"speed_limit_mps": True},
        {"max_jump_excess_m": -1.0},
        {"max_jump_excess_m": float("inf")},
        {"min_observations": 0},
        {"min_observations": True},
        {"min_unique_positions": 0},
        {"min_unique_positions": False},
        {"min_move_m": -0.1},
        {"coverage_buffer_m": 0.0},
        {"min_coverage_ratio": -0.01},
        {"min_coverage_ratio": 1.01},
        {"min_coverage_ratio": float("nan")},
        {"max_gap_m": -10.0},
    ],
)
def test_invalid_recovery_config_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        RecoveryConfig(**kwargs)


def test_invalid_assess_recovery_arguments_rejected() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    dep_path = Path(
        airport_graph,
        [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)],
    )
    flight = _dense_departure_flight(to_wgs84)
    outcome = _outcome(dep_path, stage="trajectory")

    with pytest.raises(ValueError, match="movement"):
        assess_recovery(
            outcome,
            flight,
            movement=cast(Any, "taxi"),
            expected_stand="S1",
            expected_runway="36L",
        )
    with pytest.raises(ValueError, match="expected_stand"):
        assess_recovery(
            outcome,
            flight,
            movement="departure",
            expected_stand="   ",
            expected_runway="36L",
        )
    with pytest.raises(ValueError, match="expected_runway"):
        assess_recovery(
            outcome,
            flight,
            movement="departure",
            expected_stand="S1",
            expected_runway="",
        )


def test_combined_anomalies_determinism_and_input_immutability() -> None:
    airport_graph, to_wgs84 = _build_test_airport()
    # Path has: closed loop, 2-step reversal, and undirected midpoint interface (axis_only).
    messy_path = Path(
        airport_graph,
        [
            DirectedEdge(STAND_S1, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_B, 0),
            DirectedEdge(TWY_B, TWY_C, 0),
            DirectedEdge(TWY_C, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_B, 0),
            DirectedEdge(TWY_B, TWY_A, 0),
            DirectedEdge(TWY_A, TWY_MID, 0),
            DirectedEdge(TWY_MID, RWY_MID, 0),
        ],
    )
    # 4 points (< 5), 3 unique positions (< 4), max_move = 90 m (< 100 m),
    # time_reversal before duplicate_timestamp (tests canonical ordering),
    # plus a 1 s jump of 90 m (excess 50 m > 45 m), low coverage, and large gap.
    flight = _flight_from_xy(
        to_wgs84,
        [
            (451_000.0, 4_428_000.0),
            (450_910.0, 4_428_000.0),  # 90 m in 1 s -> jump excess 50 m
            (450_910.0, 4_428_000.0),  # time reversal (t=0 < t=1)
            (450_950.0, 4_428_000.0),  # duplicate timestamp (t=0 == t=0)
        ],
        timestamps=[0, 1, 0, 0],
    )
    snapshot = tuple((obs.timestamp, obs.longitude, obs.latitude) for obs in flight.observations)
    # Bogus precomputed outcome coverage/gap must be ignored in favor of real flight evaluation.
    outcome = _outcome(
        messy_path,
        stage="od_bounded",
        runway_ref="36L",
        coverage_ratio=1.0,
        max_gap_m=0.0,
    )

    first = assess_recovery(
        outcome,
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )
    second = assess_recovery(
        outcome,
        flight,
        movement="departure",
        expected_stand="S1",
        expected_runway="36L",
    )

    assert first == second
    after_snapshot = tuple(
        (obs.timestamp, obs.longitude, obs.latitude) for obs in flight.observations
    )
    assert after_snapshot == snapshot
    assert first.direction == "axis_only"
    assert first.stage == "od_bounded"
    assert first.blockers == ("closed_loop", "kinematic_jump")
    assert first.warnings == (
        "runway_direction_axis_only",
        "path_reversal",
        "od_bounded_stage",
        "duplicate_timestamp",
        "time_reversal",
        "insufficient_observations",
        "insufficient_unique_positions",
        "insufficient_movement",
        "low_coverage",
        "large_coverage_gap",
    )
    assert len(first.blockers) == len(set(first.blockers))
    assert len(first.warnings) == len(set(first.warnings))
    assert first.coverage is not None
    assert first.coverage.coverage_ratio < 0.5
    assert first.coverage.max_gap_m > 500.0


def test_recovery_shares_chronological_projection_only_after_validation(monkeypatch):
    graph, inverse = _build_test_airport()
    path = Path(graph, [DirectedEdge(STAND_S1, TWY_A, 0), DirectedEdge(TWY_A, RWY_S, 0)])
    flight = _dense_departure_flight(inverse)
    expected_motion = summarize_flight_motion(graph, flight)
    expected_coverage = evaluate_path_coverage(path, flight, buffer_m=15)
    project = Mock(wraps=graph.metric.project_point_arrays)
    monkeypatch.setattr(graph.metric, "project_point_arrays", project)
    kwargs = dict(movement="departure", expected_stand="S1", expected_runway="36L")
    assert assess_recovery(_outcome(None), flight, **kwargs).blockers == ("missing_path",)
    assert "no_observations" in assess_recovery(_outcome(path), None, **kwargs).blockers
    project.assert_not_called()
    result = assess_recovery(
        _outcome(path, coverage_ratio=1.0),
        flight,
        config=RecoveryConfig(coverage_buffer_m=15),
        **kwargs,
    )
    project.assert_called_once_with(flight.observations)
    assert result.motion == expected_motion
    assert result.coverage == expected_coverage
    assert result.coverage.coverage_ratio < 0.5
