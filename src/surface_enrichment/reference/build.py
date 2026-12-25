"""Recompute graph-scoped physical reference samples and Stem / Link frequencies."""

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any

from airport_surface import AirportGraph, graph_id
from airport_surface.runway.direction import build_runway_axes
from db import ConnectionProvider
from db.connection import TransactionConnection
from flight.reference_quality import MatchInput, inputs, record, store_quality
from flight.timing.models import RawFix
from flight.timing.reader import time_tracks
from path_map.decomposition import DecompositionConfig, DecompositionInput
from path_map.quality.kinematic import TimedPoint
from path_map.quality.recovery import assess_path_od
from path_map.quality.window import Window, WindowConfig, assess_window
from route_library.reference import save_parts, split_references, start_build
from route_library.repository import RouteLibraryRepository
from surface_enrichment.shared.geometry import stand_anchors


def blockers(m: MatchInput, cfg: WindowConfig) -> list[str]:
    if m.status != "success":
        return ["match_failed"]
    reasons = []
    if m.stage not in ("trajectory", "od_bounded"):
        reasons.append("unknown_stage")
    if not m.same_path or not m.route_id:
        reasons.append("route_unbound")
    if m.route_status not in ("verified", "candidate") or m.anomaly_status != "passed":
        reasons.append("route_not_passed")
    if m.conflict or not m.stand_ref or not m.runway_ref:
        reasons.append("od_unresolved")
    if not m.fresh:
        reasons.append("stale_evidence")
    if m.track_role != "single":
        reasons.append("shared_or_unchecked")
    if m.tow_status in ("suspected_tow", "mismatch_unconfirmed"):
        reasons.append("tow_review")
    if m.sample_tier not in ("estimated", "priority"):
        reasons.append("timing_review")
    if not m.boundary or not m.block_time:
        reasons.append("missing_window")
    elif not m.wheel or not (
        m.wheel <= m.boundary < m.block_time
        if m.movement == "arrival"
        else m.block_time < m.boundary <= m.wheel
    ):
        reasons.append("invalid_order")
    if m.edge_source != "track_observed" or m.edge_method not in ("crossing", "wide_bracket"):
        reasons.append("unsupported_edge")
    if m.block_source_tier not in ("track_observed", "reported", "track_extrapolated"):
        reasons.append("unsupported_block")
    if m.stage == "od_bounded" and (
        m.block_source_tier != "track_observed"
        or m.block_method not in ("transition", "stop_near_stand")
        or m.edge_method != "crossing"
    ):
        reasons.append("bounded_evidence")
    if m.coverage_ratio is None or not cfg.motion.min_coverage_ratio <= m.coverage_ratio <= 1:
        reasons.append("low_coverage")
    if m.max_gap_m is None or not 0 <= m.max_gap_m <= cfg.motion.max_gap_m:
        reasons.append("coverage_gap")
    return reasons


def build_references(
    db: ConnectionProvider,
    graph: AirportGraph,
    airport: str,
    *,
    window: WindowConfig = WindowConfig(),
    config: DecompositionConfig = DecompositionConfig(),
    write: bool = False,
) -> dict[str, Any]:
    identity = graph_id(graph)
    anchors = stand_anchors(graph)
    axes = {ref: a for a in build_runway_axes(graph).values() for ref in (a.forward, a.reverse)}
    counts: Counter[str] = Counter()
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    totals: Counter[str] = Counter()
    info = dict(algorithm="surface-window-1b", window=asdict(window), decomposition=asdict(config))
    with db.session(write=write) as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": not write,
            }
        )
        matches = {m.flight_pk: m for m in inputs(session, identity, airport)}
        if not matches:
            raise ValueError("no matches for current airport and graph")
        if not any(m.fresh for m in matches.values()):
            raise ValueError("missing current 2A/2B evidence")
        ids = sorted(
            {
                m.route_id
                for m in matches.values()
                if m.route_id
                and m.same_path
                and m.route_status in ("candidate", "verified")
                and m.anomaly_status == "passed"
            }
        )
        repo = RouteLibraryRepository(TransactionConnection(session))
        routes = {}
        lengths = {}
        paths = {}
        for entry in repo.get_many(ids, graph_id=identity):
            path = entry.resolve(graph, actual_graph_id=identity)
            key = entry.route_id
            move = "arrival" if entry.movement == "arrival" else "departure"
            routes[key] = DecompositionInput(key, move, entry.runway_ref, entry.stand_ref, path)
            lengths[key] = path.total_length
            risk: list[str] = []
            assess_path_od(
                path.od,
                movement=move,
                expected_stand=entry.stand_ref,
                expected_runway=entry.runway_ref,
                blockers=risk,
                warnings=[],
            )
            if path.has_closed_loop:
                risk.append("closed_loop")
            paths[key] = risk
        if write:
            start_build(session, identity, airport, info, len(matches))

        def evaluate(m: MatchInput, fixes: list[RawFix]) -> dict[str, Any]:
            key = m.route_id or ""
            reasons = blockers(m, window)
            metrics: dict[str, Any] = dict(
                coverage=m.coverage_ratio,
                max_gap_m=m.max_gap_m,
                block_source=m.block_source_tier,
                edge_source=m.edge_source,
                fast_deleted=m.fast_deleted,
                block_method=m.block_method,
                edge_method=m.edge_method,
            )
            if m.status == "success" and key in routes:
                route = routes[key]
                reasons.extend(paths[key])
                if route.stand_ref != m.stand_ref or route.runway_ref != m.runway_ref:
                    reasons.append("label_mismatch")
                if m.boundary and m.block_time:
                    w = Window(
                        m.movement == "arrival",
                        m.boundary,
                        m.block_time,
                        anchors.get(route.stand_ref),
                        axes.get(route.runway_ref),
                        lengths[key],
                        m.stage == "od_bounded",
                    )
                    points = [
                        TimedPoint(p.timestamp, *graph.project.transform(p.longitude, p.latitude))
                        for p in fixes
                    ]
                    flags, measure = assess_window(w, points, window)
                    metrics.update(measure)
                    reasons.extend(flags)
            elif m.status == "success":
                reasons.append("no_eligible_geometry")
            if not reasons:
                counts[key] += 1
            reasons = list(dict.fromkeys(reasons))
            for counter in (totals, groups[f"{m.source_month}/{m.movement}/{m.stage}"]):
                counter.update(raw=1, success=int(m.status == "success"), admitted=int(not reasons))
                counter.update(reasons)
            return record(m, identity, reasons, metrics)

        def rows() -> Iterator[dict[str, Any]]:
            pending = set(matches)
            for pk, fixes in time_tracks(session, airport, set(matches), active_only=True):
                pending.remove(pk)
                yield evaluate(matches[pk], fixes)
            for pk in sorted(pending):
                yield evaluate(matches[pk], [])

        if write:
            store_quality(session, rows())
        else:
            for _ in rows():
                pass
        parts = split_references(identity, routes, counts, config)
        if sum(counts.values()) != totals["admitted"] or totals["raw"] != len(matches):
            raise RuntimeError("inconsistent reference frequencies")
        if write:
            save_parts(session, parts)
        return dict(
            graph=identity,
            airport=airport,
            config=info,
            totals=totals,
            groups=groups,
            exact=len(counts),
            stems=len(parts.stems),
            links=len(parts.links),
        )
