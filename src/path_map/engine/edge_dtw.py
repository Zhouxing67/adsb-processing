"""Edge-anchored Dual-Graph DTW decoders built on top of generic Viterbi.

Organized into two independent decoders for clarity:
1. Arrival (``decode_arrival_route``): plain directed edges, no reversal.
2. Departure (``decode_departure_route``): product states allowing at most one
   in-place pushback reversal near the stand.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from math import hypot, inf, log, pi

import networkx as nx
import numpy as np

from ..path import DirectedEdge, DirectedEdgeId
from .candidates import Candidate
from .recovery import PointLike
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


type _EdgeValues = dict[DirectedEdgeId, float]


@dataclass(frozen=True, slots=True)
class _Projection:
    distance: float
    remaining: float


def directed_edge_distances(
    candidates: Sequence[Candidate],
    router: DirectedNetworkRouter,
) -> dict[DirectedEdgeId, _Projection]:
    """Keep the nearest projection and its remaining distance in each direction."""
    projections: dict[DirectedEdgeId, _Projection] = {}
    for candidate in candidates:
        u, v, key = candidate.edge_id
        length = router.lengths[candidate.edge_id]
        progress = min(length, max(0.0, candidate.along_edge_m))
        for edge, rem in ((candidate.edge_id, length - progress), ((v, u, key), progress)):
            previous = projections.get(edge)
            if previous is None or candidate.distance < previous.distance:
                projections[edge] = _Projection(candidate.distance, rem)
    return projections


def _build_emission_layers(
    observation_candidates: Sequence[Sequence[Candidate]],
    observations: Sequence[PointLike],
    router: DirectedNetworkRouter,
    sigma: float,
    *,
    start_edges: Iterable[DirectedEdgeId] | None = None,
    end_edges: Iterable[DirectedEdgeId] | None = None,
) -> tuple[list[_EdgeValues], list[_EdgeValues], list[PointLike]]:
    """Build per-layer ``{directed_edge: emission_log_score}`` maps and reference points."""
    if not observation_candidates:
        raise nx.NetworkXNoPath("No reachable candidate sequence")

    emission_layers: list[dict[DirectedEdgeId, float]] = []
    remaining_layers: list[_EdgeValues] = []
    layer_points: list[PointLike] = []

    def _append_boundary(edges: Iterable[DirectedEdgeId], ref_point: PointLike, label: str) -> None:
        valid = {edge: 0.0 for edge in edges}
        if not valid:
            raise nx.NetworkXNoPath(f"No usable {label} boundary edges")
        emission_layers.append(valid)
        remaining_layers.append(
            {edge: router.lengths[edge] if label == "end" else 0.0 for edge in valid}
        )
        layer_points.append(ref_point)

    if start_edges is not None:
        _append_boundary(start_edges, observations[0], "start")

    for point, candidates in zip(observations, observation_candidates):
        edge_dists = directed_edge_distances(candidates, router)
        if not edge_dists:
            raise nx.NetworkXNoPath("Observation layer has no usable directed edges")
        emission_layers.append(
            {edge: observation_log_score(proj.distance, sigma) for edge, proj in edge_dists.items()}
        )
        remaining_layers.append({edge: proj.remaining for edge, proj in edge_dists.items()})
        layer_points.append(point)

    if end_edges is not None:
        _append_boundary(end_edges, observations[-1], "end")

    return emission_layers, remaining_layers, layer_points


@dataclass(slots=True)
class _SourceBucket:
    """Grouped reachable source states ready for vectorized matrix scoring."""

    positions: list[int] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    edge_indices: list[int] = field(default_factory=list)

    rems: list[float] = field(default_factory=list)

    def add(self, position: int, score: float, edge_idx: int, rem: float) -> None:
        self.rems.append(rem)
        self.positions.append(position)
        self.scores.append(score)
        self.edge_indices.append(edge_idx)

    def merged_with(self, other: _SourceBucket) -> _SourceBucket:
        return _SourceBucket(
            rems=self.rems + other.rems,
            positions=self.positions + other.positions,
            scores=self.scores + other.scores,
            edge_indices=self.edge_indices + other.edge_indices,
        )


@dataclass(slots=True)
class _TargetBucket:
    """Grouped target state slots sharing the same transition source set."""

    slots: list[int] = field(default_factory=list)
    edge_indices: list[int] = field(default_factory=list)

    def add(self, slot: int, edge_idx: int) -> None:
        self.slots.append(slot)
        self.edge_indices.append(edge_idx)


def _best_predecessors_matrix(
    router: DirectedNetworkRouter,
    sources: _SourceBucket,
    target_edge_indices: Sequence[int],
    target_rems: Sequence[float],
    inv_scale: float,
) -> tuple[list[float], list[int]]:
    """Vectorized best-predecessor evaluation over cached CSR Dijkstra rows."""
    num_targets = len(target_edge_indices)
    if not sources.positions or num_targets == 0:
        return [-inf] * num_targets, [-1] * num_targets

    # 1. Slice a (num_sources, num_targets) shortest-distance matrix from cached CSR rows.
    target_arr = np.asarray(target_edge_indices, dtype=np.intp)
    dist_rows = [
        router.distance_array_from_index(e_idx)[target_arr] for e_idx in sources.edge_indices
    ]
    dist_mat = np.asarray(dist_rows)

    # 2. Broadcast column vector (num_sources, 1) against distance penalties.
    scores_arr = np.asarray(sources.scores, dtype=np.float64)[:, None]
    r_prev = np.asarray(sources.rems)[:, None]
    # dist_mat is a fresh gather; cached router rows stay read-only here.
    # Unreachable distances remain +inf when adjusted by finite edge lengths.
    dist_mat += r_prev
    dist_mat -= target_rems
    np.maximum(dist_mat, 0.0, out=dist_mat)
    total_scores = scores_arr - dist_mat * inv_scale

    # 3. Column-wise argmax: pick the best predecessor row for each target.
    best_rows = np.argmax(total_scores, axis=0)
    best_vals = total_scores[best_rows, np.arange(num_targets)]

    # 4. Map matrix row indices back to original positions in the previous layer.
    best_scores: list[float] = best_vals.tolist()
    best_indices = [
        sources.positions[int(row_idx)] if val > -inf else -1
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
    prev_rems: _EdgeValues
    curr_rems: _EdgeValues
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M

    def best_predecessors(
        self,
        previous_layer: Sequence[DirectedEdgeId],
        previous_scores: Sequence[float],
        current_layer: Sequence[DirectedEdgeId],
    ) -> tuple[list[float], list[int]]:
        edge_index = self.router.edge_index
        sources = _SourceBucket()
        for index, (directed_edge, score) in enumerate(zip(previous_layer, previous_scores)):
            if score > -inf:
                sources.add(index, score, edge_index(directed_edge), self.prev_rems[directed_edge])
        target_edge_indices = [edge_index(edge) for edge in current_layer]
        return _best_predecessors_matrix(
            self.router,
            sources,
            target_edge_indices,
            [self.curr_rems[edge] for edge in current_layer],
            1.0 / self.length_scale_m,
        )


def decode_arrival_route(
    observation_candidates: Sequence[Sequence[Candidate]],
    observations: Sequence[PointLike],
    router: DirectedNetworkRouter,
    sigma: float,
    *,
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M,
    start_edges: Iterable[DirectedEdgeId] | None = None,
    end_edges: Iterable[DirectedEdgeId] | None = None,
) -> list[DirectedEdge]:
    """Decode an arrival route using plain directed-edge Dual-Graph DTW (no reversal)."""
    emission_layers, remaining_layers, _ = _build_emission_layers(
        observation_candidates,
        observations,
        router,
        sigma,
        start_edges=start_edges,
        end_edges=end_edges,
    )
    state_layers = [list(layer.keys()) for layer in emission_layers]
    emission_values = [list(layer.values()) for layer in emission_layers]
    steps = [
        ArrivalTransitionStep(router, prev, curr, length_scale_m)
        for prev, curr in zip(remaining_layers, remaining_layers[1:])
    ]
    edges = viterbi(state_layers, emission_values, steps)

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
    prev_rems: _EdgeValues
    curr_rems: _EdgeValues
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

        # 1. Partition reachable previous states into: unreversed, already-reversed, and flipped.
        before_sources = _SourceBucket()
        after_sources = _SourceBucket()
        flipped_sources = _SourceBucket()
        for index, (state, score) in enumerate(zip(previous_layer, previous_scores)):
            if score == -inf:
                continue
            directed_edge = state.directed_edge
            rem = self.prev_rems[directed_edge]
            if state.reversed_used:
                after_sources.add(index, score, edge_index(directed_edge), rem)
            else:
                before_sources.add(index, score, edge_index(directed_edge), rem)
                if self.allow_reversal:
                    u, v, key = directed_edge
                    flipped_rem = max(0.0, self.router.lengths[directed_edge] - rem)
                    flipped_sources.add(
                        index, score + reversal_penalty, edge_index((v, u, key)), flipped_rem
                    )

        # 2. Partition current-layer targets by whether reversal has been used.
        before_targets = _TargetBucket()
        after_targets = _TargetBucket()
        for slot, target_state in enumerate(current_layer):
            e_idx = edge_index(target_state.directed_edge)
            if not target_state.reversed_used:
                before_targets.add(slot, e_idx)
            else:
                after_targets.add(slot, e_idx)

        # 3. Evaluate the two allowed transition groups and scatter back to target slots:
        #    - False -> False (normal taxi before pushback reversal)
        #    - True -> True  OR  flipped(False) -> True (continue after reversal, or flip now)
        best_scores = [-inf] * len(current_layer)
        best_indices = [-1] * len(current_layer)
        for sources, targets in (
            (before_sources, before_targets),
            (after_sources.merged_with(flipped_sources), after_targets),
        ):
            if not targets.slots:
                continue
            scores, indices = _best_predecessors_matrix(
                self.router,
                sources,
                targets.edge_indices,
                [self.curr_rems[current_layer[i].directed_edge] for i in targets.slots],
                inv_scale,
            )
            for slot, score, idx in zip(targets.slots, scores, indices):
                best_scores[slot] = score
                best_indices[slot] = idx

        return best_scores, best_indices


def decode_departure_route(
    observation_candidates: Sequence[Sequence[Candidate]],
    observations: Sequence[PointLike],
    router: DirectedNetworkRouter,
    sigma: float,
    *,
    length_scale_m: float = DEFAULT_LENGTH_SCALE_M,
    max_pushback_radius_m: float | None = None,
    reversal_origin: PointLike | None = None,
    start_edges: Iterable[DirectedEdgeId] | None = None,
    end_edges: Iterable[DirectedEdgeId] | None = None,
) -> list[DirectedEdge]:
    """Decode a departure route allowing at most one in-place pushback reversal near stand."""
    emission_layers, remaining_layers, layer_points = _build_emission_layers(
        observation_candidates,
        observations,
        router,
        sigma,
        start_edges=start_edges,
        end_edges=end_edges,
    )
    origin = reversal_origin if reversal_origin is not None else observations[0]

    # 1. Expand each layer after layer 0 into (reversed_used=False) + (reversed_used=True) states.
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

    # 2. Gate pushback reversal to steps within max_pushback_radius_m of the stand origin.
    origin_x, origin_y = origin.x, origin.y
    step_scorers = [
        DepartureTransitionStep(
            router=router,
            prev_rems=remaining_layers[step - 1],
            curr_rems=remaining_layers[step],
            length_scale_m=length_scale_m,
            allow_reversal=(
                max_pushback_radius_m is None
                or hypot(layer_points[step - 1].x - origin_x, layer_points[step - 1].y - origin_y)
                <= max_pushback_radius_m
            ),
        )
        for step in range(1, len(state_layers))
    ]

    # 3. Decode optimal state sequence and insert the flipped edge at the unique False -> True step.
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
