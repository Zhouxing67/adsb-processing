from reference_builders import seeded_references
from sqlalchemy import text

from adsb_processing.airport_surface import graph_id
from adsb_processing.flight.catalogue import FlightCatalogueRepository, FlightQuery
from adsb_processing.flight.surface_reader import read_stand_candidate, read_surface


def test_surface_relationships_require_current_evidence(flight_database_factory):
    graph, db = seeded_references(flight_database_factory, "abc", peer=True)
    identity = graph_id(graph)

    def details(key, movement="arrival"):
        return read_surface(db, identity, movement, key)["relations"]

    with db.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO flight_turnarounds(arrival_flight_pk,departure_flight_pk,
                event_gap_min,dwell_min,tow_status,tow_confidence,reason)
            SELECT a.flight_pk,d.flight_pk,100,75,'suspected_tow','medium','test'
            FROM flights a CROSS JOIN flights d WHERE a.flight_id='a' AND d.flight_id='peer'
        """)
        )
        session.execute(
            text("""
            UPDATE flight_surface_profiles e SET track_role=CASE WHEN f.flight_id='b'
                THEN 'primary' ELSE 'secondary' END,shared_with_flight_pk=p.flight_pk,
                unpaired_reason='shared'
            FROM flights f CROSS JOIN flights p WHERE f.flight_pk=e.flight_pk
              AND f.flight_id IN ('b','c') AND p.flight_id IN ('b','c') AND f.flight_pk<>p.flight_pk
        """)
        )
        session.execute(
            text("""
            UPDATE flight_surface_profiles e
            SET stand_candidate='101', stand_source='paired_turnaround'
            FROM flights f WHERE f.flight_pk=e.flight_pk AND f.flight_id='a'
        """)
        )
    assert read_surface(db, "other", "arrival", "a")["relations"] is None
    arrival = details("a")
    departure = details("peer", "departure")
    assert arrival["paired_flight"] and departure["paired_flight"]
    assert arrival["paired_flight_key"] == "departure:peer"
    assert departure["paired_flight_key"] == "arrival:a"
    assert arrival["event_gap_min"] == 100
    assert arrival["stand_candidate"] == "101"
    assert arrival["stand_source"] == "paired_turnaround"
    assert arrival["tow_status"] == "suspected_tow"
    assert departure["tow_confidence"] == "medium" and departure["dwell_min"] == 75
    assert details("b")["track_role"] == "primary"
    assert details("b")["shared_flight_key"] == "arrival:c"
    assert details("c")["shared_flight"] and details("c")["paired_flight"] is None
    assert details("c")["shared_flight_key"] == "arrival:b"

    candidate = read_stand_candidate(db, identity, "arrival", "a", {"101"})
    assert candidate is not None
    assert candidate["stand"] == "101"
    assert candidate["source"] == "paired_turnaround"
    assert candidate["dwell_min"] == 75
    assert read_stand_candidate(db, identity, "arrival", "a", {"999"}) is None

    with db.session(write=True) as session:
        session.execute(
            text("""
            UPDATE flights SET updated_at=updated_at+interval '1 hour'
            WHERE flight_id IN ('peer','c')
        """)
        )
    assert details("a") is None and details("b") is None
    assert read_stand_candidate(db, identity, "arrival", "a", {"101"}) is None


def test_catalogue_surface_filters_respect_freshness(flight_database_factory):
    graph, db = seeded_references(flight_database_factory, "abc", peer=True)
    identity = graph_id(graph)

    with db.session(write=True) as session:
        session.execute(
            text("""
            INSERT INTO flight_turnarounds(arrival_flight_pk,departure_flight_pk,
                event_gap_min,dwell_min,tow_status,tow_confidence,reason)
            SELECT a.flight_pk,d.flight_pk,80,60,'suspected_tow','high','test'
            FROM flights a CROSS JOIN flights d WHERE a.flight_id='a' AND d.flight_id='peer'
        """)
        )
        session.execute(
            text("""
            UPDATE flight_surface_profiles e
            SET sample_tier='turnaround_check',
                stand_candidate='101',
                stand_source='paired_turnaround'
            FROM flights f WHERE f.flight_pk=e.flight_pk AND f.flight_id='a'
        """)
        )
        session.execute(
            text("""
            UPDATE flight_surface_profiles e
            SET unpaired_reason='no_counterpart'
            FROM flights f WHERE f.flight_pk=e.flight_pk AND f.flight_id='b'
        """)
        )

    catalogue = FlightCatalogueRepository(db)

    def keys(**kwargs):
        return catalogue.query_flight_keys(FlightQuery(route_graph_id=identity, **kwargs))

    assert keys(sample_tier="turnaround_check") == ["arrival:a"]
    assert keys(stand_candidate_only=True) == ["arrival:a"]
    assert set(keys(turnaround_status="suspected_tow")) == {"arrival:a", "departure:peer"}
    assert keys(turnaround_status="unpaired") == ["arrival:b"]
    assert keys(released_inference_only=True) == []

    # Invalidating peer hides turnaround filter match just like read_surface().
    with db.session(write=True) as session:
        session.execute(
            text(
                "UPDATE flights SET updated_at=updated_at+interval '1 hour' "
                "WHERE flight_id='peer'"
            )
        )
    assert keys(turnaround_status="suspected_tow") == []
