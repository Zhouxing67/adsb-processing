"""Compatibility for callers still passing a CandidateIndex to the router."""

from adsb_processing.airport_surface import DEFAULT_TANGENT_SAMPLE_M, RoutingConfig
from adsb_processing.airport_surface.routing import RoutingGraph

from .candidates import CandidateIndex


class DirectedNetworkRouter(RoutingGraph):
    def __init__(
        self,
        index: CandidateIndex,
        *,
        max_turn_angle_deg: float = 130.0,
        tangent_sample_m: float = DEFAULT_TANGENT_SAMPLE_M,
    ) -> None:
        super().__init__(
            tuple(index.iter_edges()), RoutingConfig(max_turn_angle_deg, tangent_sample_m)
        )
