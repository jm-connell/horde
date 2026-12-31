"""GET /api/live, the HLS proxy routes and the live flag of /api/preview/meta."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
import types
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

from app.services import follows, ytdlp_extract
from app.services.live.directory import STALE_LIVE_SEC, LiveCheck
from app.services.live.page import LiveBroadcast

#: The real channel feed read; the ``live_tab`` fixture replaces it in each test.
REAL_FETCH_CHANNEL_FEED = ytdlp_extract.fetch_channel_feed

VID = "abcdefghijk"
ADMIN_CHAN = "https://youtube.com/@adminchan"
OTHER_CHAN = "https://youtube.com/@otherchan"
MEMBER_CHAN = "https://youtube.com/@memberchan"

MANIFEST = (
    "https://manifest.googlevideo.com/api/manifest/hls_playlist/expire/9999999999"
    "/id/x/itag/95/playlist/index.m3u8"
)
SEG = (
    "https://rr1---sn-x.googlevideo.com/videoplayback/id/x.1/itag/95"
    "/source/yt_live_broadcast/expire/9999999999/sq/{n}/file/seg.ts"
)
#: A live adaptive (VP9) format: no playlist, segments are this plus ``&sq=<n>``.
TALL = (
    "https://rr3---sn-x.googlevideo.com/videoplayback?expire=9999999999"
    "&itag=315&source=yt_live_broadcast&sig=AB%3D%3D"
)
PLAYLIST_HEAD = 102
PLAYLIST_FIRST = 100
#: ``GET /api/live/channel`` for a channel that is not live.
NOT_LIVE = {"live": None, "broadcasts": []}
#: The channel feed of a Live tab (``fetch_channel_feed(..., tab="streams")``):
#: two broadcasts live now (the first is also the one the ``/live`` page plays),
#: an upcoming one and a past one.
LIVE_TAB = {
    "entries": [
        {
            "id": "ccccccccccc",
            "title": "Stage A",
            "live_status": "is_live",
            "concurrent_view_count": 5000,
        },
        {
            "id": "ddddddddddd",
            "title": "Stage B",
            "live_status": "is_live",
            "concurrent_view_count": 1200,
        },
        {"id": "eeeeeeeeeee", "title": "Grand final", "live_status": "is_upcoming"},
        {"id": "fffffffffff", "title": "Day 1", "live_status": "was_live"},
    ],
}


def _broadcast(video_id: str = VID, **over: Any) -> LiveBroadcast:
    fields: dict[str, Any] = {
        "video_id": video_id,
        "title": "Stream",
        "channel_name": None,
        "game": "Celeste",
        "viewers": 42,
        "started_at": datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
    }
    fields.update(over)
    return LiveBroadcast(**fields)


@pytest.fixture(autouse=True)
def live_tab(monkeypatch):
    """The Live tab reads of these tests: what they asked, and an empty tab
    unless a test fills ``answer``."""
    from app.services import ytdlp_extract

    reads: list[tuple[Any, ...]] = []
    answer: dict[str, Any] = {"entries": []}

    def fetch(channel_url, offset=0, limit=30, *, tab="videos"):
        reads.append((channel_url, offset, limit, tab))
        if isinstance(answer.get("raise"), BaseException):
            raise answer["raise"]
        return answer

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", fetch)
    return reads, answer


@pytest.fixture
def directory(app):
    return app.state.ctx.live.directory


# --- GET /api/live -------------------------------------------------------------


def test_live_list_only_has_followed_channels(client, session, admin_user, directory):
    follows.follow(session, admin_user.id, ADMIN_CHAN, "Admin Chan")
    directory.record(ADMIN_CHAN, "Admin Chan", _broadcast("aaaaaaaaaaa"))
    directory.record(OTHER_CHAN, "Other", _broadcast("bbbbbbbbbbb"))
    body = client.get("/api/live").json()
    assert body["enabled"] is True
    [item] = body["items"]
    assert item == {
        "channel_url": ADMIN_CHAN,
        "channel_name": "Admin Chan",
        "video_id": "aaaaaaaaaaa",
        "title": "Stream",
        "game": "Celeste",
        "viewers": 42,
        "started_at": "2026-10-01T12:00:00Z",
        "thumbnail_url": "https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault_live.jpg",
        "watch_url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
    }


def test_opening_the_live_list_or_recommended_starts_the_checks(
    client, session, admin_user, directory, monkeypatch
):
    woken: list[bool] = []
    monkeypatch.setattr(
        type(client.app.state.ctx.live), "wake_poller", lambda self: woken.append(True)
    )
    follows.follow(session, admin_user.id, ADMIN_CHAN)
    directory.record(ADMIN_CHAN, "Admin Chan", None)
    assert directory.looking() == []
    # Checked just now: nothing to wait for.
    assert client.get("/api/live").json()["checking"] is False
    assert directory.looking() == [admin_user.id] and woken == [True]
    client.get("/api/live")
    assert woken == [True]

    # Back after an hour away: the list is about to change, so ask again soon.
    later = time.time() + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    assert directory.looking() == []
    assert client.get("/api/discover/feed?prefetch=true").status_code == 200
    assert directory.looking() == [admin_user.id] and len(woken) == 2
    assert client.get("/api/live").json()["checking"] is True


def test_live_list_skips_channels_that_are_not_live(
    client, session, admin_user, directory
):
    follows.follow(session, admin_user.id, ADMIN_CHAN)
    directory.record(ADMIN_CHAN, "Admin Chan", None)
    assert client.get("/api/live").json()["items"] == []


def test_live_list_dedupes_by_video_id(client, session, admin_user, directory):
    follows.follow(session, admin_user.id, ADMIN_CHAN, "Zed")
    follows.follow(session, admin_user.id, OTHER_CHAN, "Alpha")
    directory.record(ADMIN_CHAN, "Zed", _broadcast())
    directory.record(OTHER_CHAN, "Alpha", _broadcast())
    items = client.get("/api/live").json()["items"]
    assert [i["video_id"] for i in items] == [VID]
    assert items[0]["channel_url"] == OTHER_CHAN  # sorted by name, first wins


def test_live_list_is_per_user(
    client, member_client, session, admin_user, member_user, directory
):
    follows.follow(session, admin_user.id, ADMIN_CHAN)
    follows.follow(session, member_user.id, MEMBER_CHAN)
    directory.record(ADMIN_CHAN, "A", _broadcast("aaaaaaaaaaa"))
    directory.record(MEMBER_CHAN, "M", _broadcast("mmmmmmmmmmm"))
    assert [i["video_id"] for i in client.get("/api/live").json()["items"]] == [
        "aaaaaaaaaaa"
    ]
    assert [i["video_id"] for i in member_client.get("/api/live").json()["items"]] == [
        "mmmmmmmmmmm"
    ]


def test_a_restricted_member_sees_only_allowed_channels_live(
    client, member_client, session, member_user, directory
):
    """Parental controls: a follow from before the list was set (or of a
    channel since taken off it) does not show that channel's broadcast."""
    follows.follow(session, member_user.id, MEMBER_CHAN, "Kids Craft")
    follows.follow(session, member_user.id, OTHER_CHAN, "Night Frights")
    directory.record(MEMBER_CHAN, "Kids Craft", _broadcast("kkkkkkkkkkk"))
    directory.record(OTHER_CHAN, "Night Frights", _broadcast("nnnnnnnnnnn"))

    def live_ids() -> list[str]:
        return [i["video_id"] for i in member_client.get("/api/live").json()["items"]]

    assert live_ids() == ["kkkkkkkkkkk", "nnnnnnnnnnn"]
    resp = client.put(
        f"/api/users/{member_user.id}/allowed-channels",
        json={"channels": [{"url": MEMBER_CHAN, "name": "Kids Craft"}]},
    )
    assert resp.status_code == 200, resp.text
    assert live_ids() == ["kkkkkkkkkkk"]


def test_live_list_ignores_unfollowed_channels(client, session, admin_user, directory):
    follows.follow(session, admin_user.id, ADMIN_CHAN)
    follows.unfollow(session, admin_user.id, ADMIN_CHAN)
    directory.record(ADMIN_CHAN, "A", _broadcast())
    assert client.get("/api/live").json()["items"] == []


def test_hiding_a_channels_live_streams_keeps_it_followed(
    client, session, admin_user, directory
):
    follows.follow(session, admin_user.id, ADMIN_CHAN, "Admin Chan")
    directory.record(ADMIN_CHAN, "Admin Chan", _broadcast("aaaaaaaaaaa"))
    resp = client.patch(
        "/api/follows", json={"channel_url": ADMIN_CHAN, "hide_live": True}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["hide_live"] is True
    assert client.get("/api/live").json()["items"] == []
    [followed] = client.get("/api/follows").json()["items"]
    assert followed["channel_url"] == ADMIN_CHAN and followed["hide_live"] is True
    # And back.
    client.patch("/api/follows", json={"channel_url": ADMIN_CHAN, "hide_live": False})
    assert [i["video_id"] for i in client.get("/api/live").json()["items"]] == [
        "aaaaaaaaaaa"
    ]


def test_a_new_follow_shows_live_streams_again(client, session, admin_user):
    follows.follow(session, admin_user.id, ADMIN_CHAN, "Admin Chan")
    # The handle form works as it does for PUT.
    resp = client.patch(
        "/api/follows", json={"channel_url": "@adminchan", "hide_live": True}
    )
    assert resp.status_code == 200, resp.text
    follows.unfollow(session, admin_user.id, ADMIN_CHAN)
    follows.follow(session, admin_user.id, ADMIN_CHAN, "Admin Chan")
    [row] = client.get("/api/follows").json()["items"]
    assert row["hide_live"] is False


def test_hiding_live_streams_needs_a_followed_channel(client):
    resp = client.patch(
        "/api/follows", json={"channel_url": OTHER_CHAN, "hide_live": True}
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "not_followed"


def test_live_list_enabled_flag(client, monkeypatch):
    monkeypatch.setattr("app.api.live.LIVE_POLL_SEC", 0)
    body = client.get("/api/live").json()
    assert body["items"] == []
    assert body["enabled"] is False


def test_live_list_requires_sign_in(anon_client):
    assert anon_client.get("/api/live").status_code == 401


# --- GET /api/live/channel ----------------------------------------------------


def test_channel_live_reads_a_fresh_background_check(
    client, directory, monkeypatch, live_tab
):
    def no_fetch(url):  # pragma: no cover - must not be called
        raise AssertionError("fresh state must not be re-checked")

    monkeypatch.setattr("app.api.live.check_channel", no_fetch)
    _reads, answer = live_tab
    answer["entries"] = [
        {"id": "bbbbbbbbbbb", "live_status": "is_live", "concurrent_view_count": 7}
    ]
    directory.record(ADMIN_CHAN, "Admin Chan", _broadcast())
    body = client.get(
        "/api/live/channel", params={"url": "https://www.youtube.com/@AdminChan/videos"}
    ).json()
    assert body["live"]["video_id"] == VID
    assert body["live"]["channel_url"] == ADMIN_CHAN
    assert [(b["video_id"], b["viewers"]) for b in body["broadcasts"]] == [
        (VID, 42),
        ("bbbbbbbbbbb", 7),
    ]


def test_channel_live_checks_an_unknown_channel_once(client, directory, monkeypatch):
    calls: list[str] = []

    def check(url):
        calls.append(url)
        return LiveCheck(_broadcast("ccccccccccc"))

    monkeypatch.setattr("app.api.live.check_channel", check)
    for _ in range(2):
        body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
        assert body["live"]["video_id"] == "ccccccccccc"
    assert calls == [OTHER_CHAN]


def test_channel_live_lists_every_concurrent_broadcast(client, monkeypatch, live_tab):
    """A channel live on two stages at once: both come back, the one its
    ``/live`` page plays first, each with its own viewer count. The tab is read
    as the channel page's Live tab reads it, so the two share one cache."""
    reads, answer = live_tab
    answer.update(LIVE_TAB)
    monkeypatch.setattr(
        "app.api.live.check_channel",
        lambda url: LiveCheck(_broadcast("ccccccccccc", title="Stage A", viewers=5100)),
    )
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body["live"]["video_id"] == "ccccccccccc"
    assert [(b["video_id"], b["title"], b["viewers"]) for b in body["broadcasts"]] == [
        ("ccccccccccc", "Stage A", 5100),  # the /live page's reading wins
        ("ddddddddddd", "Stage B", 1200),
    ]
    stage_b = body["broadcasts"][1]
    assert stage_b["channel_url"] == OTHER_CHAN
    assert stage_b["watch_url"] == "https://www.youtube.com/watch?v=ddddddddddd"
    assert reads == [(OTHER_CHAN, 0, 30, "streams")]


def test_channel_live_reads_no_live_tab_when_not_live(client, monkeypatch, live_tab):
    reads, _answer = live_tab
    monkeypatch.setattr("app.api.live.check_channel", lambda url: LiveCheck(None))
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body == NOT_LIVE
    assert reads == []


def test_a_failed_live_tab_read_keeps_the_broadcast(
    client, directory, monkeypatch, live_tab
):
    _reads, answer = live_tab
    answer["raise"] = RuntimeError("ERROR: [youtube:tab] unable to parse the page")
    monkeypatch.setattr(
        "app.api.live.check_channel", lambda url: LiveCheck(_broadcast())
    )
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body["live"]["video_id"] == VID
    assert [b["video_id"] for b in body["broadcasts"]] == [VID]
    assert directory.paused_until == 0


@pytest.mark.parametrize(
    "error",
    [
        "ERROR: [youtube:tab] HTTP Error 429: Too Many Requests",
        "ERROR: [youtube:tab] Sign in to confirm you're not a bot",
    ],
)
def test_youtube_pushing_back_on_the_live_tab_pauses_live_checks(
    client, directory, monkeypatch, live_tab, error
):
    """Review finding: a rate limit or bot check on the Live tab read only
    logged, and every page view asked again."""
    reads, answer = live_tab
    answer["raise"] = RuntimeError(error)
    monkeypatch.setattr(
        "app.api.live.check_channel", lambda url: LiveCheck(_broadcast())
    )
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body["live"]["video_id"] == VID
    assert directory.paused_until > 0
    client.get("/api/live/channel", params={"url": OTHER_CHAN})
    assert len(reads) == 1  # not asked again while paused


def _ytdlp_logging(message: str):
    """A yt-dlp that, like the real one under ``ignoreerrors``, reports a failed
    tab read to its logger and returns nothing."""

    class LoggingYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def extract_info(self, _url, download=False):
            assert self.opts["ignoreerrors"]
            self.opts["logger"].error(message)
            return None

    return types.SimpleNamespace(YoutubeDL=LoggingYDL)


@pytest.mark.parametrize(
    ("error", "paused"),
    [
        ("ERROR: [youtube:tab] @otherchan: HTTP Error 429: Too Many Requests", True),
        ("ERROR: [youtube:tab] @otherchan: Sign in to confirm you're not a bot", True),
        (
            "ERROR: [youtube:tab] @otherchan: This channel does not have a streams tab",
            False,
        ),
    ],
)
def test_youtube_refusing_the_real_live_tab_read_pauses_live_checks(
    client, directory, monkeypatch, error, paused
):
    """yt-dlp reads channel tabs with ``ignoreerrors``: a 429 or bot check was
    logged, not raised, and came back as an empty tab, so live checks never
    paused and the empty tab was cached as the channel's Live tab."""
    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", REAL_FETCH_CHANNEL_FEED)
    monkeypatch.setattr(ytdlp_extract, "_feed_cache", {})
    monkeypatch.setitem(sys.modules, "yt_dlp", _ytdlp_logging(error))
    monkeypatch.setattr(
        "app.api.live.check_channel", lambda url: LiveCheck(_broadcast())
    )
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert [b["video_id"] for b in body["broadcasts"]] == [VID]
    assert (directory.paused_until > 0) is paused
    assert bool(ytdlp_extract._feed_cache) is not paused


def test_a_flat_listing_keeps_a_broadcasts_viewer_count():
    from app.services.ytdlp_extract import _map_flat_video_entry

    entry = _map_flat_video_entry(
        {
            "id": "ddddddddddd",
            "url": "https://www.youtube.com/watch?v=ddddddddddd",
            "title": "Stage B",
            "live_status": "is_live",
            "concurrent_view_count": 1200,
        }
    )
    assert entry is not None
    assert entry["concurrent_view_count"] == 1200


def test_channel_live_is_null_when_not_live_or_the_check_fails(
    client, directory, monkeypatch
):
    from app.services.url_safety import UrlFetchError

    monkeypatch.setattr("app.api.live.check_channel", lambda url: LiveCheck(None))
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body == NOT_LIVE

    def boom(url):
        raise UrlFetchError("HTTP 500")

    monkeypatch.setattr("app.api.live.check_channel", boom)
    body = client.get("/api/live/channel", params={"url": MEMBER_CHAN}).json()
    assert body == NOT_LIVE


def test_channel_live_survives_a_ytdlp_failure(client, directory, monkeypatch):
    def boom(url):
        raise RuntimeError("ERROR: [youtube] Sign in to confirm")

    monkeypatch.setattr("app.api.live.check_channel", boom)
    resp = client.get("/api/live/channel", params={"url": OTHER_CHAN})
    assert resp.status_code == 200
    assert resp.json() == NOT_LIVE


def test_channel_live_drops_a_broadcast_no_check_has_confirmed_lately(
    client, directory, monkeypatch
):
    directory.record(OTHER_CHAN, "Other", _broadcast())
    state = directory.get(OTHER_CHAN)
    assert state is not None
    old = state.confirmed_at - STALE_LIVE_SEC - 60
    directory.seed([replace(state, confirmed_at=old)])  # checked_at stays fresh
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body == NOT_LIVE


def test_channel_live_backs_off_after_a_429(client, directory, monkeypatch):
    from app.services.url_safety import UrlFetchError

    calls: list[str] = []

    def limited(url):
        calls.append(url)
        raise UrlFetchError("HTTP 429")

    monkeypatch.setattr("app.api.live.check_channel", limited)
    client.get("/api/live/channel", params={"url": OTHER_CHAN})
    client.get("/api/live/channel", params={"url": MEMBER_CHAN})
    assert calls == [OTHER_CHAN]  # paused after the first
    assert directory.paused_until > 0


def test_channel_live_fetches_nothing_when_checks_are_off(
    client, directory, monkeypatch
):
    def no_fetch(url):  # pragma: no cover - must not be called
        raise AssertionError("live checks are off")

    monkeypatch.setattr("app.api.live.LIVE_POLL_SEC", 0)
    monkeypatch.setattr("app.api.live.check_channel", no_fetch)
    body = client.get("/api/live/channel", params={"url": OTHER_CHAN}).json()
    assert body == NOT_LIVE
    assert directory.get(OTHER_CHAN) is None


def test_channel_live_refuses_other_hosts(client, monkeypatch):
    def no_fetch(url):  # pragma: no cover - must not be called
        raise AssertionError("not a YouTube URL")

    monkeypatch.setattr("app.api.live.check_channel", no_fetch)
    resp = client.get("/api/live/channel", params={"url": "https://example.com/@x"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_url"


def test_channel_live_rejects_a_non_url(client):
    resp = client.get("/api/live/channel", params={"url": "   "})
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_url"


def test_channel_live_requires_sign_in(anon_client):
    assert (
        anon_client.get("/api/live/channel", params={"url": OTHER_CHAN}).status_code
        == 401
    )


# --- HLS proxy -----------------------------------------------------------------


def _info(vid: str = VID, *, live: bool = True) -> dict[str, Any]:
    return {
        "id": vid,
        "title": "t",
        "is_live": live,
        "live_status": "is_live" if live else "not_live",
        "formats": [
            {
                "format_id": "95",
                "protocol": "m3u8_native",
                "url": MANIFEST,
                "vcodec": "avc1.4d401f",
                "acodec": "mp4a.40.2",
                "height": 720,
                "width": 1280,
                "tbr": 2500,
                "fps": 30,
            }
        ],
    }


def _playlist_text() -> str:
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-TARGETDURATION:2",
        f"#EXT-X-MEDIA-SEQUENCE:{PLAYLIST_FIRST}",
    ]
    for n in range(PLAYLIST_FIRST, PLAYLIST_HEAD + 1):
        lines += ["#EXTINF:2.000,", SEG.format(n=n)]
    return "\n".join(lines) + "\n"


class Upstream:
    """Fake googlevideo: records requests; per-URL status overrides."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        self.segment_statuses: list[int] = []  # consumed by real segment fetches
        self.extra_ok_sqs: set[int] = set()  # earlier segments the DVR probe finds

    async def __call__(
        self, url: str, headers: dict[str, str], stream: bool
    ) -> httpx.Response:
        self.requests.append(url)
        request = httpx.Request("GET", url)
        if url == MANIFEST:
            return httpx.Response(
                200, content=_playlist_text().encode(), request=request
            )
        if url.startswith(TALL + "&sq="):
            sq = int(url.rsplit("=", 1)[1])
            return httpx.Response(200, content=f"WEBM{sq}".encode(), request=request)
        sq = int(url.split("/sq/")[1].split("/")[0])
        if sq > PLAYLIST_HEAD or (sq < PLAYLIST_FIRST and sq not in self.extra_ok_sqs):
            return httpx.Response(404, request=request)
        if self.segment_statuses:
            return httpx.Response(
                self.segment_statuses.pop(0), content=b"x", request=request
            )
        return httpx.Response(200, content=f"TS{sq}".encode(), request=request)


@pytest.fixture
def upstream(monkeypatch, app):
    fake = Upstream()
    monkeypatch.setattr("app.api.live._fetch", fake)
    yield fake
    app.state.ctx.live.sessions.close_all()


@pytest.fixture
def extracted(monkeypatch):
    """yt-dlp stand-in: ``calls`` records (url, force); ``info`` is the answer."""
    state: dict[str, Any] = {"info": _info(), "calls": []}

    def fake(url: str, *, force: bool = False) -> dict[str, Any]:
        state["calls"].append((url, force))
        return state["info"]

    monkeypatch.setattr("app.services.stream_preview._extract_preview_info", fake)
    return state


def _media_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln and not ln.startswith("#")]


def test_master_playlist_lists_the_variant(client, upstream, extracted):
    resp = client.get(f"/api/live/{VID}/master.m3u8")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert resp.headers["cache-control"] == "no-store"
    lines = resp.text.splitlines()
    assert lines[0] == "#EXTM3U"
    inf = next(ln for ln in lines if ln.startswith("#EXT-X-STREAM-INF:"))
    assert "BANDWIDTH=2500000" in inf
    assert "RESOLUTION=1280x720" in inf
    assert 'CODECS="avc1.4d401f,mp4a.40.2"' in inf
    assert _media_lines(resp.text) == ["v/95.m3u8"]
    assert extracted["calls"] == [(f"https://www.youtube.com/watch?v={VID}", False)]


def test_session_is_reused_between_requests(client, upstream, extracted):
    client.get(f"/api/live/{VID}/master.m3u8")
    client.get(f"/api/live/{VID}/master.m3u8")
    assert len(extracted["calls"]) == 1


def test_media_playlist_rewrites_segments_and_sequence(client, upstream, extracted):
    upstream.extra_ok_sqs = set()  # no DVR beyond the playlist
    resp = client.get(f"/api/live/{VID}/v/95.m3u8")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert f"#EXT-X-MEDIA-SEQUENCE:{PLAYLIST_FIRST}" in resp.text
    assert "#EXT-X-TARGETDURATION:2" in resp.text
    assert "#EXT-X-ENDLIST" not in resp.text
    assert _media_lines(resp.text) == [
        f"../seg/95/{n}.ts" for n in range(PLAYLIST_FIRST, PLAYLIST_HEAD + 1)
    ]
    assert "googlevideo" not in resp.text


def test_media_playlist_extends_back_when_the_dvr_probe_finds_segments(
    client, upstream, extracted
):
    upstream.extra_ok_sqs = set(range(PLAYLIST_FIRST))
    resp = client.get(f"/api/live/{VID}/v/95.m3u8")
    assert resp.status_code == 200
    uris = _media_lines(resp.text)
    seqs = [int(u.rsplit("/", 1)[1].removesuffix(".ts")) for u in uris]
    # The probe runs in the background, so the first answer may or may not include
    # the earlier segments; either way it is contiguous and ends at the live edge.
    assert seqs == list(range(seqs[0], PLAYLIST_HEAD + 1))
    assert seqs[0] <= PLAYLIST_FIRST
    first_seq = int(
        next(
            ln
            for ln in resp.text.splitlines()
            if ln.startswith("#EXT-X-MEDIA-SEQUENCE:")
        ).split(":")[1]
    )
    assert first_seq == seqs[0]


def test_segment_streams_the_upstream_body(client, upstream, extracted):
    client.get(f"/api/live/{VID}/v/95.m3u8")
    resp = client.get(f"/api/live/{VID}/seg/95/101.ts")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "video/mp2t"
    assert resp.headers["cache-control"] == "private, max-age=3600"
    assert resp.content == b"TS101"
    assert SEG.format(n=101) in upstream.requests


def test_segment_without_a_playlist_uses_nothing_unknown(client, upstream, extracted):
    # No playlist fetched yet: the session has no template, so nothing is addressable.
    resp = client.get(f"/api/live/{VID}/seg/95/101.ts")
    assert resp.status_code == 404
    assert resp.json()["code"] == "segment_gone"


def test_segment_403_re_extracts_once_and_retries(client, app, upstream, extracted):
    client.get(f"/api/live/{VID}/v/95.m3u8")
    [live_session] = app.state.ctx.live.sessions.sessions()
    live_session._resolved_at -= 3600  # the 8 s re-extraction debounce has passed
    upstream.segment_statuses = [403]
    resp = client.get(f"/api/live/{VID}/seg/95/101.ts")
    assert resp.status_code == 200
    assert resp.content == b"TS101"
    assert extracted["calls"] == [
        (f"https://www.youtube.com/watch?v={VID}", False),
        (f"https://www.youtube.com/watch?v={VID}", True),
    ]


def test_segment_persistent_403_gives_up_after_one_retry(
    client, app, upstream, extracted
):
    client.get(f"/api/live/{VID}/v/95.m3u8")
    [live_session] = app.state.ctx.live.sessions.sessions()
    live_session._resolved_at -= 3600
    upstream.segment_statuses = [403, 403, 403]
    resp = client.get(f"/api/live/{VID}/seg/95/101.ts")
    assert resp.status_code == 502
    assert resp.json()["code"] == "live_upstream"
    assert sum(1 for c in extracted["calls"] if c[1]) == 1


def test_segment_404_is_gone(client, upstream, extracted):
    client.get(f"/api/live/{VID}/v/95.m3u8")
    resp = client.get(f"/api/live/{VID}/seg/95/{PLAYLIST_HEAD + 50}.ts")
    assert resp.status_code == 404
    assert resp.json()["code"] == "segment_gone"


def test_segment_unknown_variant_is_404(client, upstream, extracted):
    resp = client.get(f"/api/live/{VID}/seg/nope/101.ts")
    assert resp.status_code == 404
    assert resp.json()["code"] == "not_found"


TALL_FORMAT = {
    "format_id": "315",
    "protocol": "https",
    "ext": "webm",
    "url": TALL,
    "vcodec": "vp9",
    "acodec": "none",
    "width": 3840,
    "height": 2160,
    "fps": 60,
    "tbr": 18016,
}


@pytest.fixture
def tall(monkeypatch, extracted):
    """A JS runtime is configured; the extra lookup finds a 2160p VP9 format."""
    extracted["info"] = _split_info()
    state: dict[str, Any] = {"formats": [TALL_FORMAT], "calls": []}

    def fake(url: str, *, force: bool = False) -> list[dict[str, Any]]:
        state["calls"].append((url, force))
        return state["formats"]

    monkeypatch.setattr("app.services.live.extract.YTDLP_JS_RUNTIME", "deno")
    monkeypatch.setattr("app.services.live.extract.extract_tall_formats", fake)
    return state


def _settle(client, app) -> None:
    """Let what a session started behind its opening finish (the first
    playlists, the DVR probe, the 1440p/2160p lookup)."""

    async def wait() -> None:
        for live_session in app.state.ctx.live.sessions.sessions():
            while live_session._tasks:
                await asyncio.sleep(0.01)

    client.portal.call(wait)


def _variants(client) -> dict[str, Any]:
    resp = client.get(f"/api/live/{VID}/variants")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_the_stream_starts_without_waiting_for_the_taller_lookup(
    client, upstream, tall, monkeypatch
):
    release = threading.Event()

    def slow(url: str, *, force: bool = False) -> list[dict[str, Any]]:
        release.wait(5)
        return [TALL_FORMAT]

    monkeypatch.setattr("app.services.live.extract.extract_tall_formats", slow)
    try:
        # The master and the playlists answer while the lookup is still running.
        master = client.get(f"/api/live/{VID}/master.m3u8")
        assert master.status_code == 200
        assert _media_lines(master.text) == ["v/232.m3u8"]
        assert client.get(f"/api/live/{VID}/v/232.m3u8").status_code == 200
    finally:
        release.set()
    # ...and once it is over, the playlist lists what it found.
    assert _variants(client) == {
        "settled": True,
        "variants": [
            {"width": 1280, "height": 720},
            {"width": 3840, "height": 2160},
        ],
    }
    assert "v/315.m3u8" in client.get(f"/api/live/{VID}/master.m3u8").text


def test_variants_answers_unsettled_when_the_lookup_outlasts_the_wait(
    client, upstream, tall, monkeypatch
):
    release = threading.Event()

    def slow(url: str, *, force: bool = False) -> list[dict[str, Any]]:
        release.wait(5)
        return [TALL_FORMAT]

    monkeypatch.setattr("app.services.live.extract.extract_tall_formats", slow)
    monkeypatch.setattr("app.api.live.VARIANTS_WAIT_SEC", 0.05)
    try:
        assert _variants(client) == {
            "settled": False,
            "variants": [{"width": 1280, "height": 720}],
        }
    finally:
        release.set()
    monkeypatch.setattr("app.api.live.VARIANTS_WAIT_SEC", 5.0)
    assert _variants(client)["settled"] is True


def test_tall_vp9_variant_is_listed_and_served_as_webm(client, upstream, tall):
    assert _variants(client)["settled"] is True
    master = client.get(f"/api/live/{VID}/master.m3u8").text
    assert "v/315.m3u8" in master and 'CODECS="vp09.00.51.08,mp4a.40.2"' in master
    assert tall["calls"] == [(f"https://www.youtube.com/watch?v={VID}", False)]
    playlist = client.get(f"/api/live/{VID}/v/315.m3u8").text
    assert "../seg/315/101.webm" in _media_lines(playlist)
    resp = client.get(f"/api/live/{VID}/seg/315/101.webm")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "video/webm"
    assert resp.content == b"WEBM101"
    assert TALL + "&sq=101" in upstream.requests


def test_opening_a_stream_logs_how_long_each_lookup_took(
    client, upstream, tall, caplog
):
    with caplog.at_level("INFO", logger="app.api.live"):
        assert _variants(client)["settled"] is True
    timed = [r.getMessage() for r in caplog.records if "lookup took" in r.message]
    assert len(timed) == 2 and all(VID in line for line in timed)
    assert timed[0].startswith("live stream lookup took")
    assert timed[1].startswith("live 1440p/2160p lookup took")


def test_tall_segment_head_answers_the_type_without_fetching(
    client, app, upstream, tall
):
    # Shaka asks HEAD for a segment type its URL does not name (HLS has no
    # WebM); that must not pull a 9 MB segment from YouTube.
    client.get(f"/api/live/{VID}/master.m3u8")
    _settle(client, app)
    before = list(upstream.requests)
    resp = client.head(f"/api/live/{VID}/seg/315/101.webm")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "video/webm"
    assert upstream.requests == before
    assert client.head(f"/api/live/{VID}/seg/nope/101.webm").status_code == 404


def test_a_failing_tall_lookup_still_plays_the_hls_ladder(
    client, upstream, tall, monkeypatch
):
    def busy(url: str, *, force: bool = False) -> list[dict[str, Any]]:
        raise HTTPException(429, "busy")  # e.g. the yt-dlp slot wait ran out

    monkeypatch.setattr("app.services.live.extract.extract_tall_formats", busy)
    assert _variants(client) == {
        "settled": True,
        "variants": [{"width": 1280, "height": 720}],
    }
    resp = client.get(f"/api/live/{VID}/master.m3u8")
    assert resp.status_code == 200
    assert "v/232.m3u8" in resp.text and "v/315.m3u8" not in resp.text


def test_no_tall_lookup_without_a_js_runtime(client, upstream, tall, monkeypatch):
    monkeypatch.setattr("app.services.live.extract.YTDLP_JS_RUNTIME", "")
    assert _variants(client)["settled"] is True
    master = client.get(f"/api/live/{VID}/master.m3u8").text
    assert "v/315.m3u8" not in master and "v/232.m3u8" in master
    assert tall["calls"] == []


def test_a_url_refresh_looks_the_taller_formats_up_again(client, app, upstream, tall):
    assert _variants(client)["settled"] is True
    [live_session] = app.state.ctx.live.sessions.sessions()
    live_session._resolved_at -= 3600  # the 8 s re-extraction debounce has passed
    upstream.segment_statuses = [403]
    assert client.get(f"/api/live/{VID}/seg/232/101.ts").status_code == 200
    url = f"https://www.youtube.com/watch?v={VID}"
    assert tall["calls"] == [(url, False), (url, True)]
    assert "v/315.m3u8" in client.get(f"/api/live/{VID}/master.m3u8").text


def test_a_muxed_ladder_runs_no_taller_lookup(client, upstream, tall, extracted):
    # The taller formats are video only; without a separate audio rendition
    # they cannot play, so they are not looked up.
    extracted["info"] = _info()
    assert _variants(client) == {
        "settled": True,
        "variants": [{"width": 1280, "height": 720}],
    }
    assert tall["calls"] == []


def test_opening_fetches_the_first_playlists_before_a_player_asks(
    client, app, upstream, extracted
):
    extracted["info"] = _split_info()
    client.get(f"/api/live/{VID}/master.m3u8")
    _settle(client, app)
    # One fetch each for the tallest video variant and the audio rendition
    # (the fixture serves one playlist URL for both), then the DVR probe.
    assert upstream.requests[:2] == [MANIFEST, MANIFEST]
    [live_session] = app.state.ctx.live.sessions.sessions()
    assert live_session.variants["232"].rendered is not None
    assert live_session.variants["234"].rendered is not None


def test_not_live_master_is_409(client, upstream, extracted):
    extracted["info"] = _info(live=False)
    resp = client.get(f"/api/live/{VID}/master.m3u8")
    assert resp.status_code == 409
    assert resp.json()["code"] == "not_live"


def test_live_without_muxed_hls_formats_is_409(client, upstream, extracted):
    extracted["info"]["formats"][0]["acodec"] = "none"
    resp = client.get(f"/api/live/{VID}/master.m3u8")
    assert resp.status_code == 409
    assert resp.json()["code"] == "not_live"


def _split_info() -> dict[str, Any]:
    """How YouTube serves many broadcasts now: video-only TS + audio-only AAC."""
    info = _info()
    base = {"protocol": "m3u8_native", "url": MANIFEST}
    info["formats"] = [
        {**base, "format_id": "233", "vcodec": "none", "acodec": None},
        {**base, "format_id": "234", "vcodec": "none", "acodec": None},
        {
            **base,
            "format_id": "232",
            "vcodec": "avc1.4D401F",
            "acodec": "none",
            "height": 720,
            "width": 1280,
            "tbr": 2448,
        },
    ]
    return info


def test_split_audio_and_video_streams_play(client, upstream, extracted):
    extracted["info"] = _split_info()
    master = client.get(f"/api/live/{VID}/master.m3u8")
    assert master.status_code == 200
    assert (
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="Audio",DEFAULT=YES,'
        'AUTOSELECT=YES,URI="v/234.m3u8"' in master.text
    )
    inf = next(ln for ln in master.text.splitlines() if ln.startswith("#EXT-X-STREAM"))
    # The video's bitrate plus the audio rendition's (128 kbit/s when unstated).
    assert "BANDWIDTH=2576000" in inf
    assert 'CODECS="avc1.4D401F,mp4a.40.2"' in inf
    assert 'AUDIO="audio"' in inf
    assert _media_lines(master.text) == ["v/232.m3u8"]

    audio = client.get(f"/api/live/{VID}/v/234.m3u8")
    assert audio.status_code == 200
    assert _media_lines(audio.text)[-1] == f"../seg/234/{PLAYLIST_HEAD}.aac"
    video = client.get(f"/api/live/{VID}/v/232.m3u8")
    assert _media_lines(video.text)[-1] == f"../seg/232/{PLAYLIST_HEAD}.ts"

    seg = client.get(f"/api/live/{VID}/seg/234/101.aac")
    assert seg.status_code == 200
    assert seg.headers["content-type"] == "audio/aac"
    assert seg.content == b"TS101"


def test_extraction_failure_is_502(client, upstream, monkeypatch):
    def boom(url: str, *, force: bool = False):
        raise RuntimeError("yt-dlp exploded")

    monkeypatch.setattr("app.services.stream_preview._extract_preview_info", boom)
    resp = client.get(f"/api/live/{VID}/master.m3u8")
    assert resp.status_code == 502
    assert resp.json()["code"] == "live_upstream"


def test_unknown_variant_playlist_is_404(client, upstream, extracted):
    resp = client.get(f"/api/live/{VID}/v/nope.m3u8")
    assert resp.status_code == 404
    assert resp.json()["code"] == "not_found"


def test_upstream_playlist_error_is_502(client, upstream, extracted, monkeypatch):
    async def failing(url: str, headers: dict[str, str], stream: bool):
        return httpx.Response(500, request=httpx.Request("GET", url))

    monkeypatch.setattr("app.api.live._fetch", failing)
    resp = client.get(f"/api/live/{VID}/v/95.m3u8")
    assert resp.status_code == 502
    assert resp.json()["code"] == "live_upstream"


@pytest.mark.parametrize(
    "path",
    [
        "/api/live/short/master.m3u8",
        "/api/live/{vid}!!/master.m3u8",
        "/api/live/{vid}/v/bad key.m3u8",
        "/api/live/{vid}/seg/95/-1.ts",
        "/api/live/{vid}/seg/95/abc.ts",
    ],
)
def test_invalid_path_parameters_are_rejected(client, upstream, extracted, path):
    resp = client.get(path.format(vid=VID))
    assert resp.status_code in (404, 422)
    assert extracted["calls"] == []


def test_live_chat_is_read_at_the_players_live_edge(
    client, upstream, extracted, monkeypatch
):
    """A player's live edge trails the newest segment by three target durations
    (the HLS hold-back): the chat a viewer gets stops there, not at "now"."""
    now = 1_763_740_900_000
    monkeypatch.setattr("app.api.live.now_ms", lambda: now)
    monkeypatch.setattr(
        "app.services.chat_replay.live.open_live_chat",
        lambda yt_id: (None, None, "is_live"),
    )
    # Nobody is playing it yet: there is no edge to allow for.
    assert client.get(f"/api/live/{VID}/chat").json()["cutoff_ms"] == now
    client.get(f"/api/live/{VID}/v/95.m3u8")  # 2 s segments
    assert client.get(f"/api/live/{VID}/chat").json()["cutoff_ms"] == now - 6000
    behind = client.get(f"/api/live/{VID}/chat", params={"behind_ms": 60_000})
    assert behind.json()["cutoff_ms"] == now - 60_000 - 6000


def test_hls_routes_require_sign_in(anon_client):
    assert anon_client.get(f"/api/live/{VID}/master.m3u8").status_code == 401
    assert anon_client.get(f"/api/live/{VID}/v/95.m3u8").status_code == 401
    assert anon_client.get(f"/api/live/{VID}/seg/95/1.ts").status_code == 401


# --- /api/preview/meta ---------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "is_live", "was_live", "live_status"),
    [
        ({"is_live": True, "live_status": "is_live"}, True, False, "is_live"),
        # yt-dlp's older flag alone.
        ({"is_live": True}, True, False, "is_live"),
        ({"live_status": "was_live"}, False, True, "was_live"),
        # Ended, YouTube still processing it: was_live too; live_status tells
        # the two apart.
        ({"live_status": "post_live"}, False, True, "post_live"),
        ({"live_status": "not_live"}, False, False, "not_live"),
        ({}, False, False, None),
    ],
)
def test_preview_meta_says_whether_a_stream_is_or_was_live(
    client, monkeypatch, flags, is_live, was_live, live_status
):
    monkeypatch.setattr(
        "app.services.stream_preview._extract_preview_info",
        lambda url, **_kw: {"id": VID, "title": "Some stream", **flags},
    )
    resp = client.get(
        "/api/preview/meta", params={"url": f"https://www.youtube.com/watch?v={VID}"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["is_live"], body["was_live"], body["live_status"]) == (
        is_live,
        was_live,
        live_status,
    )


@pytest.mark.parametrize(
    ("timestamp", "published"),
    [
        (1725192000, datetime(2024, 9, 1, 12, tzinfo=UTC)),
        (None, None),
        ("soon", None),
        (0, None),
    ],
)
def test_preview_meta_says_when_a_stream_was_published(
    client, monkeypatch, timestamp, published
):
    monkeypatch.setattr(
        "app.services.stream_preview._extract_preview_info",
        lambda url, **_kw: {"id": VID, "title": "x", "timestamp": timestamp},
    )
    resp = client.get(
        "/api/preview/meta", params={"url": f"https://www.youtube.com/watch?v={VID}"}
    )
    assert resp.status_code == 200, resp.text
    raw = resp.json()["published_at"]
    got = datetime.fromisoformat(raw.replace("Z", "+00:00")) if raw else None
    assert got == published
