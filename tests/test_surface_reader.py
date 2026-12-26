from reference_builders import seeded_references
from sqlalchemy import text

from airport_surface import graph_id
from flight.surface_reader import read_surface


def test_surface_relationships_require_current_evidence(flight_database_factory):
    graph, db = seeded_references(flight_database_factory, "abc", peer=True)
    identity = graph_id(graph)

    def details(key, movement="arrival"):
        return read_surface(db, identity, movement, key, paths=True)["relations"]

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
            UPDATE flight_enrichments e SET track_role=CASE WHEN f.flight_id='b'
                THEN 'primary' ELSE 'secondary' END,shared_with_flight_pk=p.flight_pk,
                unpaired_reason='shared'
            FROM flights f CROSS JOIN flights p WHERE f.flight_pk=e.flight_pk
              AND f.flight_id IN ('b','c') AND p.flight_id IN ('b','c') AND f.flight_pk<>p.flight_pk
        """)
        )
    assert read_surface(db, identity, "arrival", "a", paths=False)["relations"] is None
    assert read_surface(db, "other", "arrival", "a", paths=True)["relations"] is None
    arrival = details("a")
    departure = details("peer", "departure")
    assert arrival["paired_flight"] and departure["paired_flight"]
    assert arrival["tow_status"] == "suspected_tow"
    assert departure["tow_confidence"] == "medium" and departure["dwell_min"] == 75
    assert details("b")["track_role"] == "primary"
    assert details("c")["shared_flight"] and details("c")["paired_flight"] is None
    with db.session(write=True) as session:
        session.execute(
            text("""
            UPDATE flights SET updated_at=updated_at+interval '1 hour'
            WHERE flight_id IN ('peer','c')
        """)
        )
    assert details("a") is None and details("b") is None
