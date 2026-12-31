from __future__ import annotations

from pathlib import Path

import pytest

from adsb_processing.airport_surface import load_graph
from adsb_processing.path_map.engine.candidates import CandidateIndex
from adsb_processing.path_map.engine.router import DirectedNetworkRouter

ROOT = Path(__file__).resolve().parents[1]
GRAPH_FILE = ROOT / "data" / "graphs" / "zbaa_final.json"


@pytest.fixture(scope="module")
def target_graph():
    if not GRAPH_FILE.exists():
        pytest.skip("ZBAA graph regression data is not available")
    return load_graph(GRAPH_FILE)


def test_target_turn_is_measured_from_local_directed_tangents(target_graph):
    router = DirectedNetworkRouter(
        CandidateIndex(target_graph),
        max_turn_angle_deg=150,
        tangent_sample_m=10,
    )
    incoming = ("244881041", "244881044", 0)
    outgoing = ("244881044", "1055651195", 0)

    angle = router.turn_angle(incoming, outgoing)

    assert angle == pytest.approx(169.952391, abs=1e-6)
    assert not router.graph.has_edge(incoming, outgoing)
