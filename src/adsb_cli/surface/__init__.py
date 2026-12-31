"""Unified airport surface enrichment CLI (`adsb surface`)."""

from __future__ import annotations

import typer

from ..commands import WORKFLOW_HELP
from . import audit, build, evaluate, recover, status

surface_app = typer.Typer(
    help=WORKFLOW_HELP["surface"],
    no_args_is_help=True,
)

build.register(surface_app)
surface_app.add_typer(audit.audit_app, name="audit")
recover.register(surface_app)
evaluate.register(surface_app)
status.register(surface_app)

__all__ = ["surface_app"]
