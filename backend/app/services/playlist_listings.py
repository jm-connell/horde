"""The videos of a pasted playlist or channel link, read in the background.

A channel with thousands of videos takes minutes to list, longer than a browser or
a proxy waits for one answer. So the read runs on its own thread, a request waits
for it only briefly, and the page asks again. The list is kept for a while: the
import that follows needs the same one, and what it says about the videos
shows in the queue before any of them is looked up.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from . import ytdlp_extract

logger = logging.getLogger(__name__)

KEEP_SEC = 900.0
#: A link pasted again within this time gets the same list.
FRESH_SEC = 60.0
#: A read ends when no page has asked for it for this long.
ABANDONED_SEC = 90.0
MAX_KEPT = 8
MAX_CONCURRENT = 3


def job_fields(entry: Mapping[str, Any] | None) -> dict[str, Any]:
    """What a list says about a video, as fields of its download job."""
    if not entry:
        return {}
    posted = entry.get("published_at")
    duration = entry.get("duration")
    return {
        "title": entry.get("title"),
        "channel": entry.get("channel"),
        "view_count": entry.get("view_count"),
        "duration_sec": int(duration) if duration else None,
        "posted_at": datetime.fromisoformat(posted) if posted else None,
    }


class _Read:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.finished_at = 0.0
        self.asked_at = time.monotonic()
        self.waiting = 0
        self.listing: dict[str, Any] = {}
        self.error: Exception | None = None


class PlaylistListings:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reads: dict[str, _Read] = {}
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def read(
        self, url: str, wait: float | None = None, *, refresh: bool = False
    ) -> dict[str, Any] | None:
        """What ``extract_playlist_entries`` says about ``url``, or raise its error.

        None when that takes longer than ``wait`` seconds: it goes on, and a later
        call gets it. ``refresh`` is for a link that was just pasted: it does not
        want an old list, nor an error from before.
        """
        with self._lock:
            self._forget_old()
            read = self._reads.get(url)
            if refresh and read is not None and read.done.is_set():
                age = time.monotonic() - read.finished_at
                if read.error is not None or age > FRESH_SEC:
                    read = None
            if read is None:
                read = self._reads[url] = _Read()
                threading.Thread(
                    target=self._run,
                    args=(url, read),
                    daemon=True,
                    name="playlist-listing",
                ).start()
            read.waiting += 1
        try:
            finished = read.done.wait(wait)
        finally:
            with self._lock:
                read.waiting -= 1
                read.asked_at = time.monotonic()
        if not finished:
            return None
        if read.error is not None:
            with self._lock:
                if self._reads.get(url) is read:
                    del self._reads[url]  # the next call tries again
            raise read.error
        return read.listing

    def videos(self) -> dict[str, dict[str, Any]]:
        """What the lists that are kept say about a video, by its URL."""
        with self._lock:
            listings = [r.listing for r in self._reads.values() if r.done.is_set()]
        return {
            entry["url"]: entry
            for listing in listings
            for entry in listing.get("entries") or []
            if entry.get("url")
        }

    def _run(self, url: str, read: _Read) -> None:
        try:
            with self._slots:
                read.listing = ytdlp_extract.extract_playlist_entries(
                    url, wanted=lambda: self._wanted(read)
                )
        except Exception as exc:
            logger.debug("could not list %s", url, exc_info=True)
            read.error = exc
        finally:
            read.finished_at = time.monotonic()
            read.done.set()

    def _wanted(self, read: _Read) -> bool:
        with self._lock:
            idle = time.monotonic() - read.asked_at
            return read.waiting > 0 or idle < ABANDONED_SEC

    def _forget_old(self) -> None:
        finished = sorted(
            (read.finished_at, url)
            for url, read in self._reads.items()
            if read.done.is_set()
        )
        now = time.monotonic()
        for index, (finished_at, url) in enumerate(finished):
            if now - finished_at > KEEP_SEC or len(finished) - index > MAX_KEPT:
                del self._reads[url]
