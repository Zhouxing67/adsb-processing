from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from adsb_processing.flight.turnaround import Event, TurnaroundConfig
from adsb_processing.flight.turnaround.shared import classify_tracks

TIME = datetime(2024, 1, 1, tzinfo=UTC)
CONFIG = TurnaroundConfig()


def event(pk, minutes):
    return Event(
        pk, "ABC", "arrival", TIME, None, runway_end_time=TIME + timedelta(minutes=minutes)
    )


def test_component_requires_direct_owner_and_is_order_independent():
    events = {1: event(1, -10), 2: event(2, 30), 3: event(3, 40)}
    chain = [(1, 2, 5), (2, 3, 8)]
    assert {r.role for r in classify_tracks(events, chain, CONFIG).values()} == {"unresolved"}
    links = chain + [(1, 3, 5)]
    roles = classify_tracks(events, links, CONFIG)
    assert roles == classify_tracks(events, reversed(links), CONFIG)
    assert roles[1].role == "primary" and roles[1].peer == 2
    assert all(roles[k].role == "secondary" and roles[k].peer == 1 for k in (2, 3))


@pytest.mark.parametrize(
    "other",
    [
        event(2, 5),
        event(2, 29),
        replace(event(2, 40), registration="other"),
        replace(event(2, 40), protected=True),
        replace(event(2, 40), time=None),
        replace(event(2, 40), runway_end_time=None),
    ],
)
def test_uncertain_ownership_is_not_resolved_by_point_count(other):
    roles = classify_tracks({1: event(1, 0), 2: other}, [(1, 2, 500)], CONFIG)
    assert roles[1].role == roles[2].role == "unresolved"
