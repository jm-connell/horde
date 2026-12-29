"""The channel lister's back-off after YouTube refuses, on ``AppContext.catalog_pause``."""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)

BACKOFF_START_SEC = 30 * 60.0
BACKOFF_MAX_SEC = 12 * 3600.0


class CatalogPause:
    """No per-video request until a pause is over; it doubles each time in a row."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._until = 0.0
        self._length = 0.0
        #: Catalogs whose listing or details wait for the end of the pause.
        self._waiting: set[int] = set()
        #: Videos YouTube refused. Some are refused every time, so they are not
        #: asked again before a restart: one would end each pass at its place.
        self._refused: set[str] = set()

    def push_back(self) -> bool:
        """YouTube refused a request. False during a pause: it counts once."""
        with self._lock:
            if time.monotonic() < self._until:
                return False
            self._length = min(BACKOFF_MAX_SEC, self._length * 2 or BACKOFF_START_SEC)
            self._until = time.monotonic() + self._length
            minutes = self._length / 60
        logger.warning(
            "YouTube pushed back; channel video lists stop asking about videos "
            "for %.0f minutes",
            minutes,
        )
        return True

    def succeeded(self) -> None:
        with self._lock:
            self._length = 0.0

    def seconds_paused(self) -> float:
        with self._lock:
            return max(0.0, self._until - time.monotonic())

    def end(self) -> None:
        with self._lock:
            self._until = 0.0

    def refuse(self, yt_id: str) -> None:
        with self._lock:
            self._refused.add(yt_id)

    def was_refused(self, yt_id: str) -> bool:
        with self._lock:
            return yt_id in self._refused

    def wait_for_end(self, catalog_id: int) -> None:
        with self._lock:
            self._waiting.add(catalog_id)

    def take_waiting(self) -> set[int]:
        """The catalogs to go on with, once: none while the pause lasts."""
        with self._lock:
            if time.monotonic() < self._until:
                return set()
            waiting, self._waiting = self._waiting, set()
            return waiting
