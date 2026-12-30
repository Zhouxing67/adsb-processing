"""Summarize local py-spy Speedscope traces and surface CLI metrics offline."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def checkpoints(log: str) -> list[dict]:
    # Preserve repeated checkpoints. Child timings overlap their parent.
    return [
        {"name": name, "seconds": float(value)}
        for name, value in re.findall(r"(?m)^([\w.]+)\s+([\d.]+)s$", log)
    ]


def summarize_samples(data: dict) -> dict:
    frames = []
    for frame in data["shared"]["frames"]:
        file = frame.get("file", "").replace("\\", "/").split("/src/")[-1]
        frames.append((file, frame["name"], frame.get("line")))
    inclusive = Counter()
    leaves = Counter()
    callers = Counter()
    total = 0
    for profile in data["profiles"]:
        if profile["type"] != "sampled":
            raise ValueError("Expected py-spy sampled stacks")
        for stack in profile["samples"]:
            if not stack:
                continue
            total += 1
            path = [frames[i] for i in stack]
            inclusive.update({f"{file}:{name}" for file, name, _ in path})
            file, name, line = path[-1]
            leaves[f"{file}:{line}:{name}"] += 1
            for parent, current in zip(path, path[1:]):
                if current[1] == "distance_prepared" and current[0].endswith(
                    ("comparison.py", "distance.py")
                ):
                    callers[f"{parent[0]}:{parent[2]}:{parent[1]}"] += 1
                    break
    if not total:
        raise ValueError("No stack samples")
    return dict(
        samples=total,
        inclusive=dict(inclusive.most_common(80)),
        leaf_lines=dict(leaves.most_common(40)),
        distance_callers=dict(callers.most_common()),
    )


def summarize_stage(folder: Path) -> dict:
    metrics = read(folder / "metrics.json")
    result = read(folder / "result.json")
    sql = metrics.pop("sql")
    return dict(
        **metrics,
        counts=result.get("totals", result.get("counts")),
        stages=checkpoints((folder / "timings.log").read_text(encoding="utf8")),
        execute_seconds=sum(q["seconds"] for q in sql),
        slowest_sql=[{**q, "statement": q["statement"][:150]} for q in sql[:10]],
        **summarize_samples(read(folder / "profile.json")),
    )


def report(root: Path) -> None:
    stages = {key: summarize_stage(root / key) for key in ("timing", "reference", "infer")}
    total = sum(stage["wall_seconds"] for stage in stages.values())
    summary = dict(wall_seconds=total, stages=stages)
    for key in ("environment", "workload"):
        if (root / f"{key}.json").is_file():
            summary[key] = read(root / f"{key}.json")
    (root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(f"Surface wall time {total:.1f}s")
    for key, stage in stages.items():
        print(f"{key} {stage['wall_seconds']:.1f}s, SQL execute {stage['execute_seconds']:.1f}s")
        for site, count in stage["distance_callers"].items():
            print(f"  {site} {count / stage['samples']:.1%} of samples")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    report(parser.parse_args().root)
