"""Shared helpers for `adsb surface` commands."""

from __future__ import annotations

import tomllib
from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, NoReturn

import typer

from ..doctor import format_config_error, redact_secrets

if TYPE_CHECKING:
    from adsb_processing.airport_surface import AirportGraph
    from adsb_processing.db import PostgresConnection

    from ..settings import ApplicationSettings

DEFAULT_AIRPORT = "北京首都"


def enable_surface_timings() -> None:
    from adsb_processing.surface_enrichment.shared.performance import enable_timings

    enable_timings()


def load_cli_settings() -> ApplicationSettings:
    from ..settings import load_settings

    return load_settings()


def load_cli_graph(path: Any) -> AirportGraph:
    from adsb_processing.airport_surface import load_graph

    return load_graph(path)


@contextmanager
def open_postgres(dsn: str) -> Generator[PostgresConnection]:
    from adsb_processing.db import PostgresConnection

    connection = PostgresConnection(dsn)
    try:
        yield connection
    finally:
        connection.close()


def fail_command(error: Exception) -> NoReturn:
    if isinstance(error, tomllib.TOMLDecodeError) or (
        hasattr(error, "errors") and callable(error.errors)
    ):
        detail, _ = format_config_error(error)
        message = detail.strip() or type(error).__name__
    else:
        message = redact_secrets(str(error)).strip() or type(error).__name__
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1) from None
