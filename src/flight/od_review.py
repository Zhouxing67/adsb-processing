"""Review match-derived suggestions and write accepted OD values into flights."""

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, Literal, TypedDict

from sqlalchemy import select, tuple_, update

from db import ConnectionProvider

from .keys import parse_flight_key
from .od_candidates import candidate_rows
from .tables import FlightRow

type ODField = Literal["stand", "runway"]
type ReviewAction = Literal["accepted", "rejected", "undo"]
type CandidatesByFlight = dict[str, list[dict[str, Any]]]


class ReviewTarget(TypedDict):
    flight_key: str
    field: ODField
    token: str


class ODReviewRepository:
    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def for_keys(self, graph: str, keys: Sequence[str]) -> CandidatesByFlight:
        if not keys:
            return {}
        rows = candidate_rows(graph)
        pairs = [pair for key in dict.fromkeys(keys) if (pair := parse_flight_key(key)) is not None]
        if not pairs:
            return {}
        with self._database.session() as session:
            result: CandidatesByFlight = {}
            for row in session.execute(
                select(rows)
                .where(tuple_(rows.c.movement, rows.c.flight_id).in_(pairs))
                .order_by(rows.c.flight_pk, rows.c.field)
            ).mappings():
                item = {
                    name: row[name]
                    for name in ("field", "value", "reason", "state", "token", "can_accept")
                }
                result.setdefault(f"{row['movement']}:{row['flight_id']}", []).append(item)
            return result

    def decide(
        self, graph: str, targets: Sequence[ReviewTarget], action: ReviewAction, *, bulk: bool
    ) -> int:
        if not targets:
            return 0
        pairs = [pair for t in targets if (pair := parse_flight_key(t["flight_key"])) is not None]
        if not pairs:
            return 0
        with self._database.session(write=True) as session:
            # Serialize flight-field writes, then validate fresh evidence and tokens.
            flights = session.scalars(
                select(FlightRow)
                .where(tuple_(FlightRow.movement, FlightRow.flight_id).in_(pairs))
                .order_by(FlightRow.flight_pk)
                .with_for_update()
            ).all()
            flight_by_key = {f"{f.movement}:{f.flight_id}": f for f in flights}
            rows = candidate_rows(graph)
            candidates = (
                session.execute(
                    select(rows).where(tuple_(rows.c.movement, rows.c.flight_id).in_(pairs))
                )
                .mappings()
                .all()
            )
            by_target = {(f"{c['movement']}:{c['flight_id']}", c["field"]): c for c in candidates}
            updated = 0
            for target in targets:
                row = by_target.get((target["flight_key"], target["field"]))
                flight = flight_by_key.get(target["flight_key"])
                if row is None or flight is None or row["token"] != target["token"]:
                    continue
                state = row["state"]
                if action == "undo":
                    if state not in ("accepted", "rejected", "recheck"):
                        continue
                elif state in ("accepted", "rejected"):
                    continue
                elif action == "accepted" and not (state == "ready" if bulk else row["can_accept"]):
                    continue
                field = target["field"]
                decisions = dict(flight.od_review or {})
                previous = decisions.get(field, {})
                now = datetime.now(timezone.utc)
                values: dict[str, Any] = {"updated_at": now}
                if action == "undo":
                    decisions.pop(field, None)
                    if previous.get("written") and state == "accepted":
                        values.update(
                            _endpoint_values(
                                field,
                                flight.movement,
                                previous.get("previous_value"),
                                now,
                            )
                        )
                        if field == "stand":
                            timestamp = previous.get("previous_stand_updated_at")
                            values["stand_updated_at"] = (
                                datetime.fromisoformat(timestamp) if timestamp else None
                            )
                            values["stand_count"] = previous.get("previous_stand_count", 0)
                else:
                    decisions[field] = {
                        "action": action,
                        "value": row["value"],
                        "graph_id": graph,
                        "evidence": row["evidence_id"],
                        "at": now.isoformat(),
                    }
                    if action == "accepted":
                        # Candidates only fill missing fields; never overwrite an existing label.
                        values.update(_endpoint_values(field, flight.movement, row["value"], now))
                        previous_value = (
                            flight.stand
                            if field == "stand"
                            else flight.org_runway
                            if flight.movement == "departure"
                            else flight.dst_runway
                        )
                        decisions[field].update(written=True, previous_value=previous_value)
                        if field == "stand":
                            timestamp = flight.stand_updated_at
                            decisions[field].update(
                                previous_stand_count=flight.stand_count,
                                previous_stand_updated_at=timestamp.isoformat()
                                if timestamp
                                else None,
                            )
                values["od_review"] = decisions or None
                session.execute(
                    update(FlightRow)
                    .where(FlightRow.flight_pk == flight.flight_pk)
                    .values(**values)
                )
                updated += 1
            return updated


def _endpoint_values(
    field: ODField, movement: str, value: str | None, now: datetime
) -> dict[str, Any]:
    if field == "stand":
        return {"stand": value, "stand_count": int(value is not None), "stand_updated_at": now}
    if movement not in ("arrival", "departure"):
        raise ValueError("未知进出港方向不能补全跑道")
    return {"org_runway" if movement == "departure" else "dst_runway": value}
