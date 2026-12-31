"""Final chronological assertions from upstream/work/resolve.py:112,150–157."""

from collections.abc import Mapping

from adsb_processing.flight.timing.models import EventEstimate, TimeFlight
from adsb_processing.flight.timing.resolution import Estimates


def _describe(event: EventEstimate) -> str:
    time = event.time.isoformat() if event.time else "missing"
    return f"{time}({event.source}/{event.method},{','.join(event.reasons)})"


def validate_times(
    selected: set[int],
    flights: Mapping[int, TimeFlight],
    results: Mapping[int, Estimates],
    peers: Mapping[int, int],
) -> None:
    """Fail before publication even under python -O. Only a missing block is allowed."""
    errors = []
    for pk in sorted(selected):
        flight, result = flights[pk], results[pk]
        wheel, edge, block = result.wheel.time, result.edge.time, result.block.time
        sign = 1 if flight.event.movement == "arrival" else -1
        issues = []
        if wheel is None:
            issues.append("missing_wheel")
        if edge is None:
            issues.append("missing_edge")
        else:
            if wheel and (edge - wheel).total_seconds() * sign <= 0:
                issues.append("runway_order")
            if block and (block - edge).total_seconds() * sign <= 0:
                issues.append("block_order")
        peer = peers.get(pk)
        other = results[peer].block.time if peer is not None else None
        if block and other and (other - block).total_seconds() * sign <= 0:
            issues.append("turnaround_order")
        if issues:
            errors.append(
                f"flight_pk={pk} {flight.number} {flight.event.movement} {','.join(issues)} "
                f"wheel={_describe(result.wheel)} edge={_describe(result.edge)} "
                f"block={_describe(result.block)} prior={result.block_prior} "
                f"peer={peer} peer_block={other}"
            )
    if errors:
        raise ValueError(f"PEK 时序检查失败，共 {len(errors)} 班\n" + "\n".join(errors))
