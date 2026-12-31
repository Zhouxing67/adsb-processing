from dataclasses import replace

import pytest
from reference_builders import reference_graph
from shapely.geometry import LineString

from adsb_processing.airport_surface import AirportGraph
from adsb_processing.path_map.inference.geometry import Candidate
from adsb_processing.path_map.path import Path
from adsb_processing.surface_enrichment.inference.adapter import Track
from adsb_processing.surface_enrichment.inference.aprons import load_aprons
from adsb_processing.surface_enrichment.inference.fallback import Fallback


def test_mapping(tmp_path):
    path = tmp_path / "mapping.csv"
    path.write_text("stand_ref,apron_group\n001L(W),W\nN214,Apron N2\n", encoding="utf-8-sig")
    assert load_aprons(path) == {"001L(W)": "W", "N214": "Apron N2"}
    for rows in ("", "X,\n", "X,A\nX,B\n", " X,A\n", "X,A,B\n"):
        path.write_text("stand_ref,apron_group\n" + rows)
        with pytest.raises(ValueError):
            load_aprons(path)


def sample(arrival=True):
    xy = tuple((i * 100.0, 0.0) for i in range(11))
    return Track((), xy if arrival else xy[::-1], 1000, 0)


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_adjacent(movement):
    key = movement, "N214", "18R"
    t = sample(movement == "arrival")
    a = Candidate("s", "r1", "l", 8, LineString(t.points), shared_edges=4)
    b = replace(a, route_id="r2")
    refs = {(movement, "A", "18R"): [a], (movement, "B", "18R"): [b]}
    groups = dict.fromkeys(("A", "B", "N214"), "Apron N2")

    def run(mapping=groups, risk=False):
        return Fallback(refs, mapping).predict(key, t, risk, dict(stand_m=95, runway_m=240))

    result = run()
    assert result.method == "adjacent_stand_track" and result.stem_id == "s"
    assert result.grade == "low" and result.link_id is result.route_id is None
    assert run(risk=True).reason == "adjacent_risk"
    assert run({}).reason == "unknown_apron"
    assert run(dict.fromkeys(("A", "B", "M214"), "Apron N2")).reason == "unknown_apron"
    assert run(dict(groups, B="E")).reason == "no_shared_neighbor"
    refs[movement, "A", "18R"].append(replace(a, stem_id="other"))
    refs[movement, "B", "18R"].append(replace(b, stem_id="other"))
    assert run().reason == "ambiguous_stem"


def paths(arrival):
    base, coords, _ = reference_graph()
    graph = base.graph.copy()
    graph.remove_edge("2", "3")
    for node, i in [("6", 2), ("7", 4), ("8", 6), ("3", 8), ("5", 9)]:
        graph.add_node(node, pos=coords[i])
    graph.remove_edge("3", "4")
    for a, b, stand in [
        ("2", "6", None),
        ("6", "7", None),
        ("7", "8", None),
        ("8", "3", None),
        ("3", "4", "S1"),
        ("3", "5", "S2"),
    ]:
        graph.add_edge(
            a,
            b,
            ref=stand or "T",
            aeroway="parking_position" if stand else "taxiway",
            geometry=LineString([graph.nodes[a]["pos"], graph.nodes[b]["pos"]]),
        )
    airport = AirportGraph(graph, base.projection)

    def make(end):
        nodes = ["2", "6", "7", "8", "3", end]
        if not arrival:
            nodes.reverse()
        return Path(airport, [(x, y, 0) for x, y in zip(nodes, nodes[1:], strict=False)])

    return make("4"), make("5")


@pytest.mark.parametrize("movement", ["arrival", "departure"])
def test_splice(movement):
    arrival = movement == "arrival"
    source, other = paths(arrival)
    assert other.od
    runway = other.od.runway_direction or "18R"
    key = (movement, "S1", runway)
    a = Candidate.from_path("source", "a", "link", 2, source, 4)
    b = Candidate.from_path("target", "b", "other", 3, other, 4)
    refs = {(movement, "S1", "other"): [a], (movement, "S2", runway): [b]}
    t = Track(
        (),
        tuple(a.line.interpolate(i / 10, normalized=True).coords[0] for i in range(11)),
        1000.0,
        0,
    )
    fb = Fallback(refs, {})
    r = fb.predict(key, t, False, {})
    assert r.method == "junction_splice" and r.grade == "low"
    assert r.stem_id == "target" and r.link_id == "link" and r.route_id is None
    assert not fb.splices.candidates((movement, "S1", "different"))
    opposite = "departure" if arrival else "arrival"
    assert not fb.splices.candidates((opposite, "S1", runway))
    reverse = replace(t, points=t.points[::-1])
    assert fb.predict(key, reverse, False, {}).reason == "splice_mismatch"
    fb.splices.turns.clear()
    assert not fb.splices.candidates(key)
    refs[movement, "S1", "other"] = [replace(a, shared_edges=0, link_id=None)]
    assert Fallback(refs, {}).predict(key, t, False, {}).reason == "splice_stem_only"
    refs[movement, "S1", "other"] = [a]
    refs[movement, "S1", "other"].append(replace(a, link_id="another"))
    assert Fallback(refs, {}).predict(key, t, False, {}).reason == "splice_stem_only"
    refs[movement, "S2", runway].append(replace(b, stem_id="tied"))
    assert Fallback(refs, {}).predict(key, t, False, {}).reason == "ambiguous_stem"
