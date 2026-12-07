"""Generic SQLAlchemy 2.0 pagination container and single-entity helper."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class Page[T]:
    """Generic offset-paginated result slice (analogous to Java Page<T> / PageInfo)."""

    items: list[T]
    total: int
    offset: int
    limit: int


def paginate[RowT, OutT](
    session: Session,
    stmt: Select[tuple[RowT]],
    *,
    offset: int = 0,
    limit: int = 20,
    transform: Callable[[RowT], OutT],
) -> Page[OutT]:
    """Execute COUNT(*) + LIMIT/OFFSET on a single-entity SQLAlchemy Select."""
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int(session.scalar(count_stmt) or 0)
    if total == 0 or offset >= total:
        return Page(items=[], total=total, offset=offset, limit=limit)

    rows = session.scalars(stmt.limit(limit).offset(offset)).all()
    return Page(
        items=[transform(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )
