"""Flight observation loading and detail queries (PostgreSQL / SQLAlchemy 2.0)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime, timezone
from itertools import groupby
from typing import Any

from sqlalchemy import BigInteger, Text, any_, cast, column, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from db import PostgresConnection

from .models import Flight, FlightObservation
from .tables import FlightRow, adsb_observations_table

_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)
_OBS = adsb_observations_table.c
_CTID = column("ctid")

type LonLat = tuple[float, float]
type Trajectory = list[LonLat]
type TrajectoriesByPk = dict[int, Trajectory]

OBSERVATION_COLUMNS = [
    "timestamp",
    "longitude",
    "latitude",
    "altitude",
    "groundspeed",
    "vertical_rate",
    "track",
    "source_month",
]

_FULL_OBS_COLUMNS = (
    _OBS.ts,
    _OBS.longitude,
    _OBS.latitude,
    _OBS.altitude,
    _OBS.groundspeed,
    _OBS.vertical_rate,
    _OBS.track,
    _OBS.source_month,
)


def _flight_base_fields(row: FlightRow) -> dict[str, Any]:
    return {
        "flight_id": row.flight_id,
        "number": row.number,
        "a_num": row.a_num,
        "r_type": row.r_type,
        "org_name": row.org_name,
        "dst_name": row.dst_name,
        "org_runway": row.org_runway,
        "dst_runway": row.dst_runway,
        "dep_stand_position": row.stand if row.movement == "departure" else None,
        "arr_stand_position": row.stand if row.movement == "arrival" else None,
        "sche_dep": row.sche_dep,
        "sche_arr": row.sche_arr,
        "actual_dep": row.actual_dep,
        "actual_arr": row.actual_arr,
    }


def _active_conflicts(row: FlightRow) -> dict[str, list[Any]]:
    stand_col = "dep_stand_position" if row.movement == "departure" else "arr_stand_position"
    result: dict[str, list[Any]] = {}
    if isinstance(row.conflict_fields, Mapping):
        for field_name, values in row.conflict_fields.items():
            if isinstance(values, list) and len(values) > 1:
                result[str(field_name)] = list(values)
    if row.number_count > 1 and "number" not in result:
        result["number"] = []
    if row.stand_count > 1 and stand_col not in result:
        result[stand_col] = []
    return result


def _od_error_for_row(row: FlightRow) -> str | None:
    od_fields = (
        ("dep_stand_position", "org_runway")
        if row.movement == "departure"
        else ("arr_stand_position", "dst_runway")
    )
    active = _active_conflicts(row)
    conflicting = [field for field in od_fields if field in active]
    return f"Conflicting OD fields: {', '.join(conflicting)}" if conflicting else None


def _build_flight(flight_row: FlightRow, obs_rows: Iterable[RowMapping]) -> Flight:
    movement = flight_row.movement
    flight_id = flight_row.flight_id
    observations = tuple(
        FlightObservation(
            flight_id=flight_id,
            timestamp=obs["ts"].astimezone(timezone.utc),
            longitude=float(obs["longitude"]),
            latitude=float(obs["latitude"]),
            metadata={
                "altitude": obs["altitude"],
                "groundspeed": obs["groundspeed"],
                "vertical_rate": obs["vertical_rate"],
                "track": obs["track"],
                "source_month": obs["source_month"],
            },
        )
        for obs in obs_rows
    )
    return Flight(
        flight_id=flight_id,
        movement=movement,
        observations=observations,
        number=flight_row.number,
        org_name=flight_row.org_name,
        dst_name=flight_row.dst_name,
        r_type=flight_row.r_type,
        a_num=flight_row.a_num,
        org_runway=flight_row.org_runway,
        dst_runway=flight_row.dst_runway,
        dep_stand_position=flight_row.stand if movement == "departure" else None,
        arr_stand_position=flight_row.stand if movement == "arrival" else None,
        sche_dep=flight_row.sche_dep,
        sche_arr=flight_row.sche_arr,
        actual_dep=flight_row.actual_dep,
        actual_arr=flight_row.actual_arr,
        od_error=_od_error_for_row(flight_row),
    )


def _load_coordinates_by_pk(
    session: Session,
    pks: Sequence[int],
) -> TrajectoriesByPk:
    """Fetch time-ordered ``(longitude, latitude)`` sequences grouped by ``flight_pk``."""
    obs_rows = session.execute(
        select(_OBS.flight_pk, _OBS.longitude, _OBS.latitude)
        .where(_OBS.flight_pk == any_(cast(list(pks), ARRAY(BigInteger))))
        .order_by(_OBS.flight_pk, _OBS.ts, _CTID)
    ).all()
    return {
        fpk: [(float(row[1]), float(row[2])) for row in group]
        for fpk, group in groupby(obs_rows, key=lambda r: int(r[0]))
    }


class FlightObservationRepository:
    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def flight(self, movement: str, identifier: str) -> Flight:
        with self._database.session() as session:
            flight_row = session.scalar(
                select(FlightRow).where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == identifier,
                )
            )
            if flight_row is None:
                raise ValueError(f"Flight not found: {movement}/{identifier}")
            obs_rows = session.execute(
                select(*_FULL_OBS_COLUMNS)
                .where(_OBS.flight_pk == flight_row.flight_pk)
                .order_by(_OBS.ts, _CTID)
            ).mappings()
            return _build_flight(flight_row, obs_rows)

    def flights_batch(
        self,
        movement: str,
        identifiers: Sequence[str],
        *,
        lightweight: bool = False,
    ) -> dict[str, Flight]:
        """Load multiple flights for one movement in two indexed queries.

        When ``lightweight=True``, fetches only ``(flight_pk, longitude, latitude)`` and
        skips per-observation metadata/timestamp parsing (ideal for map matching).
        """
        unique_ids = list(dict.fromkeys(identifiers))
        if not unique_ids:
            return {}
        with self._database.session() as session:
            flight_rows = session.scalars(
                select(FlightRow).where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == any_(cast(unique_ids, ARRAY(Text))),
                )
            ).all()
            if not flight_rows:
                return {}
            pk_to_row = {row.flight_pk: row for row in flight_rows}
            pks = list(pk_to_row.keys())

            if lightweight:
                coords_by_pk = _load_coordinates_by_pk(session, pks)
                result: dict[str, Flight] = {}
                for fpk, coords in coords_by_pk.items():
                    row = pk_to_row[fpk]
                    if coords:
                        result[row.flight_id] = Flight(
                            flight_id=row.flight_id,
                            movement=movement,
                            observations=tuple(
                                FlightObservation(
                                    flight_id=row.flight_id,
                                    timestamp=_EPOCH_UTC,
                                    longitude=lon,
                                    latitude=lat,
                                )
                                for lon, lat in coords
                            ),
                            org_runway=row.org_runway,
                            dst_runway=row.dst_runway,
                            dep_stand_position=row.stand if movement == "departure" else None,
                            arr_stand_position=row.stand if movement == "arrival" else None,
                            od_error=_od_error_for_row(row),
                        )
                return result

            obs_rows = session.execute(
                select(_OBS.flight_pk, *_FULL_OBS_COLUMNS)
                .where(_OBS.flight_pk == any_(cast(pks, ARRAY(BigInteger))))
                .order_by(_OBS.flight_pk, _OBS.ts, _CTID)
            ).mappings()
            result = {}
            for fpk, group in groupby(obs_rows, key=lambda r: int(r["flight_pk"])):
                row = pk_to_row[fpk]
                obs_list = list(group)
                if obs_list:
                    result[row.flight_id] = _build_flight(row, obs_list)
            return result

    def trajectories_batch(
        self, movement: str, identifiers: Sequence[str]
    ) -> dict[str, Trajectory]:
        """Load ordered ``(longitude, latitude)`` trajectories for multiple flights."""
        unique_ids = list(dict.fromkeys(identifiers))
        if not unique_ids:
            return {}
        with self._database.session() as session:
            flight_rows = session.execute(
                select(FlightRow.flight_pk, FlightRow.flight_id).where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == any_(cast(unique_ids, ARRAY(Text))),
                )
            ).all()
            if not flight_rows:
                return {}
            pk_to_fid = {int(fpk): str(fid) for fpk, fid in flight_rows}
            coords_by_pk = _load_coordinates_by_pk(session, list(pk_to_fid.keys()))
            return {fid: coords_by_pk.get(fpk, []) for fpk, fid in pk_to_fid.items()}

    def detail(
        self,
        movement: str,
        identifier: str,
        offset: int,
        limit: int,
    ) -> tuple[list[str], dict[str, Any], dict[str, list[Any]], list[dict[str, Any]], int]:
        with self._database.session() as session:
            flight_row = session.scalar(
                select(FlightRow).where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == identifier,
                )
            )
            if flight_row is None:
                return list(OBSERVATION_COLUMNS), {}, {}, [], 0

            fields = _flight_base_fields(flight_row)
            fields["source_month"] = flight_row.source_month

            obs_rows = session.execute(
                select(*_FULL_OBS_COLUMNS)
                .where(_OBS.flight_pk == flight_row.flight_pk)
                .order_by(_OBS.ts, _CTID)
                .limit(limit)
                .offset(offset)
            ).mappings()
            observations = [
                {
                    "timestamp": (
                        row["ts"].astimezone(timezone.utc) if row["ts"] is not None else None
                    ),
                    "longitude": row["longitude"],
                    "latitude": row["latitude"],
                    "altitude": row["altitude"],
                    "groundspeed": row["groundspeed"],
                    "vertical_rate": row["vertical_rate"],
                    "track": row["track"],
                    "source_month": row["source_month"],
                }
                for row in obs_rows
            ]
            return (
                list(OBSERVATION_COLUMNS),
                fields,
                _active_conflicts(flight_row),
                observations,
                flight_row.point_count,
            )

    def iterate(
        self,
        movement: str,
        limit: int | None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
        lightweight: bool = False,
    ) -> Iterator[Flight]:
        batch_size = 1000
        with self._database.session() as session:
            stmt = (
                select(FlightRow.flight_id)
                .where(FlightRow.movement == movement)
                .order_by(FlightRow.flight_id)
            )
            if limit is not None and not exclude_flight_ids:
                stmt = stmt.limit(limit)
            flight_ids = list(session.scalars(stmt).all())

        if exclude_flight_ids:
            flight_ids = [fid for fid in flight_ids if fid not in exclude_flight_ids]
            if limit is not None:
                flight_ids = flight_ids[:limit]

        for start in range(0, len(flight_ids), batch_size):
            chunk_ids = flight_ids[start : start + batch_size]
            loaded = self.flights_batch(movement, chunk_ids, lightweight=lightweight)
            for fid in chunk_ids:
                flight = loaded.get(fid)
                if flight is not None:
                    yield flight
