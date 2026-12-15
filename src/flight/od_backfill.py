"""Project and apply independently decoded endpoints with conditional match invalidation."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Literal

from sqlalchemy import and_, select, tuple_

from db import ConnectionProvider
from db.connection import TransactionConnection
from utils.runway import parse_runway_refs

from .database import _UNSET, apply_flight_od_mutation
from .keys import database_flight_key, parse_flight_key
from .match_results import FlightMatchResultRepository
from .tables import FlightMatchResultRow as Match
from .tables import FlightRow

type ODField = Literal["stand", "runway", "both"]


def reconcile_backfill_diagnostics(
    diagnostics: Mapping[str, Any] | None,
    *,
    stand: str | None,
    runway: str | None,
) -> dict[str, Any] | None:
    """Refresh current conflicts without rewriting the original phase-one assessment."""
    if diagnostics is None:
        return None
    evidence = dict(diagnostics)
    decoded = evidence.get("decoded_od")
    if not isinstance(decoded, dict) or evidence.get("phase1_result") not in (
        "accepted",
        "label_conflict",
    ):
        return evidence
    conflicts: list[str] = []
    if stand and stand != decoded.get("stand"):
        conflicts.append("stand")
    if runway:
        decoded_runways = set(decoded.get("runways") or parse_runway_refs(decoded.get("runway")))
        final_runways = set(parse_runway_refs(runway))
        if not decoded_runways or not final_runways or not final_runways.issubset(decoded_runways):
            conflicts.append("runway")
    evidence["conflicts"] = conflicts
    return evidence


def should_preserve_match_after_backfill(
    match: Match | None,
    *,
    stand: str | None,
    runway: str | None,
) -> bool:
    """Preserve a formal match only when phase-1 trajectory matching remains strictly valid."""
    if match is None or match.status != "success":
        return False
    evidence = match.diagnostics
    if not isinstance(evidence, dict):
        return False
    if evidence.get("stage") != "trajectory" or evidence.get("phase1_result") != "accepted":
        return False
    decoded = evidence.get("decoded_od")
    if not isinstance(decoded, dict):
        return False
    if stand and (not match.stand_ref or stand != match.stand_ref):
        return False
    if runway:
        path_runways = set(parse_runway_refs(match.runway_ref))
        final_runways = set(parse_runway_refs(runway))
        if not path_runways or not final_runways or not final_runways.issubset(path_runways):
            return False
    reconciled = reconcile_backfill_diagnostics(evidence, stand=stand, runway=runway)
    return bool(reconciled) and not reconciled.get("conflicts")


@dataclass(frozen=True, slots=True)
class ODSnapshot:
    flight_key: str
    stand: str | None
    runway: str | None
    decoded_stand: str | None
    decoded_runway: str | None
    match_updated_at: datetime | None
    token: str
    preserves_match: bool = False


@dataclass(frozen=True, slots=True)
class ODBackfillOutcome:
    updated: int = 0
    preserved: int = 0
    invalidated: int = 0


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
                    Match.is_standard(),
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
        evidence = match.diagnostics if match and match.diagnostics else {}
        decoded = evidence.get("decoded_od")
        if (
            isinstance(decoded, dict)
            and evidence.get("phase1_result") in ("accepted", "label_conflict", "incomplete_od")
            and evidence.get("movement") in (None, flight.movement)
        ):
            if (stand := decoded.get("stand")) in self.stands:
                stand_ref = stand
            if (ref := decoded.get("runway")) in self.runways:
                runway_ref = ref
        preserves = should_preserve_match_after_backfill(
            match,
            stand=stand_ref or flight.stand,
            runway=runway_ref or runway,
        )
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
        return ODSnapshot(
            key, flight.stand, runway, stand_ref, runway_ref, version, token, preserves
        )

    def preview(self, keys: Sequence[str]) -> list[ODSnapshot]:
        with self.database.session() as session:
            return [self._snapshot(f, m) for f, m in session.execute(self._query(keys, lock=False))]

    def apply(self, tokens: Mapping[str, str], field: ODField) -> ODBackfillOutcome:
        if not tokens:
            return ODBackfillOutcome()
        preserved = 0
        invalidated_pairs: list[tuple[str, str]] = []
        now = datetime.now(UTC)
        with self.database.session(write=True) as session:
            for flight, match in session.execute(self._query(list(tokens), lock=True)):
                item = self._snapshot(flight, match)
                if tokens.get(item.flight_key) != item.token:
                    continue
                target_stand = (
                    item.decoded_stand if field != "runway" and item.decoded_stand else _UNSET
                )
                target_runway = (
                    item.decoded_runway if field != "stand" and item.decoded_runway else _UNSET
                )
                changed = apply_flight_od_mutation(
                    flight,
                    stand=target_stand,
                    runway=target_runway,
                    source="backfill",
                    now=now,
                )
                if not changed:
                    continue
                departure = flight.movement == "departure"
                final_runway = flight.org_runway if departure else flight.dst_runway
                if should_preserve_match_after_backfill(
                    match,
                    stand=flight.stand,
                    runway=final_runway,
                ):
                    match.diagnostics = reconcile_backfill_diagnostics(
                        match.diagnostics,
                        stand=flight.stand,
                        runway=final_runway,
                    )
                    preserved += 1
                else:
                    invalidated_pairs.append((flight.movement, flight.flight_id))
            if invalidated_pairs:
                session.flush()
                tx = TransactionConnection(session, database_error=self.database.database_error)
                FlightMatchResultRepository(tx).delete_many(self.graph, invalidated_pairs)
        invalidated = len(invalidated_pairs)
        return ODBackfillOutcome(
            updated=preserved + invalidated,
            preserved=preserved,
            invalidated=invalidated,
        )
