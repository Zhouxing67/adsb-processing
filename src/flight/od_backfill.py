"""Project and apply independently decoded endpoints without changing the matched path."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Literal

from sqlalchemy import and_, select, tuple_

from db import ConnectionProvider

from .keys import database_flight_key, parse_flight_key
from .tables import FlightMatchResultRow as Match
from .tables import FlightRow

type ODField = Literal["stand", "runway", "both"]


def reconcile_backfill_diagnostics(
    diagnostics: Mapping[str, Any] | None,
    *,
    stand: str | None,
    runway: str | None,
    fallback_stand: str | None = None,
    fallback_runway: str | None = None,
) -> dict[str, Any] | None:
    """Re-evaluate endpoint conflict diagnostics against updated flight labels."""
    if diagnostics is None:
        return None
    evidence = dict(diagnostics)
    phase1 = evidence.get("phase1_result")
    if phase1 == "incomplete_od":
        evidence["reported_stand"] = stand
        evidence["reported_runway"] = runway
        return evidence
    if phase1 not in ("accepted", "label_conflict"):
        return evidence
    decoded_stand = evidence.get("stand") or fallback_stand
    decoded_runways = evidence.get("runways") or tuple(
        part.strip() for part in str(fallback_runway or "").upper().split("/") if part.strip()
    )
    conflicts: list[str] = []
    if stand and stand != decoded_stand:
        conflicts.append("stand")
    if runway and runway not in decoded_runways:
        conflicts.append("runway")
    evidence["reported_stand"] = stand
    evidence["reported_runway"] = runway
    evidence["conflicts"] = conflicts
    evidence["phase1_result"] = "label_conflict" if conflicts else "accepted"
    return evidence


@dataclass(frozen=True, slots=True)
class ODSnapshot:
    flight_key: str
    stand: str | None
    runway: str | None
    decoded_stand: str | None
    decoded_runway: str | None
    match_updated_at: datetime | None
    token: str


class ODBackfill:
    def __init__(
        self,
        database: ConnectionProvider,
        graph: str,
        stands: frozenset[str],
        runways: frozenset[str],
    ) -> None:
        self.database = database
        self.graph = graph
        self.stands = stands
        self.runways = runways

    def _query(self, keys: Sequence[str], *, lock: bool):
        pairs = [pair for key in keys if (pair := parse_flight_key(key))]
        query = (
            select(FlightRow, Match)
            .join(
                Match,
                and_(
                    FlightRow.movement == Match.movement,
                    FlightRow.flight_id == Match.flight_id,
                    Match.graph_id == self.graph,
                ),
                isouter=not lock,
            )
            .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(pairs))
            .order_by(FlightRow.flight_pk)
        )
        return query.with_for_update() if lock else query

    def _snapshot(self, flight: FlightRow, match: Match | None) -> ODSnapshot:
        key = database_flight_key(flight.movement, flight.flight_id)
        runway = flight.org_runway if flight.movement == "departure" else flight.dst_runway
        stand_ref = runway_ref = None
        version = match.updated_at if match else None
        if match and match.status == "success" and match.edges_json not in (None, "", "[]"):
            evidence = match.diagnostics or {}
            if (
                evidence.get("stage") == "trajectory"
                and evidence.get("phase1_result") in ("accepted", "label_conflict", "incomplete_od")
                and evidence.get("movement") in (None, flight.movement)
            ):
                if match.stand_ref in self.stands:
                    stand_ref = match.stand_ref
                # Ordinary matching can copy the reported direction instead of inferring it.
                if match.config_json.get("trajectory_only") or not evidence.get("reported_runway"):
                    if match.runway_ref in self.runways:
                        runway_ref = match.runway_ref
        identity = (
            self.graph,
            key,
            flight.updated_at.astimezone(UTC),
            flight.stand,
            runway,
            version.astimezone(UTC) if version else None,
            stand_ref,
            runway_ref,
            match.edges_json if match else None,
        )
        token = sha256(repr(identity).encode()).hexdigest()
        return ODSnapshot(key, flight.stand, runway, stand_ref, runway_ref, version, token)

    def preview(self, keys: Sequence[str]) -> list[ODSnapshot]:
        with self.database.session() as session:
            return [self._snapshot(f, m) for f, m in session.execute(self._query(keys, lock=False))]

    def apply(self, tokens: Mapping[str, str], field: ODField) -> int:
        updated = 0
        if not tokens:
            return updated
        with self.database.session(write=True) as session:
            for flight, match in session.execute(self._query(list(tokens), lock=True)):
                item = self._snapshot(flight, match)
                if tokens.get(item.flight_key) != item.token:
                    continue
                departure = flight.movement == "departure"
                conflicts = dict(flight.conflict_fields)
                history = dict(flight.od_review or {})
                changed = False
                if field != "runway" and item.decoded_stand and item.decoded_stand != item.stand:
                    flight.stand = item.decoded_stand
                    flight.stand_count = 1
                    flight.stand_updated_at = datetime.now(UTC)
                    conflicts.pop("dep_stand_position" if departure else "arr_stand_position", None)
                    history.pop("stand", None)
                    changed = True
                if field != "stand" and item.decoded_runway and item.decoded_runway != item.runway:
                    if departure:
                        flight.org_runway = item.decoded_runway
                    else:
                        flight.dst_runway = item.decoded_runway
                    conflicts.pop("org_runway" if departure else "dst_runway", None)
                    history.pop("runway", None)
                    changed = True
                if changed:
                    flight.conflict_fields = conflicts
                    if flight.od_review:
                        flight.od_review = history
                    flight.updated_at = datetime.now(UTC)
                    if match.diagnostics is not None:
                        final_runway = flight.org_runway if departure else flight.dst_runway
                        match.diagnostics = reconcile_backfill_diagnostics(
                            match.diagnostics,
                            stand=flight.stand,
                            runway=final_runway,
                            fallback_stand=match.stand_ref,
                            fallback_runway=match.runway_ref,
                        )
                    updated += 1
        return updated
