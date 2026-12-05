"""HMM map matching for :class:`airport_surface.AirportGraph`."""

from .batch import (
    BatchStats,
    MatchOutcome,
    ParallelBatchMatcher,
    default_match_workers,
    match_batch,
    match_batch_parallel,
)
from .matcher import Matcher, get_od
from .models import (
    FlightOD,
    MapMatchingError,
    MapMatchingFailure,
    MatchConfig,
)
from .path import (
    DirectedEdge,
    Path,
    PathGraphMismatch,
    PathOD,
    PathRecord,
    collapse_backtracks,
    find_closed_loop,
    find_reversal_indices,
    find_reversals,
    path_total_length,
)

__all__ = [
    "BatchStats",
    "MatchOutcome",
    "ParallelBatchMatcher",
    "default_match_workers",
    "match_batch",
    "match_batch_parallel",
    "DirectedEdge",
    "FlightOD",
    "get_od",
    "MapMatchingError",
    "MapMatchingFailure",
    "Matcher",
    "MatchConfig",
    "Path",
    "PathGraphMismatch",
    "PathOD",
    "PathRecord",
    "collapse_backtracks",
    "find_closed_loop",
    "find_reversal_indices",
    "find_reversals",
    "path_total_length",
]
