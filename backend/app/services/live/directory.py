"""Which followed channels are live: polled in the background, read by ``/api/live``.

One worker checks channels, one ``/live`` page at a time with a pause between
requests, and only while the answer is of use to somebody: the channels of the
users who looked at the live list or Recommended in the last minutes
(``LiveDirectory.look``), or everybody's while a "Subscribed channel went live"
notification is on. The page also says when the channel last streamed. One that did
in the last ``OFTEN_FOR_SEC`` is checked every ``LIVE_POLL_SEC``, the others every
``RARE_POLL_SEC``. A 429 from YouTube pauses polling for a while instead of pressing
on.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlmodel import Session

from ...config import LIVE_POLL_SEC, LIVE_POLL_SPACING_SEC
from ...context import current, get_engine
from .. import notifications
from ..notifications.events import CHANNEL_LIVE
from ..url_safety import UnsafeUrlError, UrlFetchError
from ..workers import BackgroundWorker
from .page import (
    VIDEO_ID_RE,
    LiveBroadcast,
    LivePageUnreadable,
    fetch_live_page,
    last_live_at,
    parse_live_page,
)

logger = logging.getLogger(__name__)

STARTUP_DELAY_SEC = 20
RATE_LIMIT_BACKOFF_SEC = 30 * 60
#: A live entry not confirmed for this long (failed checks) is dropped.
STALE_LIVE_SEC = max(20 * 60, 2 * LIVE_POLL_SEC)
#: How long after they last asked somebody still counts as looking. An open page
#: asks every minute.
LOOKING_SEC = 5 * 60
#: A channel that streamed this recently is checked every ``LIVE_POLL_SEC``.
OFTEN_FOR_SEC = 30 * 86_400
#: How often a channel that did not is checked.
RARE_POLL_SEC = 6 * 3600
#: Checks before the worker reads again who follows what and who is looking.
CHECKS_PER_PASS = 20


@dataclass(frozen=True)
class ChannelLiveState:
    channel_url: str
    channel_name: str | None
    broadcast: LiveBroadcast | None
    checked_at: float
    #: When the broadcast was last confirmed live (0 when never).
    confirmed_at: float = 0.0
    #: When the channel was last live (0: never, None: not known).
    last_live_at: float | None = None

    @property
    def streams_often(self) -> bool:
        """Whether it may well go live soon. Not known counts as yes."""
        last = self.last_live_at
        return last is None or time.time() - last < OFTEN_FOR_SEC


@dataclass(frozen=True)
class LiveCheck:
    """One look at a channel's ``/live`` page."""

    broadcast: LiveBroadcast | None
    last_live_at: float | None = None


class LiveDirectory:
    """Thread-safe map of followed channel -> its last live check."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[str, ChannelLiveState] = {}
        #: User id -> until when they count as looking.
        self._looking: dict[int, float] = {}
        self.paused_until = 0.0
        #: Since when "went live" notifications are wanted (None: they are not).
        #: What was live before is not news.
        self.announcing_since: float | None = None

    def look(self, user_id: int) -> bool:
        """This user is looking at what is live. True when they were not before."""
        now = time.time()
        with self._lock:
            new = self._looking.get(user_id, 0.0) <= now
            self._looking[user_id] = now + LOOKING_SEC
        return new

    def looking(self) -> list[int]:
        now = time.time()
        with self._lock:
            return [user_id for user_id, until in self._looking.items() if until > now]

    def get(self, channel_url: str) -> ChannelLiveState | None:
        with self._lock:
            return self._states.get(channel_url)

    def live(self, channel_urls: set[str] | None = None) -> list[ChannelLiveState]:
        now = time.time()
        with self._lock:
            states = list(self._states.values())
        out = [
            s
            for s in states
            if s.broadcast is not None
            and now - s.confirmed_at < STALE_LIVE_SEC
            and (channel_urls is None or s.channel_url in channel_urls)
        ]
        out.sort(key=lambda s: (s.channel_name or s.channel_url).casefold())
        return out

    def viewers_of(self, video_id: str) -> int | None:
        """The last check's viewer count of a broadcast live now, when known."""
        for state in self.live():
            if state.broadcast is not None and state.broadcast.video_id == video_id:
                return state.broadcast.viewers
        return None

    def record(
        self,
        channel_url: str,
        channel_name: str | None,
        broadcast: LiveBroadcast | None,
        last_live_at: float | None = None,
    ) -> None:
        now = time.time()
        with self._lock:
            prev = self._states.get(channel_url)
            if broadcast is not None:
                last_live_at = now
            elif last_live_at is None and prev is not None:
                last_live_at = prev.last_live_at
            self._states[channel_url] = ChannelLiveState(
                channel_url=channel_url,
                channel_name=(broadcast.channel_name if broadcast else None)
                or channel_name,
                broadcast=broadcast,
                checked_at=now,
                confirmed_at=now if broadcast is not None else 0.0,
                last_live_at=last_live_at,
            )

    def record_failure(
        self, channel_url: str, channel_name: str | None, *, gone: bool = False
    ) -> None:
        """A failed check keeps the last answer (until it goes stale). ``gone``:
        YouTube has no such channel, so it is not going live either."""
        now = time.time()
        with self._lock:
            prev = self._states.get(channel_url) or ChannelLiveState(
                channel_url, channel_name, None, now
            )
            last = 0.0 if gone else prev.last_live_at
            self._states[channel_url] = replace(prev, checked_at=now, last_live_at=last)

    def retain(self, channel_urls: set[str]) -> None:
        with self._lock:
            for url in [u for u in self._states if u not in channel_urls]:
                del self._states[url]

    def due(self, targets: dict[str, str | None], interval: float) -> list[str]:
        """Channels whose last check is older than ``interval`` (``RARE_POLL_SEC``
        for one that has not streamed lately), the most urgent first.

        Channels live at their last check come first (so the list notices a
        broadcast ending, and keeps confirming the live ones, however long the
        follow list is), then never-checked ones, then those that have waited the
        longest for their interval, so neither kind keeps the other from its turn.
        """
        now = time.time()
        with self._lock:
            states = dict(self._states)

        def overdue(url: str) -> float:
            state = states.get(url)
            if state is None:
                return float("inf")
            wait = interval if state.streams_often else max(interval, RARE_POLL_SEC)
            return (now - state.checked_at) / max(wait, 1.0)

        def is_live(url: str) -> bool:
            state = states.get(url)
            return state is not None and state.broadcast is not None

        due = [u for u in targets if overdue(u) >= 1.0]
        due.sort(key=lambda u: (not is_live(u), -overdue(u)))
        return due

    def catching_up(self, channel_urls: set[str], interval: float) -> bool:
        """Whether channels that may well be live now are waiting for a check, as
        when somebody opens Horde after a while."""
        due = self.due(dict.fromkeys(channel_urls), interval)
        states = [self.get(url) for url in due]
        return any(state is not None and state.streams_often for state in states)

    def seed(self, states: list[ChannelLiveState]) -> None:
        """Put entries in directly (the browser suite has no network)."""
        with self._lock:
            for state in states:
                self._states[state.channel_url] = state


def _confirm_with_ytdlp(video_id: str) -> LiveBroadcast | None:
    """The page could not be read: ask yt-dlp whether this video is live."""
    from ..ytdlp_common import (
        QuietYtdlpLogger,
        extract_info_gated,
        youtube_extractor_args,
    )

    url = f"https://www.youtube.com/watch?v={video_id}"
    info: Any = extract_info_gated(
        url,
        {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "logger": QuietYtdlpLogger(),
            "extractor_args": youtube_extractor_args(),
        },
        cache_key=url,
        cookie_retry=False,
    )
    if not isinstance(info, dict):
        return None
    if not (info.get("is_live") is True or info.get("live_status") == "is_live"):
        return None
    started = info.get("release_timestamp") or info.get("timestamp")
    return LiveBroadcast(
        video_id=video_id,
        title=info.get("title"),
        channel_name=info.get("channel") or info.get("uploader"),
        game=None,
        viewers=int(info["concurrent_view_count"])
        if info.get("concurrent_view_count")
        else None,
        started_at=datetime.fromtimestamp(float(started), tz=UTC) if started else None,
    )


def check_channel(channel_url: str) -> LiveCheck:
    """Whether the channel is live, or when it last was. Raises UrlFetchError on
    failure."""
    html = fetch_live_page(channel_url)
    try:
        broadcast = parse_live_page(html)
    except LivePageUnreadable as exc:
        logger.info(
            "live page of %s was unreadable; confirming with yt-dlp", channel_url
        )
        broadcast = _confirm_with_ytdlp(exc.video_id)
    return LiveCheck(broadcast, last_live_at(html, time.time()))


#: Entries of a channel's Live tab read for the broadcasts it runs at the same
#: time: the first page, as the channel page's Live tab asks for it (one cache).
LIVE_TAB_ENTRIES = 30


def also_live(channel_url: str, broadcast: LiveBroadcast) -> tuple[LiveBroadcast, ...]:
    """The channel's other broadcasts live at the same time as ``broadcast``.

    The ``/live`` page plays one broadcast; a channel live on several stages at
    once (a tournament) lists them all on its Live tab. Read through the channel
    feed, cached for a few minutes and shared with the channel page's own Live
    tab, so a page open on a live channel reads it at most that often. Raises
    when the read fails.
    """
    from ..ytdlp_extract import fetch_channel_feed

    feed = fetch_channel_feed(channel_url, 0, LIVE_TAB_ENTRIES, tab="streams")
    seen = {broadcast.video_id}
    others: list[LiveBroadcast] = []
    for entry in feed.get("entries") or []:
        video_id = str(entry.get("id") or "")
        if entry.get("live_status") != "is_live" or not VIDEO_ID_RE.match(video_id):
            continue
        if video_id in seen:
            continue
        seen.add(video_id)
        viewers = entry.get("concurrent_view_count")
        others.append(
            LiveBroadcast(
                video_id=video_id,
                title=entry.get("title") or None,
                channel_name=entry.get("channel") or broadcast.channel_name,
                game=None,
                viewers=int(viewers) if isinstance(viewers, int | float) else None,
                started_at=None,
            )
        )
    return tuple(others)


def _announce_if_new(
    since: float | None,
    previous: ChannelLiveState | None,
    channel_url: str,
    name: str | None,
    broadcast: LiveBroadcast | None,
) -> None:
    """Notify when a channel that was checked before and was not live now is.

    A channel seen for the first time (after a start, or a new follow) stays quiet,
    so a restart does not announce everything that has been live for hours. So does
    one last checked before ``since``, when a notification was turned on.
    """
    if broadcast is None or previous is None or previous.broadcast is not None:
        return
    if since is None or previous.checked_at < since:
        return
    notifications.emit(
        CHANNEL_LIVE,
        {
            "channel": broadcast.channel_name or name or channel_url,
            "channel_url": channel_url,
            "title": broadcast.title,
            "video_id": broadcast.video_id,
        },
        dedupe_key=f"live:{broadcast.video_id}",
        dedupe_ttl=6 * 3600,
    )


def _wanted_channels(
    session: Session, directory: LiveDirectory
) -> dict[str, str | None]:
    """The channels whose live state is of use to somebody now: url -> name."""
    from .. import follows

    announcing = bool(notifications.targets.subscribers(CHANNEL_LIVE, {}))
    if not announcing:
        directory.announcing_since = None
    elif directory.announcing_since is None:
        directory.announcing_since = time.time()
    looking = directory.looking()
    if not announcing and not looking:
        return {}
    followed = follows.all_followed_urls(session)
    directory.retain(set(followed))
    if announcing:
        return followed
    wanted: set[str] = set()
    for user_id in looking:
        wanted |= follows.live_urls(session, user_id)
    return {url: name for url, name in followed.items() if url in wanted}


def poll_due_channels(
    directory: LiveDirectory,
    sleep: Callable[[float], bool],
    *,
    interval: float,
    spacing: float,
) -> bool:
    """Check due channels, the most urgent first. ``sleep(seconds)`` pauses and
    returns True to stop. True when it left some for the next pass."""
    with Session(get_engine()) as session:
        targets = _wanted_channels(session, directory)
    for _ in range(CHECKS_PER_PASS):
        if time.time() < directory.paused_until:
            return False
        # Looked up again each time: a live channel may be due again by now.
        due = directory.due(targets, interval)
        if not due:
            return False
        channel_url = due[0]
        name = targets.get(channel_url)
        try:
            found = check_channel(channel_url)
            _announce_if_new(
                directory.announcing_since,
                directory.get(channel_url),
                channel_url,
                name,
                found.broadcast,
            )
            directory.record(channel_url, name, found.broadcast, found.last_live_at)
        except UrlFetchError as exc:
            directory.record_failure(channel_url, name, gone=exc.status == 404)
            if "429" in str(exc):
                directory.paused_until = time.time() + RATE_LIMIT_BACKOFF_SEC
                logger.warning(
                    "YouTube rate-limited live checks; pausing them for %s minutes",
                    RATE_LIMIT_BACKOFF_SEC // 60,
                )
                return False
            logger.debug("live check failed for %s", channel_url, exc_info=True)
        except UnsafeUrlError:
            directory.record_failure(channel_url, name)
            logger.debug("live check refused for %s", channel_url, exc_info=True)
        except Exception:
            directory.record_failure(channel_url, name)
            logger.warning("live check failed for %s", channel_url, exc_info=True)
        if sleep(spacing):
            return False
    return True


def _worker_loop(worker: BackgroundWorker) -> None:
    if worker.sleep(STARTUP_DELAY_SEC):
        return
    while not worker.stopping:
        more = False
        try:
            more = poll_due_channels(
                current().live.directory,
                worker.sleep,
                interval=LIVE_POLL_SEC,
                spacing=LIVE_POLL_SPACING_SEC,
            )
        except Exception:
            logger.warning("live poller pass failed", exc_info=True)
        # Wake early for a new follow, or somebody who starts looking.
        if not more and worker.wait_for_wake(min(60.0, LIVE_POLL_SEC)):
            return


def create_worker() -> BackgroundWorker:
    return BackgroundWorker("live-poller", _worker_loop)
