"""Root Typer application for the unified `adsb` CLI."""

from __future__ import annotations

from importlib import import_module
from typing import Any

import typer
from typer.core import TyperGroup

from .commands import WORKFLOW_HELP


class WorkflowGroup(TyperGroup):
    """Resolve only the selected command group, keeping workflow imports separate."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        for name, help_text in WORKFLOW_HELP.items():
            self.add_command(TyperGroup(name=name, help=help_text))

    def resolve_command(
        self, ctx: Any, args: list[str],
    ) -> tuple[str | None, Any, list[str]]:
        # Context and command base types belong to Typer's internal backend.
        # Keep that framework boundary opaque instead of importing private types.
        name, command, remaining = super().resolve_command(ctx, args)
        if name is None or command is None:
            return name, command, remaining
        if name in WORKFLOW_HELP:
            module = import_module(f"cli.{name}")
            workflow = typer.main.get_command(getattr(module, f"{name}_app"))
            workflow.name = name
            return name, workflow, remaining
        return name, command, remaining


app = typer.Typer(
    name="adsb",
    cls=WorkflowGroup,
    help=(
        "ADS-B airport surface graph, path matching, and route library CLI. "
        "(For remote CSV ingestion, use standalone scripts/ingest_csv_to_postgres.py.)"
    ),
    no_args_is_help=True,
)


@app.callback()
def root() -> None:
    """Dispatch commands without importing unselected workflows."""


@app.command("doctor")
def doctor() -> None:
    """Check Python, config, airport graph, PostgreSQL, frontend build, and port."""
    from .doctor import run_doctor

    raise typer.Exit(code=run_doctor())


def main() -> None:
    app()
