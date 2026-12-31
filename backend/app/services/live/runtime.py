"""The live feature's per-app state (``AppContext.live``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ...config import LIVE_DVR_WINDOW_SEC
from .directory import LiveDirectory
from .sessions import LiveSessionManager
from .viewers import LiveViewers

if TYPE_CHECKING:
    from ..workers import BackgroundWorker


@dataclass
class LiveRuntime:
    directory: LiveDirectory = field(default_factory=LiveDirectory)
    sessions: LiveSessionManager = field(
        default_factory=lambda: LiveSessionManager(dvr_window_sec=LIVE_DVR_WINDOW_SEC)
    )
    #: Viewer counts of the broadcasts being watched (``/api/live/{id}/viewers``).
    viewers: LiveViewers = field(default_factory=LiveViewers)
    #: The live-check worker once started (None in tests and the browser suite).
    poller: BackgroundWorker | None = None

    def look(self, user_id: int) -> None:
        """This user is looking at what is live: check their channels while they do."""
        if self.directory.look(user_id):
            self.wake_poller()

    def wake_poller(self) -> None:
        """Check newly followed channels now instead of at the next pass."""
        if self.poller is not None:
            self.poller.wake()
