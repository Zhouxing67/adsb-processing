"""Isolated browser-regression backend; never reads or writes user graph data."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import uvicorn
from flight_builders import make_flight
from flight_database_fixture import create_flight_database
from pyproj import Proj
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from airport_workbench.flights.application import create_flight_app
from airport_workbench.graph.application import create_graph_app
from airport_workbench.graph.editor import EditorSession

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, required=True)
parser.add_argument("--flights", type=int, default=0)
args = parser.parse_args()
graph = nx.MultiGraph()
graph.add_node("1", pos=(116.59, 40.07))
graph.add_node("2", pos=(116.595, 40.07))
if args.flights:
    # The isolated edge has two degree-one ends. Arrivals terminate at node 2.
    graph.nodes["2"]["aeroway"] = "parking_position"
graph.add_edge(
    "1",
    "2",
    geometry=LineString([(116.59, 40.07), (116.595, 40.07)]),
    aeroway="parking_position",
    ref="A01",
    name="Stand A",
)
flights = [
    make_flight(
        f"F{i:02}",
        [(116.59, 40.07), (116.592, 40.07), (116.595, 40.07)],
        start_time=datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        step_seconds=60,
        actual_arr=datetime(2024, 1, 1, 0, 2, 0, tzinfo=timezone.utc),
        stand="A01" if i == 0 else ("D02" if i == 1 else None),
    )
    for i in range(args.flights)
]
database = create_flight_database(
    flights,
    ["arrival" if i % 2 == 0 else "departure" for i in range(args.flights)],
)
airport_graph = AirportGraph(graph, Proj("EPSG:32650"))
try:
    app = (
        create_flight_app(
            airport_graph, Path("outputs/browser-regression/unused.json"), flight_database=database
        )
        if args.flights
        else create_graph_app(
            EditorSession(airport_graph), Path("outputs/browser-regression/unused.json")
        )
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port)
finally:
    database.close()
