"""Public map matching entry point using edge-anchored Dual-Graph DTW."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache

import networkx as nx

from airport_surface import AirportGraph
from flight import Flight, MovementType

from .engine.candidates import Candidate, CandidateIndex
from .engine.edge_dtw import decode_arrival_route, decode_departure_route
from .engine.recovery import PointLike, ProjectedPoint, project_observations
from .engine.router import DirectedNetworkRouter
from .engine.runway_direction import infer_single_runway_ref
from .models import FlightOD, MapMatchingError, MapMatchingFailure, MatchConfig
from .path import DirectedEdge, DirectedEdgeId, Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _RunwayBoundary:
    """Directed runway-side boundary edges (interface + roll) and runway-roll edges to trim."""

    boundary_edges: frozenset[DirectedEdgeId]
    roll_edges: frozenset[DirectedEdgeId]


@dataclass(frozen=True, slots=True)
class _RunwaySpec:
    """Resolved runway OD label together with its boundary and trim edge sets."""

    od: FlightOD
    boundary_edges: frozenset[DirectedEdgeId]
    roll_edges: frozenset[DirectedEdgeId]


class Matcher:
    """Reusable matcher state for many flights on the same airport graph."""

    def __init__(
        self,
        airport_graph: AirportGraph,
        config: MatchConfig = MatchConfig(),
    ) -> None:
        self.airport_graph = airport_graph
        self.config = config
        self.index = CandidateIndex(airport_graph)
        self._runway_boundary = lru_cache(maxsize=64)(self._build_runway_boundary)

    @cached_property
    def _directed_router(self) -> DirectedNetworkRouter:
        return DirectedNetworkRouter(
            self.index,
            max_turn_angle_deg=self.config.max_transition_turn_angle_deg,
            tangent_sample_m=self.config.turn_tangent_sample_m,
        )

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def get_od(self, flight: Flight, movetype: MovementType | str | None = None) -> FlightOD:
        """Resolve business endpoints without computing a taxi path."""
        if movetype is not None:
            if movetype not in ("arrival", "departure") or (
                flight.movement is not None and flight.movement != movetype
            ):
                raise MapMatchingError(
                    MapMatchingFailure.INVALID_OD,
                    f"Invalid movement {movetype!r} for flight with movement {flight.movement!r}",
                )
            if flight.movement is None:
                resolved_movement = (
                    movetype.value if isinstance(movetype, MovementType) else movetype
                )
                flight = replace(flight, movement=resolved_movement)

        is_departure = self._validate_flight_direction(flight)
        self._flight_stand_edges(flight)

        # Short-circuit spatial lookup when runway_ref is already reported.
        candidates: list[Candidate] = []
        if not flight.runway_ref:
            observations = project_observations(self.airport_graph, flight)
            indices = range(len(observations))
            if is_departure:
                indices = indices[::-1]
            for index in indices:
                candidates = self._candidates(index, observations[index])
                if candidates:
                    break
            if not candidates:
                raise MapMatchingError(
                    MapMatchingFailure.NO_CANDIDATES, "No observation has edge candidates"
                )
        return self._flight_runway_spec(flight, candidates, is_departure).od

    def map_flight(self, flight: Flight) -> Path:
        """Match a flight: pure turn-constrained trajectory first, OD prior fallback second."""
        is_departure = self._validate_flight_direction(flight)
        layers, matched_observations = self._prepare_observation_layers(flight)

        # Phase 1: Try pure trajectory decoding without virtual OD boundary layers.
        pure_path = self._try_phase1_pure_match(flight, layers, matched_observations, is_departure)
        if pure_path is not None:
            return pure_path

        # Phase 2: Fall back to OD-bounded decoding with zero-emission start/end layers.
        return self._match_phase2_od_bounded(flight, layers, matched_observations, is_departure)

    # ------------------------------------------------------------------
    # Two-phase matching pipeline
    # ------------------------------------------------------------------

    def _prepare_observation_layers(
        self, flight: Flight
    ) -> tuple[list[list[Candidate]], list[ProjectedPoint]]:
        """Project observations, batch-query candidates, and drop frames with no hits."""
        observations = project_observations(self.airport_graph, flight)
        candidate_lists = self.index.candidates_batch(
            observations,
            self.config.candidate_radius,
            self.config.max_candidates,
        )
        matched_observations: list[ProjectedPoint] = []
        layers: list[list[Candidate]] = []
        for point, candidates in zip(observations, candidate_lists):
            if not candidates:
                continue
            matched_observations.append(point)
            layers.append(candidates)

        if not layers:
            raise MapMatchingError(
                MapMatchingFailure.NO_CANDIDATES,
                "At least one observation with edge candidates is required; got 0",
                context={"observation_count": len(observations)},
            )
        logger.debug(
            "Edge-DTW map matching retained %d of %d observations",
            len(layers),
            len(observations),
        )
        return layers, matched_observations

    def _try_phase1_pure_match(
        self,
        flight: Flight,
        layers: list[list[Candidate]],
        matched_observations: list[ProjectedPoint],
        is_departure: bool,
    ) -> Path | None:
        """Decode without OD constraints; accept iff trimmed endpoints match stand/runway rules."""
        try:
            phase1_edges = self._decode(layers, matched_observations, is_departure=is_departure)
        except nx.NetworkXNoPath:
            return None
        candidate_path = Path(self.airport_graph, phase1_edges, validate=False).trim_runway_edges(
            is_departure=is_departure
        )
        if candidate_path and self._is_valid_pure_path(flight, candidate_path, is_departure):
            return candidate_path
        return None

    def _match_phase2_od_bounded(
        self,
        flight: Flight,
        layers: list[list[Candidate]],
        matched_observations: list[ProjectedPoint],
        is_departure: bool,
    ) -> Path:
        """Decode with zero-emission stand/runway boundary layers anchored to flight OD."""
        stand_edges = self._flight_stand_edges(flight)
        runway = self._flight_runway_spec(
            flight, layers[-1] if is_departure else layers[0], is_departure
        )
        start_edges, end_edges = (
            (stand_edges, runway.boundary_edges)
            if is_departure
            else (runway.boundary_edges, stand_edges)
        )
        # Anchor pushback radius to the known stand centroid rather than observations[0],
        # so missing early ADS-B frames near the stand do not shift the pushback zone.
        reversal_origin = self._directed_router.edge_centroid(stand_edges) if is_departure else None
        try:
            edges = self._decode(
                layers,
                matched_observations,
                is_departure=is_departure,
                start_edges=start_edges,
                end_edges=end_edges,
                reversal_origin=reversal_origin,
            )
        except nx.NetworkXNoPath as exc:
            raise MapMatchingError(
                MapMatchingFailure.NO_LEGAL_PATH,
                "No turn-constrained path matches the observations and flight OD",
            ) from exc

        trimmed = Path(self.airport_graph, edges, validate=False).trim_runway_edges(
            is_departure=is_departure,
            runway_edges=runway.roll_edges,
        )
        if not trimmed:
            raise MapMatchingError(
                MapMatchingFailure.NO_MOVEMENT,
                "Retained candidates have no along-network movement; "
                "a directed path cannot be determined",
            )
        if not self._is_valid_phase2_path(flight, trimmed, runway, is_departure):
            raise MapMatchingError(
                MapMatchingFailure.NO_LEGAL_PATH,
                "Decoded path does not terminate at a valid target runway interface",
            )
        return trimmed

    def _decode(
        self,
        layers: list[list[Candidate]],
        observations: list[ProjectedPoint],
        *,
        is_departure: bool,
        start_edges: frozenset[DirectedEdgeId] | None = None,
        end_edges: frozenset[DirectedEdgeId] | None = None,
        reversal_origin: PointLike | None = None,
    ) -> list[DirectedEdge]:
        if is_departure:
            return decode_departure_route(
                layers,
                observations,
                self._directed_router,
                self.config.gps_sigma,
                length_scale_m=self.config.length_scale_m,
                max_pushback_radius_m=self.config.max_pushback_radius_m,
                reversal_origin=reversal_origin,
                start_edges=start_edges,
                end_edges=end_edges,
            )
        return decode_arrival_route(
            layers,
            observations,
            self._directed_router,
            self.config.gps_sigma,
            length_scale_m=self.config.length_scale_m,
            start_edges=start_edges,
            end_edges=end_edges,
        )

    # ------------------------------------------------------------------
    # Validation & pure-path acceptance
    # ------------------------------------------------------------------

    def _validate_flight_direction(self, flight: Flight) -> bool:
        if flight.od_error:
            raise MapMatchingError(
                MapMatchingFailure.INVALID_OD,
                f"Invalid flight OD: {flight.od_error}",
                context={"od_error": flight.od_error},
            )
        if flight.movement not in ("departure", "arrival"):
            raise MapMatchingError(
                MapMatchingFailure.MISSING_OD,
                "Missing flight OD: departure or arrival direction is required",
                context={"field": "movement"},
            )
        return flight.movement == "departure"

    def _is_valid_pure_path(self, flight: Flight, path: Path, is_departure: bool) -> bool:
        """Accept a Phase 1 path iff its topology OD matches direction and reported labels."""
        od = path.od
        expected_movement = "departure" if is_departure else "arrival"
        if od is None or od.movement != expected_movement:
            return False
        if flight.stand_ref and od.stand_ref != flight.stand_ref:
            return False
        if flight.runway_ref and flight.runway_ref.upper() not in od.runway_refs:
            return False
        return True

    def _is_valid_phase2_path(
        self,
        flight: Flight,
        path: Path,
        runway: _RunwaySpec,
        is_departure: bool,
    ) -> bool:
        """Accept a Phase 2 path iff its trimmed endpoints form a legal OD for the target runway."""
        if not self._is_valid_pure_path(flight, path, is_departure):
            return False
        if not flight.runway_ref and runway.od.runway_ref:
            od = path.od
            assert od is not None
            inferred_refs = {
                ref.strip().upper()
                for ref in runway.od.runway_ref.split("/")
                if ref.strip()
            }
            if inferred_refs and not (inferred_refs & od.runway_refs):
                return False
        return True

    # ------------------------------------------------------------------
    # OD & runway boundary resolution
    # ------------------------------------------------------------------

    def _flight_stand_edges(self, flight: Flight) -> frozenset[DirectedEdgeId]:
        if not flight.stand_ref:
            raise MapMatchingError(
                MapMatchingFailure.MISSING_OD,
                "Missing flight OD: stand is required",
                context={"fields": ["stand"]},
            )
        stand_edges = self._directed_router.directed_stand_edges(
            self.airport_graph.stand_to_edges.get(flight.stand_ref, ())
        )
        if not stand_edges:
            raise MapMatchingError(
                MapMatchingFailure.UNKNOWN_OD,
                f"Unknown or unusable stand in flight OD: {flight.stand_ref!r}",
                context={"field": "stand", "value": flight.stand_ref},
            )
        return stand_edges

    def _flight_runway_spec(
        self,
        flight: Flight,
        end_candidates: list[Candidate],
        is_departure: bool,
    ) -> _RunwaySpec:
        movement = MovementType(flight.movement)
        stand = flight.stand_ref
        assert stand is not None  # validated by _flight_stand_edges
        if flight.runway_ref:
            runway_ref = flight.runway_ref.upper()
            boundary = self._runway_boundary(runway_ref, is_departure)
            if not boundary.boundary_edges:
                raise MapMatchingError(
                    MapMatchingFailure.UNKNOWN_OD,
                    f"Unknown or unusable runway in flight OD: {flight.runway_ref!r}",
                    context={"field": "runway", "value": flight.runway_ref},
                )
            od = FlightOD(movement, stand, runway_ref, "reported")
            return _RunwaySpec(od, boundary.boundary_edges, boundary.roll_edges)

        all_roll_edges = self._runway_boundary(None, is_departure).roll_edges
        hit = next((c.edge_id for c in end_candidates if c.edge_id in all_roll_edges), None)
        if hit is None:
            raise MapMatchingError(
                MapMatchingFailure.MISSING_OD,
                "Missing flight OD: runway is required when track does not reach a runway",
                context={"fields": ["runway"]},
            )
        refs = self.airport_graph.runway_edge_refs(hit)
        inferred_ref = infer_single_runway_ref(
            self.airport_graph,
            flight,
            refs,
            is_departure=is_departure,
        )
        od = FlightOD(movement, stand, inferred_ref, "inferred", hit)
        boundary = self._runway_boundary(refs[0] if refs else None, is_departure)
        return _RunwaySpec(od, boundary.boundary_edges, boundary.roll_edges)

    def _build_runway_boundary(self, runway_ref: str | None, is_departure: bool) -> _RunwayBoundary:
        graph = self.airport_graph
        roll_edges: set[DirectedEdgeId] = set()
        for u, v, key in graph.runway_edges(runway_ref):
            roll_edges.update(((u, v, key), (v, u, key)))
        boundary_edges: set[DirectedEdgeId] = {
            edge for edge in roll_edges if edge in self._directed_router.lengths
        }
        for interface in graph.iter_runway_interfaces(runway_ref):
            boundary_edges.update(
                self._directed_router.directed_runway_interface_edges(
                    interface.node, interface.taxiway_edges, departure=is_departure
                )
            )
        return _RunwayBoundary(frozenset(boundary_edges), frozenset(roll_edges))

    def _candidates(self, observation_index: int, point: PointLike) -> list[Candidate]:
        """Find the nearest candidates in one complete-radius spatial query."""
        return self.index.candidates(
            observation_index,
            point,
            self.config.candidate_radius,
            self.config.max_candidates,
        )


def get_od(
    airport_graph: AirportGraph,
    flight: Flight,
    movetype: MovementType | str | None = None,
    *,
    config: MatchConfig = MatchConfig(),
) -> FlightOD:
    """Resolve a flight's surface OD. Reuse Matcher.get_od for many flights on one graph."""
    return Matcher(airport_graph, config).get_od(flight, movetype)
