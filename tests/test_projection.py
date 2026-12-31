"""Projection contracts independent of airport topology."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import isinf
from unittest.mock import Mock

import networkx as nx
import numpy as np
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight.models import (
    Flight,
    FlightObservation,
    MatchPoint,
    MatchTrack,
    TimedFix,
)
from adsb_processing.flight.timing.models import GroundPoint
from adsb_processing.path_map.engine.recovery import observation_xy, project_observations
from adsb_processing.surface_enrichment.shared.geometry import timed_points
from adsb_processing.surface_enrichment.shared.ground import ground_points, project_ground_points
from adsb_processing.utils.projection import MetricProjection, resolve_projection

T = datetime(2024, 7, 1, tzinfo=UTC)
COORDS = [(116.60, 40.08), (116.58, 40.07), (116.60, 40.08)]


@pytest.mark.parametrize("spec", ["EPSG:32650", "EPSG:32649"])
def test_graph_and_metric_share_the_original_crs_and_axis_order(spec):
    proj = resolve_projection(spec)
    metric = MetricProjection(proj)
    graph = AirportGraph(nx.MultiGraph(), metric)
    assert graph.metric is metric
    assert graph.project is metric.forward
    assert graph.to_wgs84 is metric.inverse
    assert graph.projection.srs == metric.srs == proj.srs
    expected = Transformer.from_proj(Proj("EPSG:4326"), proj, always_xy=True)
    lon, lat = COORDS[0]
    xy = metric.project(lon, lat)
    assert xy == expected.transform(lon, lat)
    assert metric.unproject(*xy) == pytest.approx((lon, lat), abs=1e-10, rel=0)
    assert metric.meridian_convergence(lon, lat) == proj.get_factors(lon, lat).meridian_convergence
    line = LineString(COORDS)
    projected = graph.project_shape(line)
    assert list(projected.coords) == [expected.transform(*p) for p in COORDS]
    assert graph.to_wgs84_shape(projected).equals_exact(line, 1e-10)


def test_batch_contract_empty_mismatch_generators_and_singleton():
    metric = MetricProjection(Proj("EPSG:32650"))
    expected = [metric.project(*p) for p in COORDS]
    metric.forward = Mock(wraps=metric.forward)
    xs, ys = metric.project_many([], [])
    assert xs.shape == ys.shape == (0,)
    assert metric.project_points([]) == []
    with pytest.raises(ValueError, match="equal length"):
        metric.project_many([116, 117], [40])
    metric.forward.transform.assert_not_called()
    xs, ys = metric.project_many((p[0] for p in COORDS), (p[1] for p in COORDS))
    assert xs.dtype == ys.dtype == np.float64
    assert list(zip(xs, ys, strict=True)) == expected
    assert metric.forward.transform.call_count == 1
    assert metric.project_points([MatchPoint(*COORDS[0])]) == expected[:1]
    assert metric.forward.transform.call_count == 2
    assert all(isinf(v) for v in metric.project_points([MatchPoint(116, 100)])[0])


def test_match_inputs_preserve_order_and_duplicate_positions():
    metric = MetricProjection(Proj("EPSG:32650"))
    expected = [metric.project(*p) for p in COORDS]
    track = MatchTrack("F", tuple(MatchPoint(*p) for p in COORDS))
    flight = Flight("F", tuple(FlightObservation("F", T, *p) for p in COORDS))
    for source in (flight, track):
        xs, ys = observation_xy(metric, source)
        assert list(zip(xs, ys, strict=True)) == expected
        assert [(p.x, p.y) for p in project_observations(metric, source)] == expected


def test_ground_projection_preserves_filter_before_conflict_and_full_track_indices():
    metric = MetricProjection(Proj("EPSG:32650"))
    first = TimedFix(T, *COORDS[0], 10, -30, False)
    conflict = replace(first, timestamp=T + timedelta(seconds=1))
    last = replace(first, timestamp=T + timedelta(seconds=2), longitude=116.58, altitude_m=65)
    fixes = [
        replace(first, deleted=True),
        first,
        first,
        replace(first, altitude_m=66),
        conflict,
        replace(conflict, speed_kt=11),
        last,
    ]
    coords = metric.project_points(fixes)
    expected = [
        GroundPoint(T, coords[1], 10 * 1.852),
        GroundPoint(last.timestamp, coords[-1], 10 * 1.852),
    ]
    assert ground_points(fixes, coords) == expected
    spy = Mock(wraps=metric)
    assert project_ground_points(fixes, spy) == expected
    spy.project_points.assert_called_once_with([first, last])
    points = timed_points(fixes, metric)
    assert [p.timestamp for p in points] == [f.timestamp for f in fixes]
    assert [(p.x_m, p.y_m) for p in points] == coords
