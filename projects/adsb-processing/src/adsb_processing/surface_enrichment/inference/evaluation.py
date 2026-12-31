"""Read-only 3A holdout evaluation. Never use full-track timing or route IDs for prediction."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from random import Random
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.airport_surface.geometry import stand_anchors
from adsb_processing.airport_surface.runway.direction import DirectedAxis, build_runway_axes
from adsb_processing.db import ConnectionProvider
from adsb_processing.flight.inference_store import Evidence, evidence
from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.reference_quality import MatchInput, timing_pool
from adsb_processing.flight.timing.pipeline import Context, Phase
from adsb_processing.flight.timing.reader import time_flights
from adsb_processing.flight.timing.resolution import Priors
from adsb_processing.flight.timing.rules import resolve_phase
from adsb_processing.path_map.decomposition import DecompositionConfig, DecompositionInput
from adsb_processing.path_map.path import DirectedEdge
from adsb_processing.path_map.path import Path as Walk
from adsb_processing.route_library.inference import require_c2
from adsb_processing.route_library.models import deserialize_edges
from adsb_processing.route_library.reference import split_references
from adsb_processing.surface_enrichment.inference.adapter import FlightBank, route_spec
from adsb_processing.surface_enrichment.inference.aprons import load_aprons
from adsb_processing.surface_enrichment.inference.pek import VERSION, donor_order
from adsb_processing.surface_enrichment.reference.adapter import HoldoutWindows, apron, decompose
from adsb_processing.surface_enrichment.shared.aprons import ZBAA_MAPPING
from adsb_processing.surface_enrichment.shared.elevation import HeightBaseline, height_sample
from adsb_processing.surface_enrichment.timing.batch import PEK_WIDTHS, extract
from adsb_processing.surface_enrichment.timing.prediction import (
    ProjectedAnchors,
    ShortTimes,
    classify,
)

DEFAULT_HOLDOUT_REPORT = Path("docs/surface-enrichment/phase-c3-holdout.json")
DEFAULT_RELATIVE_APRONS = Path("data/airports/ZBAA/aip_2026_12/stand_apron.csv")


def fold(pk: int, peer: int | None) -> str:
    group = min(pk, peer or pk)
    value = int(sha256(f"3A-v1/{group}".encode()).hexdigest(), 16) % 10
    return "test" if value == 0 else "validation" if value == 1 else "train"


def degrade(points: list[TimedFix], pk: int, arrival: bool) -> Iterator[tuple[str, list[TimedFix]]]:
    # Mask whole timestamps, including soft-deleted observations used by July.
    times = sorted({p.timestamp for p in points})
    n = len(times)
    k = max(1, n // 5)
    for name, removed in [
        ("thin", Random(pk).sample(times, n // 2)),
        ("gap", times[n // 3 : 2 * n // 3]),
        ("stand_end", times[-k:] if arrival else times[:k]),
        ("runway_end", times[:k] if arrival else times[-k:]),
    ]:
        mask = set(removed)
        yield name, [p for p in points if p.timestamp not in mask]


def tracks(session: Session, ids: Iterable[int]) -> Iterator[tuple[int, list[TimedFix]]]:
    rows = session.execute(
        text("""
        SELECT flight_pk,ts,longitude,latitude,groundspeed,altitude,deleted
        FROM adsb_observations WHERE flight_pk=ANY(:ids)
        ORDER BY flight_pk,ts,observation_id
    """).execution_options(yield_per=8192),
        dict(ids=sorted(ids)),
    )
    for pk, group in groupby(rows, key=lambda row: row[0]):
        yield pk, [TimedFix(*r[1:]) for r in group]


def training(
    identity: str,
    paths: Mapping[str, DecompositionInput],
    counts: Counter[str],
) -> tuple[dict[str, Any], dict[str, tuple[DirectedEdge, ...]]]:
    cfg = DecompositionConfig()
    parts = split_references(
        identity,
        paths,
        counts,
        cfg,
        parts=decompose([paths[k] for k in counts], cfg),
        share_links=True,
    )
    stems: dict[str, tuple[DirectedEdge, ...]] = {
        str(p["stem"]): deserialize_edges(p["edges"]) for p in parts.stems
    }
    routes: dict[str, Any] = {}
    for m in parts.mappings:
        r = paths[m["route"]]
        routes[r.route_id] = route_spec(
            r.movement,
            r.stand_ref,
            r.runway_ref,
            r.apron_group or "",
            m["stem"],
            r.route_id,
            m["link"],
            r.path.edges,
            len(stems[m["stem"]]),
            m["junction"] is not None,
        )
    return routes, stems


def score(
    stats: dict[str, dict[str, Counter[str]]],
    scenario: str,
    result: Any,
    truth: DecompositionInput,
    known: bool,
    stems: Mapping[str, tuple[DirectedEdge, ...]],
) -> None:
    bucket = f"{result.method}/{result.grade}" if result.method else "abstain"
    edges = truth.path.edges
    stem = stems.get(result.stem_id, ()) if result.stem_id else ()
    correct = bool(stem) and stem == (
        edges[: len(stem)] if truth.movement == "arrival" else edges[-len(stem) :]
    )
    for name in (scenario, "all"):
        row = stats[name][bucket]
        row.update(
            n=1,
            stem=int(correct),
            exact=int(result.route_id is not None),
            exact_hit=int(result.route_id == truth.route_id),
            outside=int(not known),
            outside_hit=int(not known and correct),
            stem_only=int(bool(stem) and not result.route_id),
            stem_only_hit=int(correct and not result.route_id),
        )


def summarize(stats: dict[str, dict[str, dict[str, Any]]]) -> None:
    for buckets in stats.values():
        n = sum(row["n"] for row in buckets.values())
        rejected = buckets.get("abstain", {}).get("n", 0)
        for name, row in buckets.items():
            row["share"] = row["n"] / n
            if name != "abstain":
                row["stem_accuracy"] = row["stem"] / row["n"]
                row["exact_recall"] = row["exact_hit"] / row["n"]
                row["exact_accuracy"] = row["exact_hit"] / row["exact"] if row["exact"] else None
        buckets["total"] = dict(n=n, coverage=1 - rejected / n, rejection=rejected / n)


def run(s: Session, g: AirportGraph, aprons: Mapping[str, str]) -> dict[str, Any]:
    identity = graph_id(g)
    airport = "北京首都"
    require_c2(s, identity, airport)
    flights = time_flights(s, airport)
    paths: dict[str, DecompositionInput] = {}
    for rid, m, st, rw, e in s.execute(
        text("""
        SELECT route_id,movement,stand_ref,runway_ref,edges_json FROM route_library
        WHERE graph_id=:g AND anomaly_status='passed' AND status IN ('candidate','verified')
        """),
        dict(g=identity),
    ):
        paths[rid] = DecompositionInput(
            rid, m, rw, st, Walk(g, deserialize_edges(e)), apron(st, aprons)
        )
    # Only individual 1B physical quality flags. No global decomposition or frequencies.
    groups: dict[str, dict[int, str]] = defaultdict(dict)
    peers: dict[int, int | None] = {}
    for pk, rid, peer, stage, coverage in s.execute(
        text("""
        SELECT q.flight_pk,q.physical_route_id,coalesce(a.departure_flight_pk,b.arrival_flight_pk),
          q.stage,(q.quality_metrics->>'coverage')::float
        FROM public.flight_surface_routes q JOIN public.flights f USING(flight_pk)
        LEFT JOIN public.flight_turnarounds a ON a.arrival_flight_pk=q.flight_pk
        LEFT JOIN public.flight_turnarounds b ON b.departure_flight_pk=q.flight_pk
        WHERE q.graph_id=:g AND q.admitted AND f.od_review IS NULL
          AND q.quality_metrics->>'block_source'='track_observed'
        ORDER BY q.flight_pk
    """),
        dict(g=identity),
    ):
        part = fold(pk, peer)
        if part != "train" and (stage != "trajectory" or coverage is None or coverage < 0.85):
            continue
        groups[part][pk] = rid
        peers[pk] = peer
    reviews = evidence(s, identity, airport)
    train = groups["train"]
    donors = {pk: reviews[pk] for pk in train}
    order = donor_order(donors)
    counts = Counter(train[pk] for pk in order)
    routes, stems = training(identity, paths, counts)
    bank = FlightBank(stand_anchors(g, geographic=True), aprons, routes)
    for pk, points in tracks(s, train):
        donor = donors[pk]
        # Use C1 directly. C2 month-wide imputation can include holdout rows.
        bank.collect(Evidence(donor.match, True, train[pk], {}, ()), points)
    if bank.counts != counts:
        raise ValueError("Incomplete training tracks")
    bank.finish(order)
    _, pool = timing_pool(s, identity, airport)
    windows = HoldoutWindows(
        (r for r in pool if r.pk in train), aprons, {pk: r.match for pk, r in donors.items()}
    )
    del reviews, donors
    axes = {ref: a for a in build_runway_axes(g).values() for ref in (a.forward, a.reverse)}
    oriented = {ref: DirectedAxis.orient(a, ref) for ref, a in axes.items()}
    anchors = ProjectedAnchors(stand_anchors(g))
    report: dict[str, Any] = dict(
        graph=identity,
        algorithm=VERSION,
        aprons=len(aprons),
        sizes={k: len(v) for k, v in groups.items()},
        exact=len(counts),
        stems=len(stems),
    )
    print(report, flush=True)
    sample = Random(32).sample(sorted(train), min(4000, len(train)))
    raw = dict(tracks(s, sample))
    heights = []
    for pk, points in raw.items():
        f = flights[pk]
        if f.runway in oriented and f.event.time:
            h = height_sample(g.metric, oriented[f.runway], f, points)
            if h is not None:
                heights.append((f.event.time, h))
    baseline = HeightBaseline(heights)
    short = ShortTimes()
    priors = Priors()
    for pk, points in raw.items():
        f = flights[pk]
        priors.learn(
            f, extract(f, points, g.metric, anchors, oriented, PEK_WIDTHS, baseline, short, True)
        )
    short.fit()
    del raw
    for part in ("validation", "test"):
        cases = groups[part]
        assert cases
        stats: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(Counter))
        reasons: Counter[str] = Counter()
        selected = Random(33).sample(sorted(cases), min(2000, len(cases)))
        for pk, points in tracks(s, selected):
            f = flights[pk]
            e = f.event
            other = flights.get(peers[pk]) if peers[pk] is not None else None
            tow = None
            if other and other.event.stand and e.stand:
                tow = "same_stand" if other.event.stand == e.stand else "mismatch_unconfirmed"
            for name, visible in degrade(points, pk, e.movement == "arrival"):
                est = extract(
                    f,
                    visible,
                    g.metric,
                    anchors,
                    oriented,
                    PEK_WIDTHS,
                    baseline,
                    ShortTimes(),
                    True,
                )
                resolve_phase(Phase.EXTRAPOLATE, Context(f, est, short=short))
                resolve_phase(Phase.PRIOR, Context(f, est, provider=True, priors=priors))
                row = classify(f, est)
                m = MatchInput(
                    e.movement,
                    str(pk),
                    pk,
                    f.month,
                    "failed",
                    None,
                    "unknown",
                    e.stand,
                    f.runway,
                    f.runway_conflict,
                    None,
                    None,
                    None,
                    None,
                    None,
                    "single",
                    tow,
                    row.tier,
                    True,
                    est.edge.time,
                    est.block.time,
                    est.wheel.time,
                    est.block.source,
                    est.edge.source,
                    est.edge.method,
                    est.block.method,
                    est.fast_deleted,
                    event_time=e.time,
                    timing_flags=list(row.reasons),
                )
                masked = Evidence(
                    m,
                    False,
                    None,
                    windows.predict(m),
                    (),
                    peer_stand=other.event.stand if other else None,
                )
                result = bank.predict(masked, visible, {})
                score(stats, name, result, paths[cases[pk]], cases[pk] in counts, stems)
                reasons[result.reason] += 1
        assert reasons.total() == 4 * len(selected)
        summarize(stats)
        report[part] = dict(flights=len(selected), stats=stats, reasons=reasons)
        print(part, reasons, flush=True)
    return report


def evaluate_holdout(
    db: ConnectionProvider,
    graph: AirportGraph,
    *,
    output_path: Path = DEFAULT_HOLDOUT_REPORT,
) -> dict[str, Any]:
    """Run read-only repeatable-read holdout evaluation and write the JSON report."""
    with db.session() as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": True,
            }
        )
        aprons = graph.stand_apron_map()
        if not aprons:
            fallback = (
                DEFAULT_RELATIVE_APRONS if DEFAULT_RELATIVE_APRONS.is_file() else ZBAA_MAPPING
            )
            aprons = load_aprons(fallback)
        report = run(session, graph, aprons)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf8",
    )
    return report
