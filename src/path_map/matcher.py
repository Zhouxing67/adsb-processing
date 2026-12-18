"""Public map matching entry point using edge-anchored Dual-Graph DTW."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from functools import cached_property

import networkx as nx
from shapely.geometry import LineString, Point

from airport_surface import AirportGraph, RoutingConfig
from airport_surface.routing import RoutingGraph
from flight import Flight, MovementType

from .engine.candidates import Candidate, CandidateIndex
from .engine.edge_dtw import decode_arrival_route, decode_departure_route
from .engine.recovery import PointLike, ProjectedPoint, project_observations
from .models import (
    ConflictField,
    DecodedOD,
    EndpointAssessment,
    FlightOD,
    MapMatchingError,
    MapMatchingFailure,
    MatchConfig,
    MatchDiagnostics,
)
from .path import DirectedEdge, DirectedEdgeId, EdgeId, Path, parse_runway_refs

logger = logging.getLogger(__name__)
_MIN_RUNWAY_SEPARATION_M = 100.0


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
        self._projected = airport_graph.projected_edges()
        self.index = CandidateIndex(airport_graph, projected=self._projected)
        self._boundaries: dict[tuple[str | None, bool], _RunwayBoundary] = {}

    @cached_property
    def _directed_router(self) -> RoutingGraph:
        config = RoutingConfig(
            max_turn_angle_deg=self.config.max_transition_turn_angle_deg,
            tangent_sample_m=self.config.turn_tangent_sample_m,
        )
        return self.airport_graph.routing_graph(config, projected=self._projected)

    @cached_property
    def _projected_runway_edges(self) -> tuple[tuple[EdgeId, tuple[str, ...], LineString], ...]:
        all_roll = self._runway_boundary(None, True).roll_edges
        result: list[tuple[EdgeId, tuple[str, ...], LineString]] = []
        for edge_id, line in self.index.iter_edges():
            if edge_id in all_roll:
                refs = tuple(self.airport_graph.runway_edge_refs(edge_id))
                result.append((edge_id, refs, line))
        return tuple(result)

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

        self._validate_reported_od(flight)
        is_departure = self._validate_flight_direction(flight)
        self._flight_stand_edges(flight)

        # Short-circuit spatial lookup when runway_ref is already reported.
        candidates: list[Candidate] = []
        end_point: ProjectedPoint | None = None
        if not flight.runway_ref:
            observations = project_observations(self.airport_graph, flight)
            indices = range(len(observations))
            if is_departure:
                indices = indices[::-1]
            for index in indices:
                candidates = self._candidates(index, observations[index])
                if candidates:
                    end_point = observations[index]
                    break
            if not candidates:
                raise MapMatchingError(
                    MapMatchingFailure.NO_CANDIDATES, "No observation has edge candidates"
                )
        return self._flight_runway_spec(
            flight, candidates, is_departure, end_point=end_point
        ).od

    def map_flight(self, flight: Flight) -> Path:
        """Match a flight: pure turn-constrained trajectory first, OD prior fallback second."""
        path, _ = self.match_with_diagnostics(flight)
        return path

    def match_with_diagnostics(self, flight: Flight) -> tuple[Path, MatchDiagnostics]:
        is_departure = self._validate_flight_direction(flight)
        try:
            layers, matched_observations = self._prepare_observation_layers(flight)
            pure_path = self._decode_pure_path(layers, matched_observations, is_departure)
        except MapMatchingError:
            self._validate_reported_od(flight)
            raise
        assessment = self._assess_endpoints(flight, pure_path)
        if pure_path is not None and assessment.phase1_result != "direction_mismatch":
            assessment = replace(assessment, decoded_od=self._decode_od(pure_path, is_departure))
        phase2_attempted = False
        try:
            # A conflicting source label invalidates the match, not the observed endpoints.
            self._validate_reported_od(flight)
            if pure_path is not None and assessment.phase1_result == "accepted":
                return pure_path, replace(assessment, stage="trajectory")
            phase2_attempted = True
            path = self._match_phase2_od_bounded(flight, layers, matched_observations, is_departure)
        except MapMatchingError as exc:
            exc.diagnostics = assessment
            exc.phase2_attempted = phase2_attempted
            raise
        return path, replace(assessment, stage="od_bounded")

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

    @staticmethod
    def _decode_od(path: Path, is_departure: bool) -> DecodedOD:
        stand, runway = path.endpoints(is_departure=is_departure)
        if runway is None:
            return DecodedOD(stand)
        _, refs = runway
        if len(refs) > 2:
            return DecodedOD(stand)
        direction = path.runway_direction(is_departure=is_departure)
        return DecodedOD(stand, direction, tuple(sorted(refs)))

    def _decode_pure_path(
        self,
        layers: list[list[Candidate]],
        matched_observations: list[ProjectedPoint],
        is_departure: bool,
    ) -> Path | None:
        """Decode and trim the trajectory before comparing its endpoints with reported labels."""
        try:
            phase1_edges = self._decode(layers, matched_observations, is_departure=is_departure)
        except nx.NetworkXNoPath:
            return None
        return Path(self.airport_graph, phase1_edges, validate=False).trim_runway_edges(
            is_departure=is_departure
        )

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
            flight,
            layers[-1] if is_departure else layers[0],
            is_departure,
            end_point=matched_observations[-1] if is_departure else matched_observations[0],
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
        if not self._is_valid_phase2_path(flight, trimmed, runway):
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

    @staticmethod
    def _validate_reported_od(flight: Flight) -> None:
        if flight.od_error:
            raise MapMatchingError(
                MapMatchingFailure.INVALID_OD,
                f"Invalid flight OD: {flight.od_error}",
                context={"od_error": flight.od_error},
            )

    @staticmethod
    def _validate_flight_direction(flight: Flight) -> bool:
        if flight.movement not in ("departure", "arrival"):
            raise MapMatchingError(
                MapMatchingFailure.MISSING_OD,
                "Missing flight OD: departure or arrival direction is required",
                context={"field": "movement"},
            )
        return flight.movement == "departure"

    @staticmethod
    def _assess_endpoints(flight: Flight, path: Path | None) -> MatchDiagnostics:
        if path is None:
            return MatchDiagnostics("no_path")
        od = path.od if path else None
        if od is None:
            return MatchDiagnostics("incomplete_od")

        conflicts: list[ConflictField] = []
        result: EndpointAssessment
        if od.movement != flight.movement:
            result = "direction_mismatch"
        else:
            if flight.stand_ref and flight.stand_ref != od.stand_ref:
                conflicts.append("stand")
            if flight.runway_ref and flight.runway_ref not in od.runway_refs:
                conflicts.append("runway")
            result = "label_conflict" if conflicts else "accepted"
        return MatchDiagnostics(
            result,
            movement=od.movement,
            reported_stand=flight.stand_ref,
            reported_runway=flight.runway_ref,
            conflicts=tuple(conflicts),
        )

    def _is_valid_phase2_path(
        self,
        flight: Flight,
        path: Path,
        runway: _RunwaySpec,
    ) -> bool:
        """Accept a Phase 2 path iff its trimmed endpoints form a legal OD for the target runway."""
        if self._assess_endpoints(flight, path).phase1_result != "accepted":
            return False
        if not flight.runway_ref and runway.od.runway_ref:
            od = path.od
            assert od is not None
            inferred_refs = set(parse_runway_refs(runway.od.runway_ref))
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
        *,
        end_point: PointLike | None = None,
    ) -> _RunwaySpec:
        movement = MovementType(flight.movement)
        stand = flight.stand_ref
        assert stand is not None  # validated by _flight_stand_edges
        if flight.runway_ref:
            runway_ref = flight.runway_ref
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
        if hit is None and end_point is not None:
            hit = self._infer_nearby_runway_edge(end_point)
        if hit is None:
            raise MapMatchingError(
                MapMatchingFailure.MISSING_OD,
                "Missing flight OD: runway is required when track does not reach a runway",
                context={"fields": ["runway"]},
            )
        refs = self.airport_graph.runway_edge_refs(hit)
        # Before decoding there is no taxiway interface to determine direction.
        inferred_ref = "/".join(sorted(refs)) or None
        od = FlightOD(movement, stand, inferred_ref, "inferred", hit)
        boundary = self._runway_boundary(refs[0] if refs else None, is_departure)
        return _RunwaySpec(od, boundary.boundary_edges, boundary.roll_edges)

    def _infer_nearby_runway_edge(self, point: PointLike) -> EdgeId | None:
        """Infer an unambiguous physical runway edge within ``runway_inference_radius_m``."""
        radius = self.config.runway_inference_radius_m
        query_point = Point(point.x, point.y)
        best_by_runway: dict[tuple[str, ...], tuple[float, EdgeId]] = {}
        for edge_id, refs, line in self._projected_runway_edges:
            dist = float(query_point.distance(line))
            if dist > radius:
                continue
            prev = best_by_runway.get(refs)
            if prev is None or dist < prev[0]:
                best_by_runway[refs] = (dist, edge_id)
        if not best_by_runway:
            return None
        ranked = sorted(best_by_runway.values(), key=lambda item: item[0])
        if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < _MIN_RUNWAY_SEPARATION_M:
            return None
        return ranked[0][1]

    def _runway_boundary(self, runway_ref: str | None, is_departure: bool) -> _RunwayBoundary:
        runway_ref = runway_ref.strip().upper() if runway_ref is not None else None
        cache_key = (runway_ref, is_departure)
        if cache_key in self._boundaries:
            return self._boundaries[cache_key]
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
        boundary = _RunwayBoundary(frozenset(boundary_edges), frozenset(roll_edges))
        # Only cache known runways. Arbitrary invalid flight labels must not grow the cache.
        if boundary_edges or runway_ref is None:
            self._boundaries[cache_key] = boundary
        return boundary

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
