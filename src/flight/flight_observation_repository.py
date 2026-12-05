"""Flight observation loading and detail queries (PostgreSQL)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from itertools import groupby
from typing import Any, Iterator

from db import PostgresConnection

from .models import Flight, FlightObservation

_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)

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

FLIGHT_SELECT_SQL = """
    SELECT
        flight_pk,
        movement,
        flight_id,
        number,
        a_num,
        r_type,
        org_name,
        dst_name,
        org_runway,
        dst_runway,
        CASE WHEN stand_is_overridden THEN stand_override ELSE raw_stand_position END
            AS effective_stand,
        stand_is_overridden,
        conflict_fields,
        sche_dep,
        sche_arr,
        actual_dep,
        actual_arr,
        start_time,
        end_time,
        point_count,
        number_count,
        CASE WHEN stand_is_overridden THEN
            CASE WHEN stand_override IS NULL THEN 0 ELSE 1 END
        ELSE stand_count END AS effective_stand_count,
        source_month
    FROM public.flights
"""


def _flight_base_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    movement = str(row["movement"])
    effective_stand = row["effective_stand"]
    return {
        "flight_id": str(row["flight_id"]),
        "number": row["number"],
        "a_num": row["a_num"],
        "r_type": row["r_type"],
        "org_name": row["org_name"],
        "dst_name": row["dst_name"],
        "org_runway": row["org_runway"],
        "dst_runway": row["dst_runway"],
        "dep_stand_position": effective_stand if movement == "departure" else None,
        "arr_stand_position": effective_stand if movement == "arrival" else None,
        "sche_dep": row["sche_dep"],
        "sche_arr": row["sche_arr"],
        "actual_dep": row["actual_dep"],
        "actual_arr": row["actual_arr"],
    }


def _active_conflicts(row: Mapping[str, Any]) -> dict[str, list[Any]]:
    movement = str(row["movement"])
    stand_col = "dep_stand_position" if movement == "departure" else "arr_stand_position"
    stand_overridden = bool(row.get("stand_is_overridden"))
    raw_conflicts = row.get("conflict_fields")
    result: dict[str, list[Any]] = {}
    if isinstance(raw_conflicts, Mapping):
        for field_name, values in raw_conflicts.items():
            if stand_overridden and field_name == stand_col:
                continue
            if isinstance(values, list) and len(values) > 1:
                result[str(field_name)] = list(values)
    if int(row.get("number_count") or 0) > 1 and "number" not in result:
        result["number"] = []
    if (
        not stand_overridden
        and int(row.get("effective_stand_count") or 0) > 1
        and stand_col not in result
    ):
        result[stand_col] = []
    return result


def _od_error_for_row(row: Mapping[str, Any]) -> str | None:
    movement = str(row["movement"])
    od_fields = (
        ("dep_stand_position", "org_runway")
        if movement == "departure"
        else ("arr_stand_position", "dst_runway")
    )
    active = _active_conflicts(row)
    conflicting = [field for field in od_fields if field in active]
    return f"Conflicting OD fields: {', '.join(conflicting)}" if conflicting else None


def _build_flight_from_db(
    flight_row: Mapping[str, Any],
    obs_rows: Iterable[Mapping[str, Any]],
) -> Flight:
    movement = str(flight_row["movement"])
    flight_id = str(flight_row["flight_id"])
    effective_stand = flight_row["effective_stand"]
    observations = tuple(
        FlightObservation.from_trusted(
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
    return Flight.from_database(
        flight_id=flight_id,
        movement=movement,
        observations=observations,
        number=flight_row["number"],
        org_name=flight_row["org_name"],
        dst_name=flight_row["dst_name"],
        r_type=flight_row["r_type"],
        a_num=flight_row["a_num"],
        org_runway=flight_row["org_runway"],
        dst_runway=flight_row["dst_runway"],
        dep_stand_position=effective_stand if movement == "departure" else None,
        arr_stand_position=effective_stand if movement == "arrival" else None,
        sche_dep=flight_row["sche_dep"],
        sche_arr=flight_row["sche_arr"],
        actual_dep=flight_row["actual_dep"],
        actual_arr=flight_row["actual_arr"],
        od_error=_od_error_for_row(flight_row),
    )


class FlightObservationRepository:
    def __init__(self, database: PostgresConnection) -> None:
        self._database = database

    def flight(self, movement: str, identifier: str) -> Flight:
        with self._database.connection() as connection:
            flight_row = connection.execute(
                f"{FLIGHT_SELECT_SQL} WHERE movement = :movement AND flight_id = :flight_id",
                {"movement": movement, "flight_id": identifier},
            ).mappings().fetchone()
            if flight_row is None:
                raise ValueError(f"Flight not found: {movement}/{identifier}")
            obs_rows = connection.execute(
                """
                SELECT ts, longitude, latitude, altitude, groundspeed,
                       vertical_rate, track, source_month
                FROM public.adsb_observations
                WHERE flight_pk = :flight_pk
                ORDER BY ts, ctid
                """,
                {"flight_pk": flight_row["flight_pk"]},
            ).mappings()
            return _build_flight_from_db(flight_row, obs_rows)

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
        with self._database.connection() as connection:
            flight_rows = connection.execute(
                f"{FLIGHT_SELECT_SQL} "
                "WHERE movement = :movement AND flight_id = ANY(:flight_ids)",
                {"movement": movement, "flight_ids": unique_ids},
            ).mappings().fetchall()
            if not flight_rows:
                return {}
            pk_to_row: dict[int, Mapping[str, Any]] = {
                int(row["flight_pk"]): row for row in flight_rows
            }
            if lightweight:
                obs_tuples = connection.execute(
                    """
                    SELECT flight_pk, longitude, latitude
                    FROM public.adsb_observations
                    WHERE flight_pk = ANY(:flight_pks)
                    ORDER BY flight_pk, ts, ctid
                    """,
                    {"flight_pks": list(pk_to_row.keys())},
                ).fetchall()
                result: dict[str, Flight] = {}
                for fpk, group in groupby(obs_tuples, key=lambda r: int(r[0])):
                    row_meta = pk_to_row[fpk]
                    fid = str(row_meta["flight_id"])
                    effective_stand = row_meta["effective_stand"]
                    observations = tuple(
                        FlightObservation.from_trusted(
                            flight_id=fid,
                            timestamp=_EPOCH_UTC,
                            longitude=float(row[1]),
                            latitude=float(row[2]),
                        )
                        for row in group
                    )
                    if observations:
                        result[fid] = Flight.from_database(
                            flight_id=fid,
                            movement=movement,
                            observations=observations,
                            org_runway=row_meta["org_runway"],
                            dst_runway=row_meta["dst_runway"],
                            dep_stand_position=effective_stand if movement == "departure" else None,
                            arr_stand_position=effective_stand if movement == "arrival" else None,
                            od_error=_od_error_for_row(row_meta),
                        )
                return result

            obs_rows = connection.execute(
                """
                SELECT flight_pk, ts, longitude, latitude, altitude, groundspeed,
                       vertical_rate, track, source_month
                FROM public.adsb_observations
                WHERE flight_pk = ANY(:flight_pks)
                ORDER BY flight_pk, ts, ctid
                """,
                {"flight_pks": list(pk_to_row.keys())},
            ).mappings()
            result = {}
            for fpk, group in groupby(obs_rows, key=lambda r: int(r["flight_pk"])):
                row_meta = pk_to_row[fpk]
                obs_list = list(group)
                if obs_list:
                    result[str(row_meta["flight_id"])] = _build_flight_from_db(row_meta, obs_list)
            return result

    def trajectories_batch(
        self, movement: str, identifiers: Sequence[str]
    ) -> dict[str, list[tuple[float, float]]]:
        """Load ordered ``(longitude, latitude)`` trajectories for multiple flights."""
        unique_ids = list(dict.fromkeys(identifiers))
        if not unique_ids:
            return {}
        with self._database.connection() as connection:
            flight_rows = connection.execute(
                "SELECT flight_pk, flight_id FROM public.flights "
                "WHERE movement = :movement AND flight_id = ANY(:flight_ids)",
                {"movement": movement, "flight_ids": unique_ids},
            ).fetchall()
            if not flight_rows:
                return {}
            pk_to_fid: dict[int, str] = {int(row[0]): str(row[1]) for row in flight_rows}
            obs_rows = connection.execute(
                """
                SELECT flight_pk, longitude, latitude
                FROM public.adsb_observations
                WHERE flight_pk = ANY(:flight_pks)
                ORDER BY flight_pk, ts, ctid
                """,
                {"flight_pks": list(pk_to_fid.keys())},
            ).fetchall()
            result: dict[str, list[tuple[float, float]]] = {fid: [] for fid in pk_to_fid.values()}
            for fpk, group in groupby(obs_rows, key=lambda r: int(r[0])):
                fid = pk_to_fid[fpk]
                result[fid] = [(float(row[1]), float(row[2])) for row in group]
            return result

    def detail(
        self,
        movement: str,
        identifier: str,
        offset: int,
        limit: int,
    ) -> tuple[list[str], dict[str, Any], dict[str, list[Any]], list[dict[str, Any]], int]:
        with self._database.connection() as connection:
            flight_row = connection.execute(
                f"{FLIGHT_SELECT_SQL} WHERE movement = :movement AND flight_id = :flight_id",
                {"movement": movement, "flight_id": identifier},
            ).mappings().fetchone()
            if flight_row is None:
                return list(OBSERVATION_COLUMNS), {}, {}, [], 0

            fields = _flight_base_fields(flight_row)
            fields["source_month"] = flight_row["source_month"]

            total = int(flight_row["point_count"])

            obs_rows = connection.execute(
                """
                SELECT ts, longitude, latitude, altitude, groundspeed,
                       vertical_rate, track, source_month
                FROM public.adsb_observations
                WHERE flight_pk = :flight_pk
                ORDER BY ts, ctid
                LIMIT :limit OFFSET :offset
                """,
                {
                    "flight_pk": flight_row["flight_pk"],
                    "limit": limit,
                    "offset": offset,
                },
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
            inconsistent = _active_conflicts(flight_row)
            return list(OBSERVATION_COLUMNS), fields, inconsistent, observations, total

    def iterate(
        self,
        movement: str,
        limit: int | None,
        *,
        exclude_flight_ids: set[str] | frozenset[str] | None = None,
        lightweight: bool = False,
    ) -> Iterator[Flight]:
        batch_size = 1000
        with self._database.connection() as connection:
            sql = (
                "SELECT flight_id FROM public.flights "
                "WHERE movement = :movement ORDER BY flight_id"
            )
            params: dict[str, Any] = {"movement": movement}
            if limit is not None and not exclude_flight_ids:
                sql += " LIMIT :limit"
                params["limit"] = limit
            flight_ids = [str(row[0]) for row in connection.execute(sql, params).fetchall()]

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
