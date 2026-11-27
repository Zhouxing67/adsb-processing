"""Edge-anchored Dual-Graph DTW decoders built on top of generic Viterbi.

Organized into two independent decoders for clarity:
1. Arrival (``decode_arrival_route``): plain directed edges, no reversal.
2. Departure (``decode_departure_route``): product states allowing at most one
   in-place pushback reversal near the stand.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import inf, log, pi

import networkx as nx
import numpy as np
from shapely.geometry import Point

from .candidates import Candidate
from .path import DirectedEdge, DirectedEdgeId
from .router import DirectedNetworkRouter
from .viterbi import viterbi

DEFAULT_LENGTH_SCALE_M = 50.0
REVERSAL_PENALTY_M = 40.0


# ---------------------------------------------------------------------------
# Shared scoring & layer construction helpers
# ---------------------------------------------------------------------------


def observation_log_score(distance: float, sigma: float) -> float:
    r"""Observation log probability density for 2D point-to-edge distance.

    $$
    \log P(d \mid \sigma) = -\frac{d^2}{2\sigma^2} - \log(\sigma\sqrt{2\pi})
    $$
    """
    return -(distance**2) / (2 * sigma**2) - log(sigma * (2 * pi) ** 0.5)


def directed_edge_distances(
    candidates: Sequence[Candidate],
    router: DirectedNetworkRouter,
) -> dict[DirectedEdgeId, float]:
    """Expand undirected edge candidates to both travel directions keeping min 2D distance."""
    del router  # CandidateIndex guarantees every indexed edge is valid in both directions.
    distances: dict[DirectedEdgeId, float] = {}
    for candidate in candidates:
        u, v, key = candidate.edge_id
        for directed_edge in ((u, v, key), (v, u, key)):
            previous = distances.get(directed_edge)
            if previous is None or candidate.distance < previous:
                distances[directed_edge] = candidate.distance
    return distances


def _build_emission_layers(
    observation_candidates: Sequence[Sequence[Candidate]],
    observations: Sequence[Point],
    router: DirectedNetworkRouter,
    sigma: float,
    *,
    start_edges: Iterable[DirectedEdgeId] | None = None,
    end_edges: Iterable[DirectedEdgeId] | None = None,
) -> tuple[list[dict[DirectedEdgeId, float]], list[Point]]:
    """Build per-layer ``{directed_edge: emission_log_score}`` maps and reference points."""
    if not observation_candidates:
        raise nx.NetworkXNoPath("No reachable candidate sequence")

    emission_layers: list[dict[DirectedEdgeId, float]] = []
    layer_points: list[Point] = []

    if start_edges is not None:
        valid_start = {edge: 0.0 for edge in start_edges}
        if not valid_start:
            raise nx.NetworkXNoPath("No usable start boundary edges")
        emission_layers.append(valid_start)
        layer_points.append(observations[0])

    for point, candidates in zip(observations, observation_candidates):
        edge_dists = directed_edge_distances(candidates, router)
        if not edge_dists:
            raise nx.NetworkXNoPath("Observation layer has no usable directed edges")
        emission_layers.append(
            {edge: observation_log_score(dist, sigma) for edge, dist in edge_dists.items()}
        )
        layer_points.append(point)

    if end_edges is not None:
        valid_end = {edge: 0.0 for edge in end_edges}
        if not valid_end:
            raise nx.NetworkXNoPath("No usable end boundary edges")
        emission_layers.append(valid_end)
        layer_points.append(observations[-1])

    return emission_layers, layer_points


def _best_predecessors_matrix(
    router: DirectedNetworkRouter,
    src_positions: list[int],
    src_scores: list[float],
    src_edge_indices: list[int],
    target_edge_indices: list[int],
    inv_scale: float,
) -> tuple[list[float], list[int]]:
    """Vectorized best-predecessor evaluation over cached CSR Dijkstra rows."""
    num_targets = len(target_edge_indices)
    if not src_positions or num_targets == 0:
        return [-inf] * num_targets, [-1] * num_targets

    target_arr = np.asarray(target_edge_indices, dtype=np.intp)
    dist_rows = [router.distance_array_from_index(e_idx)[target_arr] for e_idx in src_edge_indices]
    dist_mat = np.vstack(dist_rows)
    scores_arr = np.asarray(src_scores, dtype=np.float64)[:, None]
    total_scores = scores_arr - dist_mat * inv_scale

    best_rows = np.argmax(total_scores, axis=0)
    best_vals = total_scores[best_rows, np.arange(num_targets)]
    best_scores: list[float] = best_vals.tolist()
    best_indices = [
        src_positions[int(row_idx)] if val > -inf else -1
        for row_idx, val in zip(best_rows.tolist(), best_scores)
    ]
    return best_scores, best_indices


# ---------------------------------------------------------------------------
# 1. Arrival decoder (simple: directed edges only, zero reversals)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ArrivalTransitionStep:
    """Length-regularized transition scorer for arrival trajectories (no reversal)."""

    router: DirectedNetworkRouter
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M

    def best_predecessors(
        self,
        previous_layer: Sequence[DirectedEdgeId],
        previous_scores: Sequence[float],
        current_layer: Sequence[DirectedEdgeId],
    ) -> tuple[list[float], list[int]]:
        edge_index = self.router.edge_index
        src_positions: list[int] = []
        src_scores: list[float] = []
        src_edge_indices: list[int] = []
        for index, (directed_edge, score) in enumerate(zip(previous_layer, previous_scores)):
            if score > -inf:
                src_positions.append(index)
                src_scores.append(score)
                src_edge_indices.append(edge_index(directed_edge))
        target_edge_indices = [edge_index(edge) for edge in current_layer]
        return _best_predecessors_matrix(
            self.router,
            src_positions,
            src_scores,
            src_edge_indices,
            target_edge_indices,
            1.0 / self.length_scale_m,
        )


def decode_arrival_route(
    observation_candidates: Sequence[Sequence[Candidate]],
    observations: Sequence[Point],
    router: DirectedNetworkRouter,
    sigma: float,
    *,
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M,
    start_edges: Iterable[DirectedEdgeId] | None = None,
    end_edges: Iterable[DirectedEdgeId] | None = None,
) -> list[DirectedEdge]:
    """Decode an arrival route using plain directed-edge Dual-Graph DTW (no reversal)."""
    emission_layers, _ = _build_emission_layers(
        observation_candidates,
        observations,
        router,
        sigma,
        start_edges=start_edges,
        end_edges=end_edges,
    )
    state_layers = [list(layer.keys()) for layer in emission_layers]
    emission_values = [list(layer.values()) for layer in emission_layers]
    step = ArrivalTransitionStep(router=router, length_scale_m=length_scale_m)
    edges = viterbi(state_layers, emission_values, [step] * (len(state_layers) - 1))

    output: list[DirectedEdge] = [DirectedEdge(*edges[0])]
    for previous, current in zip(edges, edges[1:]):
        if previous == current:
            continue
        tail = router.route_tail(previous, current)
        assert tail is not None
        output.extend(tail)
    return output


# ---------------------------------------------------------------------------
# 2. Departure decoder (product state: at most one pushback reversal near stand)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DepartureState:
    """Product state pairing a directed edge with whether pushback reversal was used."""

    directed_edge: DirectedEdgeId
    reversed_used: bool = False


@dataclass(frozen=True, slots=True)
class DepartureTransitionStep:
    """Transition scorer allowing at most one in-place reversal (False -> True)."""

    router: DirectedNetworkRouter
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M
    allow_reversal: bool = False
    reversal_penalty_m: float = REVERSAL_PENALTY_M

    def best_predecessors(
        self,
        previous_layer: Sequence[DepartureState],
        previous_scores: Sequence[float],
        current_layer: Sequence[DepartureState],
    ) -> tuple[list[float], list[int]]:
        edge_index = self.router.edge_index
        inv_scale = 1.0 / self.length_scale_m
        reversal_penalty = -self.reversal_penalty_m * inv_scale

        before_pos: list[int] = []
        before_scores: list[float] = []
        before_edges: list[int] = []

        after_pos: list[int] = []
        after_scores: list[float] = []
        after_edges: list[int] = []

        flipped_pos: list[int] = []
        flipped_scores: list[float] = []
        flipped_edges: list[int] = []

        for index, (state, score) in enumerate(zip(previous_layer, previous_scores)):
            if score == -inf:
                continue
            directed_edge = state.directed_edge
            if state.reversed_used:
                after_pos.append(index)
                after_scores.append(score)
                after_edges.append(edge_index(directed_edge))
            else:
                before_pos.append(index)
                before_scores.append(score)
                before_edges.append(edge_index(directed_edge))
                if self.allow_reversal:
                    u, v, key = directed_edge
                    flipped_pos.append(index)
                    flipped_scores.append(score + reversal_penalty)
                    flipped_edges.append(edge_index((v, u, key)))

        before_target_slots: list[int] = []
        before_target_edges: list[int] = []
        after_target_slots: list[int] = []
        after_target_edges: list[int] = []
        for slot, target_state in enumerate(current_layer):
            e_idx = edge_index(target_state.directed_edge)
            if not target_state.reversed_used:
                before_target_slots.append(slot)
                before_target_edges.append(e_idx)
            else:
                after_target_slots.append(slot)
                after_target_edges.append(e_idx)

        best_scores = [-inf] * len(current_layer)
        best_indices = [-1] * len(current_layer)

        if before_target_slots:
            scores, indices = _best_predecessors_matrix(
                self.router,
                before_pos,
                before_scores,
                before_edges,
                before_target_edges,
                inv_scale,
            )
            for slot, score, idx in zip(before_target_slots, scores, indices):
                best_scores[slot] = score
                best_indices[slot] = idx

        if after_target_slots:
            scores, indices = _best_predecessors_matrix(
                self.router,
                after_pos + flipped_pos,
                after_scores + flipped_scores,
                after_edges + flipped_edges,
                after_target_edges,
                inv_scale,
            )
            for slot, score, idx in zip(after_target_slots, scores, indices):
                best_scores[slot] = score
                best_indices[slot] = idx

        return best_scores, best_indices


def decode_departure_route(
    observation_candidates: Sequence[Sequence[Candidate]],
    observations: Sequence[Point],
    router: DirectedNetworkRouter,
    sigma: float,
    *,
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M,
    max_pushback_radius_m: float | None = None,
    reversal_origin: Point | None = None,
    start_edges: Iterable[DirectedEdgeId] | None = None,
    end_edges: Iterable[DirectedEdgeId] | None = None,
) -> list[DirectedEdge]:
    """Decode a departure route allowing at most one in-place pushback reversal near stand."""
    emission_layers, layer_points = _build_emission_layers(
        observation_candidates,
        observations,
        router,
        sigma,
        start_edges=start_edges,
        end_edges=end_edges,
    )
    origin = reversal_origin if reversal_origin is not None else observations[0]

    state_layers: list[list[DepartureState]] = [
        [DepartureState(edge, reversed_used=False) for edge in emission_layers[0]]
    ]
    emission_values: list[list[float]] = [list(emission_layers[0].values())]
    for layer in emission_layers[1:]:
        state_layers.append(
            [DepartureState(edge, reversed_used=False) for edge in layer]
            + [DepartureState(edge, reversed_used=True) for edge in layer]
        )
        layer_scores = list(layer.values())
        emission_values.append(layer_scores + layer_scores)

    step_scorers = [
        DepartureTransitionStep(
            router=router,
            length_scale_m=length_scale_m,
            allow_reversal=(
                max_pushback_radius_m is None
                or layer_points[step - 1].distance(origin) <= max_pushback_radius_m
            ),
        )
        for step in range(1, len(state_layers))
    ]

    states = viterbi(state_layers, emission_values, step_scorers)

    output: list[DirectedEdge] = [DirectedEdge(*states[0].directed_edge)]
    for previous, current in zip(states, states[1:]):
        # reversed_used can only transition False -> True once, uniquely identifying
        # the exact pushback reversal step without storing extra backref flags.
        if (not previous.reversed_used) and current.reversed_used:
            u, v, key = previous.directed_edge
            start_edge: DirectedEdgeId = (v, u, key)
            output.append(DirectedEdge(*start_edge))
        else:
            start_edge = previous.directed_edge
        if start_edge == current.directed_edge:
            continue
        tail = router.route_tail(start_edge, current.directed_edge)
        assert tail is not None
        output.extend(tail)
    return output
