"""Unified Typer CLI package (`adsb`)."""

import os

# Cap OpenBLAS threads before NumPy/SciPy import so each process avoids ~1.5 GB
# of Windows virtual commit charge when running multiprocess matching.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from .app import app, main  # noqa: E402

__all__ = ["app", "main"]
