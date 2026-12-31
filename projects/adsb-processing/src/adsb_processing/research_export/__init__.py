"""Read-only producer adapter for research snapshots."""

from .publish import publish_snapshot
from .reader import FlightSnapshot, read_flight_snapshot

__all__ = ["FlightSnapshot", "publish_snapshot", "read_flight_snapshot"]
