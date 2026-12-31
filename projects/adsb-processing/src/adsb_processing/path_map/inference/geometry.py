"""Compare chronological observations with a directed route in projected metres."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from math import ceil
from typing import Literal

import numpy as np
import shapely
from shapely.geometry import LineString

from adsb_processing.path_map.path import Path
from adsb_processing.path_map.quality.coverage import projected_path_xy

type XY = tuple[float, float]
type Grade = Literal["high", "medium", "low"]
type Method = Literal[
    "same_od_track", "frequency_prior", "junction_splice", "adjacent_stand_track", "stem_recheck"
]


@dataclass(frozen=True, slots=True)
class Candidate:
    stem_id: str
    route_id: str
    link_id: str | None
    count: int
    line: LineString
    path: Path | None = field(default=None, repr=False, compare=False)
    shared_edges: int = 0
    samples: np.ndarray = field(init=False, repr=False, compare=False)

    @classmethod
    def from_path(
        cls, stem: str, route: str, link: str | None, count: int, path: Path, shared_edges: int = 0
    ):
        x, y = projected_path_xy(path)
        return cls(
            stem, route, link, count, LineString(np.column_stack((x, y))), path, shared_edges
        )

    def __post_init__(self) -> None:
        if self.count < 1 or not 0 < self.line.length < float("inf"):
            raise ValueError("invalid reference frequency or length")
        stations = np.linspace(0, self.line.length, ceil(self.line.length / 25) + 1)
        samples = shapely.line_interpolate_point(self.line, stations)
        samples.setflags(write=False)
        object.__setattr__(self, "samples", samples)


@dataclass(frozen=True, slots=True)
class RouteInferenceResult:
    reason: str
    method: Method | None = None
    grade: Grade | None = None
    stem_id: str | None = None
    route_id: str | None = None
    link_id: str | None = None


@dataclass(frozen=True, slots=True)
class Fit:
    md: float
    hit: float
    rev: float
    rhit: float
    back: float
    span: float


def compare(track: Sequence[XY], candidate: Candidate) -> Fit:
    """Reverse support uses uniformly sampled path positions, not graph vertices."""
    line = candidate.line
    points = shapely.points(track)
    errors = shapely.distance(points, line)
    along = shapely.line_locate_point(line, points)
    steps = np.diff(along)
    back = float(np.maximum(-steps, 0).sum() / max(float(np.abs(steps).sum()), 1.0))
    reverse = shapely.distance(
        candidate.samples, LineString(track) if len(track) > 1 else points[0]
    )
    return Fit(
        float(np.minimum(errors, 320).mean()),
        float((errors <= 100).mean()),
        float(np.minimum(reverse, 320).mean()),
        float((reverse <= 100).mean()),
        back,
        float(np.ptp(along) / line.length),
    )
