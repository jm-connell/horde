"""GET /api/channels/feed: the streams tab (a channel's live streams, past and
current) and the refresh of the uploads from YouTube (``live=true``)."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from app.models import ChannelCatalog, ChannelCatalogStatus, ChannelCatalogVideo
from app.services import channel_catalog, return_youtube_dislike, ytdlp_extract

CHANNEL = "https://www.youtube.com/@alpha"


@pytest.fixture(autouse=True)
def no_background_lookups(monkeypatch):
    """A feed fills in missing views, dates and votes in the background: here
    that finds nothing (and asks nobody), and is over before the test ends."""
    monkeypatch.setattr(ytdlp_extract, "extract_preview", lambda url, **_kw: {})
    monkeypatch.setattr(return_youtube_dislike, "fetch_votes", lambda yt_id: None)
    yield
    for thread in threading.enumerate():
        if thread.name == "feed-enrich":
            thread.join(timeout=10)
            assert not thread.is_alive(), "feed enrichment still running"


def _streams_page() -> dict[str, Any]:
    return {
        "channel": "Alpha",
        "channel_url": CHANNEL,
        "entries": [
            {
                "id": "liveliveliv",
                "url": "https://www.youtube.com/watch?v=liveliveliv",
                "title": "Live now",
                "duration": None,
                "live_status": "is_live",
            },
            {
                "id": "pastpastpas",
                "url": "https://www.youtube.com/watch?v=pastpastpas",
                "title": "Yesterday's stream",
                "duration": 4 * 3600,
                "view_count": 1200,
                "live_status": "was_live",
            },
        ],
        "has_more": False,
    }


def test_streams_tab_reads_the_streams_tab_and_reports_live_status(client, monkeypatch):
    calls: list[tuple[str, int, int, str]] = []

    def fake(channel_url, offset=0, limit=30, *, tab="videos"):
        calls.append((channel_url, offset, limit, tab))
        return _streams_page()

    def no_catalog(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("the streams tab does not use the uploads catalog")

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", fake)
    monkeypatch.setattr(channel_catalog, "catalog_feed_page", no_catalog)
    monkeypatch.setattr(channel_catalog, "maybe_enqueue_for_feed", no_catalog)

    resp = client.get(
        "/api/channels/feed", params={"url": CHANNEL, "tab": "streams", "limit": 10}
    )
    assert resp.status_code == 200
    entries = resp.json()["entries"]
    assert [(e["id"], e["live_status"], e["duration"]) for e in entries] == [
        ("liveliveliv", "is_live", None),
        ("pastpastpas", "was_live", 4 * 3600),
    ]
    assert calls == [(CHANNEL, 0, 10, "streams")]


def test_unknown_tab_is_rejected(client):
    resp = client.get("/api/channels/feed", params={"url": CHANNEL, "tab": "shorts"})
    assert resp.status_code == 422


def test_streams_tab_url():
    assert (
        ytdlp_extract._channel_videos_url(
            "https://www.youtube.com/@a/videos", "streams"
        )
        == "https://www.youtube.com/@a/streams"
    )
    assert (
        ytdlp_extract._channel_videos_url("https://www.youtube.com/@a")
        == "https://www.youtube.com/@a/videos"
    )


# --- live=true: the uploads, refreshed from YouTube --------------------------------


@pytest.fixture
def youtube_uploads(monkeypatch):
    """The channel's uploads as YouTube lists them, newest first; ``fail`` makes
    the next that many requests fail."""
    state: dict[str, Any] = {"ids": ["oldupload01"], "fail": 0}

    def fake(channel_url, offset=0, limit=30, *, tab="videos"):
        if state["fail"]:
            state["fail"] -= 1
            raise RuntimeError("Sign in to confirm you're not a bot")
        entries = [
            {
                "id": yt_id,
                "url": f"https://www.youtube.com/watch?v={yt_id}",
                "title": f"Upload {yt_id}",
                "duration": 600,
                "view_count": 10,
                "published_at": "2026-01-02T00:00:00+00:00",
            }
            for yt_id in state["ids"]
        ]
        return {
            "channel": "Alpha",
            "channel_url": channel_url,
            "entries": entries[offset : offset + limit],
            "has_more": False,
            "playlist_count": None,
        }

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", fake)
    return state


def _refresh(client):
    return client.get("/api/channels/feed", params={"url": CHANNEL, "live": "true"})


def test_a_live_refresh_puts_new_uploads_on_the_channels_list(
    client, session, youtube_uploads
):
    # The channel's list as an earlier listing left it.
    catalog = ChannelCatalog(
        channel_url=CHANNEL,
        channel_name="Alpha",
        status=ChannelCatalogStatus.ready,
        indexed_count=1,
    )
    session.add(catalog)
    session.commit()
    session.add(
        ChannelCatalogVideo(
            catalog_id=catalog.id,
            yt_id="oldupload01",
            url="https://www.youtube.com/watch?v=oldupload01",
            title="Upload oldupload01",
            duration=600,
            position=0,
        )
    )
    session.commit()
    youtube_uploads["ids"].insert(0, "newupload01")

    page = _refresh(client).json()

    assert page["from_catalog"] is True
    assert [e["id"] for e in page["entries"]] == ["newupload01", "oldupload01"]
    assert page["entries"][0]["title"] == "Upload newupload01"
    # It is kept: the stored list counts it from now on.
    status = client.get(
        "/api/channels/catalog/status", params={"channel_url": CHANNEL}
    ).json()
    assert status["channel_catalog"]["indexed_count"] == 2


def test_a_live_refresh_that_fails_shows_youtubes_page_or_says_it_could_not(
    client, youtube_uploads
):
    youtube_uploads["fail"] = 1  # the refresh fails, the plain page then loads
    page = _refresh(client).json()
    assert [e["id"] for e in page["entries"]] == ["oldupload01"]
    assert page["from_catalog"] is False

    youtube_uploads["fail"] = 2
    resp = _refresh(client)
    assert resp.status_code == 400
    assert resp.json()["code"] == "channel_feed_unavailable"
    assert "bot" not in resp.json()["detail"]
