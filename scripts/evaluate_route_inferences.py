"""Read-only 3A evaluation. Never use full-track timing or route IDs for prediction."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from random import Random
from typing import Any

from sqlalchemy import text

from airport_surface import graph_id, load_graph
from airport_surface.runway.direction import build_runway_axes
from cli.settings import load_settings
from db import PostgresConnection
from flight.inference_store import Target
from flight.reference_quality import MatchInput
from flight.timing.models import RawFix
from flight.timing.reader import time_flights
from flight.timing.resolution import Priors, classify
from path_map.decomposition import DecompositionConfig, DecompositionInput
from path_map.inference.geometry import Candidate
from path_map.path import Path as Walk
from route_library.inference import Library
from route_library.models import deserialize_edges
from route_library.reference import split_references
from surface_enrichment.inference.aprons import load_aprons
from surface_enrichment.inference.batch import VERSION, evaluate
from surface_enrichment.inference.fallback import Fallback
from surface_enrichment.shared.elevation import HeightBaseline, height_sample
from surface_enrichment.shared.geometry import DirectedAxis, stand_anchors
from surface_enrichment.timing.batch import PEK_WIDTHS, extract
from surface_enrichment.timing.prediction import ShortTimes


def fold(pk: int, peer: int | None) -> str:
    group = min(pk, peer or pk)
    value = int(sha256(f"3A-v1/{group}".encode()).hexdigest(), 16) % 10
    return "test" if value == 0 else "validation" if value == 1 else "train"


def degrade(points: list[RawFix], pk: int, arrival: bool):
    # Keep high speed runway messages. Mask low speed observation timestamps as units.
    times = sorted({p.timestamp for p in points if not p.deleted})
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


def tracks(session, ids):
    rows = session.execute(
        text("""
        SELECT flight_pk,ts,longitude,latitude,groundspeed,altitude,deleted
        FROM adsb_observations WHERE flight_pk=ANY(:ids)
        AND (NOT deleted OR groundspeed>30)
        ORDER BY flight_pk,ts,observation_id
    """).execution_options(yield_per=8192),
        dict(ids=sorted(ids)),
    )
    for pk, group in groupby(rows, key=lambda row: row[0]):
        yield pk, [RawFix(*r[1:]) for r in group]


def training(identity, paths, counts):
    parts = split_references(identity, paths, counts, DecompositionConfig())
    stems = {p["stem"]: deserialize_edges(p["edges"]) for p in parts.stems}
    lib: Library = defaultdict(list)
    for m in parts.mappings:
        r = paths[m["route"]]
        length = len(stems[m["stem"]]) if m["junction"] else 0
        lib[r.movement, r.stand_ref, r.runway_ref].append(
            Candidate.from_path(m["stem"], r.route_id, m["link"], m["n"], r.path, length)
        )
    return lib, stems


def score(stats, scenario, result, truth, known, stems):
    bucket = f"{result.method}/{result.grade}" if result.method else "abstain"
    edges = truth.path.edges
    stem = stems.get(result.stem_id, ())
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


def summarize(stats):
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


def run(s, g, aprons):
    identity = graph_id(g)
    assert s.scalar(
        text("select 1 from current_reference_graphs where graph_id=:g"), dict(g=identity)
    )
    airport = "北京首都"
    flights = time_flights(s, airport)
    paths = {}
    for rid, m, st, rw, e in s.execute(
        text("""
        SELECT route_id,movement,stand_ref,runway_ref,edges_json FROM route_library
        WHERE graph_id=:g AND anomaly_status='passed' AND status IN ('candidate','verified')
        """),
        dict(g=identity),
    ):
        paths[rid] = DecompositionInput(rid, m, rw, st, Walk(g, deserialize_edges(e)))
    # Only individual 1B physical quality flags. No global decomposition or frequencies.
    groups = defaultdict(dict)
    peers = {}
    for pk, rid, peer, stage, coverage in s.execute(
        text("""
        SELECT q.flight_pk,q.route_id,coalesce(a.departure_flight_pk,b.arrival_flight_pk),
          q.stage,(q.metrics->>'coverage')::float
        FROM _flight_match_quality q JOIN flights f USING(flight_pk)
        LEFT JOIN flight_turnarounds a ON a.arrival_flight_pk=q.flight_pk
        LEFT JOIN flight_turnarounds b ON b.departure_flight_pk=q.flight_pk
        WHERE q.graph_id=:g AND q.admitted AND f.od_review IS NULL
          AND q.metrics->>'block_source'='track_observed'
        ORDER BY q.flight_pk
    """),
        dict(g=identity),
    ):
        part = fold(pk, peer)
        if part != "train" and (stage != "trajectory" or coverage < 0.85):
            continue
        groups[part][pk] = rid
        peers[pk] = peer
    counts = Counter(groups["train"].values())
    lib, stems = training(identity, paths, counts)
    fallback = Fallback(lib, aprons)
    axes = {ref: a for a in build_runway_axes(g).values() for ref in (a.forward, a.reverse)}
    oriented = {ref: DirectedAxis.orient(a, ref) for ref, a in axes.items()}
    anchors = stand_anchors(g)
    report: dict[str, Any] = dict(
        graph=identity,
        algorithm=VERSION,
        aprons=fallback.summary,
        sizes={k: len(v) for k, v in groups.items()},
        exact=len(counts),
        stems=len(stems),
    )
    print(report, flush=True)
    train = groups["train"]
    sample = Random(32).sample(sorted(train), min(4000, len(train)))
    raw = dict(tracks(s, sample))
    heights = []
    for pk, points in raw.items():
        f = flights[pk]
        if f.runway in oriented and f.event.time:
            h = height_sample(g, oriented[f.runway], f, points)
            if h is not None:
                heights.append((f.event.time, h))
    baseline = HeightBaseline(heights)
    short = ShortTimes()
    priors = Priors()
    for pk, points in raw.items():
        f = flights[pk]
        priors.learn(f, extract(f, points, g, anchors, oriented, PEK_WIDTHS, baseline, short, True))
    short.fit()
    del raw
    for part in ("validation", "test"):
        cases = groups[part]
        assert cases
        stats = defaultdict(lambda: defaultdict(Counter))
        reasons = Counter()
        selected = Random(33).sample(sorted(cases), min(2000, len(cases)))
        for pk, points in tracks(s, selected):
            f = flights[pk]
            e = f.event
            other = flights.get(peers[pk])
            tow = None
            if other and other.event.stand and e.stand:
                tow = "same_stand" if other.event.stand == e.stand else "mismatch_unconfirmed"
            for name, visible in degrade(points, pk, e.movement == "arrival"):
                est = extract(
                    f, visible, g, anchors, oriented, PEK_WIDTHS, baseline, ShortTimes(), True
                )
                priors.resolve(f, est, short, provider=True)
                row = classify(f, est)
                m = MatchInput(
                    e.movement,
                    str(pk),
                    pk,
                    "masked",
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
                )
                conflict = bool(
                    set(est.edge.reasons) & {"multiple_crossings", "disagreeing_bounds"}
                )
                target = Target(m, (), "no_candidates", False, conflict, False, bool(row.reasons))
                result = evaluate(target, visible, g, anchors, axes, lib, {}, fallback)
                score(stats, name, result, paths[cases[pk]], cases[pk] in counts, stems)
                reasons[result.reason] += 1
        assert reasons.total() == 4 * len(selected)
        summarize(stats)
        report[part] = dict(flights=len(selected), stats=stats, reasons=reasons)
        print(part, reasons, flush=True)
    return report


if __name__ == "__main__":
    settings = load_settings()
    db = PostgresConnection(settings.database.dsn)
    try:
        with db.session() as session:
            session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": True,
                }
            )
            graph = load_graph(settings.graph_path)
            report = run(
                session,
                graph,
                graph.stand_apron_map()
                or load_aprons(Path("data/airports/ZBAA/aip_2026_12/stand_apron.csv")),
            )
        Path("docs/surface-enrichment/phase-3a-holdout.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8"
        )
    finally:
        db.close()
