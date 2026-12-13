"""PostgreSQL connections via SQLAlchemy + psycopg."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Protocol

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.pool import QueuePool


class Base(DeclarativeBase):
    """Shared SQLAlchemy 2.0 declarative base for PostgreSQL table mappings."""


def normalize_postgres_dsn(dsn: str) -> str:
    """Normalize a PostgreSQL DSN to use the psycopg (v3) SQLAlchemy driver."""
    cleaned = dsn.strip()
    if not cleaned:
        raise ValueError("Database DSN must be a non-empty string")
    if cleaned.startswith("postgresql+psycopg://"):
        return cleaned
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned.removeprefix("postgresql://")
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned.removeprefix("postgres://")
    raise ValueError(f"Unsupported database DSN scheme (expected postgresql://): {dsn!r}")


class ConnectionProvider(Protocol):
    """Minimal connection/transaction contract accepted by PostgreSQL repositories."""

    database_error: type[Exception]

    @contextmanager
    def session(self, *, write: bool = False) -> Generator[Session]: ...


class TransactionConnection:
    """Explicit transaction-bound session source implementing ConnectionProvider."""

    def __init__(
        self,
        session: Session,
        *,
        database_error: type[Exception] = SQLAlchemyError,
    ) -> None:
        self._session = session
        self.database_error = database_error

    @contextmanager
    def session(self, *, write: bool = False) -> Generator[Session]:
        yield self._session


class PostgresConnection:
    """Manage a pooled SQLAlchemy Engine for PostgreSQL."""

    def __init__(self, dsn: str, *, connect_timeout: int | None = None) -> None:
        self.dsn = normalize_postgres_dsn(dsn)
        self.database_error: type[Exception] = SQLAlchemyError
        connect_args = {"connect_timeout": connect_timeout} if connect_timeout is not None else {}
        self._engine = create_engine(
            self.dsn,
            poolclass=QueuePool,
            pool_size=8,
            max_overflow=8,
            pool_pre_ping=False,
            pool_recycle=300,
            connect_args=connect_args,
        )

    def close(self) -> None:
        self._engine.dispose()

    @contextmanager
    def transaction(self) -> Generator[TransactionConnection]:
        """Open an explicit write transaction shared by repositories bound to the yielded handle."""
        with Session(self._engine) as session:
            with session.begin():
                yield TransactionConnection(
                    session,
                    database_error=self.database_error,
                )

    @contextmanager
    def session(self, *, write: bool = False) -> Generator[Session]:
        """Open a SQLAlchemy 2.0 ORM/Core Session."""
        with Session(self._engine) as session:
            if write:
                with session.begin():
                    yield session
            else:
                yield session
