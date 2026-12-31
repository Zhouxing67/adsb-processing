"""Flight header mapping and shared OD text normalization SQL fragments."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from types import MappingProxyType

from .models import FlightHeader
from .tables import FlightRow

STAND_SQL = "nullif(upper(trim(f.stand)), '')"
RUNWAY_SQL = "nullif(upper(trim(f.runway)), '')"


def _detach_json_mapping(value: object) -> Mapping[str, object]:
    """Return a shallow read-only view over a deep copy detached from ORM state."""
    if not isinstance(value, Mapping):
        return MappingProxyType({})
    return MappingProxyType(deepcopy(dict(value)))


def header_from_row(row: FlightRow) -> FlightHeader:
    """Map an already loaded ``FlightRow`` to an ORM-free ``FlightHeader`` without querying."""
    return FlightHeader(
        flight_pk=row.flight_pk,
        movement=row.movement,
        flight_id=row.flight_id,
        number=row.number,
        a_num=row.a_num,
        r_type=row.r_type,
        org_name=row.org_name,
        dst_name=row.dst_name,
        stand=row.stand,
        runway=row.runway,
        sche_dep=row.sche_dep,
        sche_arr=row.sche_arr,
        actual_dep=row.actual_dep,
        actual_arr=row.actual_arr,
        source_month=row.source_month,
        updated_at=row.updated_at,
        conflict_fields=_detach_json_mapping(row.conflict_fields),
        od_review=None if row.od_review is None else _detach_json_mapping(row.od_review),
    )
