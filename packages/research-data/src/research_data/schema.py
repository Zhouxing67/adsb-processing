"""Arrow contracts for one airport snapshot. No database or training assumptions."""

import re
from typing import Literal
from urllib.parse import quote

import pyarrow as pa

type Movement = Literal["arrival", "departure"]

ARRIVAL_EVENTS = ("aldt", "runway_exit", "aibt")
DEPARTURE_EVENTS = ("aobt", "runway_entry", "atot")


def flight_key(airport: str, movement: Movement, flight_id: str) -> str:
    """Encode the exact business ID once, independently of database and dataset versions."""
    if not re.fullmatch("[A-Z]{4}", airport):
        raise ValueError("airport must be a four-letter uppercase ICAO code")
    if movement not in ("arrival", "departure"):
        raise ValueError("invalid movement")
    return f"{airport}:{movement}:{quote(flight_id, safe='')}"


_TEXT = pa.string()
_TIME = pa.timestamp("us", tz="UTC")
_FLAG = pa.bool_()
_REASONS = pa.list_(pa.field("element", _TEXT, nullable=False))


def _od_fields(name: str) -> list[pa.Field]:
    return [
        pa.field(name, _TEXT),
        pa.field(f"{name}_conflict", _FLAG, nullable=False),
        pa.field(f"original_{name}", _TEXT),
        pa.field(f"original_{name}_known", _FLAG, nullable=False),
        pa.field(f"original_{name}_conflict", _FLAG),
        pa.field(f"{name}_revision_source", _TEXT),
        pa.field(f"{name}_revised_at", _TIME),
    ]


FLIGHTS_SCHEMA = pa.schema(
    [
        pa.field("flight_key", _TEXT, nullable=False),
        pa.field("airport", _TEXT, nullable=False),
        pa.field("movement", _TEXT, nullable=False),
        pa.field("flight_id", _TEXT, nullable=False),
        pa.field("source_month", _TEXT),
        pa.field("flight_number", _TEXT),
        pa.field("registration", _TEXT),
        pa.field("aircraft_type", _TEXT),
        pa.field("origin_name", _TEXT),
        pa.field("destination_name", _TEXT),
        pa.field("scheduled_arrival_at", _TIME),
        pa.field("scheduled_departure_at", _TIME),
        pa.field("reported_arrival_at", _TIME),
        pa.field("reported_departure_at", _TIME),
        *_od_fields("runway"),
        *_od_fields("stand"),
        pa.field("observation_count", pa.int64(), nullable=False),
        pa.field("effective_observation_count", pa.int64(), nullable=False),
        pa.field("track_start_at", _TIME),
        pa.field("track_end_at", _TIME),
        pa.field("track_role", _TEXT),
        pa.field("screening_graph_id", _TEXT),
        pa.field("screening_source_updated_at", _TIME),
        pa.field("screening_computed_at", _TIME),
        *[
            pa.field(f"{event}{suffix}", dtype)
            for event in ARRIVAL_EVENTS + DEPARTURE_EVENTS
            for suffix, dtype in (("", _TIME), ("_source", _TEXT), ("_confidence", _TEXT))
        ],
        pa.field("taxi_in_s", pa.float64()),
        pa.field("taxi_out_s", pa.float64()),
        pa.field("surface_taxi_s", pa.float64()),
        pa.field("runway_occupancy_s", pa.float64()),
        pa.field("sample_tier", _TEXT),
        pa.field("block_source_tier", _TEXT),
        pa.field("uses_post_hoc_track", _FLAG),
        pa.field("uses_paired_turnaround", _FLAG),
        pa.field("includes_deleted_fast", _FLAG),
        pa.field("timing_reasons", _REASONS),
        pa.field("timing_stand", _TEXT),
        pa.field("timing_runway", _TEXT),
        pa.field("source_updated_at", _TIME, nullable=False),
        pa.field("timing_graph_id", _TEXT),
        pa.field("timing_source_updated_at", _TIME),
        pa.field("timing_computed_at", _TIME),
        pa.field("timing_graph_matches", _FLAG),
        pa.field("timing_source_matches", _FLAG),
    ]
)

TIMING_EVENTS_SCHEMA = pa.schema(
    [
        pa.field("flight_key", _TEXT, nullable=False),
        pa.field("event", _TEXT, nullable=False),
        pa.field("event_at", _TIME),
        pa.field("evidence_present", _FLAG, nullable=False),
        pa.field("source", _TEXT),
        pa.field("method", _TEXT),
        pa.field("confidence", _TEXT),
        pa.field("lower_at", _TIME),
        pa.field("upper_at", _TIME),
        pa.field("reasons", _REASONS),
    ]
)
