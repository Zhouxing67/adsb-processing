"""combine.py:125–155,165–168 and finish.py:54–78,110–116. Seconds, per local month."""

from collections import defaultdict
from dataclasses import dataclass
from statistics import median


@dataclass(slots=True)
class Window:
    pk: int
    month: str
    ar: bool
    r: str
    s: str
    apron: str
    event: int
    wh: int
    ed: int | None
    bl: int | None
    bracket: bool
    supported: bool
    peer: int | None
    edge_fill: str | None = None
    block_fill: str | None = None
    same: bool = False

    @property
    def sg(self) -> int:
        return 1 if self.ar else -1

    def check_order(self) -> None:
        # combine.py:145–149 does not retain a reversed final block.
        if self.bl is not None and self.sg * (self.bl - (self.ed or self.wh)) <= 0:
            self.bl = None

    def keys(self) -> tuple[tuple[str, ...], ...]:
        op = "A" if self.ar else "D"
        return ((op, self.r, self.s), (op, self.r, self.apron), (op, self.r), (op,))


type Key = tuple[str, ...]
type Pool = dict[Key, list[int]]


def medians(pool: Pool, minimum: int) -> dict[Key, int]:
    return {k: round(median(vals)) for k, vals in pool.items() if len(vals) >= minimum}


type Medians = tuple[dict[Key, int], dict[Key, int]]


def train_month(rows: list[Window]) -> Medians:
    edges: Pool = defaultdict(list)
    blocks: Pool = defaultdict(list)
    for d in rows:
        if d.ed is None:
            continue
        wr = d.sg * (d.ed - d.wh)
        if d.bracket and 10 <= wr <= 240:
            for key in d.keys()[2:]:
                edges[key].append(wr)
        if d.bl is not None and d.supported and 50 < d.sg * (d.bl - d.ed) < 4000:
            for key in d.keys():
                blocks[key].append(d.sg * (d.bl - d.ed))
    return medians(edges, 20), medians(blocks, 15)


def fill(rows: list[Window], learned: Medians) -> None:
    edge, block = learned
    for d in rows:
        if d.ed is None:
            key = next((k for k in d.keys()[2:] if k in edge), None)
            if key is None:
                d.edge_fill = "insufficient"
                continue
            leg = edge[key]
            if d.bl is not None and d.sg * (d.bl - d.wh) <= leg:
                d.edge_fill = "conflict"
                continue
            d.ed = d.wh + d.sg * leg
            d.edge_fill = "/".join(key)
        if d.bl is None:
            key = next((k for k in d.keys() if k in block), None)
            if key is None:
                d.block_fill = "insufficient"
                continue
            # tracks.py:21–24 emits no points when the V5 block itself is absent.
            d.bl = d.ed + d.sg * block[key]
            d.block_fill = "/".join(key)


def complete(rows: dict[int, Window]) -> None:
    months: dict[str, list[Window]] = defaultdict(list)
    for d in rows.values():
        d.check_order()
        months[d.month].append(d)
    for batch in months.values():
        fill(batch, train_month(batch))
    for a in rows.values():
        if not a.ar or a.peer is None:
            continue
        d = rows.get(a.peer)
        if not d or d.ar or d.peer != a.pk or not 0 < d.event - a.event <= 172800:
            continue
        if a.bl is None or d.bl is None:
            continue
        if a.bl >= d.bl:
            for side in (a, d):
                if side.block_fill:
                    side.bl = None
                    side.block_fill = "turnaround_conflict"
        elif a.s and a.s == d.s and 300 <= d.bl - a.bl <= 86400:
            a.same = d.same = True
