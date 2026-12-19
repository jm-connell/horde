"""Library: keyword search, channel list, progress expiry, tags, the library map."""

import threading
from datetime import UTC, datetime, timedelta

import pytest

from app.services import library


def _ago(days: int = 0, hours: int = 0) -> datetime:
    return datetime.now(UTC) - timedelta(days=days, hours=hours)


def _titles(client, **params) -> list[str]:
    return [
        row["title"] for row in client.get("/api/videos", params=params).json()["items"]
    ]


def test_keyword_search_needs_every_word_as_a_whole_word(client, add_video):
    add_video(title="I painted his House to Fix his WiFi", channel="LTT")
    add_video(title="I painted a mural", channel="LTT")
    add_video(title="How to fix a router", channel="LTT")
    add_video(title="I bought a cheap used car", channel="LTT")
    add_video(title="The RTX 4090 graphics card", channel="LTT")
    add_video(
        title="Upgrade your home WiFi",
        channel="LTT",
        description="Switch carriers and save on your phone plan.",
    )

    assert _titles(client, q="paint fix") == ["I painted his House to Fix his WiFi"]
    assert _titles(client, q="car") == ["I bought a cheap used car"]


def test_watch_state_queries_need_a_user(session):
    with pytest.raises(ValueError, match="user_id"):
        library.query_videos(session, continue_watching=True)
    with pytest.raises(ValueError, match="user_id"):
        library.query_videos(session, sort="last_watched_at")


def test_the_scanner_tick_expires_stale_progress(
    session, add_video, admin_user, set_watch, monkeypatch
):
    """Expiry left the progress ping; the scanner's periodic pass must still run it."""
    from app.logging_config import FailureLog
    from app.models import UserVideoState
    from app.services import scanner

    stale, fresh = add_video(title="Old"), add_video(title="New")
    set_watch(admin_user, stale, 50.0, _ago(days=30))
    set_watch(admin_user, fresh, 50.0, datetime.now(UTC))
    monkeypatch.setattr(scanner, "scan_once", lambda **_k: None)
    worker = type("W", (), {"stopping": False})()
    failures = FailureLog(scanner.logger, "test")

    def position(video) -> float:
        session.expire_all()
        return session.get(UserVideoState, (admin_user.id, video.id)).position_sec

    scanner._scan_pass(worker, failures, failures, expire_progress=False)
    assert position(stale) == 50.0

    scanner._scan_pass(worker, failures, failures, expire_progress=True)
    assert position(stale) == 0.0
    assert position(fresh) == 50.0


def test_channel_list_skips_the_review_queue_and_sorts(client, add_video):
    older = _ago(days=2)
    add_video(title="A1", channel="Alpha", added_at=older)
    add_video(title="A2", channel="Alpha", added_at=_ago(hours=1))
    add_video(title="B1", channel="Beta", added_at=older)
    add_video(title="B2", channel="Beta", added_at=older)
    add_video(title="B3", channel="Beta", added_at=older)
    add_video(
        title="Review junk",
        channel="Alpha",
        needs_review=True,
        added_at=datetime.now(UTC),
        file_path="imports/junk.mp4",
    )

    def listed(sort: str) -> list[tuple[str, int]]:
        rows = client.get(
            "/api/channels", params={"sort": sort, "order": "desc"}
        ).json()
        return [(row["channel"], row["count"]) for row in rows]

    assert listed("video_count") == [("Beta", 3), ("Alpha", 2)]
    assert listed("recent_download") == [("Alpha", 2), ("Beta", 3)]


def test_parse_and_dump_tags():
    assert library.parse_tags("not json") == []
    assert library.dump_tags(["  x ", "", "y"]) == '["x", "y"]'


def test_a_channel_feed_marks_library_videos_with_their_library_details(
    client, add_video, monkeypatch
):
    """A feed entry already in the library links to it and takes its height, views
    and real upload date when YouTube's listing leaves them out."""
    from app.services import channel_catalog, return_youtube_dislike, ytdlp_extract

    channel = "https://www.youtube.com/@ltt"
    video = add_video(
        title="Dated",
        channel="LTT",
        source_url="https://www.youtube.com/watch?v=abcdefghijk",
        published_at=datetime(2020, 5, 1, tzinfo=UTC),
        view_count=12,
        height_px=1080,
        yt_id="abcdefghijk",
    )
    page = {
        "channel": "LTT",
        "channel_url": channel,
        "entries": [
            {"id": "abcdefghijk", "url": video.source_url, "title": "Dated"},
            {
                "id": "notinlibrar",
                "url": "https://youtu.be/notinlibrar",
                "title": "New",
            },
        ],
        "has_more": False,
    }
    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", lambda *_a, **_k: page)
    monkeypatch.setattr(ytdlp_extract, "extract_preview", lambda url, **_kw: {})
    monkeypatch.setattr(return_youtube_dislike, "fetch_votes", lambda yt_id: None)
    monkeypatch.setattr(channel_catalog, "maybe_enqueue_for_feed", lambda *a, **k: None)

    resp = client.get("/api/channels/feed", params={"url": channel, "tab": "streams"})
    for thread in threading.enumerate():
        if thread.name == "feed-enrich":
            thread.join(timeout=10)
    assert resp.status_code == 200
    owned, other = resp.json()["entries"]
    assert owned["in_library"] is True
    assert owned["video_id"] == video.id
    assert owned["library_height_px"] == 1080
    assert owned["view_count"] == 12
    assert owned["published_at"].startswith("2020-05-01")
    assert other["in_library"] is False
    assert other["video_id"] is None
