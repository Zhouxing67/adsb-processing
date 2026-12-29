"""Send one typed PostgreSQL recordset per batch, including nested JSON and arrays."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Result
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import TextClause


def _timestamp(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Unsupported batch value: {type(value).__name__}")


def execute_batch(
    session: Session, statement: TextClause, rows: Sequence[dict[str, Any]]
) -> Result[Any]:
    """The caller declares field types in json_to_recordset(CAST(:rows AS json))."""
    payload = json.dumps(rows, default=_timestamp, ensure_ascii=False, separators=(",", ":"))
    return session.execute(statement, {"rows": payload})
