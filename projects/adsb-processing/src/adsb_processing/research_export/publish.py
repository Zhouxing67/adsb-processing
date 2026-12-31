"""Publish an already detached snapshot with provenance and quality counts."""

import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from research_data import DatasetInfo, write_dataset
from research_data.manifest import Producer
from research_data.quality import quality_summary

from .reader import FlightSnapshot


def _producer() -> Producer:
    producer = Producer(
        name="adsb-processing", version=version("adsb-processing"), git_commit=None, git_dirty=None
    )
    root = next((p for p in Path(__file__).resolve().parents if (p / ".git").exists()), None)
    if (
        root
        and (root / "projects/adsb-processing/src").resolve() == Path(__file__).resolve().parents[2]
    ):

        def git(*args: str) -> str:
            return (
                subprocess.check_output(
                    ["git", *args], cwd=root, stderr=subprocess.DEVNULL, timeout=10
                )
                .decode("utf-8", errors="replace")
                .strip()
            )

        try:
            producer["git_commit"] = git("rev-parse", "HEAD")
            producer["git_dirty"] = bool(git("status", "--porcelain"))
        except (OSError, subprocess.SubprocessError):
            pass
    return producer


def publish_snapshot(snapshot: FlightSnapshot, output: Path) -> Path:
    """Create a new version in output/<ICAO>/<dataset_id> without touching the database."""
    if not len(snapshot.flights):
        raise ValueError("Empty airport population. Check the airport name and graph.")
    now = datetime.now(UTC)
    icao = snapshot.airport["icao"]
    identifier = f"{icao}-{now:%Y%m%dT%H%M%SZ}-{uuid4().hex[:12]}"
    target = output / icao / identifier
    counts = quality_summary(snapshot.flights, snapshot.timing_events)
    warnings = []
    build = snapshot.surface_build
    if build is None:
        warnings.append("No surface build for this airport and graph")
    else:
        if build["stale"]:
            warnings.append(f"Surface build stale ({build['stale_reason'] or 'unknown'})")
        if not build["inference_released"]:
            warnings.append("Route inference not released")
    for field in ("timing_source_matches", "timing_graph_matches"):
        if counts[field + "_false"]:
            warnings.append(f"{field} false for {counts[field + '_false']} flights")
    info = DatasetInfo(
        dataset_id=identifier,
        created_at=now.isoformat(),
        airport=snapshot.airport,
        producer=_producer(),
        source=snapshot.source,
        surface_build=build,
        quality_summary=counts,
        warnings=warnings,
    )
    write_dataset(target, info=info, flights=snapshot.flights, timing_events=snapshot.timing_events)
    return target
