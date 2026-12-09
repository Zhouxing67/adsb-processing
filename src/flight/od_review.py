"""Read and review the missing endpoints projected by flight_od_candidates."""

import json
from collections.abc import Sequence
from typing import Any, Literal, TypedDict

from sqlalchemy import column, table, text

from db import ConnectionProvider

type ODField = Literal["stand", "runway"]
type ReviewAction = Literal["accepted", "rejected", "undo"]


class ReviewTarget(TypedDict):
    flight_key: str
    field: ODField
    token: str


candidates = table(
    "flight_od_candidates",
    *(
        column(name)
        for name in (
            "flight_pk",
            "movement",
            "flight_id",
            "graph_id",
            "field",
            "value",
            "reason",
            "evidence_id",
            "token",
            "state",
        )
    ),
    schema="public",
)


class ODReviewRepository:
    def __init__(self, database: ConnectionProvider) -> None:
        self._database = database

    def for_keys(self, graph: str, keys: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        if not keys:
            return {}
        with self._database.session() as session:
            rows = session.execute(
                text("""
                SELECT c.movement || ':' || c.flight_id AS flight_key,
                       c.field, c.value, c.reason, c.state, c.token, c.can_accept
                FROM unnest(CAST(:keys AS text[])) k(key)
                -- Keep the page keys on the outer side of the indexed lookup.
                -- OFFSET 0 prevents flattening this back into a full candidate-view join.
                CROSS JOIN LATERAL (
                    SELECT * FROM public.flight_od_candidates
                    WHERE graph_id = :graph AND movement = split_part(k.key, ':', 1)
                      AND flight_id = substr(k.key, strpos(k.key, ':') + 1)
                    OFFSET 0
                ) c
                ORDER BY c.flight_pk, c.field
            """),
                {"keys": list(dict.fromkeys(keys)), "graph": graph},
            ).mappings()
            result: dict[str, list[dict[str, Any]]] = {}
            for row in rows:
                item = dict(row)
                result.setdefault(item.pop("flight_key"), []).append(item)
            return result

    def accepted_options(self, graph: str) -> dict[str, set[str]]:
        with self._database.session() as session:
            rows = session.execute(
                text("""
                SELECT DISTINCT c.field, c.value
                FROM public.flights f
                CROSS JOIN LATERAL (
                    SELECT field, value FROM public.flight_od_candidates
                    WHERE graph_id = :graph AND movement = f.movement AND flight_id = f.flight_id
                      AND state = 'accepted'
                    OFFSET 0
                ) c
                WHERE f.od_review IS NOT NULL
            """),
                {"graph": graph},
            )
            result: dict[str, set[str]] = {"stand": set(), "runway": set()}
            for field, value in rows:
                result[field].add(value)
            return result

    def decide(
        self, graph: str, targets: Sequence[ReviewTarget], action: ReviewAction, *, bulk: bool
    ) -> int:
        # Lock in stable order, then re-read eligibility in a fresh READ COMMITTED statement.
        # One request reviews one field per flight, preserving decisions on its other field.
        if not targets:
            return 0
        payload = json.dumps(list(targets))
        params = {"targets": payload, "graph": graph, "action": action, "bulk": bulk}
        target_sql = """
            SELECT split_part(flight_key, ':', 1) AS movement,
                   substr(flight_key, strpos(flight_key, ':') + 1) AS flight_id, field, token
            FROM jsonb_to_recordset(CAST(:targets AS jsonb))
                 AS t(flight_key text, field text, token text)
        """
        with self._database.session(write=True) as session:
            session.execute(
                text(f"""
                WITH targets AS ({target_sql})
                SELECT f.flight_pk FROM public.flights f JOIN targets USING (movement, flight_id)
                ORDER BY f.flight_pk FOR UPDATE OF f
            """),
                params,
            ).all()
            return len(
                session.execute(
                    text(f"""
                WITH targets AS ({target_sql})
                UPDATE public.flights f SET od_review = CASE WHEN :action = 'undo'
                    THEN nullif(f.od_review - c.field, '{{}}'::jsonb)
                    ELSE jsonb_set(coalesce(f.od_review, '{{}}'::jsonb), ARRAY[c.field],
                        jsonb_build_object('action', CAST(:action AS text), 'value', c.value,
                            'graph_id', c.graph_id, 'evidence', c.evidence_id, 'at', now()))
                    END
                FROM public.flight_od_candidates c
                JOIN targets USING (movement, flight_id, field, token)
                WHERE f.flight_pk = c.flight_pk AND c.graph_id = :graph
                  AND CASE WHEN :action = 'undo' THEN c.state IN ('accepted','rejected','recheck')
                           WHEN c.state IN ('accepted','rejected') THEN false
                           WHEN :action = 'rejected' THEN true
                           WHEN :bulk THEN c.state = 'ready'
                           ELSE c.can_accept
                      END
                RETURNING f.flight_pk
            """),
                    params,
                ).all()
            )
