"""How many are watching a live broadcast right now, for the watch page.

YouTube's own watch page polls ``youtubei/v1/updated_metadata`` for this: one
small JSON request that answers the exact count while the video is live (and
only its total views once it is not). Every viewer of a broadcast shares one
read per ``FRESH_SEC``; a request that finds a read in flight gets the last
answer instead of waiting for it. A broadcast that ended is asked again only
every ``ENDED_SEC``. A failed read (or an answer this cannot read) keeps the
last answer until it is ``STALE_SEC`` old; YouTube pushing back pauses reads
for ``PAUSE_SEC``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..ytdlp_common import (
    ERROR_KIND_BOT,
    ERROR_KIND_POT,
    ERROR_KIND_RATE_LIMIT,
    QuietYtdlpLogger,
    classify_ytdlp_error,
    youtube_extractor_args,
)

logger = logging.getLogger(__name__)

#: A broadcast's count is read from YouTube at most this often: under the
#: watch page's 15 s poll, so a poll a little early still finds it due.
FRESH_SEC = 12.0
#: A broadcast that ended is asked again only this often (a page opened while
#: it was live keeps asking).
ENDED_SEC = 300.0
#: A last answer older than this (reads kept failing) is no longer served.
STALE_SEC = 120.0
#: An entry nobody asked about for this long is dropped.
IDLE_SEC = 600.0
#: Reads pause this long after YouTube rate-limits or challenges one.
PAUSE_SEC = 15 * 60
_PUSHBACK_KINDS = frozenset({ERROR_KIND_RATE_LIMIT, ERROR_KIND_BOT, ERROR_KIND_POT})


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


class ViewersUnreadable(ValueError):
    """The answer has no view count renderer, or a live one without a count."""


def parse_viewers(response: Any) -> int | None:
    """The live count in an ``updated_metadata`` answer; None when the video is
    not live (the same renderer then carries its total views). Raises
    ``ViewersUnreadable`` for an answer without a count (a layout change)."""
    actions = _dict(response).get("actions")
    for raw in actions if isinstance(actions, list) else []:
        update = _dict(_dict(raw).get("updateViewershipAction"))
        renderer = _dict(_dict(update.get("viewCount")).get("videoViewCountRenderer"))
        if not renderer:
            continue
        if renderer.get("isLive") is not True:
            return None
        count = renderer.get("originalViewCount")
        if isinstance(count, str) and count.isdigit():
            return int(count)
        text = _dict(renderer.get("unlabeledViewCountValue")).get("simpleText")
        digits = (
            "".join(c for c in text if c.isdigit()) if isinstance(text, str) else ""
        )
        if digits:
            return int(digits)
        raise ViewersUnreadable("a live view count renderer without a count")
    raise ViewersUnreadable("no view count renderer")


def fetch_viewers(video_id: str) -> int | None:
    """How many watch ``video_id`` now; None when it is not live. Raises when
    YouTube cannot be read."""
    import yt_dlp
    from yt_dlp.extractor.youtube import YoutubeBaseInfoExtractor

    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 10,
        "logger": QuietYtdlpLogger(),
        "extractor_args": youtube_extractor_args(),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        response = YoutubeBaseInfoExtractor(ydl)._call_api(
            "updated_metadata", {"videoId": video_id}, video_id, note=False
        )
    return parse_viewers(response)


def _wait(answer: tuple[float, int | None] | None) -> float:
    """How long after a read the next one is due: longer once it ended."""
    return ENDED_SEC if answer is not None and answer[1] is None else FRESH_SEC


@dataclass(frozen=True)
class ViewerCount:
    #: False when YouTube has not answered lately (never asked, failing, paused).
    known: bool
    #: People watching; None when the video is not live (or the count is unknown).
    viewers: int | None


@dataclass
class _Entry:
    lock: threading.Lock = field(default_factory=threading.Lock)
    #: (when, viewers) of the last answer, swapped whole so readers see one pair.
    answer: tuple[float, int | None] | None = None
    #: When a read was last tried (answered or not).
    tried_at: float = float("-inf")
    asked_at: float = 0.0


class LiveViewers:
    """Thread-safe per-broadcast viewer counts (``AppContext.live.viewers``)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, _Entry] = {}
        #: ``time.time()`` before which nothing is read from YouTube.
        self.paused_until = 0.0

    def read(self, video_id: str, *, may_fetch: bool) -> ViewerCount:
        """The count of ``video_id``, read from YouTube first when the last read
        is older than ``FRESH_SEC`` and ``may_fetch`` allows it."""
        now = time.monotonic()
        with self._lock:
            for vid in [
                v for v, e in self._entries.items() if now - e.asked_at > IDLE_SEC
            ]:
                del self._entries[vid]
            entry = self._entries.setdefault(video_id, _Entry())
            entry.asked_at = now
        due = (
            may_fetch
            and time.time() >= self.paused_until
            and now - entry.tried_at >= _wait(entry.answer)
        )
        if due and entry.lock.acquire(blocking=False):
            try:
                # Another request may have read it while this one waited.
                if time.monotonic() - entry.tried_at >= _wait(entry.answer):
                    self._refresh(video_id, entry)
            finally:
                entry.lock.release()
        answer = entry.answer
        if answer is None or time.monotonic() - answer[0] > _wait(answer) + STALE_SEC:
            return ViewerCount(known=False, viewers=None)
        return ViewerCount(known=True, viewers=answer[1])

    def _refresh(self, video_id: str, entry: _Entry) -> None:
        entry.tried_at = time.monotonic()
        try:
            viewers = fetch_viewers(video_id)
        except Exception as exc:
            # Only the count is lost: the stream and its last count stand.
            kind, _ = classify_ytdlp_error(
                exc, url=f"https://www.youtube.com/watch?v={video_id}"
            )
            if kind in _PUSHBACK_KINDS:
                self.paused_until = time.time() + PAUSE_SEC
                logger.warning(
                    "YouTube pushed back on a live viewer count read (%s); "
                    "pausing them for %s minutes",
                    kind,
                    PAUSE_SEC // 60,
                    exc_info=True,
                )
            else:
                logger.debug(
                    "could not read the viewer count of %s", video_id, exc_info=True
                )
            return
        entry.answer = (time.monotonic(), viewers)
