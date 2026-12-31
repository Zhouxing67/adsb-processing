from collections import Counter
from datetime import timedelta

import pytest
from flight_builders import DEFAULT_START_UTC, make_flight
from reference_builders import reference_graph
from sqlalchemy import text

from adsb_processing.airport_surface import graph_id
from adsb_processing.flight.recovery.store import Approval
from adsb_processing.flight.turnaround.stops import StopConfig
from adsb_processing.flight.turnaround.store import stand_reviews
from adsb_processing.path_map import Matcher, MatchOutcome
from adsb_processing.path_map.models import MatchDiagnostics
from adsb_processing.surface_enrichment.recovery.apply import apply_review
from adsb_processing.surface_enrichment.recovery.assessment import record_quality
from adsb_processing.surface_enrichment.recovery.rehearsal import rehearse_recovery
from adsb_processing.surface_enrichment.turnaround.batch import save_screening
from adsb_processing.surface_enrichment.turnaround.preview import preview_turnarounds


@pytest.mark.parametrize("direction,blocked", [("18R", False), ("36L", True)])
def test_replacement_and_rollback(flight_database_factory, monkeypatch, direction, blocked):
    airport, coords, path = reference_graph()
    matcher = Matcher(airport)
    identity = graph_id(airport)
    arrival = make_flight(
        "a",
        coords + coords[-1:],
        movement="arrival",
        runway=direction,
        dst_name="test",
        a_num="ABC",
        actual_arr=DEFAULT_START_UTC,
        observation_metadata=[{"groundspeed": v} for v in [20] * 10 + [0, 0]],
    )
    later = DEFAULT_START_UTC + timedelta(hours=1)
    departure = make_flight(
        "d",
        coords[::-1],
        movement="departure",
        stand="S1",
        org_name="test",
        a_num="ABC",
        start_time=later,
        actual_dep=later,
    )
    db = flight_database_factory([arrival, departure]).postgres
    with db.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO flight_match_results(graph_id,movement,flight_id,status,failure_type)
            VALUES (:graph,'arrival','a','failed','missing_od')
        """),
            {"graph": identity},
        )
    preview = preview_turnarounds(db, airport, "test", stop_config=StopConfig())
    save_screening(db, airport, preview)
    (review,) = stand_reviews(db, airport="test", graph_id=identity).values()

    def rematch(matcher, batch):
        assert [item.stand for _, item in batch] == [None, "S1"]
        yield MatchOutcome("a", 12, 0, failure_type="missing_od")
        yield MatchOutcome.succeeded(
            "a",
            path,
            observation_count=12,
            elapsed_seconds=0,
            stand_ref="S1",
            runway_ref=direction,
            diagnostics=MatchDiagnostics(phase1_result="incomplete_od", stage="od_bounded"),
        )

    monkeypatch.setattr(
        "adsb_processing.surface_enrichment.recovery.rehearsal.match_batch", rematch
    )
    result = rehearse_recovery(db, matcher, review)
    counts: Counter[str] = Counter()
    record_quality(counts, result)
    assert counts["blocked" if blocked else "constraint_only_warning"] == 1
    assert counts["block_runway_direction_conflict"] == int(blocked)
    assert stand_reviews(db, airport="test", graph_id=identity) == {review.arrival_pk: review}
    with db.session() as session:
        assert session.scalar(text("SELECT status FROM flight_match_results")) == "failed"
        assert session.scalar(text("SELECT count(*) FROM flight_turnarounds")) == 1
    monkeypatch.setattr("adsb_processing.surface_enrichment.recovery.apply.match_batch", rematch)
    request = Approval(review.arrival_pk, "stand", "S1", review.arrival_updated, identity, "test")
    assert apply_review(db, matcher, request) == result
    if blocked:
        with pytest.raises(ValueError, match="quality review"):
            apply_review(db, matcher, request, write=True)
    else:
        apply_review(db, matcher, request, write=True)
        with pytest.raises(ValueError, match="stale"):
            apply_review(db, matcher, request, write=True)
    with db.session() as session:
        assert session.scalar(text("SELECT status FROM flight_match_results")) == (
            "failed" if blocked else "success"
        )
        assert session.scalar(text("SELECT stand FROM flights WHERE movement='arrival'")) == (
            None if blocked else "S1"
        )
        assert session.scalar(text("SELECT count(*) FROM flight_turnarounds")) == int(blocked)
