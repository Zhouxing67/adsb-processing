"""Flight observation loading and detail queries (PostgreSQL / SQLAlchemy 2.0)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from itertools import groupby
from typing import Any, Literal

from sqlalchemy import BigInteger, Select, Text, any_, cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import RowMapping

from db import ConnectionProvider

from .models import Flight, FlightObservation
from .tables import FlightMatchResultRow, FlightRow, adsb_observations_table

FLIGHT_READ_BATCH_SIZE = 1000
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)
_OBS = adsb_observations_table.c


type LonLat = tuple[float, float]
type Trajectory = list[LonLat]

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
    _OBS.observation_id,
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


def _ordered_coordinates(pks: Sequence[int]) -> Select:
    return (
        select(_OBS.flight_pk, _OBS.longitude, _OBS.latitude)
        .where(_OBS.flight_pk == any_(cast(list(pks), ARRAY(BigInteger))))
        .order_by(_OBS.flight_pk, _OBS.ts, _OBS.observation_id)
    )


class FlightObservationRepository:
    def __init__(self, database: ConnectionProvider) -> None:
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
                .order_by(_OBS.ts, _OBS.observation_id)
            ).mappings()
            return _build_flight(flight_row, obs_rows)

    def flights_batch(
        self,
        movement: str,
        identifiers: Sequence[str],
    ) -> dict[str, Flight]:
        """Load multiple flights for one movement with lightweight coordinates for map matching."""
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
            query = _ordered_coordinates(list(pk_to_row)).add_columns(_OBS.track)
            result: dict[str, Flight] = {}
            for fpk, points in groupby(session.execute(query), key=lambda r: int(r[0])):
                row = pk_to_row[fpk]
                result[row.flight_id] = Flight(
                    flight_id=row.flight_id,
                    movement=movement,
                    observations=tuple(
                        FlightObservation(
                            flight_id=row.flight_id,
                            timestamp=_EPOCH_UTC,
                            longitude=float(lon),
                            latitude=float(lat),
                            metadata={"track": track} if track is not None else {},
                        )
                        for _, lon, lat, track in points
                    ),
                    org_runway=row.org_runway,
                    dst_runway=row.dst_runway,
                    dep_stand_position=row.stand if movement == "departure" else None,
                    arr_stand_position=row.stand if movement == "arrival" else None,
                    od_error=_od_error_for_row(row),
                )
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
            rows = session.execute(_ordered_coordinates(list(pk_to_fid)))
            coords_by_pk = {
                fpk: [(float(lon), float(lat)) for _, lon, lat in group]
                for fpk, group in groupby(rows, key=lambda r: int(r[0]))
            }
            return {fid: coords_by_pk.get(fpk, []) for fpk, fid in pk_to_fid.items()}

    def detail(
        self,
        movement: str,
        identifier: str,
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
                .order_by(_OBS.ts, _OBS.observation_id)
            ).mappings()
            observations = [
                {
                    "observation_id": str(row["observation_id"]),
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

    def edit(
        self,
        movement: str,
        identifier: str,
        observation_id: int,
        *,
        anchor_id: int | None = None,
        placement: Literal["before", "after"] = "before",
    ) -> None:
        """Delete or relocate a point, refreshing summaries and invalidating all graph results."""
        with self._database.session(write=True) as session:
            flight = session.scalar(
                select(FlightRow)
                .where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == identifier,
                )
                .with_for_update()
            )
            if flight is None:
                raise KeyError("未知航班")
            rows = session.execute(
                select(_OBS.observation_id, _OBS.ts)
                .where(_OBS.flight_pk == flight.flight_pk)
                .order_by(_OBS.ts, _OBS.observation_id)
            ).all()
            points = [(int(row[0]), row[1]) for row in rows]
            if observation_id not in {point[0] for point in points}:
                raise KeyError("未知观测点")
            if anchor_id is None:
                session.execute(
                    delete(adsb_observations_table).where(
                        _OBS.flight_pk == flight.flight_pk,
                        _OBS.observation_id == observation_id,
                    )
                )
            else:
                changes = relocate_timestamps(points, observation_id, anchor_id, placement)
                if not changes:
                    return
                for point_id, timestamp in changes.items():
                    session.execute(
                        update(adsb_observations_table)
                        .where(
                            _OBS.flight_pk == flight.flight_pk,
                            _OBS.observation_id == point_id,
                        )
                        .values(ts=timestamp)
                    )
            summary = session.execute(
                select(
                    func.min(_OBS.ts),
                    func.max(_OBS.ts),
                    func.count(),
                    func.count(func.distinct(func.row(_OBS.longitude, _OBS.latitude))),
                ).where(_OBS.flight_pk == flight.flight_pk)
            ).one()
            flight.start_time, flight.end_time = summary[0], summary[1]
            flight.point_count, flight.effective_point_count = int(summary[2]), int(summary[3])
            flight.updated_at = datetime.now(timezone.utc)
            session.execute(
                delete(FlightMatchResultRow).where(
                    FlightMatchResultRow.movement == movement,
                    FlightMatchResultRow.flight_id == identifier,
                )
            )

    def iterate(
        self,
        movement: str,
        limit: int | None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
    ) -> Iterator[Flight]:
        for batch in self.iterate_batches(movement, limit, exclude_flight_ids=exclude_flight_ids):
            yield from batch

    def iterate_batches(
        self,
        movement: str,
        limit: int | None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
    ) -> Iterator[list[Flight]]:
        batch_size = FLIGHT_READ_BATCH_SIZE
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
            loaded = self.flights_batch(movement, chunk_ids)
            yield [loaded[fid] for fid in chunk_ids if fid in loaded]


def relocate_timestamps(
    points: Sequence[tuple[int, datetime]],
    observation_id: int,
    anchor_id: int,
    placement: Literal["before", "after"],
) -> dict[int, datetime]:
    """Keep unaffected relative order, shifting only collisions after the inserted point."""
    original = dict(points)
    if anchor_id == observation_id:
        raise ValueError("目标点不能是自身")
    if anchor_id not in original:
        raise KeyError("未知目标观测点")
    ordered = [point_id for point_id, _ in points if point_id != observation_id]
    index = ordered.index(anchor_id) + int(placement == "after")
    ordered.insert(index, observation_id)
    if ordered == [point_id for point_id, _ in points]:
        return {}
    previous = original[ordered[index - 1]] if index else None
    following = original[ordered[index + 1]] if index + 1 < len(ordered) else None
    tick = timedelta(microseconds=1)
    if previous is None:
        assert following is not None
        timestamp = following - timedelta(seconds=1)
    elif following is None:
        timestamp = previous + timedelta(seconds=1)
    else:
        timestamp = previous + max(tick, (following - previous) // 2)
    changes = {observation_id: timestamp}
    for point_id in ordered[index + 1 :]:
        if original[point_id] > timestamp:
            break
        timestamp += tick
        changes[point_id] = timestamp
    return changes
