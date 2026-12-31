"""Logical-point rk allocation preserves grouping, midpoint O(1) moves, and gap rebalancing."""

from __future__ import annotations

import pytest

from adsb_processing.flight.observations import RK_STEP, relocate_rk


@pytest.mark.parametrize(
    "rks",
    [
        [0, 1024, 2048, 3072],
        [0, 1, 2, 3],
        [-2048, -1024, 0, 1024],
    ],
)
@pytest.mark.parametrize(
    "moved,anchor,placement",
    [
        (3, 1, "before"),
        (1, 4, "after"),
        (4, 2, "before"),
        (1, 3, "after"),
    ],
)
def test_relocate_rk_preserves_other_relative_order(rks, moved, anchor, placement):
    points = [(i + 1, rks[i], 116.5 + i * 0.001, 40.07) for i in range(len(rks))]
    changes = relocate_rk(points, moved, anchor, placement)
    updated = {obs_id: rk for obs_id, rk, _, _ in points} | changes
    actual = sorted(updated, key=lambda obs_id: (updated[obs_id], obs_id))
    expected = [obs_id for obs_id, _, _, _ in points if obs_id != moved]
    expected.insert(expected.index(anchor) + int(placement == "after"), moved)
    assert actual == expected
    assert [i for i in actual if i != moved] == [i for i, _, _, _ in points if i != moved]


def test_relocate_rk_updates_only_moved_group_when_gap_exists():
    # Group A (ids 1,2) at rk=0, Group B (id 3) at rk=1024, Group C (ids 4,5) at rk=2048
    points = [
        (1, 0, 116.50, 40.07),
        (2, 0, 116.50, 40.07),
        (3, 1024, 116.51, 40.07),
        (4, 2048, 116.52, 40.07),
        (5, 2048, 116.52, 40.07),
    ]
    # Move Group C to the front -> only ids 4 and 5 change to -RK_STEP
    assert relocate_rk(points, 4, 1, "before") == {4: -RK_STEP, 5: -RK_STEP}
    # Move Group C between A (0) and B (1024) -> midpoint 512, only ids 4 and 5 change
    assert relocate_rk(points, 5, 3, "before") == {4: 512, 5: 512}
    # Move Group A to the end -> 2048 + RK_STEP, only ids 1 and 2 change
    assert relocate_rk(points, 2, 4, "after") == {1: 2048 + RK_STEP, 2: 2048 + RK_STEP}


def test_relocate_rk_rebalances_when_neighbor_gap_exhausted():
    points = [
        (1, 0, 116.50, 40.07),
        (2, 1, 116.51, 40.07),
        (3, 2, 116.52, 40.07),
    ]
    changes = relocate_rk(points, 3, 2, "before")
    updated = {obs_id: rk for obs_id, rk, _, _ in points} | changes
    assert updated == {1: 0, 3: RK_STEP, 2: 2 * RK_STEP}


def test_relocate_rk_noop_for_same_group_or_unchanged_position():
    points = [
        (1, 0, 116.50, 40.07),
        (2, 0, 116.50, 40.07),
        (3, 1024, 116.51, 40.07),
    ]
    assert relocate_rk(points, 1, 2, "after") == {}
    assert relocate_rk(points, 1, 3, "before") == {}
    assert relocate_rk(points, 3, 2, "after") == {}


def test_relocate_rk_rejects_self_or_missing_ids():
    points = [(1, 0, 116.50, 40.07), (2, 1024, 116.51, 40.07)]
    with pytest.raises(ValueError):
        relocate_rk(points, 1, 1, "before")
    with pytest.raises(KeyError):
        relocate_rk(points, 99, 2, "before")
    with pytest.raises(KeyError):
        relocate_rk(points, 1, 99, "before")
