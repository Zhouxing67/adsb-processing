from itertools import product

import numpy as np
import pytest

from path_map.inference._distance_numba import scan
from path_map.inference.distance import (
    directed,
    directed_numpy,
    distance,
    distance_prepared,
    prepare_track,
)


def test_distance_limits():
    a = [[0, 240, 0, 0]]
    b = [[0, 0, 0, 0], [135, 480, 0, 0]]
    assert distance(a, b)[0] == pytest.approx((0.008 * 480**2 / 4) ** 0.5)
    b[1][0] = 136
    assert distance(a, b)[:2] == [240, 0]
    assert distance(a, [[0, 600, 0, 0]])[:5] == [320, 0, 0, 0, 360]
    line = [[i, i * 100, 0, 0] for i in range(5)]
    assert distance(line[::-1][::4], line)[2:4] == [1, 0.75]


@pytest.mark.parametrize(
    ("length", "seconds", "valid"),
    [
        (0, 0, False),
        (4.999, 1, False),
        (5, -135, True),
        (480, 135, True),
        (480.001, 1, False),
        (25, -136, False),
    ],
)
def test_segment_limits(length, seconds, valid):
    track = prepare_track([[0, 0, 0], [seconds, length, 0]])
    assert track.seg_ok.tolist() == [valid]


def test_asymmetric_coverage_cap_and_peak():
    a = [[0, 0, 0], [1, 100, 0], [2, 400, 0]]
    b = [[0, 0, 0]]
    expected = [140, 2 / 3, 0, 0, 400, 0, 1, 0, 0, 0]
    assert distance_prepared(prepare_track(a), prepare_track(b)) == expected
    assert distance(b, a) == expected[5:] + expected[:5]


def test_backtracking_skips_uncovered_points_and_uses_first_duplicate():
    b = [[0, 0, 0], [1, 100, 0], [2, 200, 0], [3, 0, 0]]
    a = [[0, 200, 0], [1, 100, 101], [2, 0, 0]]
    assert directed(a, b) == [101 / 3, 2 / 3, 2 / 3, 1 / 3, 101]


def test_projection_position_and_penalty():
    b = [[0, 0, 0], [1, 100, 0]]
    a = [[0, 25, 0], [1, 75, 0]]
    assert directed(a, b) == [15**0.5, 1, 0.5, 0, 15**0.5]


def test_point_projection_tie_follows_interleaved_order():
    # At x=50 the projection penalty and the squared distance to (54, 2)
    # are both 20. The long time gap disables the unrelated segment.
    a = [[0, 50, 0], [1, 0, 0]]
    line = [[0, 0, 0], [1, 100, 0]]
    assert directed(a, [*line, [200, 54, 2]])[2] == 0.25
    assert directed(a, [[-200, 54, 2], *line])[2] == 0.5


def assert_same_bits(source, target):
    a, b = prepare_track(source), prepare_track(target)
    expected = np.asarray(directed_numpy(a, b) + directed_numpy(b, a))
    actual = np.asarray(distance_prepared(a, b))
    np.testing.assert_array_equal(actual.view(np.uint64), expected.view(np.uint64))


def test_compiled_distance_matches_numpy_at_boundaries():
    for dt, length, fraction, offset in product(
        (-136, -135, 0, 135, 136),
        (0, 4.999, 5, 480, 480.001),
        (0, 0.5, 1),
        (0, 99.999, 100, 100.001, 320, 321),
    ):
        assert_same_bits(
            [[0, fraction * length, offset]],
            [[0, 0, 0], [dt, length, 0], [dt, 0, 0]],
        )
    assert scan.nopython_signatures


def test_compiled_distance_matches_numpy_random_tracks():
    rng = np.random.default_rng(231)

    def track(n):
        steps = np.round(rng.normal(size=(n, 3)) * [40, 80, 80], 1)
        return steps.cumsum(axis=0).tolist()

    for _ in range(300):
        assert_same_bits(track(rng.integers(1, 62)), track(rng.integers(1, 75)))


@pytest.mark.parametrize("size", [127, 128, 129, 256, 257])
def test_long_tracks_preserve_error_and_backtrack_summation(size):
    # Repeated direction changes produce many non-integral backtracking terms.
    target = [[i, i * 50, 0] for i in range(6)]
    source = [[i, (i * 173.1) % 250, (i * 1.7) % 90] for i in range(size)]
    assert_same_bits(source, target)


def test_nonfinite_coordinates_preserve_numpy_argmin():
    assert_same_bits([[0, 0, 0], [1, 50, 0]], [[0, np.nan, 0], [1, 50, 0]])
