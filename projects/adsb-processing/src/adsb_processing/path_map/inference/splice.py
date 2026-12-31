"""Join admitted directed stand arms to shared Stems at their original junction."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import pairwise

from adsb_processing.airport_surface import DirectedEdgeId
from adsb_processing.path_map.path import Path
from adsb_processing.path_map.quality.recovery import assess_path_od

from .geometry import Candidate

type Turn = tuple[str, DirectedEdgeId, DirectedEdgeId]
type Key = tuple[str, str, str]
type Arm = tuple[DirectedEdgeId, ...]


class Splices:
    def __init__(self, references: Iterable[tuple[Key, Candidate]]):
        self.stems: dict[Key, dict[str, Path]] = defaultdict(dict)
        self.sources: dict[tuple[str, str], list[Candidate]] = defaultdict(list)
        self.turns: Counter[Turn] = Counter()
        self.links: dict[tuple[str, str, Arm], set[str]] = defaultdict(set)
        for (movement, stand, runway), c in references:
            path = c.path
            if path is None:
                continue
            self.sources[movement, stand].append(c)
            for a, b in pairwise(path.edge_ids):
                self.turns[movement, a, b] += c.count
            n = c.shared_edges
            if not n:
                continue
            arrival = movement == "arrival"
            stem = path.subpath(stop=n) if arrival else path.subpath(start=-n)
            node = stem[-1].to_ if arrival else stem[0].from_
            self.stems[movement, runway, node][c.stem_id] = stem
            if c.link_id:
                arm = path.edge_ids[n:] if arrival else path.edge_ids[:-n]
                self.links[movement, stand, arm].add(c.link_id)

    def candidates(self, key: Key) -> list[Candidate]:
        movement, stand, runway = key
        direction = "arrival" if movement == "arrival" else "departure"
        arrival = direction == "arrival"
        seen: set[tuple[str, Arm]] = set()
        result = []
        for source in sorted(self.sources.get((movement, stand), ()), key=lambda c: c.route_id):
            path = source.path
            assert path is not None
            for i, node in enumerate(path.nodes[1:-1], 1):
                for stem_id, stem in self.stems.get((movement, runway, node), {}).items():
                    arm = path.edge_ids[i:] if arrival else path.edge_ids[:i]
                    if (stem_id, arm) in seen or len(stem) < 4 * len(arm):
                        continue
                    seen.add((stem_id, arm))
                    a, b = (stem[-1].id, arm[0]) if arrival else (arm[-1], stem[0].id)
                    support = self.turns[movement, a, b]
                    if not support:
                        continue
                    graph = stem.airport_graph
                    router = graph.routing_graph(direction)
                    if not router.has_edge(a) or b not in router.successors(a):
                        continue
                    edges = stem.edge_ids + arm if arrival else arm + stem.edge_ids
                    joined = Path(graph, edges)
                    if len(set(joined.nodes)) != len(edges) + 1:
                        continue
                    blockers: list[str] = []
                    assess_path_od(
                        joined.od,
                        movement=direction,
                        expected_stand=stand,
                        expected_runway=runway,
                        blockers=blockers,
                        warnings=[],
                    )
                    if blockers:
                        continue
                    ids = self.links.get((movement, stand, arm), set())
                    link = next(iter(ids)) if len(ids) == 1 else None
                    # route_id identifies the source arm only, never an inferred Exact.
                    result.append(
                        Candidate.from_path(stem_id, source.route_id, link, support, joined)
                    )
        return result
