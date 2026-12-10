"""Timestamp allocation preserves the requested sequence even at database precision limits."""
from datetime import datetime, timedelta, timezone

import pytest

from flight.observations import relocate_timestamps


@pytest.mark.parametrize("times", [[0, 10, 20, 30], [0, 0, 0, 0], [0, 1, 1, 2]])
@pytest.mark.parametrize("moved,anchor,placement", [(3, 1, "before"), (1, 4, "after"),
                                                      (4, 2, "before"), (1, 3, "after")])
def test_relocation_preserves_all_other_relative_order(times, moved, anchor, placement):
    epoch = datetime(2024, 1, 1, tzinfo=timezone.utc)
    points = [(i + 1, epoch + timedelta(microseconds=t)) for i, t in enumerate(times)]
    changes = relocate_timestamps(points, moved, anchor, placement)
    timestamps = dict(points) | changes
    actual = sorted(timestamps, key=lambda i: (timestamps[i], i))
    expected = [i for i, _ in points if i != moved]
    expected.insert(expected.index(anchor) + (placement == "after"), moved)
    assert actual == expected
    assert [i for i in actual if i != moved] == [i for i, _ in points if i != moved]


def test_move_to_existing_position_does_not_change_timestamps():
    now = datetime.now(timezone.utc)
    assert relocate_timestamps([(1, now), (2, now)], 1, 2, "before") == {}
