"""July splice_ext.py:15–21,35–72. Arms keep directed parallel-edge keys."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from .comparison import Row

type Edges = tuple[tuple[str, str, int], ...]
type Key = tuple[str, str, str, str]


@dataclass(frozen=True, slots=True)
class Route:
    key: Key
    stem: str
    full: str
    link: str | None
    edges: Edges
    stem_length: int
    shared: bool

    def parts(self) -> tuple[Edges, Edges]:
        n = self.stem_length
        if self.key[0] == "进港":
            return self.edges[:n], self.edges[n:]
        return self.edges[-n:], self.edges[:-n]


def nodes(edges: Edges) -> tuple[str, ...]:
    return (edges[0][0], *(e[1] for e in edges))


def splice(routes: list[Route], freq: Counter[str]) -> dict[Key, list[Row]]:
    turns = Counter()
    stems = Counter()
    links = {}
    mains = defaultdict(dict)
    junctions = set()
    for r in routes:
        di, s, rw, ap = r.key
        n = freq[r.full]
        if not n:
            continue
        stem, link = r.parts()
        if link:
            links[di, s, ap, link] = r.link
        stems[r.stem] += n
        q = nodes(r.edges)
        turns.update({(di, *tr): n for tr in zip(q, q[1:], q[2:])})
        path = nodes(stem)
        if r.shared and len(set(path)) == len(path):
            node = path[-1 if di == "进港" else 0]
            mains[di, ap, node][rw, r.stem] = stem
            junctions.add((di, ap, node))
    parts = Counter()
    for r in routes:
        di, s, _, ap = r.key
        if not freq[r.full]:
            continue
        arr = di == "进港"
        for k in range(1, len(r.edges)):
            node = r.edges[-k][0] if arr else r.edges[k - 1][1]
            if (di, ap, node) not in junctions:
                continue
            arm = r.edges[-k:] if arr else r.edges[:k]
            if len(set(nodes(arm))) != k + 1:
                break
            parts[di, s, ap, arm] += freq[r.full]
    out: dict[Key, list[Row]] = defaultdict(list)
    for (di, s, ap, arm), n in parts.items():
        node = arm[0][0] if di == "进港" else arm[-1][1]
        for (rw, main), stem in mains[di, ap, node].items():
            a, b = (stem, arm) if di == "进港" else (arm, stem)
            seq = nodes(a + b)
            t = turns[di, a[-1][0], node, b[0][1]]
            if len(set(seq)) != len(seq) or not t or len(stem) / (len(seq) - 1) < 0.8:
                continue
            out[di, s, rw, ap].append(
                dict(
                    main=main,
                    link=links.get((di, s, ap, arm)),
                    main_n=stems[main],
                    link_n=n,
                    turn_n=t,
                    nedge=len(seq) - 1,
                )
            )
    for choices in out.values():
        choices.sort(
            key=lambda v: (
                not v["link"],
                -v["main_n"] * v["link_n"],
                -v["turn_n"],
                v["nedge"],
                v["main"],
            )
        )
    return dict(out)
