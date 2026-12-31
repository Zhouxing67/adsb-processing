"""Convert project records to PEK's July evidence and restore project path objects."""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from datetime import timedelta, timezone
from typing import Any

from adsb_processing.flight.models import TimedFix
from adsb_processing.flight.reference_quality import MatchInput, TimingEvidence
from adsb_processing.flight.turnaround import XY
from adsb_processing.path_map.decomposition import (
    DecompositionConfig,
    DecompositionInput,
    RouteParts,
    slice_route,
)
from adsb_processing.pek_legacy.reference.admission import (
    Anchors,
    Sample,
    StandLocations,
    assess,
    axis,
    ground,
)
from adsb_processing.pek_legacy.reference.branch import Exact, group
from adsb_processing.pek_legacy.reference.branch import apron as apron
from adsb_processing.pek_legacy.reference.windows import (
    Medians,
    Window,
    complete,
    fill,
    train_month,
)


def _windows(
    pool: Iterable[TimingEvidence],
    aprons: Mapping[str, str],
    matches: Mapping[int, MatchInput] | None = None,
) -> dict[int, Window]:
    rows = {}
    local = timezone(timedelta(hours=8))
    for f in pool:
        # A calibrated observation retains the original interval even when its source changes.
        bracket = f.method in ("crossing", "wide_bracket") and bool(f.lower and f.upper)
        supported = f.source in ("track_observed", "track_extrapolated")
        # combine.py:117–119 takes a matched endpoint when higher-priority labels are absent.
        match = matches.get(f.pk) if matches else None
        stand = f.stand or (match.matched_stand if match else None) or ""
        runway = f.runway or (match.matched_runway if match else None) or ""
        rows[f.pk] = Window(
            f.pk,
            f.event.astimezone(local).strftime("%Y-%m"),
            f.movement == "arrival",
            runway,
            stand,
            apron(stand, aprons) if stand else "",
            int(f.event.timestamp()),
            int((f.wheel or f.event).timestamp()),
            int(f.boundary.timestamp()) if f.boundary else None,
            int(f.block.timestamp()) if f.block else None,
            bracket,
            supported,
            f.peer,
        )
    return rows


def prepare_windows(
    pool: Iterable[TimingEvidence],
    aprons: Mapping[str, str],
    matches: Mapping[int, MatchInput] | None = None,
) -> dict[int, Window]:
    rows = _windows(pool, aprons, matches)
    complete(rows)
    return rows


class HoldoutWindows:
    """Fit finish.py medians on the training partition only, before masking queries."""

    def __init__(
        self,
        pool: Iterable[TimingEvidence],
        aprons: Mapping[str, str],
        matches: Mapping[int, MatchInput],
    ):
        self.aprons = aprons
        months: dict[str, list[Window]] = defaultdict(list)
        for row in _windows(pool, aprons, matches).values():
            row.check_order()
            months[row.month].append(row)
        self.learned: dict[str, Medians] = {k: train_month(v) for k, v in months.items()}

    def predict(self, m: MatchInput) -> dict[str, Any]:
        if not m.event_time:
            return {}
        item = TimingEvidence(
            m.flight_pk,
            m.movement,
            m.event_time,
            m.stand_ref,
            m.runway_ref,
            m.wheel,
            m.boundary,
            m.block_time,
            m.block_source_tier or "missing",
            m.edge_method,
            None,
            None,
            None,
        )
        w = _windows([item], self.aprons)[m.flight_pk]
        w.check_order()
        fill([w], self.learned.get(w.month, ({}, {})))
        return dict(
            boundary_epoch=w.ed, block_epoch=w.bl, edge_fill=w.edge_fill, block_fill=w.block_fill
        )


def decompose(
    routes: list[DecompositionInput], config: DecompositionConfig
) -> Iterator[RouteParts]:
    """Input order is the PEK tie-break order, independent of project string IDs."""
    paths = [
        Exact(
            r.movement,
            r.runway_ref,
            r.apron_group,
            r.stand_ref,
            tuple(edge.id for edge in r.path.edges),
            i,
        )
        for i, r in enumerate(routes)
    ]
    for members, length in group(paths, config.ratio * 100, config.max_tail_edges):
        for i in members:
            yield slice_route(routes[i], length, clustered=len(members) > 1)


def locations(anchors: Mapping[str, XY]) -> Anchors:
    return StandLocations({s: (0, x, y, 0.0) for s, (x, y) in anchors.items()})


def assess_match(
    m: MatchInput,
    fixes: list[TimedFix],
    anchors: Anchors,
    length: float | None,
    flags: tuple[str, ...],
    w: Window | None,
) -> tuple[list[str], dict[str, Any]]:
    if not m.start_time or not m.end_time or not m.event_time:
        return ["缺原始观测或报送时窗"], {}
    if not m.stand_ref or not m.runway_ref:
        return ["od_unresolved"], {}
    if not w or w.ed is None or w.bl is None:
        return ["missing_window"], {}
    if not any(m.runway_ref in pair[:2] for pair in axis):
        return ["缺跑道轴线"], {}
    sample = Sample(
        m.movement == "arrival",
        m.stand_ref,
        m.runway_ref,
        int(m.start_time.timestamp()),
        int(m.end_time.timestamp()),
        w.bl,
        w.ed,
        m.coverage_ratio,
        m.max_gap_m,
        length,
        flags,
        w.same,
    )
    raw = (
        (int(p.timestamp.timestamp()), p.longitude, p.latitude, p.altitude_m, p.speed_kt * 1.852)
        for p in fixes
        if p.altitude_m is not None and p.speed_kt is not None
    )
    return assess(sample, ground(raw, int(m.event_time.timestamp()), sample.sg), anchors)


# combine.py:100–128, finish.py:30. The original external reports are not project columns.
TIMING_FLAGS = {
    "large_shift": "起降较原值偏移",
    "unusual_elapsed": "时长异常",
    "shared_track": "共轨主记录",
    "runway_conflict": "跑道轨迹分歧",
    "multiple_crossings": "多次越界",
    "stand_review": "机位候选分歧",
    "near_far_conflict": "近远属性冲突",
}


def flags_for(m: MatchInput) -> tuple[str, ...]:
    flags = [TIMING_FLAGS[k] for k in (m.timing_flags or ()) if k in TIMING_FLAGS]
    if m.conflict:
        flags.append("机位或跑道分歧")
    if m.time_axis and m.time_axis != m.runway_ref:
        flags.append("定时轴线分歧")
    return tuple(flags)
