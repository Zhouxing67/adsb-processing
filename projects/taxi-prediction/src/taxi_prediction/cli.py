"""Offline task audit and experiment execution. Only JSON goes to stdout."""

import argparse
import json
from pathlib import Path

from research_data import open_experiment

from .audit import audit_populations, audit_taxi_in
from .experiment import ExperimentRunner, ExperimentSpec, Registry
from .sampling import build_populations
from .splits import ZBAA_2024
from .tasks import load_taxi_in


def main() -> int:
    parser = argparse.ArgumentParser(prog="taxi")
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="Validate a snapshot and audit all arrivals")
    audit.add_argument("dataset")
    audit.add_argument("--split", choices=["zbaa-2024"], help="Include sample counts and reasons")
    experiment = commands.add_parser("experiment")
    actions = experiment.add_subparsers(dest="action", required=True)
    run = actions.add_parser("run")
    run.add_argument("config", type=Path)
    replay = actions.add_parser("replay")
    replay.add_argument("original", type=Path)
    for command in (run, replay):
        command.add_argument("--dataset", required=True, type=Path)
        command.add_argument("--output", required=True, type=Path)
        command.add_argument(
            "--include-test", action="store_true", help="Also evaluate the held-out test set"
        )
    args = parser.parse_args()
    try:
        if args.command == "experiment":
            runner = ExperimentRunner(Registry())
            if args.action == "replay":
                path = runner.replay(
                    args.original, args.dataset, args.output, include_test=args.include_test
                )
            else:
                path = runner.run(
                    ExperimentSpec.from_toml(args.config),
                    args.dataset,
                    args.output,
                    include_test=args.include_test,
                )
            result = open_experiment(path)
            status = result.metadata["status"]
            print(
                json.dumps(
                    {"path": str(path.resolve()), "status": status, "summary": result.summary()},
                    indent=2,
                )
            )
            return int(status != "completed")
        task = load_taxi_in(args.dataset)
        report = audit_taxi_in(task)
        if args.split:
            report["populations"] = audit_populations(build_populations(task, ZBAA_2024))
    except (ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(bool(report["duration_mismatches"]))
