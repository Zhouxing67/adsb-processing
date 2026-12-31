# `path_map`

The package matches validated ADS-B observations to directed edge sequences on an
airport graph using edge-anchored Dual-Graph DTW. The
[algorithm guide](../../../../../docs/algorithm/path_map.md) explains the dual-graph turn constraints,
scoring model, and two-phase workflow. The
[matching quickstart guide](../../../../../docs/guides/quickstart_matching.md) covers commands,
TOML settings, and report files.

## Python entry points

`Matcher` selects the arrival or departure router per flight. Use
`matcher.router_for(movement)` to inspect the same graph. Set
`MatchConfig(routing_mode="legacy")` for explicit baseline runs. Dual mode
never retries failed flights on the legacy network.

For one flight, `matcher.evaluate(flight)` returns a `MatchEvaluation` with the
path, diagnostics and optional coverage. Coverage uses the full input track,
including observations skipped during decoding. Use `match_with_diagnostics()`
or `map_flight()` to skip coverage. Batch callers use `evaluate()` and retain
only the coverage ratio and maximum gap in `MatchOutcome`.

`match_batch()` (single-process streaming) and `ParallelBatchMatcher` (multiprocess worker pool with bounded in-flight chunks)
are the shared matching interfaces used by the batch runner and the flight
workbench. Both yield one `MatchOutcome` at a time so callers can write reports
or update task progress without holding the whole batch in memory.

From the repository root, with [local settings](../../../../../config.example.toml) in place:

```python
from adsb_processing.airport_surface import load_graph
from adsb_cli.settings import load_settings
from adsb_processing.flight import open_flight_database
from adsb_processing.path_map import BatchStats, Matcher, match_batch

settings = load_settings()
database = open_flight_database(settings.database, read_only=True)
matcher = Matcher(load_graph(settings.graph_path), settings.matching)
inputs = ((flight.flight_id, flight) for flight in database.observations.iterate("arrival", limit=10))

stats = BatchStats()
for outcome in match_batch(matcher, inputs):
    stats.add(outcome.status, outcome.failure_type, outcome.elapsed_seconds)
    print(outcome.key, outcome.status, outcome.reason)
print(stats.summary())
```

A work item carries a caller-supplied key and either a loaded `Flight` or a
callable that loads it lazily (in `match_batch`). Expected matching errors
(`MapMatchingError`) are recorded in `MatchOutcome`. Workbench supplies lazy
loaders and sets `capture_system_errors=True` to keep task progress accurate,
while the batch runner propagates unexpected exceptions.

For a single flight, call `matcher.map_flight(flight)`. The flight must provide
its movement direction (`departure` or `arrival`). The matcher first runs
turn-constrained pure-trajectory decoding (allowing at most one pushback reversal
near the stand for departures) and accepts the result immediately when its
trimmed endpoints connect a stand edge to a runway-interface taxiway edge
consistently with any reported `stand_ref`/`runway_ref`. When trajectory evidence
alone is insufficient or conflicts with reported labels, it falls back to
OD-bounded decoding (requiring `stand_ref`, and inferring the runway from the
runway-end observations if `runway_ref` is omitted).

## Surface OD for downstream callers

`from adsb_processing.path_map import get_od` exposes
`get_od(airport_graph, flight, movetype=None, *, config=MatchConfig())`.
For multiple flights on one graph, reuse `matcher.get_od(flight, movetype)`.
An explicit `arrival` or `departure` supplies a missing flight direction and must
agree with an existing direction. Both entry points raise `MapMatchingError` on
resolution failure. OD resolution does not run Viterbi or establish that a taxi
path exists.

The immutable `FlightOD` includes ordered `origin` and `destination` labels,
movement, stand and runway references, and a `runway_source` of `reported` or
`inferred`. For inference, `runway_hit_edge` identifies the observed runway edge.
The runway label keeps both ends of a physical runway such as `01/19`, or is
`None` for an unlabelled runway edge. A reported runway uses the supplied
designator.

## Module layout

| Module | Responsibility |
|---|---|
| `models.py` | `MatchConfig` defaults, `FlightOD`, `MapMatchingFailure`, and `MapMatchingError`. |
| `engine/candidates.py` | Shared projected geometries, grid index, and vectorized batch candidate recall. |
| `airport_surface/routing.py` | Directed dual line-graph, local tangent turn pruning, CSR Dijkstra distance cache, and lazy `route_tail` reconstruction. |
| `engine/viterbi.py` | Generic PEP 695 layered Viterbi DP engine (`StepScorer[S]` protocol and `viterbi[S]`). |
| `engine/edge_dtw.py` | Edge-anchored Dual-Graph DTW scoring, vectorized predecessor evaluation, and arrival/departure decoders. |
| `matcher.py` | `Matcher` two-phase orchestration, OD boundary resolution, and `get_od()`. |
| `engine/recovery.py` | Observation projection and metric point contracts; runway trimming lives on `Path`. |
| `path.py` | `DirectedEdge`, `Path` traversal/geometry/validation, and graph-versioned `PathRecord` serialization. |
| `batch.py` | Streaming `match_batch()`, multiprocess `ParallelBatchMatcher`, `MatchOutcome`, and `BatchStats`. |

PostgreSQL connection pooling is in [`db/connection.py`](../db/connection.py), and
flight queries live in [`flight/database.py`](../flight/database.py).
The batch runner owns files and console reports. The workbench owns task queues
and HTTP responses. Both share the same configuration model and summary fields.

Workbench routes are registered in [`airport_workbench/flights/application.py`](../../../../../src/airport_workbench/flights/application.py).
Add SQL-backed query methods to `FlightDatabase`; keep HTTP parameter handling
and responses in the route. Session-specific matching state is managed by
[`airport_workbench/flights/`](../../../../../src/airport_workbench/flights/).

### Reproducible matching

Equal scores keep the first state. Boundary edges use directed tuple order;
observation candidates use distance, then canonical edge ID, with the canonical
direction first. Stable index order also fixes neighbor order for equal-cost
route reconstruction. Workers do not carry ADS-B track samples. After runway
trimming, each path looks up its arrival or departure direction from the actual
taxiway edge and interface node. The graph precomputes these directions from
the taxiway tangent and the position along the physical runway. A flight can
report only a single designator. If it is missing, the match result may retain
a physical pair such as `01/19` for the route library. Only a uniquely decoded
first-pass direction is eligible for flight runway backfill.

### Airport routing

Use `airport_graph.routing_graph()` for standalone routing. The matcher shares one
ordered projection from `AirportGraph.projected_edges()` with its candidate index
and lazy router. Create a new matcher after editing the physical graph. Both
movements still use the same bidirectional topology. The old `engine/router.py`
constructor delegates to the airport router for compatibility.
