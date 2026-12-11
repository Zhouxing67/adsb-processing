"""Revision-keyed snapshot adapter for mutable graph editing sessions."""

from pathlib import Path as FilePath
from typing import Any

from ..shared.surface_state import build_surface_state
from .editor import EditorSession


class BrowserState:
    """Build and cache revision-keyed graph GeoJSON & topology snapshots."""

    def __init__(self, session: EditorSession) -> None:
        self.session = session
        self._cache_key: tuple[int, bool, str] | None = None
        self._cached_state: dict[str, Any] | None = None

    def state(self, can_finish: bool, save_path: FilePath) -> dict[str, Any]:
        with self.session.lock:
            revision = getattr(self.session, "revision", 0)
            key = (revision, can_finish, str(save_path))
            if self._cache_key == key and self._cached_state is not None:
                return dict(self._cached_state)
            snapshot = self._state(can_finish, save_path)
            self._cache_key = key
            self._cached_state = snapshot
            return dict(snapshot)

    def _state(self, can_finish: bool, save_path: FilePath) -> dict[str, Any]:
        return build_surface_state(
            self.session.airport_graph,
            save_path,
            can_undo=self.session.can_undo,
            can_finish=can_finish,
            revision=self.session.revision,
            topology_revision=self.session.topology_revision,
        )
