from __future__ import annotations

import random
from collections.abc import Sequence
from decimal import localcontext
from typing import Any, Literal, cast

import networkx as nx
import pytest
from pyproj import Proj, Transformer
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph, DirectedEdge, EdgeId, NodeId
from adsb_processing.path_map.decomposition import (
    DecompositionConfig,
    DecompositionInput,
    RouteParts,
    decompose_routes,
)
from adsb_processing.path_map.path import Path

type PartSignature = tuple[
    str,
    tuple[DirectedEdge, ...],
    tuple[DirectedEdge, ...] | None,
    NodeId | None,
]


class _GraphBuilder:
    """Map readable symbolic names to canonical decimal NodeIds and build AirportGraph."""

    def __init__(self) -> None:
        self._node_ids: dict[str, NodeId] = {}
        self._edges: list[EdgeId] = []

    def node(self, label: str) -> NodeId:
        node_id = self._node_ids.get(label)
        if node_id is None:
            node_id = str(len(self._node_ids) + 1)
            self._node_ids[label] = node_id
        return node_id

    def add_chain(
        self,
        labels: Sequence[str],
        *,
        key_overrides: dict[int, int] | None = None,
    ) -> tuple[EdgeId, ...]:
        overrides = key_overrides or {}
        ids = [self.node(label) for label in labels]
        edge_ids = tuple((ids[i], ids[i + 1], overrides.get(i, 0)) for i in range(len(ids) - 1))
        self._edges.extend(edge_ids)
        return edge_ids

    def directed_edges(
        self,
        labels: Sequence[str],
        *,
        key_overrides: dict[int, int] | None = None,
    ) -> tuple[DirectedEdge, ...]:
        overrides = key_overrides or {}
        ids = [self.node(label) for label in labels]
        return tuple(
            DirectedEdge(ids[i], ids[i + 1], overrides.get(i, 0)) for i in range(len(ids) - 1)
        )

    def build(self) -> AirportGraph:
        projection = Proj("EPSG:32650")
        to_wgs84 = Transformer.from_proj(projection, "EPSG:4326", always_xy=True)

        graph = nx.MultiGraph()
        for idx, node_id in enumerate(self._node_ids.values()):
            pos = to_wgs84.transform(450_000.0 + idx * 10.0, 4_428_000.0)
            graph.add_node(node_id, pos=pos)

        for u, v, key in self._edges:
            if not graph.has_edge(u, v, key):
                graph.add_edge(
                    u,
                    v,
                    key=key,
                    aeroway="taxiway",
                    geometry=LineString([graph.nodes[u]["pos"], graph.nodes[v]["pos"]]),
                )

        return AirportGraph(graph, projection)


def _parts_signature(parts: Sequence[RouteParts]) -> tuple[PartSignature, ...]:
    return tuple(
        (
            part.route_id,
            part.stem.edges,
            part.link.edges if part.link is not None else None,
            part.junction_node,
        )
        for part in parts
    )


def _assert_invariants(
    inputs: Sequence[DecompositionInput],
    results: tuple[RouteParts, ...],
    *,
    config: DecompositionConfig = DecompositionConfig(),
) -> dict[str, RouteParts]:
    """Verify exact bijection, ordering, lossless edge concatenation, and reverse determinism."""
    assert len(results) == len(inputs)
    route_ids = [part.route_id for part in results]
    assert route_ids == sorted(route_ids)
    assert set(route_ids) == {item.route_id for item in inputs}

    by_id = {item.route_id: item for item in inputs}
    result_by_id: dict[str, RouteParts] = {}

    for part in results:
        exact_input = by_id[part.route_id]
        exact_path = exact_input.path
        assert part.stem.airport_graph is exact_path.airport_graph
        assert len(part.stem) > 0

        if part.link is None:
            assert part.stem.edges == exact_path.edges
            if part.junction_node is not None:
                expected_junction = (
                    part.stem.edges[-1].to_
                    if exact_input.movement == "arrival"
                    else part.stem.edges[0].from_
                )
                assert part.junction_node == expected_junction
        else:
            assert part.link.airport_graph is exact_path.airport_graph
            assert len(part.link) > 0
            assert part.junction_node is not None
            if exact_input.movement == "arrival":
                assert part.stem.edges + part.link.edges == exact_path.edges
                assert part.stem.nodes[-1] == part.link.nodes[0] == part.junction_node
            else:
                assert part.link.edges + part.stem.edges == exact_path.edges
                assert part.link.nodes[-1] == part.stem.nodes[0] == part.junction_node

        result_by_id[part.route_id] = part

    reversed_results = decompose_routes(list(reversed(inputs)), config=config)
    assert _parts_signature(reversed_results) == _parts_signature(results)
    return result_by_id


def test_empty_input_returns_empty_tuple():
    assert decompose_routes([]) == ()
    assert decompose_routes(()) == ()


def test_arrival_threshold_boundary():
    # R-A-B-C-J-X vs R-A-B-C-J-Y: 4/5 >= ceil(5 * 0.80) = 4
    builder = _GraphBuilder()
    e1 = builder.add_chain(["R", "A", "B", "C", "J", "X"])
    e2 = builder.add_chain(["R", "A", "B", "C", "J", "Y"])
    graph = builder.build()
    inputs = [
        DecompositionInput("r2", "arrival", "36L", "S2", Path(graph, e2), "A1"),
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph, e1), "A1"),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    expected_stem = builder.directed_edges(["R", "A", "B", "C", "J"])
    assert by_id["r1"].stem.edges == expected_stem
    assert by_id["r2"].stem.edges == expected_stem
    assert by_id["r1"].link is not None
    assert by_id["r2"].link is not None
    assert by_id["r1"].link.edges == builder.directed_edges(["J", "X"])
    assert by_id["r2"].link.edges == builder.directed_edges(["J", "Y"])
    assert by_id["r1"].junction_node == builder.node("J")
    assert by_id["r2"].junction_node == builder.node("J")


def test_legacy_mode_and_threshold_are_independent_of_decimal_context():
    builder = _GraphBuilder()
    edges = [builder.add_chain(["R", "A", "B", "C", "J", stand]) for stand in ("X", "Y")]
    graph = builder.build()
    inputs = [
        DecompositionInput(
            stand, "arrival", "36L", stand, Path(graph, chain, legacy_interfaces=True)
        )
        for stand, chain in zip(("X", "Y"), edges, strict=True)
    ]
    with localcontext() as ctx:
        ctx.prec = 1
        # 5 * 0.81 = 4.05 requires five edges even at low ambient precision.
        separate = decompose_routes(inputs, DecompositionConfig(ratio=0.81))
        assert all(part.link is None for part in separate)
    for part in decompose_routes(inputs):
        assert part.link is not None
        assert part.stem.to_record().legacy_interfaces
        assert part.link.to_record().legacy_interfaces


def test_departure_preserves_actual_edge_direction():
    # X-J-C-B-A-R vs Y-J-C-B-A-R: Stem J-C-B-A-R, Links X-J and Y-J
    builder = _GraphBuilder()
    e1 = builder.add_chain(["X", "J", "C", "B", "A", "R"])
    e2 = builder.add_chain(["Y", "J", "C", "B", "A", "R"])
    graph = builder.build()
    inputs = [
        DecompositionInput("d1", "departure", "36L", "S1", Path(graph, e1), "A1"),
        DecompositionInput("d2", "departure", "36L", "S2", Path(graph, e2), "A1"),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    expected_stem = builder.directed_edges(["J", "C", "B", "A", "R"])
    assert by_id["d1"].stem.edges == expected_stem
    assert by_id["d2"].stem.edges == expected_stem
    assert by_id["d1"].link is not None
    assert by_id["d2"].link is not None
    assert by_id["d1"].link.edges == builder.directed_edges(["X", "J"])
    assert by_id["d2"].link.edges == builder.directed_edges(["Y", "J"])
    assert by_id["d1"].junction_node == builder.node("J")
    assert by_id["d2"].junction_node == builder.node("J")


def test_ceiling_rounding_rejects_4_of_6():
    # R-A-B-C-J-P-X vs R-A-B-C-J-Q-Y: 4/6 < ceil(6 * 0.80) = 5 -> independent
    builder = _GraphBuilder()
    e1 = builder.add_chain(["R", "A", "B", "C", "J", "P", "X"])
    e2 = builder.add_chain(["R", "A", "B", "C", "J", "Q", "Y"])
    graph = builder.build()
    inputs = [
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph, e1), "A1"),
        DecompositionInput("r2", "arrival", "36L", "S2", Path(graph, e2), "A1"),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    assert by_id["r1"].link is None
    assert by_id["r2"].link is None
    assert by_id["r1"].junction_node is None
    assert by_id["r2"].junction_node is None


def test_decimal_rounding_avoids_float_over_ceil():
    # 100 * 0.14 == 14.000000000000002 in IEEE 754 float, where math.ceil gives 15.
    # Decimal ceiling must give 14, so sharing 14 of 100 edges must merge.
    shared = [f"N{i}" for i in range(15)]  # 14 edges: N0->N1 ... N13->N14
    tail_1 = [f"A{i}" for i in range(86)]  # +86 edges -> total 100
    tail_2 = [f"B{i}" for i in range(86)]  # +86 edges -> total 100
    builder = _GraphBuilder()
    e1 = builder.add_chain(shared + tail_1)
    e2 = builder.add_chain(shared + tail_2)
    graph = builder.build()
    inputs = [
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph, e1)),
        DecompositionInput("r2", "arrival", "36L", "S2", Path(graph, e2)),
    ]
    config = DecompositionConfig(ratio=0.14)

    results = decompose_routes(inputs, config=config)
    by_id = _assert_invariants(inputs, results, config=config)

    assert len(by_id["r1"].stem) == 14
    assert len(by_id["r2"].stem) == 14
    assert by_id["r1"].junction_node == builder.node("N14")
    assert by_id["r2"].junction_node == builder.node("N14")


def test_max_tail_edges_tightens_threshold():
    # Arrival threshold case (4/5), K=0 requires all 5 edges -> independent
    builder = _GraphBuilder()
    e1 = builder.add_chain(["R", "A", "B", "C", "J", "X"])
    e2 = builder.add_chain(["R", "A", "B", "C", "J", "Y"])
    graph = builder.build()
    inputs = [
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph, e1)),
        DecompositionInput("r2", "arrival", "36L", "S2", Path(graph, e2)),
    ]
    config_k0 = DecompositionConfig(ratio=0.80, max_tail_edges=0)

    results = decompose_routes(inputs, config=config_k0)
    by_id = _assert_invariants(inputs, results, config=config_k0)

    assert by_id["r1"].link is None
    assert by_id["r2"].link is None
    assert by_id["r1"].junction_node is None
    assert by_id["r2"].junction_node is None

    # K=1 allows 1 tail edge (max(4, 5 - 1) = 4) -> merges
    config_k1 = DecompositionConfig(ratio=0.80, max_tail_edges=1)
    results_k1 = decompose_routes(inputs, config=config_k1)
    by_id_k1 = _assert_invariants(inputs, results_k1, config=config_k1)
    assert by_id_k1["r1"].junction_node == builder.node("J")
    assert by_id_k1["r2"].junction_node == builder.node("J")


def test_parallel_edge_keys_prevent_false_merge():
    # Second route uses key=1 on C-J -> only 3 shared edges (< 4) -> independent
    builder = _GraphBuilder()
    e1 = builder.add_chain(["R", "A", "B", "C", "J", "X"])
    e2 = builder.add_chain(["R", "A", "B", "C", "J", "Y"], key_overrides={3: 1})
    graph = builder.build()
    inputs = [
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph, e1)),
        DecompositionInput("r2", "arrival", "36L", "S2", Path(graph, e2)),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    assert by_id["r1"].link is None
    assert by_id["r2"].link is None
    assert by_id["r1"].junction_node is None
    assert by_id["r2"].junction_node is None


def test_longest_common_prefix_exceeds_threshold():
    # 10 edges each, threshold 8, actual LCP 9 (ending at J)
    builder = _GraphBuilder()
    e1 = builder.add_chain(["R", "A", "B", "C", "D", "E", "F", "G", "H", "J", "X"])
    e2 = builder.add_chain(["R", "A", "B", "C", "D", "E", "F", "G", "H", "J", "Y"])
    graph = builder.build()
    inputs = [
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph, e1)),
        DecompositionInput("r2", "arrival", "36L", "S2", Path(graph, e2)),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    expected_stem = builder.directed_edges(["R", "A", "B", "C", "D", "E", "F", "G", "H", "J"])
    assert len(expected_stem) == 9
    assert by_id["r1"].stem.edges == expected_stem
    assert by_id["r2"].stem.edges == expected_stem
    assert by_id["r1"].link is not None
    assert by_id["r1"].link.edges == builder.directed_edges(["J", "X"])
    assert by_id["r2"].link is not None
    assert by_id["r2"].link.edges == builder.directed_edges(["J", "Y"])
    assert by_id["r1"].junction_node == builder.node("J")
    assert by_id["r2"].junction_node == builder.node("J")


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_full_prefix_member_keeps_junction_without_link(
    movement: Literal["arrival", "departure"],
):
    # Arrival: R-A-B-C-J (short) vs R-A-B-C-J-Y (long)
    # Departure: J-C-B-A-R (short) vs Y-J-C-B-A-R (long)
    short_nodes = ["R", "A", "B", "C", "J"] if movement == "arrival" else ["J", "C", "B", "A", "R"]
    long_nodes = (
        ["R", "A", "B", "C", "J", "Y"] if movement == "arrival" else ["Y", "J", "C", "B", "A", "R"]
    )
    builder = _GraphBuilder()
    e_short = builder.add_chain(short_nodes)
    e_long = builder.add_chain(long_nodes)
    graph = builder.build()
    inputs = [
        DecompositionInput("short", movement, "36L", "S1", Path(graph, e_short)),
        DecompositionInput("long", movement, "36L", "S2", Path(graph, e_long)),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    expected_stem = builder.directed_edges(short_nodes)
    expected_link = (
        builder.directed_edges(["J", "Y"])
        if movement == "arrival"
        else builder.directed_edges(["Y", "J"])
    )
    assert by_id["short"].stem.edges == expected_stem
    assert by_id["short"].link is None
    assert by_id["short"].junction_node == builder.node("J")
    assert by_id["long"].stem.edges == expected_stem
    assert by_id["long"].link is not None and by_id["long"].link.edges == expected_link
    assert by_id["long"].junction_node == builder.node("J")


def test_single_stand_seed_reentry():
    # Same stand S1: R-A-B-C-D-E-X (len 6), R-A-B-C-D-E (len 5)
    # Another stand S2: R-A-B-C-D-Y (len 5)
    # First seed (len 6, threshold 5) matches only S1 -> remove only longest seed.
    # Remaining two (len 5, threshold 4) merge on Stem R-A-B-C-D with junction D.
    n_long = ["R", "A", "B", "C", "D", "E", "X"]
    n_mid = ["R", "A", "B", "C", "D", "E"]
    n_other = ["R", "A", "B", "C", "D", "Y"]
    builder = _GraphBuilder()
    e_long = builder.add_chain(n_long)
    e_mid = builder.add_chain(n_mid)
    e_other = builder.add_chain(n_other)
    graph = builder.build()
    inputs = [
        DecompositionInput("r_long", "arrival", "36L", "S1", Path(graph, e_long)),
        DecompositionInput("r_mid", "arrival", "36L", "S1", Path(graph, e_mid)),
        DecompositionInput("r_other", "arrival", "36L", "S2", Path(graph, e_other)),
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    assert by_id["r_long"].stem.edges == builder.directed_edges(n_long)
    assert by_id["r_long"].link is None
    assert by_id["r_long"].junction_node is None

    expected_stem = builder.directed_edges(["R", "A", "B", "C", "D"])
    assert by_id["r_mid"].stem.edges == expected_stem
    assert by_id["r_mid"].link is not None
    assert by_id["r_mid"].link.edges == builder.directed_edges(["D", "E"])
    assert by_id["r_mid"].junction_node == builder.node("D")

    assert by_id["r_other"].stem.edges == expected_stem
    assert by_id["r_other"].link is not None
    assert by_id["r_other"].link.edges == builder.directed_edges(["D", "Y"])
    assert by_id["r_other"].junction_node == builder.node("D")


def test_group_isolation_by_runway_apron_and_default_apron():
    builder = _GraphBuilder()
    e1 = builder.add_chain(["R", "A", "B", "C", "J", "X"])
    e2 = builder.add_chain(["R", "A", "B", "C", "J", "Y"])
    graph = builder.build()
    p1 = Path(graph, e1)
    p2 = Path(graph, e2)

    # Different runways
    diff_runway = [
        DecompositionInput("r1", "arrival", "36L", "S1", p1, "A1"),
        DecompositionInput("r2", "arrival", "36R", "S2", p2, "A1"),
    ]
    res_rwy = _assert_invariants(diff_runway, decompose_routes(diff_runway))
    assert res_rwy["r1"].junction_node is None and res_rwy["r2"].junction_node is None

    # Different known aprons
    diff_apron = [
        DecompositionInput("r1", "arrival", "36L", "S1", p1, "A1"),
        DecompositionInput("r2", "arrival", "36L", "S2", p2, "A2"),
    ]
    res_apron = _assert_invariants(diff_apron, decompose_routes(diff_apron))
    assert res_apron["r1"].junction_node is None and res_apron["r2"].junction_node is None

    # None apron must not match a known apron
    none_vs_known = [
        DecompositionInput("r1", "arrival", "36L", "S1", p1, None),
        DecompositionInput("r2", "arrival", "36L", "S2", p2, "A1"),
    ]
    res_none = _assert_invariants(none_vs_known, decompose_routes(none_vs_known))
    assert res_none["r1"].junction_node is None and res_none["r2"].junction_node is None

    # Two routes both with None apron form their own group and do merge
    both_none = [
        DecompositionInput("r1", "arrival", "36L", "S1", p1, None),
        DecompositionInput("r2", "arrival", "36L", "S2", p2, None),
    ]
    res_both_none = _assert_invariants(both_none, decompose_routes(both_none))
    assert res_both_none["r1"].junction_node == builder.node("J")
    assert res_both_none["r2"].junction_node == builder.node("J")


def test_identical_paths_and_single_edge_paths():
    builder = _GraphBuilder()
    e_long = builder.add_chain(["R", "A", "B", "C", "J"])
    e_single = builder.add_chain(["R", "Z"])
    graph = builder.build()
    p = Path(graph, e_long)
    p_single = Path(graph, e_single)

    # Identical paths on different stands merge with link=None and junction=J
    diff_stands = [
        DecompositionInput("r1", "arrival", "36L", "S1", p),
        DecompositionInput("r2", "arrival", "36L", "S2", p),
    ]
    res = _assert_invariants(diff_stands, decompose_routes(diff_stands))
    assert res["r1"].link is None and res["r1"].junction_node == builder.node("J")
    assert res["r2"].link is None and res["r2"].junction_node == builder.node("J")

    # Identical paths on the same stand stay independent
    same_stand = [
        DecompositionInput("r1", "arrival", "36L", "S1", p),
        DecompositionInput("r2", "arrival", "36L", "S1", p),
    ]
    res_same = _assert_invariants(same_stand, decompose_routes(same_stand))
    assert res_same["r1"].link is None and res_same["r1"].junction_node is None
    assert res_same["r2"].link is None and res_same["r2"].junction_node is None

    # Single-edge paths on different stands
    single_inputs = [
        DecompositionInput("s1", "arrival", "36L", "S1", p_single),
        DecompositionInput("s2", "arrival", "36L", "S2", p_single),
    ]
    res_single = _assert_invariants(single_inputs, decompose_routes(single_inputs))
    assert res_single["s1"].link is None and res_single["s1"].junction_node == builder.node("Z")
    assert res_single["s2"].link is None and res_single["s2"].junction_node == builder.node("Z")


def test_shuffle_determinism_and_input_immutability():
    # Mixed arrival/departure with single-stand re-entry, full prefix, and parallel edges
    builder = _GraphBuilder()
    edge_sets = [
        builder.add_chain(["R", "A", "B", "C", "D", "E", "X1"]),
        builder.add_chain(["R", "A", "B", "C", "D", "E"]),
        builder.add_chain(["R", "A", "B", "C", "D", "Y1"]),
        builder.add_chain(["R", "A", "B", "C", "D", "Y2"]),
        builder.add_chain(["R", "A", "B", "C", "D", "Y3"], key_overrides={3: 1}),
        builder.add_chain(["X2", "J", "C", "B", "A", "R"]),
        builder.add_chain(["Y2", "J", "C", "B", "A", "R"]),
        builder.add_chain(["J", "C", "B", "A", "R"]),
    ]
    graph = builder.build()
    base_inputs = [
        DecompositionInput("a1", "arrival", "36L", "S1", Path(graph, edge_sets[0]), "T3"),
        DecompositionInput("a2", "arrival", "36L", "S1", Path(graph, edge_sets[1]), "T3"),
        DecompositionInput("a3", "arrival", "36L", "S2", Path(graph, edge_sets[2]), "T3"),
        DecompositionInput("a4", "arrival", "36L", "S3", Path(graph, edge_sets[3]), "T3"),
        DecompositionInput("a5", "arrival", "36L", "S4", Path(graph, edge_sets[4]), "T3"),
        DecompositionInput("d1", "departure", "36L", "S1", Path(graph, edge_sets[5]), "T3"),
        DecompositionInput("d2", "departure", "36L", "S2", Path(graph, edge_sets[6]), "T3"),
        DecompositionInput("d3", "departure", "36L", "S3", Path(graph, edge_sets[7]), "T3"),
    ]

    snapshot_list = list(base_inputs)
    snapshot_edges = {item.route_id: item.path.edges for item in base_inputs}

    baseline = decompose_routes(base_inputs)
    _assert_invariants(base_inputs, baseline)
    baseline_sig = _parts_signature(baseline)

    # Input sequence and contained Path objects must remain untouched
    assert base_inputs == snapshot_list
    for item in base_inputs:
        assert item.path.edges == snapshot_edges[item.route_id]

    rng = random.Random(20261224)
    for _ in range(12):
        shuffled = list(base_inputs)
        rng.shuffle(shuffled)
        result = decompose_routes(shuffled)
        assert _parts_signature(result) == baseline_sig


def test_invalid_config_and_inputs_raise_value_error():
    builder_1 = _GraphBuilder()
    edges_1 = builder_1.add_chain(["R", "A", "B"])
    graph_1 = builder_1.build()

    builder_2 = _GraphBuilder()
    edges_2 = builder_2.add_chain(["R", "A", "B"])
    graph_2 = builder_2.build()

    valid_path = Path(graph_1, edges_1)

    # Invalid ratios
    for bad_ratio in [0.0, -0.1, 1.01, float("nan"), float("inf"), float("-inf"), True, False]:
        with pytest.raises(ValueError):
            DecompositionConfig(ratio=cast(Any, bad_ratio))

    # Invalid max_tail_edges
    for bad_k in [-1, -10, True, False, 1.5]:
        with pytest.raises(ValueError):
            DecompositionConfig(max_tail_edges=cast(Any, bad_k))

    # Blank identifiers & invalid movement
    with pytest.raises(ValueError):
        DecompositionInput("", "arrival", "36L", "S1", valid_path)
    with pytest.raises(ValueError):
        DecompositionInput("   ", "arrival", "36L", "S1", valid_path)
    with pytest.raises(ValueError):
        DecompositionInput("r1", cast(Any, "taxi"), "36L", "S1", valid_path)
    with pytest.raises(ValueError):
        DecompositionInput("r1", "arrival", "  ", "S1", valid_path)
    with pytest.raises(ValueError):
        DecompositionInput("r1", "arrival", "36L", "", valid_path)
    with pytest.raises(ValueError):
        DecompositionInput("r1", "arrival", "36L", "S1", valid_path, apron_group=" ")

    # Empty path & unvalidated invalid paths
    n_r = builder_1.node("R")
    n_a = builder_1.node("A")
    n_b = builder_1.node("B")
    with pytest.raises(ValueError):
        DecompositionInput("r1", "arrival", "36L", "S1", Path(graph_1, [], validate=False))
    with pytest.raises(ValueError):
        DecompositionInput(
            "r1", "arrival", "36L", "S1", Path(graph_1, [(n_r, "999", 0)], validate=False)
        )
    with pytest.raises(ValueError):
        DecompositionInput(
            "r1", "arrival", "36L", "S1", Path(graph_1, [(n_r, n_r, 0)], validate=False)
        )
    with pytest.raises(ValueError):
        DecompositionInput(
            "r1",
            "arrival",
            "36L",
            "S1",
            Path(graph_1, [(n_r, n_a, 0), (n_b, n_a, 0)], validate=False),
        )

    # Duplicate route_id
    with pytest.raises(ValueError, match="Duplicate"):
        decompose_routes(
            [
                DecompositionInput("dup", "arrival", "36L", "S1", valid_path),
                DecompositionInput("dup", "arrival", "36L", "S2", valid_path),
            ]
        )

    # Mixed AirportGraph instances (even with identical topology)
    with pytest.raises(ValueError, match="AirportGraph"):
        decompose_routes(
            [
                DecompositionInput("r1", "arrival", "36L", "S1", valid_path),
                DecompositionInput("r2", "arrival", "36L", "S2", Path(graph_2, edges_2)),
            ]
        )


def test_moderate_scale_multi_cluster_and_same_stand_degenerate():
    # 200 same-stand routes + 200 multi-stand routes across 10 stems
    builder = _GraphBuilder()
    specs: list[tuple[str, str, str, tuple[EdgeId, ...]]] = []

    for i in range(200):
        trunk = [f"S{k}" for k in range(10)] + [f"SS_{i}"]
        specs.append((f"same_{i:03d}", "36L", "ONLY_STAND", builder.add_chain(trunk)))

    for cluster_idx in range(10):
        base = [f"C{cluster_idx}_{k}" for k in range(10)]
        for stand_idx in range(20):
            nodes = base + [f"C{cluster_idx}_T{stand_idx}"]
            specs.append(
                (
                    f"multi_{cluster_idx:02d}_{stand_idx:02d}",
                    "36L",
                    f"ST_{stand_idx}",
                    builder.add_chain(nodes),
                )
            )

    graph = builder.build()
    inputs = [
        DecompositionInput(rid, "arrival", rwy, stand, Path(graph, edges))
        for rid, rwy, stand, edges in specs
    ]

    results = decompose_routes(inputs)
    by_id = _assert_invariants(inputs, results)

    for i in range(200):
        part = by_id[f"same_{i:03d}"]
        assert part.link is None
        assert part.junction_node is None

    for cluster_idx in range(10):
        for stand_idx in range(20):
            part = by_id[f"multi_{cluster_idx:02d}_{stand_idx:02d}"]
            assert len(part.stem) == 9
            assert part.link is not None and len(part.link) == 1
            assert part.junction_node == builder.node(f"C{cluster_idx}_9")
