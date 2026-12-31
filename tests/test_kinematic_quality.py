from datetime import datetime, timedelta, timezone

import networkx as nx
import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from pyproj import Proj, Transformer

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.flight import MatchTrack
from adsb_processing.path_map.quality.kinematic import (
    KinematicConfig,
    KinematicSummary,
    TimedPoint,
    summarize_flight_motion,
    summarize_motion,
)


def point(second, x, y=0):
    return TimedPoint(DEFAULT_START_UTC + timedelta(seconds=second), x, y)


def test_empty_and_single_point():
    assert summarize_motion([]) == KinematicSummary(0, 0, None, None, None, None, ())
    t = DEFAULT_START_UTC
    assert summarize_motion([point(0, 5)]) == KinematicSummary(1, 1, t, t, 0, None, ())


@pytest.mark.parametrize(
    "points, unique, move, excess",
    [
        ([(0, 0), (1, 85), (2, 0)], 2, 85, 45),
        ([(0, 0), (2, 60), (6, -60)], 3, 60, -20),
        ([(0, 0), (1, 86)], 2, 86, 46),
        ([(0, 0), (1, 0)], 1, 0, -40),
        ([(0, 0), (2, 0), (3, 60, 80)], 2, 100, 60),
    ],
)
def test_motion(points, unique, move, excess):
    samples = [point(*p) for p in points]
    original = samples.copy()
    assert summarize_motion(samples) == KinematicSummary(
        len(samples), unique, samples[0].timestamp, samples[-1].timestamp, move, excess, ()
    )
    assert samples == original


def test_invalid_steps_are_reported_once_without_bridging():
    samples = [point(1, 0), point(1, 100), point(0, 200)]
    result = summarize_motion(samples)
    assert result.reason_codes == ("duplicate_timestamp", "time_reversal")
    assert result.max_jump_excess_m is None
    assert (result.start_time, result.end_time) == (samples[2].timestamp, samples[0].timestamp)
    samples.extend([point(0, 900), point(2, 901)])
    result = summarize_motion(samples)
    assert result.reason_codes == ("duplicate_timestamp", "time_reversal")
    assert result.max_jump_excess_m == -79


def test_fractional_seconds_and_offsets():
    later = point(0.5, 0).timestamp.astimezone(timezone(timedelta(hours=8)))
    result = summarize_motion([point(0, 0), TimedPoint(later, 0, 6)], KinematicConfig(10))
    assert result.max_jump_excess_m == 1
    assert result.end_time == point(0.5, 0).timestamp


@pytest.mark.parametrize("speed", [0, -1, float("nan"), float("inf")])
def test_invalid_speed(speed):
    with pytest.raises(ValueError, match="speed_limit"):
        KinematicConfig(speed)


def test_invalid_observation():
    with pytest.raises(ValueError, match="timezone"):
        TimedPoint(datetime(2024, 1, 1), 0, 0)
    for xy in [(float("nan"), 0), (0, float("-inf"))]:
        with pytest.raises(ValueError, match="finite"):
            point(0, *xy)


def test_flight_projection_uses_actual_time_and_meters():
    projection = Proj("EPSG:32650")
    graph = AirportGraph(nx.MultiGraph(), projection)
    inverse = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    coords = [inverse.transform(x, 4_428_000) for x in (450_000, 450_100)]
    flight = make_flight("f", coords, step_seconds=2)
    result = summarize_flight_motion(graph, flight)
    assert result.max_move_m == pytest.approx(100)
    assert result.max_jump_excess_m == pytest.approx(20)


def test_chronological_batch_keeps_ties_repeats_and_excludes_deleted(flight_database_factory):
    a, b, c = (116.0, 40.0), (116.1, 40.0), (116.2, 40.0)
    times = [point(i, 0).timestamp for i in (2, 0, 1, 1)]
    flight = make_flight("f", [a, a, b, c], timestamps=times, stand="S1")
    other = make_flight("g", [b, c])
    db = flight_database_factory([flight, other], movement_types=["arrival", "arrival"])
    repo = db.observations
    read = repo.chronological_flights_batch
    assert read("arrival", []) == {}
    assert read("departure", ["f"]) == {}
    batch = read("arrival", ["f", "g", "f", "unknown"])
    assert set(batch) == {"f", "g"}
    assert batch["f"].stand == "S1"
    assert [o.timestamp for o in batch["f"].observations] == sorted(times)
    assert [o.longitude for o in batch["f"].observations] == [116, 116.1, 116.2, 116]
    matcher = repo.match_tracks_batch("arrival", ["f"])["f"]
    assert isinstance(matcher, MatchTrack)
    assert [p.longitude for p in matcher.points] == [116, 116, 116.1, 116.2]
    obs_id = repo.detail("arrival", "g", raw=True)[3][0]["observation_id"]
    repo.edit("arrival", "g", int(obs_id))
    assert [o.longitude for o in read("arrival", ["g"])["g"].observations] == [116.2]
