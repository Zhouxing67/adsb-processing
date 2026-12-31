"""Recompute graph-scoped physical reference samples and Stem / Link frequencies."""

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import asdict
from typing import Any

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.airport_surface.runway.direction import build_runway_axes
from adsb_processing.db import ConnectionProvider
from adsb_processing.db.connection import TransactionConnection
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.observations import time_tracks
from adsb_processing.flight.reference_quality import (
    MatchInput,
    inputs,
    record,
    store_quality,
    timing_pool,
)
from adsb_processing.path_map.decomposition import DecompositionConfig, DecompositionInput
from adsb_processing.path_map.quality.recovery import assess_path_od
from adsb_processing.path_map.quality.window import Window, WindowConfig, assess_window
from adsb_processing.route_library.reference import save_parts, split_references, start_build
from adsb_processing.route_library.repository import RouteLibraryRepository
from adsb_processing.surface_enrichment.shared.aprons import ZBAA_MAPPING, load_aprons
from adsb_processing.surface_enrichment.shared.geometry import timed_points
from adsb_processing.surface_enrichment.shared.performance import StageTimer

from .catalog import Catalog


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
    stand_aprons: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    timer = StageTimer("reference")
    identity = graph_id(graph)
    pek = airport == "北京首都"
    anchors = {} if pek else stand_anchors(graph)
    axes = (
        {}
        if pek
        else {ref: a for a in build_runway_axes(graph).values() for ref in (a.forward, a.reverse)}
    )
    counts: Counter[str] = Counter()
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    totals: Counter[str] = Counter()
    info: dict[str, Any] = dict(
        algorithm="surface-window-1b", window=asdict(window), decomposition=asdict(config)
    )
    if pek:
        if stand_aprons is None:
            stand_aprons = graph.stand_apron_map() or load_aprons(ZBAA_MAPPING)
        info = dict(
            algorithm="pek-july-route15",
            decomposition=asdict(config),
            stand_aprons=len(stand_aprons),
            missing_sources=["历史近远机位表", "历史来源复核表", "跨月专用点集"],
        )
    else:
        resolved_aprons = graph.stand_apron_map() if stand_aprons is None else stand_aprons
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
                and (
                    pek
                    or (
                        m.route_status in ("candidate", "verified") and m.anomaly_status == "passed"
                    )
                )
            }
        )
        repo = RouteLibraryRepository(TransactionConnection(session))
        routes = {}
        lengths = {}
        paths = {}
        entries = repo.get_many(ids, graph_id=identity)
        catalog = None
        if pek:
            assert stand_aprons is not None
            info["timing_pool_revision"], pool = timing_pool(session, identity, airport)
            catalog = Catalog(graph, identity, matches, entries, stand_aprons, pool)
        else:
            for entry in entries:
                path = entry.resolve(graph, actual_graph_id=identity)
                key = entry.route_id
                move = "arrival" if entry.movement == "arrival" else "departure"
                routes[key] = DecompositionInput(
                    key,
                    move,
                    entry.runway_ref,
                    entry.stand_ref,
                    path,
                    apron_group=resolved_aprons.get(entry.stand_ref),
                )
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

        timer.mark("inputs_and_catalog")

        def evaluate(m: MatchInput, fixes: list[TimedFix]) -> dict[str, Any]:
            key = m.route_id or ""
            reasons = [] if catalog else blockers(m, window)
            metrics: dict[str, Any] = dict(
                coverage=m.coverage_ratio,
                max_gap_m=m.max_gap_m,
                block_source=m.block_source_tier,
                edge_source=m.edge_source,
                fast_deleted=m.fast_deleted,
                block_method=m.block_method,
                edge_method=m.edge_method,
            )
            if catalog:
                reasons = catalog.evaluate(m, fixes, metrics)
            elif m.status == "success" and key in routes:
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
                    points = timed_points(fixes, graph.metric)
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
                if catalog:
                    if "first_round" in metrics:
                        counter["first/" + metrics["first_round"]] += 1
                    for flag in (
                        "second_round",
                        "pek_admitted",
                        "missing_coverage",
                        "missing_gap",
                        "matched_endpoint_fallback",
                    ):
                        if metrics.get(flag):
                            counter[flag] += 1
                    for field in ("edge_fill", "block_fill"):
                        if metrics.get(field):
                            state = metrics[field]
                            if state not in ("insufficient", "conflict", "turnaround_conflict"):
                                state = "estimated"
                            counter[field + "/" + state] += 1
                    if (metrics.get("apron_group") or "").startswith("unknown:"):
                        counter["unknown_apron"] += 1
                counter.update(reasons)
            return record(m, identity, reasons, metrics)

        def rows() -> Iterator[dict[str, Any]]:
            pending = set(matches)
            track_keys = (
                {pk for pk, m in matches.items() if catalog.early_rejection(m) is None}
                if catalog
                else set(matches)
            )
            for pk, fixes in time_tracks(session, airport, track_keys, active_only=not pek):
                pending.remove(pk)
                yield evaluate(matches[pk], fixes)
            for pk in sorted(pending):
                yield evaluate(matches[pk], [])

        if write:
            store_quality(session, rows())
        else:
            for _ in rows():
                pass
        timer.mark("assessment_and_persistence")
        parts = (
            catalog.parts(identity, counts, config)
            if catalog
            else split_references(identity, routes, counts, config)
        )
        timer.mark("decomposition")
        if sum(counts.values()) != totals["admitted"] or totals["raw"] != len(matches):
            raise RuntimeError("inconsistent reference frequencies")
        if write:
            save_parts(session, parts)
            timer.mark("save_parts")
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
