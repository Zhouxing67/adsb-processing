"""Shared reporting for OD recovery. No aggregate grants write permission."""

from collections import Counter

from adsb_processing.path_map.quality.recovery import RecoveryQuality


def review_tier(quality: RecoveryQuality) -> str:
    if quality.blockers:
        return "blocked"
    if (
        quality.direction != "aligned"
        or quality.stage not in ("trajectory", "od_bounded")
        or set(quality.warnings) - {"od_bounded_stage"}
    ):
        return "needs_review"
    return "constraint_only_warning" if quality.stage == "od_bounded" else "no_flags"


def record_quality(counts: Counter[str], quality: RecoveryQuality) -> None:
    """Count each outcome once, even if several reasons overlap."""
    counts["assessed"] += 1
    counts["direction_" + quality.direction] += 1
    counts["stage_" + (quality.stage or "unknown")] += 1
    counts.update("block_" + code for code in quality.blockers)
    counts.update("warn_" + code for code in quality.warnings)
    counts[review_tier(quality)] += 1
