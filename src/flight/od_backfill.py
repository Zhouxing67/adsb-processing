"""Backfill each OD field from phase one or the final matched path."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Literal

from sqlalchemy import and_, select, tuple_

from db import ConnectionProvider
from db.connection import TransactionConnection
from utils.runway import parse_runway_refs

from .database import write_od_updates
from .keys import database_flight_key, parse_flight_key
from .match_results import FlightMatchResultRepository
from .od_mutation import UNSET, UnsetType, build_od_update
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
class ODBackfillPlan:
    target_stand: str | None | UnsetType
    target_runway: str | None | UnsetType
    final_stand: str | None
    final_runway: str | None
    will_change: bool
    preserves_match: bool


def plan_od_backfill(
    *,
    current_stand: str | None,
    current_runway: str | None,
    decoded_stand: str | None,
    decoded_runway: str | None,
    match: Match | None,
    field: ODField,
) -> ODBackfillPlan:
    """Compute the executable OD backfill targets, final labels, and match preservation verdict."""
    target_stand: str | None | UnsetType = (
        decoded_stand
        if field != "runway" and decoded_stand and decoded_stand != current_stand
        else UNSET
    )
    target_runway: str | None | UnsetType = (
        decoded_runway
        if field != "stand" and decoded_runway and decoded_runway != current_runway
        else UNSET
    )
    will_change = not isinstance(target_stand, UnsetType) or not isinstance(
        target_runway, UnsetType
    )
    final_stand = current_stand if isinstance(target_stand, UnsetType) else target_stand
    final_runway = current_runway if isinstance(target_runway, UnsetType) else target_runway
    preserves = (
        should_preserve_match_after_backfill(
            match,
            stand=final_stand,
            runway=final_runway,
        )
        if will_change
        else True
    )
    return ODBackfillPlan(
        target_stand=target_stand,
        target_runway=target_runway,
        final_stand=final_stand,
        final_runway=final_runway,
        will_change=will_change,
        preserves_match=preserves,
    )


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
    invalidated_keys: tuple[str, ...] = ()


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

    def _snapshot(
        self,
        flight: FlightRow,
        match: Match | None,
        *,
        field: ODField = "both",
    ) -> tuple[ODSnapshot, ODBackfillPlan]:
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
        # Keep each usable phase-one endpoint, even if it already matches the label.
        if (
            match is not None
            and match.status == "success"
            and match.edges_json
            and evidence.get("phase1_result") != "direction_mismatch"
            and evidence.get("movement") in (None, flight.movement)
        ):
            if stand_ref is None and match.stand_ref in self.stands:
                stand_ref = match.stand_ref
            if runway_ref is None and match.runway_ref in self.runways:
                runway_ref = match.runway_ref
        plan = plan_od_backfill(
            current_stand=flight.stand,
            current_runway=runway,
            decoded_stand=stand_ref,
            decoded_runway=runway_ref,
            match=match,
            field=field,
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
        snapshot = ODSnapshot(
            key,
            flight.stand,
            runway,
            stand_ref,
            runway_ref,
            version,
            token,
            plan.preserves_match,
        )
        return snapshot, plan

    def preview(self, keys: Sequence[str], *, field: ODField = "both") -> list[ODSnapshot]:
        with self.database.session() as session:
            return [
                self._snapshot(f, m, field=field)[0]
                for f, m in session.execute(self._query(keys, lock=False))
            ]

    def apply(self, tokens: Mapping[str, str], field: ODField) -> ODBackfillOutcome:
        if not tokens:
            return ODBackfillOutcome()
        preserved = 0
        updates: list[dict[str, Any]] = []
        invalidated_pairs: list[tuple[str, str]] = []
        invalidated_keys: list[str] = []
        now = datetime.now(UTC)
        with self.database.session(write=True) as session:
            for flight, match in session.execute(self._query(list(tokens), lock=True)):
                item, plan = self._snapshot(flight, match, field=field)
                if tokens.get(item.flight_key) != item.token:
                    continue
                if not plan.will_change:
                    continue
                values = build_od_update(
                    flight,
                    stand=plan.target_stand,
                    runway=plan.target_runway,
                    source="backfill",
                    now=now,
                )
                if values is None:
                    continue
                updates.append(values)
                if plan.preserves_match:
                    match.diagnostics = reconcile_backfill_diagnostics(
                        match.diagnostics,
                        stand=plan.final_stand,
                        runway=plan.final_runway,
                    )
                    preserved += 1
                else:
                    invalidated_pairs.append((flight.movement, flight.flight_id))
                    invalidated_keys.append(item.flight_key)
            write_od_updates(session, updates)
            if invalidated_pairs:
                tx = TransactionConnection(session, database_error=self.database.database_error)
                FlightMatchResultRepository(tx).delete_many(self.graph, invalidated_pairs)
        invalidated = len(invalidated_pairs)
        return ODBackfillOutcome(
            updated=preserved + invalidated,
            preserved=preserved,
            invalidated=invalidated,
            invalidated_keys=tuple(invalidated_keys),
        )
