"""Profile the three PEK surface builds on the local development database."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from time import perf_counter, process_time

STEPS = {
    "timing": ["--screen-first", "--models", "--include-fast"],
    "reference": [],
    "infer": [],
}


def save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def snapshot(root: Path) -> None:
    """Collect per-flight checksums and workload outside the measured stages."""
    from sqlalchemy import text

    from adsb_cli.surface._common import open_postgres
    from adsb_processing.flight.surface_builds import read_surface_build_status

    def result(stage: str) -> dict:
        return json.loads((root / stage / "result.json").read_text(encoding="utf8"))

    reference, infer = result("reference"), result("infer")
    graph = infer["graph"]
    if graph != reference["graph"]:
        raise ValueError("Reference and inference graphs differ")
    with open_postgres(local_dsn()) as db, db.session() as session:
        session.connection(
            execution_options={
                "isolation_level": "REPEATABLE READ",
                "postgresql_readonly": True,
            }
        )
        status = read_surface_build_status(session, graph).to_dict()
        params = dict(graph=graph, airport=infer["airport"])
        stats = session.execute(
            text("""
            WITH pools AS (
                SELECT inference_method,
                       (inference_metrics->'pooled'->>'nt')::int AS n,
                       (inference_metrics->'fit'->>'nt')::int AS f
                FROM public.flight_surface_routes WHERE graph_id=:graph AND NOT admitted
            )
            SELECT CASE WHEN grouping(inference_method)=1 THEN 'all'
                        ELSE coalesce(inference_method,'abstained') END AS method,
                   count(*) AS targets, count(n) AS pools, sum(n) AS pooled_pairs,
                   count(f) AS fits, sum(f) AS fit_pairs,
                   percentile_disc(ARRAY[0.5,0.95,0.99]) WITHIN GROUP (ORDER BY n)
                       AS pooled_p50_p95_p99, max(n) AS pooled_max
            FROM pools GROUP BY GROUPING SETS ((),(inference_method)) ORDER BY targets DESC
        """),
            params,
        ).mappings()
        pools = [dict(row) for row in stats]
        counts = {}
        for name, query in {
            "profiles": """SELECT flight_pk,
                                  to_jsonb(p)-'screening_computed_at'-'timing_computed_at'
                           FROM public.flight_surface_profiles p WHERE airport=:airport""",
            "pairs": """SELECT arrival_flight_pk, to_jsonb(t)
                        FROM public.flight_turnarounds t JOIN public.flight_surface_profiles p
                        ON p.flight_pk=t.arrival_flight_pk WHERE p.airport=:airport""",
            "routes": """SELECT flight_pk, to_jsonb(r)-'inference_computed_at'
                         FROM public.flight_surface_routes r WHERE graph_id=:graph""",
        }.items():
            statement = text(f"SELECT pk, md5(data::text) FROM ({query}) a(pk,data) ORDER BY pk")
            rows = session.execute(statement.execution_options(yield_per=5000), params)
            counts[name] = 0
            with (root / f"{name}.tsv").open("w", encoding="utf8") as output:
                for pk, digest in rows:
                    output.write(f"{pk}\t{digest}\n")
                    counts[name] += 1
        save(
            root / "workload.json",
            dict(
                status=status,
                pools=pools,
                rows=counts,
                donors=infer["donors"],
                postgres=session.scalar(text("SELECT version()")),
            ),
        )
        if (
            status["stale"] is not False
            or status["inference_released"] is not False
            or counts["routes"] != reference["totals"]["raw"]
            or counts["profiles"] != result("timing")["counts"]["total"]
            or next(p["targets"] for p in pools if p["method"] == "all")
            != infer["totals"]["targets"]
        ):
            raise ValueError("Check status and cardinalities before accepting baseline")


def local_dsn() -> str:
    from sqlalchemy.engine import make_url

    from adsb_cli.surface._common import load_cli_settings

    dsn = load_cli_settings().database.dsn
    url = make_url(dsn)
    if url.host != "127.0.0.1" or url.database != "adsb_local" or url.port != 5432:
        raise SystemExit("Expected local adsb_local on port 5432")
    return dsn


def child(directory: Path, stage: str) -> None:
    start = perf_counter()
    import psutil
    from sqlalchemy import event, text
    from sqlalchemy.engine import Engine

    from adsb_cli import main
    from adsb_cli.surface._common import open_postgres

    with open_postgres(local_dsn()) as db, db.session() as session:
        if session.scalar(text("SELECT current_database()")) != "adsb_local":
            raise SystemExit("Wrong database")
        if session.scalar(text("SELECT bool_or(inference_released) FROM public.surface_builds")):
            raise SystemExit("Refusing to replace released results")

    statements = {}

    @event.listens_for(Engine, "before_cursor_execute")
    def before(conn, cursor, statement, parameters, context, many):
        context.surface_start = perf_counter()

    @event.listens_for(Engine, "after_cursor_execute")
    def after(conn, cursor, statement, parameters, context, many):
        elapsed = perf_counter() - context.surface_start
        key = re.sub(r"\s+", " ", statement).strip()
        item = statements.setdefault(key, dict(calls=0, seconds=0, max_seconds=0))
        item["calls"] += 1
        item["seconds"] += elapsed
        item["max_seconds"] = max(item["max_seconds"], elapsed)
        if cursor.rowcount is not None and cursor.rowcount >= 0:
            item["reported_rows"] = item.get("reported_rows", 0) + cursor.rowcount

    (directory / "pid").write_text(str(os.getpid()))
    sys.argv = ["adsb", "surface", stage, *STEPS[stage], "--write", "--timings"]
    try:
        main()
    finally:
        save(
            directory / "metrics.json",
            dict(
                command=sys.argv,
                wall_seconds=perf_counter() - start,
                cpu_seconds=process_time(),
                peak_bytes=psutil.Process().memory_info().peak_wset,
                sql=sorted(
                    [dict(statement=k, **v) for k, v in statements.items()],
                    key=lambda x: -x["seconds"],
                ),
            ),
        )


def run(root: Path, stage: str, spy: str) -> None:
    folder = root / stage
    folder.mkdir()
    print(stage, datetime.now(), flush=True)
    with (folder / "result.json").open("wb") as out, (folder / "timings.log").open("wb") as log:
        task = subprocess.Popen(
            [sys.executable, __file__, "--write", "--child", stage, "--directory", str(folder)],
            stdout=out,
            stderr=log,
        )
        while not (folder / "pid").exists() or not (pid := (folder / "pid").read_text()):
            try:
                task.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                continue
            raise SystemExit(f"Preflight failed, see {folder}/timings.log")
        with (folder / "spy.log").open("wb") as trace:
            profiler = subprocess.Popen(
                [
                    spy,
                    "record",
                    "--pid",
                    pid,
                    "-r",
                    "50",
                    "-f",
                    "speedscope",
                    "-o",
                    str(folder / "profile.json"),
                ],
                stdout=trace,
                stderr=trace,
            )
            code = task.wait()
            sampled = profiler.wait(timeout=60)
    if code or sampled or not (folder / "profile.json").exists():
        raise SystemExit(f"Build exit {code}, profiler exit {sampled}, inspect {folder}")
    json.loads((folder / "result.json").read_text(encoding="utf8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        required=True,
        help="Replace local development surface results",
    )
    parser.add_argument("--child", choices=STEPS, help=argparse.SUPPRESS)
    parser.add_argument("--directory", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        child(args.directory, args.child)
    else:
        import shutil

        import psutil

        spy = shutil.which("py-spy")
        if not spy:
            parser.error("py-spy missing from PATH")
        os.environ["PYTHONIOENCODING"] = "utf-8"
        root = Path("outputs/performance") / datetime.now().strftime("%Y%m%d_%H%M%S")
        root.mkdir(parents=True)
        print(root, flush=True)
        save(
            root / "environment.json",
            dict(
                python=sys.version,
                cpu=os.cpu_count(),
                memory=psutil.virtual_memory().total,
                git=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                spy=subprocess.check_output([spy, "--version"], text=True).strip(),
                psutil=psutil.__version__,
                rate=50,
            ),
        )
        for stage in STEPS:
            run(root, stage, spy)
        from surface_profile_report import report

        snapshot(root)
        report(root)
