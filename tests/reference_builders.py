import networkx as nx
from flight_builders import DEFAULT_START_UTC as T
from flight_builders import make_flight
from pyproj import Proj, Transformer
from shapely.geometry import LineString
from sqlalchemy import text

from adsb_processing.airport_surface import AirportGraph, graph_id
from adsb_processing.path_map.path import DirectedEdge, Path
from adsb_processing.route_library.models import serialize_edges


def reference_graph():
    projection = Proj("EPSG:32650")
    inverse = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)
    coords = [inverse.transform(450000 + 100 * i, 4428000) for i in range(11)]
    graph = nx.MultiGraph()
    for i, pos in enumerate(
        [inverse.transform(450000, 4430000), coords[0], coords[5], coords[-1]], 1
    ):
        graph.add_node(str(i), pos=pos)
    for a, b, kind, ref in [
        ("1", "2", "runway", "18R/36L"),
        ("2", "3", "taxiway", "T"),
        ("3", "4", "parking_position", "S1"),
    ]:
        graph.add_edge(
            a,
            b,
            aeroway=kind,
            ref=ref,
            geometry=LineString([graph.nodes[a]["pos"], graph.nodes[b]["pos"]]),
        )
    airport = AirportGraph(graph, projection)
    path = Path(airport, [DirectedEdge("2", "3", 0), DirectedEdge("3", "4", 0)])
    return airport, coords, path


def seeded_references(flight_database_factory, ids=("a", "b", "c", "d"), *, peer=False):
    graph, coords, path = reference_graph()
    flights = [
        make_flight(i, coords, movement="arrival", stand="S1", runway="18R", dst_name="test")
        for i in ids
    ]
    if peer:
        flights.append(
            make_flight(
                "peer",
                coords[::-1],
                movement="departure",
                stand="S1",
                runway="18R",
                org_name="test",
            )
        )
    db = flight_database_factory(flights).postgres
    params = dict(g=graph_id(graph), edges=serialize_edges(path.edges), t=T)
    with db.session(write=True) as s:
        for sql in [
            """INSERT INTO route_library(route_id,graph_id,movement,stand_ref,runway_ref,
            runway_interface_node,edges_json,edge_count,total_length_m,support_count,anomaly_status)
            VALUES ('route',:g,'arrival','S1','18R','2',:edges,2,1000,
                    (SELECT count(*) FROM flights WHERE movement='arrival'),'passed')""",
            """INSERT INTO flight_match_results(graph_id,movement,flight_id,status,stand_ref,
            runway_ref,route_id,coverage_ratio,max_gap_m,diagnostics)
            SELECT :g,movement,flight_id,'success',stand,runway,'route',1,0,
            jsonb_build_object('stage',case flight_id when 'c' then 'inferred'
             when 'd' then 'od_bounded' else 'trajectory' end) FROM flights
            WHERE movement='arrival'""",
            """INSERT INTO flight_surface_profiles(flight_pk,airport,movement,
            screening_graph_id,screening_updated_at,track_role,screening_evidence,
            screening_computed_at,timing_graph_id,timing_updated_at,
            aldt,runway_exit,aibt,block_source_tier,sample_tier,uses_post_hoc_track,
            uses_paired_turnaround,timing_evidence,timing_computed_at)
            SELECT flight_pk,'test',movement,:g,updated_at,'single','{}',now(),
            CASE WHEN movement='arrival' THEN :g END,
            CASE WHEN movement='arrival' THEN updated_at END,
            CASE WHEN movement='arrival' THEN :t - interval '60 seconds' END,
            CASE WHEN movement='arrival' THEN :t END,
            CASE WHEN movement='arrival' THEN :t + interval '100 seconds' END,
            CASE WHEN movement='arrival' THEN
              (CASE flight_id WHEN 'b' THEN 'model_estimated' ELSE 'track_observed' END) END,
            CASE WHEN movement='arrival' THEN 'estimated' END,
            CASE WHEN movement='arrival' THEN false END,
            CASE WHEN movement='arrival' THEN false END,
            CASE WHEN movement='arrival' THEN
              '{"runway_exit":{"source":"track_observed","method":"crossing"},
                "aibt":{"method":"transition"}}'::jsonb ELSE '{}'::jsonb END,
            CASE WHEN movement='arrival' THEN now() END
            FROM flights""",
        ]:
            s.execute(text(sql), params)

    return graph, db
