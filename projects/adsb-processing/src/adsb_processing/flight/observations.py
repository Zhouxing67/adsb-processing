"""Flight observation loading and detail queries (PostgreSQL / SQLAlchemy 2.0)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import batched, groupby
from typing import Any, Literal

from sqlalchemy import BigInteger, Select, Text, any_, cast, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from adsb_processing.db import ConnectionProvider
from adsb_processing.db.connection import TransactionConnection

from .header import header_from_row
from .match_results import FlightMatchResultRepository
from .models import Flight, FlightHeader, FlightObservation, MatchPoint, MatchTrack, TimedFix
from .surface_builds import mark_surface_stale
from .tables import FlightRow, adsb_observations_table

FLIGHT_READ_BATCH_SIZE = 1000
TIME_TRACK_BATCH_SIZE = 4000
TIME_TRACK_YIELD_PER = 8192
RK_STEP = 1024
_OBS = adsb_observations_table.c


type ObservationDetail = tuple[
    list[str], dict[str, Any], dict[str, list[Any]], list[dict[str, Any]], int
]
type LonLat = tuple[float, float]
type Trajectory = list[LonLat]
type ObservationOrderRow = tuple[int, int, float, float]


@dataclass(frozen=True, slots=True)
class _LogicalPointGroup:
    coord: LonLat
    rk: int
    observation_ids: tuple[int, ...]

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


def _flight_base_fields(header: FlightHeader) -> dict[str, Any]:
    return {
        "flight_id": header.flight_id,
        "number": header.number,
        "a_num": header.a_num,
        "r_type": header.r_type,
        "org_name": header.org_name,
        "dst_name": header.dst_name,
        "runway": header.runway,
        "stand": header.stand,
        "sche_dep": header.sche_dep,
        "sche_arr": header.sche_arr,
        "actual_dep": header.actual_dep,
        "actual_arr": header.actual_arr,
    }


def _active_conflicts(header: FlightHeader) -> dict[str, list[Any]]:
    result: dict[str, list[Any]] = {}
    for field_name in ("stand", "runway"):
        values = header.conflict_fields.get(field_name)
        if isinstance(values, list) and len(values) > 1:
            result[field_name] = deepcopy(values)
    return result


def _od_error_for_header(header: FlightHeader) -> str | None:
    active = _active_conflicts(header)
    conflicting = [field for field in ("stand", "runway") if field in active]
    return f"Conflicting OD fields: {', '.join(conflicting)}" if conflicting else None


def _build_flight(header: FlightHeader, obs_rows: Iterable[RowMapping]) -> Flight:
    flight_id = header.flight_id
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
        movement=header.movement,
        observations=observations,
        number=header.number,
        org_name=header.org_name,
        dst_name=header.dst_name,
        r_type=header.r_type,
        a_num=header.a_num,
        stand=header.stand,
        runway=header.runway,
        sche_dep=header.sche_dep,
        sche_arr=header.sche_arr,
        actual_dep=header.actual_dep,
        actual_arr=header.actual_arr,
        od_error=_od_error_for_header(header),
    )


def _ordered_coordinates(pks: Sequence[int]) -> Select:
    return (
        select(_OBS.flight_pk, _OBS.longitude, _OBS.latitude)
        .where(
            _OBS.flight_pk == any_(cast(list(pks), ARRAY(BigInteger))),
            ~_OBS.deleted,
        )
        .order_by(_OBS.flight_pk, _OBS.rk, _OBS.ts, _OBS.observation_id)
    )


def time_tracks(
    session: Session,
    airport: str,
    keys: set[int],
    *,
    active_only: bool,
    min_speed_kt: float | None = None,
) -> Iterator[tuple[int, list[TimedFix]]]:
    """Stream real-time-ordered fixes for one airport, preserving duplicates and timezone."""
    if not keys:
        return
    # Batch sorted flight_pks so PostgreSQL uses idx_adsb_observations_raw_flight_ts
    # without sorting the entire observations table.
    clauses = [
        "o.flight_pk = ANY(:keys)",
        "CASE WHEN f.movement='arrival' THEN f.dst_name ELSE f.org_name END=:airport",
    ]
    if min_speed_kt is not None:
        clauses.append("o.groundspeed >= :min_speed_kt")
    if active_only:
        clauses.append("NOT o.deleted")
    query = text(
        "SELECT o.flight_pk,o.ts,o.longitude,o.latitude,o.groundspeed,o.altitude,o.deleted "
        "FROM public.adsb_observations o JOIN public.flights f USING (flight_pk) "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY o.flight_pk,o.ts,o.observation_id"
    ).execution_options(yield_per=TIME_TRACK_YIELD_PER)
    for chunk in batched(sorted(keys), TIME_TRACK_BATCH_SIZE):
        params: dict[str, Any] = {"keys": list(chunk), "airport": airport}
        if min_speed_kt is not None:
            params["min_speed_kt"] = min_speed_kt
        rows = session.execute(query, params)
        for pk, group in groupby(rows, key=lambda row: row[0]):
            yield pk, [TimedFix(*row[1:]) for row in group]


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
            header = header_from_row(flight_row)
            obs_rows = session.execute(
                select(*_FULL_OBS_COLUMNS)
                .where(_OBS.flight_pk == header.flight_pk, ~_OBS.deleted)
                .order_by(_OBS.rk, _OBS.ts, _OBS.observation_id)
            ).mappings()
            return _build_flight(header, obs_rows)

    def chronological_flights_batch(
        self, movement: str, identifiers: Sequence[str]
    ) -> dict[str, Flight]:
        """Read active observations in event order, retaining repeated positions.

        Like match_tracks_batch, omit unknown flights and those with no active points.
        Unlike the matcher feed, use real timestamps and ignore logical point ranks.
        """
        unique_ids = list(dict.fromkeys(identifiers))
        if not unique_ids:
            return {}
        with self._database.session() as session:
            flights = session.scalars(
                select(FlightRow).where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == any_(cast(unique_ids, ARRAY(Text))),
                )
            )
            by_pk = {row.flight_pk: header_from_row(row) for row in flights}
            if not by_pk:
                return {}
            query = (
                select(_OBS.flight_pk, *_FULL_OBS_COLUMNS)
                .where(
                    _OBS.flight_pk == any_(cast(list(by_pk), ARRAY(BigInteger))),
                    ~_OBS.deleted,
                )
                .order_by(_OBS.flight_pk, _OBS.ts, _OBS.observation_id)
            )
            rows = session.execute(query).mappings()
            return {
                by_pk[pk].flight_id: _build_flight(by_pk[pk], points)
                for pk, points in groupby(rows, key=lambda row: row["flight_pk"])
            }

    def match_tracks_batch(
        self,
        movement: str,
        identifiers: Sequence[str],
    ) -> dict[str, MatchTrack]:
        """Load multiple logical-order spatial tracks for map matching."""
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
            pk_to_header = {row.flight_pk: header_from_row(row) for row in flight_rows}
            query = _ordered_coordinates(list(pk_to_header)).add_columns(_OBS.track)
            result: dict[str, MatchTrack] = {}
            for fpk, points in groupby(session.execute(query), key=lambda r: int(r[0])):
                header = pk_to_header[fpk]
                result[header.flight_id] = MatchTrack(
                    flight_id=header.flight_id,
                    movement=movement,
                    points=tuple(
                        MatchPoint(
                            longitude=float(lon),
                            latitude=float(lat),
                            track=float(track) if track is not None else None,
                        )
                        for _, lon, lat, track in points
                    ),
                    stand=header.stand,
                    runway=header.runway,
                    od_error=_od_error_for_header(header),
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
        *,
        raw: bool = False,
    ) -> ObservationDetail:
        with self._database.session() as session:
            flight_row = session.scalar(
                select(FlightRow).where(
                    FlightRow.movement == movement,
                    FlightRow.flight_id == identifier,
                )
            )
            if flight_row is None:
                return list(OBSERVATION_COLUMNS), {}, {}, [], 0
            header = header_from_row(flight_row)

        return self.detail_for_header(header, raw=raw)

    def detail_for_header(self, header: FlightHeader, *, raw: bool) -> ObservationDetail:
        with self._database.session() as session:
            fields = _flight_base_fields(header)
            fields["source_month"] = header.source_month

            query = select(*_FULL_OBS_COLUMNS, _OBS.deleted).where(
                _OBS.flight_pk == header.flight_pk
            )
            if raw:
                query = query.order_by(_OBS.ts, _OBS.observation_id)
            else:
                query = query.where(~_OBS.deleted).order_by(_OBS.rk, _OBS.ts, _OBS.observation_id)
            obs_rows = session.execute(query).mappings()
            observations: list[dict[str, Any]] = [
                {
                    "observation_id": str(row["observation_id"]),
                    "deleted": row["deleted"],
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
            if not raw:
                # Equal coordinates share rk. Within a group the earliest ts/id represents it.
                groups: dict[LonLat, dict[str, Any]] = {}
                for record in observations:
                    coord: LonLat = (record["longitude"], record["latitude"])
                    representative = groups.setdefault(coord, record)
                    representative["record_count"] = representative.get("record_count", 0) + 1
                observations = list(groups.values())
            return (
                ["deleted", *OBSERVATION_COLUMNS]
                if raw else [*OBSERVATION_COLUMNS, "record_count"],
                fields,
                _active_conflicts(header),
                observations,
                len(observations),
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
        """Delete or relocate a logical point (same lon/lat), updating summaries and cache."""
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
                select(_OBS.observation_id, _OBS.rk, _OBS.longitude, _OBS.latitude)
                .where(_OBS.flight_pk == flight.flight_pk, ~_OBS.deleted)
                .order_by(_OBS.rk, _OBS.ts, _OBS.observation_id)
            ).all()
            points: list[ObservationOrderRow] = []
            target_coord: LonLat | None = None
            for row in rows:
                obs_id = int(row[0])
                rk_val = row[1]
                assert rk_val is not None
                lon, lat = float(row[2]), float(row[3])
                points.append((obs_id, int(rk_val), lon, lat))
                if obs_id == observation_id:
                    target_coord = (lon, lat)
            if target_coord is None:
                raise KeyError("未知观测点")
            if anchor_id is None:
                target_lon, target_lat = target_coord
                session.execute(
                    update(adsb_observations_table)
                    .where(
                        _OBS.flight_pk == flight.flight_pk,
                        ~_OBS.deleted,
                        _OBS.longitude == target_lon,
                        _OBS.latitude == target_lat,
                    )
                    .values(deleted=True)
                )
                summary = session.execute(
                    select(
                        func.min(_OBS.ts),
                        func.max(_OBS.ts),
                        func.count(),
                        func.count(func.distinct(func.row(_OBS.longitude, _OBS.latitude))),
                    ).where(_OBS.flight_pk == flight.flight_pk, ~_OBS.deleted)
                ).one()
                flight.start_time, flight.end_time = summary[0], summary[1]
                flight.point_count, flight.effective_point_count = int(summary[2]), int(summary[3])
            else:
                changes = relocate_rk(points, observation_id, anchor_id, placement)
                if not changes:
                    return
                ids_by_rk: dict[int, list[int]] = {}
                for point_id, new_rk in changes.items():
                    ids_by_rk.setdefault(new_rk, []).append(point_id)
                for new_rk, point_ids in ids_by_rk.items():
                    session.execute(
                        update(adsb_observations_table)
                        .where(
                            _OBS.flight_pk == flight.flight_pk,
                            _OBS.observation_id == any_(cast(point_ids, ARRAY(BigInteger))),
                        )
                        .values(rk=new_rk)
                    )
            flight.updated_at = datetime.now(timezone.utc)
            FlightMatchResultRepository(TransactionConnection(session)).delete_many(
                None, [(movement, identifier)]
            )
            airport = flight.dst_name if flight.movement == "arrival" else flight.org_name
            if airport:
                mark_surface_stale(session, airport=airport, reason="observations_edited")

    def iterate(
        self,
        movement: str,
        limit: int | None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
    ) -> Iterator[MatchTrack]:
        for batch in self.iterate_batches(movement, limit, exclude_flight_ids=exclude_flight_ids):
            yield from batch

    def iterate_batches(
        self,
        movement: str,
        limit: int | None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
    ) -> Iterator[list[MatchTrack]]:
        batch_size = FLIGHT_READ_BATCH_SIZE
        with self._database.session() as session:
            stmt = (
                select(FlightRow.flight_id)
                .where(
                    FlightRow.movement == movement,
                    FlightRow.start_time.is_not(None),
                    FlightRow.end_time.is_not(None),
                )
                .order_by(FlightRow.flight_id)
            )
            if exclude_flight_ids:
                excluded = func.unnest(cast(list(exclude_flight_ids), ARRAY(Text))).column_valued(
                    "excluded_id"
                )
                stmt = stmt.where(
                    ~select(excluded).where(excluded == FlightRow.flight_id).exists()
                )
            if limit is not None:
                stmt = stmt.limit(limit)
            flight_ids = list(session.scalars(stmt).all())

        for start in range(0, len(flight_ids), batch_size):
            chunk_ids = flight_ids[start : start + batch_size]
            loaded = self.match_tracks_batch(movement, chunk_ids)
            yield [loaded[fid] for fid in chunk_ids if fid in loaded]


def _group_logical_points(points: Sequence[ObservationOrderRow]) -> list[_LogicalPointGroup]:
    by_coord: dict[LonLat, tuple[int, list[int]]] = {}
    for obs_id, rk, lon, lat in points:
        coord = (lon, lat)
        entry = by_coord.get(coord)
        if entry is None:
            by_coord[coord] = (rk, [obs_id])
        else:
            entry[1].append(obs_id)
    return [
        _LogicalPointGroup(coord=coord, rk=rk, observation_ids=tuple(obs_ids))
        for coord, (rk, obs_ids) in by_coord.items()
    ]


def relocate_rk(
    points: Sequence[ObservationOrderRow],
    observation_id: int,
    anchor_id: int,
    placement: Literal["before", "after"],
) -> dict[int, int]:
    """Relocate a logical point (same lon/lat) using sparse BIGINT rk with midpoint spacing."""
    if anchor_id == observation_id:
        raise ValueError("目标点不能是自身")
    obs_rk = {obs_id: rk for obs_id, rk, _, _ in points}
    if observation_id not in obs_rk:
        raise KeyError("未知观测点")
    if anchor_id not in obs_rk:
        raise KeyError("未知目标观测点")

    groups = _group_logical_points(points)
    coord_by_obs = {
        obs_id: group.coord for group in groups for obs_id in group.observation_ids
    }
    moved_coord = coord_by_obs[observation_id]
    anchor_coord = coord_by_obs[anchor_id]
    if moved_coord == anchor_coord:
        return {}

    moved_group = next(group for group in groups if group.coord == moved_coord)
    remaining = [group for group in groups if group.coord != moved_coord]
    anchor_index = next(i for i, group in enumerate(remaining) if group.coord == anchor_coord)
    target_index = anchor_index + int(placement == "after")
    reordered = [*remaining[:target_index], moved_group, *remaining[target_index:]]
    if [group.coord for group in reordered] == [group.coord for group in groups]:
        return {}

    prev_rk = reordered[target_index - 1].rk if target_index > 0 else None
    next_rk = reordered[target_index + 1].rk if target_index + 1 < len(reordered) else None
    if prev_rk is None:
        assert next_rk is not None
        new_rk = next_rk - RK_STEP
        return {obs_id: new_rk for obs_id in moved_group.observation_ids}
    if next_rk is None:
        new_rk = prev_rk + RK_STEP
        return {obs_id: new_rk for obs_id in moved_group.observation_ids}
    if next_rk - prev_rk >= 2:
        new_rk = prev_rk + (next_rk - prev_rk) // 2
        return {obs_id: new_rk for obs_id in moved_group.observation_ids}

    # No integer gap left between neighbors: rebalance all logical points in this flight.
    changes: dict[int, int] = {}
    for index, group in enumerate(reordered):
        assigned_rk = index * RK_STEP
        for obs_id in group.observation_ids:
            if obs_rk[obs_id] != assigned_rk:
                changes[obs_id] = assigned_rk
    return changes
