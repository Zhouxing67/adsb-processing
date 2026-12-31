"""HMM map matching for :class:`airport_surface.AirportGraph`."""

from .batch import (
    BatchStats,
    MatchOutcome,
    ParallelBatchMatcher,
    default_match_workers,
    match_batch,
)
from .matcher import Matcher, MatchEvaluation, get_od
from .models import (
    FlightOD,
    MapMatchingError,
    MapMatchingFailure,
    MatchConfig,
    MatchDiagnostics,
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
from .quality import DEFAULT_COVERAGE_BUFFER_M, PathCoverage, evaluate_path_coverage

__all__ = [
    "BatchStats",
    "MatchOutcome",
    "ParallelBatchMatcher",
    "default_match_workers",
    "match_batch",
    "DEFAULT_COVERAGE_BUFFER_M",
    "DirectedEdge",
    "FlightOD",
    "get_od",
    "MapMatchingError",
    "MapMatchingFailure",
    "Matcher",
    "MatchEvaluation",
    "MatchConfig",
    "MatchDiagnostics",
    "Path",
    "PathCoverage",
    "PathGraphMismatch",
    "PathOD",
    "PathRecord",
    "collapse_backtracks",
    "evaluate_path_coverage",
    "find_closed_loop",
    "find_reversal_indices",
    "find_reversals",
    "path_total_length",
]
