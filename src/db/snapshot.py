"""Bounded reuse of read-only results across identical PostgreSQL snapshots."""

from collections.abc import Callable
from copy import deepcopy

from sqlalchemy import ColumnElement, Text, case, cast, func


def snapshot_marker() -> ColumnElement[str | None]:
    """Compare the complete visible XID set, bypassing transactions with local writes."""
    return case(
        (func.pg_current_xact_id_if_assigned().is_(None), cast(func.pg_current_snapshot(), Text))
    )


class SnapshotCache[T]:
    """Keep one detached value per repository. Any change in visibility is a miss."""

    def __init__(self) -> None:
        self._entry: tuple[str, str | None, T] | None = None

    def read(
        self, snapshot: str | None, load: Callable[[], T], *, scope: str | None = None
    ) -> T:
        if snapshot is None:
            return load()
        entry = self._entry
        if entry is not None and entry[:2] == (snapshot, scope):
            return deepcopy(entry[2])
        value = load()
        self._entry = snapshot, scope, deepcopy(value)
        return value
