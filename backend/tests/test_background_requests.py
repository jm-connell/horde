"""How much the background workers ask of YouTube while nobody uses Horde.

Every worker ``main`` starts is run through a simulated day, against its real code
and a fake YouTube, and each request that would leave the machine is counted. A
worker over its budget is asking for the same thing again and again: a retry
without a back-off, an item never marked as tried, a redirect on every read (#275).

A new worker has to be added to ``BUDGETS`` or ``NO_REQUESTS`` below. Raise a
budget only for requests somebody needs, never to get the test green.
"""

from __future__ import annotations

import socket
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpcore
import httpx
import pytest

from app.models import (
    ChannelAutodownload,
    ChannelCatalog,
    ChannelCatalogStatus,
    ChannelFollow,
    KbChannel,
    KbChannelStatus,
    Playlist,
)
from app.services.workers import BackgroundWorker

WWW = "https://www.youtube.com"
HOUR = 3600.0
DAY = 24 * HOUR

#: The simulated install: this many library videos, and this many each of
#: subscribed channels, channels downloaded automatically, channels Ask was given
#: and subscribed playlists. More videos than one metadata pass takes (20).
VIDEOS = 25
EACH = 3

#: The most requests a worker may make in a day on that install, whatever YouTube
#: answers.
BUDGETS = {
    # Every video once and its captions, and every subscribed playlist once an hour.
    "metadata-sync": 2 * VIDEOS + EACH * 24,
    # A video list per channel, once.
    "horde-channel-catalog": EACH * 3,
    # New uploads of each channel, every 15 minutes.
    "autodownload-poller": EACH * 96,
    # Nobody is looking at what is live, and nobody asked to be told.
    "live-poller": 0,
    # A failing video waits up to an hour, and the others wait with it.
    "subtitle-retry": 2 * VIDEOS,
    # Ask lists its own channels and the subscribed ones once a day; one that
    # fails is tried again after 1, 2, 4 and 8 hours.
    "ask": 2 * EACH * 5,
    # Every video once, and a few again after a failure.
    "comments": 3 * VIDEOS,
    # Recommended asks only for users who opened it lately.
    "discovery": 0,
    # Looks queued downloads up; none are queued.
    "job-metadata": 0,
}
#: The most any of them makes in a day while YouTube refuses to answer: asking on
#: at the usual pace only makes that last longer.
WHILE_REFUSED = 100
#: Workers with nothing to ask YouTube.
NO_REQUESTS = {
    "codec-probe-backfill",
    "channel-retention",
    "discovery-rank",
    "download-reaper",
    "horde-ai-timer",
    "horde-ai-worker",
    "media-sidecars",
    "model-tests",
    "nightly-backup",
    "notifications",
    "pot-probe",  # asks the PO-token helper beside Horde
    "scanner-poller",
    "stream-ai",
    "trash-purge",
}


class _TimeIsUp(BaseException):
    """Ends a worker's loop. Not an ``Exception``: the loops log those and go on."""


class Clock:
    """Time that passes only when the test's thread waits, so a day takes seconds.

    It runs in the past: what the app's caches keep from it has expired for the
    tests that come after.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = time.time() - 30 * DAY
        self._ends = float("inf")
        owner = threading.current_thread()
        real_wait, real_sleep = threading.Event.wait, time.sleep

        def wait(event: threading.Event, timeout: float | None = None) -> bool:
            # Without a timeout it is ``Thread.start`` waiting for its thread.
            if threading.current_thread() is not owner or timeout is None:
                return real_wait(event, timeout)
            if not event.is_set():
                self._pass(timeout)
            return event.is_set()

        def sleep(seconds: float) -> None:
            if threading.current_thread() is not owner:
                real_sleep(seconds)
            else:
                self._pass(seconds)

        clock = self

        class SimulatedDatetime(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return datetime.fromtimestamp(clock.now, tz)

        monkeypatch.setattr(threading.Event, "wait", wait)
        monkeypatch.setattr(time, "sleep", sleep)
        monkeypatch.setattr(time, "time", lambda: self.now)
        monkeypatch.setattr(time, "monotonic", lambda: self.now)
        for name, module in list(sys.modules.items()):
            if name.startswith("app.") and vars(module).get("datetime") is datetime:
                monkeypatch.setattr(module, "datetime", SimulatedDatetime)

    def _pass(self, seconds: float) -> None:
        self.now += max(seconds, 0.001)
        if self.now >= self._ends:
            raise _TimeIsUp

    def run(self, worker: BackgroundWorker, seconds: float) -> None:
        self._ends = self.now + seconds
        try:
            worker._target(worker)
        except _TimeIsUp:
            pass
        finally:
            self._ends = float("inf")


class FakeYouTube:
    """Answers every request the way ``mood`` says, and counts them."""

    def __init__(self, mood: str, monkeypatch: pytest.MonkeyPatch) -> None:
        import yt_dlp

        self.asked: list[str] = []
        #: Address path -> the page's HTML, where it matters.
        self.pages: dict[str, str] = {}
        failure = {
            "gone": "ERROR: [youtube] x: Video unavailable",
            "refusing": "ERROR: [youtube] x: HTTP Error 429: Too Many Requests",
        }.get(mood)
        status = {"answering": 200, "gone": 404, "refusing": 429}[mood]

        def extract_info(_ydl: Any, url: str, *_a: Any, **_k: Any) -> dict[str, Any]:
            self.asked.append(url)
            if failure:
                raise yt_dlp.utils.DownloadError(failure)
            return {"id": "x", "title": "Title", "channel": "Channel", "entries": []}

        def urlopen(_ydl: Any, request: Any) -> None:
            self.asked.append(str(getattr(request, "url", request)))
            raise yt_dlp.networking.exceptions.TransportError("no network in tests")

        def handle_request(_t: Any, request: httpx.Request) -> httpx.Response:
            host = request.headers["host"]
            self.asked.append(f"https://{host}{request.url.path}")
            www = f"https://www.youtube.com{request.url.path}"
            # As in the EU: any other host redirects to ``www``, which sends a
            # visitor without the consent cookie on a detour.
            if host == "consent.youtube.com":
                return httpx.Response(302, headers={"Location": f"{www}?ucbcb=1"})
            if host != "www.youtube.com":
                return httpx.Response(301, headers={"Location": www})
            if "cookie" not in request.headers and not request.url.query:
                consent = f"https://consent.youtube.com{request.url.path}"
                return httpx.Response(302, headers={"Location": consent})
            page = self.pages.get(request.url.path, "<html></html>")
            return httpx.Response(status, text=page)

        monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", extract_info)
        monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)
        monkeypatch.setattr(
            httpx.HTTPTransport,
            "__init__",
            # Without the TLS set-up, most of the time a client takes to make.
            lambda t, **_k: setattr(t, "_pool", httpcore.ConnectionPool()),
        )
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda _host, port, *_a, **_k: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
            ],
        )


@pytest.fixture
def clock(monkeypatch) -> Clock:
    from app import main  # noqa: F401 - loads every module whose clock is replaced
    from app.services import ytdlp_common, ytdlp_extract

    # Module state that holds times or answers from another test.
    ytdlp_common.ensure_plugins_loaded()
    monkeypatch.setattr(ytdlp_common, "_info_cache", {})
    monkeypatch.setattr(ytdlp_common, "_last_extract_at", 0.0)
    monkeypatch.setattr(ytdlp_common, "_last_interactive_at", 0.0)
    monkeypatch.setattr(ytdlp_common, "_last_extract_failure", None)
    monkeypatch.setattr(ytdlp_extract, "_feed_cache", {})
    return Clock(monkeypatch)


@pytest.fixture
def workers(
    clock, init_db, session, add_video, admin_user, monkeypatch
) -> Iterator[dict[str, BackgroundWorker]]:
    """The loops ``main`` starts on a busy install, by name, not started."""
    from fastapi import FastAPI

    from app import main
    from app.context import install_context
    from app.services.downloads.queue import DownloadQueue

    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    then = datetime.fromtimestamp(clock.now, UTC) - timedelta(days=3)
    for n in range(VIDEOS):
        add_video(
            source_url=f"https://www.youtube.com/watch?v=aaaaaaaaa{n + 1:02d}",
            channel="Library",
            channel_url="https://www.youtube.com/@library",
            write_file=True,
        )
    for n in range(EACH):
        automatic = f"https://www.youtube.com/@automatic{n}"
        session.add_all(
            [
                ChannelFollow(
                    user_id=admin_user.id,
                    channel_url=f"https://youtube.com/@subscribed{n}",
                    channel_name=f"Subscribed {n}",
                ),
                ChannelAutodownload(channel_url=automatic, enabled=True),
                ChannelCatalog(
                    channel_url=automatic,
                    # As the daily refresh leaves it.
                    status=ChannelCatalogStatus.queued,
                    indexed_count=5,
                    updated_at=then,
                    finished_at=then,
                ),
                KbChannel(
                    channel_url=f"https://youtube.com/@asked{n}",
                    status=KbChannelStatus.ready,
                ),
                Playlist(
                    name=f"Playlist {n}",
                    subscribed=True,
                    source_url=f"https://www.youtube.com/playlist?list=PL{n}",
                    owner_user_id=admin_user.id,
                ),
            ]
        )
    session.commit()

    app = FastAPI()
    ctx = init_db["ctx"]
    install_context(app, ctx)
    main.install_caches(app, ctx)
    started: list[Any] = []
    monkeypatch.setattr(ctx.workers, "start", started.append)
    main._start_workers(app, ctx)
    # The rest (download and ffmpeg pools, file watcher) act only on an event.
    yield {w.name: w for w in started if isinstance(w, BackgroundWorker)}


def test_every_worker_has_a_budget(workers):
    unknown = workers.keys() - BUDGETS.keys() - NO_REQUESTS
    assert not unknown, "give each a budget in BUDGETS, or add it to NO_REQUESTS"
    assert not BUDGETS.keys() - workers.keys()


def test_the_other_workers_ask_nothing(workers, clock, monkeypatch):
    youtube = FakeYouTube("answering", monkeypatch)
    for name in sorted(NO_REQUESTS & workers.keys()):
        clock.run(workers[name], HOUR)
        assert youtube.asked == [], name


@pytest.mark.parametrize("mood", ["answering", "gone", "refusing"])
@pytest.mark.parametrize("name", BUDGETS)
def test_an_idle_day_stays_within_budget(workers, clock, monkeypatch, name, mood):
    youtube = FakeYouTube(mood, monkeypatch)
    clock.run(workers[name], DAY)
    budget = BUDGETS[name]
    if mood == "refusing":
        budget = min(budget, WHILE_REFUSED)
    assert len(youtube.asked) <= budget, youtube.asked[-10:]


def test_videos_that_fail_do_not_hold_up_the_rest(workers, clock, monkeypatch):
    """A metadata pass takes 20 videos: 20 gone from YouTube used to fill them all."""
    youtube = FakeYouTube("gone", monkeypatch)
    clock.run(workers["metadata-sync"], 3 * HOUR)
    videos = [url for url in youtube.asked if "/watch?v=" in url]
    assert len(videos) == len(set(videos)) == VIDEOS


@pytest.mark.parametrize("because", ["somebody looks", "a notification"])
def test_live_checks_go_to_the_channels_that_stream(
    workers, clock, monkeypatch, init_db, admin_user, because
):
    """A whole day with Horde open, or with "went live" notifications on: only the
    channel that streamed this month is asked about every five minutes."""
    from app.services import notifications

    if because == "a notification":
        monkeypatch.setattr(
            notifications.targets, "subscribers", lambda _event, _payload: ["phone"]
        )
    else:
        directory = init_db["ctx"].live.directory
        monkeypatch.setattr(directory, "looking", lambda: [admin_user.id])
    youtube = FakeYouTube("answering", monkeypatch)
    youtube.pages["/@subscribed0/live"] = '"/@a/streams" "Streamed 2 days ago"'
    youtube.pages["/@subscribed1/live"] = '"/@b/streams" "Streamed 2 years ago"'
    clock.run(workers["live-poller"], DAY)

    asked = [youtube.asked.count(f"{WWW}/@subscribed{n}/live") for n in range(EACH)]
    assert sum(asked) == len(youtube.asked)
    assert 200 <= asked[0] <= 288
    assert all(3 <= count <= 5 for count in asked[1:])
