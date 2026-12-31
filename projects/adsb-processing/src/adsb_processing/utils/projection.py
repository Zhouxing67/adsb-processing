"""WGS84 longitude/latitude and local metric coordinates."""

import math
from collections.abc import Iterable, Sequence
from typing import Protocol

import numpy as np
from numpy.typing import NDArray
from pyproj import CRS, Proj, Transformer
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

type XY = tuple[float, float]
type XYArrays = tuple[NDArray[np.float64], NDArray[np.float64]]


class LonLatPoint(Protocol):
    @property
    def longitude(self) -> float: ...

    @property
    def latitude(self) -> float: ...


def resolve_projection(specification: str) -> Proj:
    """Resolve and validate an explicitly selected metric projected CRS."""
    try:
        crs = CRS.from_user_input(specification)
    except Exception as error:
        raise ValueError(f"Invalid projection: {specification!r}") from error

    if not crs.is_projected:
        raise ValueError(f"Projection must be a projected CRS, got {crs.name!r}")
    horizontal_axes = crs.axis_info[:2]
    if len(horizontal_axes) != 2 or any(
        not math.isclose(axis.unit_conversion_factor or 0, 1.0) for axis in horizontal_axes
    ):
        raise ValueError("Projection horizontal units must be metres")
    return Proj(crs)


class MetricProjection:
    """Reusable transformers for one projected CRS. Coordinates use longitude first."""

    wgs84 = Proj("EPSG:4326")

    def __init__(self, projection: Proj) -> None:
        self.projection = projection
        self.forward = Transformer.from_proj(self.wgs84, projection, always_xy=True)
        self.inverse = Transformer.from_proj(projection, self.wgs84, always_xy=True)

    @property
    def srs(self) -> str:
        return self.projection.srs

    def project(self, lon: float, lat: float) -> XY:
        return self.forward.transform(lon, lat)

    def unproject(self, x: float, y: float) -> XY:
        return self.inverse.transform(x, y)

    def project_many(self, longitudes: Iterable[float], latitudes: Iterable[float]) -> XYArrays:
        lons = np.fromiter(longitudes, dtype=np.float64)
        lats = np.fromiter(latitudes, dtype=np.float64)
        if lons.size != lats.size:
            raise ValueError("longitudes and latitudes must have equal length")
        if not lons.size:
            return lons, lats
        return self.forward.transform(lons, lats)

    def project_point_arrays(self, points: Sequence[LonLatPoint]) -> XYArrays:
        return self.project_many((p.longitude for p in points), (p.latitude for p in points))

    def project_points(self, points: Sequence[LonLatPoint]) -> list[XY]:
        xs, ys = self.project_point_arrays(points)
        return list(zip(xs.tolist(), ys.tolist(), strict=True))

    def project_shape[T: BaseGeometry](self, geometry: T) -> T:
        return transform(self.forward.transform, geometry)

    def unproject_shape[T: BaseGeometry](self, geometry: T) -> T:
        return transform(self.inverse.transform, geometry)

    def meridian_convergence(self, lon: float, lat: float) -> float:
        return self.projection.get_factors(lon, lat).meridian_convergence
