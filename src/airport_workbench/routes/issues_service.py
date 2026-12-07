"""Archived matching-issue management service for the workbench."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from flight.flight_repository import FlightDatabase, database_flight_key
from flight.match_issue_repository import MatchIssueRepository

logger = logging.getLogger(__name__)


class MatchIssueService:
    """Archive, list, and remove flights in public.match_issues."""

    def __init__(
        self,
        flight_database: FlightDatabase,
        *,
        graph_id: str,
        resolve_items: Callable[[Sequence[str]], dict[str, Any]],
    ) -> None:
        self.flight_database = flight_database
        self.graph_id = graph_id
        self._resolve_items = resolve_items

    def issue_map(self) -> dict[str, str | None]:
        return self._issue_map(self.flight_database.issues)

    @staticmethod
    def _issue_map(repository: MatchIssueRepository) -> dict[str, str | None]:
        return {
            database_flight_key(entry.movement, entry.flight_id): entry.reason
            for entry in repository.list_all(catalogue_only=True)
        }

    def list_issue_keys(self) -> dict[str, Any]:
        keys = sorted(self.issue_map())
        return {"flight_keys": keys, "count": len(keys)}

    def add_issues(
        self,
        flight_keys: Sequence[str],
        *,
        reason: str | None = None,
    ) -> dict[str, Any]:
        keys = list(dict.fromkeys(flight_keys))
        if not keys:
            raise ValueError("至少选择一条航班")
        resolved = self._resolve_items(keys)
        for key in keys:
            if key not in resolved:
                raise KeyError(f"未知 flight_key: {key}")
        default_reasons: dict[str, str | None] = {}
        if reason is None:
            stored = self.flight_database.match_results.get_by_keys(self.graph_id, keys)
            default_reasons = {key: record.reason for key, record in stored.items()}

        records = [
            (
                resolved[key].movement_type,
                resolved[key].flight_id,
                reason if reason is not None else default_reasons.get(key),
                self.graph_id,
            )
            for key in keys
        ]
        try:
            with self.flight_database.postgres.transaction() as transaction:
                issues = MatchIssueRepository(transaction)
                inserted, existing = issues.add(records)
                issue_keys = sorted(self._issue_map(issues))
        except self.flight_database.database_error as error:
            logger.exception("Failed to archive %d match issues", len(records))
            raise RuntimeError("异常航班归档失败") from error
        return {
            "inserted": inserted,
            "existing": existing,
            "deleted": 0,
            "issue_flight_keys": issue_keys,
        }

    def remove_issues(self, flight_keys: Sequence[str]) -> dict[str, Any]:
        keys = list(dict.fromkeys(flight_keys))
        if not keys:
            raise ValueError("至少选择一条航班")
        resolved = self._resolve_items(keys)
        for key in keys:
            if key not in resolved:
                raise KeyError(f"未知 flight_key: {key}")
        pairs = [(resolved[key].movement_type, resolved[key].flight_id) for key in keys]
        try:
            with self.flight_database.postgres.transaction() as transaction:
                issues = MatchIssueRepository(transaction)
                deleted = issues.remove(pairs)
                issue_keys = sorted(self._issue_map(issues))
        except self.flight_database.database_error as error:
            logger.exception("Failed to remove %d match issues", len(pairs))
            raise RuntimeError("异常航班移出失败") from error
        return {
            "inserted": 0,
            "existing": 0,
            "deleted": deleted,
            "issue_flight_keys": issue_keys,
        }
