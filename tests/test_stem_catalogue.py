from reference_builders import seeded_references

from adsb_processing.airport_surface import graph_id
from adsb_processing.flight.catalogue import FlightCatalogueRepository, FlightQuery
from adsb_processing.route_library.repository import RouteLibraryRepository
from adsb_processing.route_library.surface import stem_catalogue
from adsb_processing.surface_enrichment.reference.build import build_references
from airport_workbench.routes.schemas import StemCatalogue


def test_stems_only_include_current_admitted_routes_and_flights(flight_database_factory):
    graph, db = seeded_references(flight_database_factory, "abcefg")
    identity = graph_id(graph)
    catalogue = FlightCatalogueRepository(db)

    def read():
        return StemCatalogue.model_validate(stem_catalogue(db, graph, identity))

    assert not read().available
    build_references(db, graph, "test", write=True)
    result = read()
    assert result.available and not result.stale and result.graph_id == identity
    (stem,) = result.items
    (route,) = stem.routes
    assert route.route_id == "route" and route.link_id is None
    assert stem.total_length_m > 0 and len(stem.edges) >= 1
    assert stem.reference_count == route.reference_count > 0
    criteria = FlightQuery(stem_id=stem.stem_id, route_graph_id=identity)
    keys = catalogue.query_flight_keys(criteria)
    assert len(keys) == stem.reference_count and "arrival:c" not in keys
    rows, count, _ = catalogue.query_catalogue_page(criteria, result_graph_id=identity, limit=1)
    assert len(rows) == 1 and count == len(keys)
    assert not catalogue.query_flight_keys(FlightQuery(stem_id=stem.stem_id, route_graph_id="old"))

    RouteLibraryRepository(db).update_status("route", "rejected")
    stale_result = read()
    assert stale_result.available and stale_result.stale and stale_result.items
    build_references(db, graph, "test", write=True)
    rebuilt = read()
    assert rebuilt.available and not rebuilt.stale and not rebuilt.items
    assert not catalogue.query_flight_keys(criteria)
