"""Library query helpers: keyword matching, progress expiry, tags, channels."""

from datetime import UTC, datetime, timedelta

import pytest

from app.services import library


def _ago(days: int = 0, hours: int = 0) -> datetime:
    return datetime.now(UTC) - timedelta(days=days, hours=hours)


def test_query_token_and_matches_split_title_terms(session, add_video):
    hit = add_video(title="I painted his House to Fix his WiFi", channel="LTT")
    add_video(title="I painted a mural", channel="LTT")
    add_video(title="How to fix a router", channel="LTT")
    rows = library.query_videos(session, q="paint fix", needs_review=False)
    assert [v.id for v in rows] == [hit.id]


def test_query_whole_word_not_substring(session, add_video):
    car = add_video(title="I bought a cheap used car", channel="LTT")
    add_video(title="The RTX 4090 graphics card", channel="LTT")
    add_video(
        title="Upgrade your home WiFi",
        channel="LTT",
        description="Switch carriers and save on your phone plan.",
    )
    rows = library.query_videos(session, q="car", needs_review=False)
    assert [v.id for v in rows] == [car.id]


def test_watch_state_queries_need_a_user(session):
    with pytest.raises(ValueError, match="user_id"):
        library.query_videos(session, continue_watching=True)
    with pytest.raises(ValueError, match="user_id"):
        library.query_videos(session, sort="last_watched_at")


def test_expire_stale_progress(session, add_video, admin_user, set_watch):
    from app.models import UserVideoState

    stale, fresh = add_video(title="Old"), add_video(title="New")
    set_watch(admin_user, stale, 50.0, _ago(days=30))
    set_watch(admin_user, fresh, 50.0, datetime.now(UTC))
    library.expire_stale_progress(session)
    session.expire_all()
    assert session.get(UserVideoState, (admin_user.id, stale.id)).position_sec == 0.0
    assert session.get(UserVideoState, (admin_user.id, fresh.id)).position_sec == 50.0


def test_the_scanner_tick_expires_stale_progress(
    session, add_video, admin_user, set_watch, monkeypatch
):
    """Expiry left the progress ping; the scanner's periodic pass must still run it."""
    from app.logging_config import FailureLog
    from app.models import UserVideoState
    from app.services import scanner

    stale = add_video(title="Old")
    set_watch(admin_user, stale, 50.0, _ago(days=30))
    monkeypatch.setattr(scanner, "scan_once", lambda **_k: None)
    worker = type("W", (), {"stopping": False})()
    failures = FailureLog(scanner.logger, "test")

    scanner._scan_pass(worker, failures, failures, expire_progress=False)
    session.expire_all()
    assert session.get(UserVideoState, (admin_user.id, stale.id)).position_sec == 50.0

    scanner._scan_pass(worker, failures, failures, expire_progress=True)
    session.expire_all()
    assert session.get(UserVideoState, (admin_user.id, stale.id)).position_sec == 0.0


def test_channel_stats_skips_review_and_sorts(session, add_video):
    older = _ago(days=2)
    newer = _ago(hours=1)
    add_video(title="A1", channel="Alpha", added_at=older)
    add_video(title="A2", channel="Alpha", added_at=newer)
    add_video(title="B1", channel="Beta", added_at=older)
    add_video(
        title="Review junk",
        channel="Alpha",
        needs_review=True,
        added_at=datetime.now(UTC),
        file_path="imports/junk.mp4",
    )
    rows = library.channel_stats(session, sort="video_count", order="desc")
    by_name = {r.channel: r for r in rows}
    assert by_name["Alpha"].count == 2
    assert by_name["Beta"].count == 1
    alpha_first = library.channel_stats(session, sort="recent_download", order="desc")
    assert alpha_first[0].channel == "Alpha"


def test_parse_and_dump_tags():
    assert library.parse_tags("not json") == []
    assert library.dump_tags(["  x ", "", "y"]) == '["x", "y"]'


def test_youtube_library_map_includes_published_at(session, add_video):
    published = datetime(2020, 5, 1, tzinfo=UTC)
    video = add_video(
        title="Dated",
        channel="LTT",
        source_url="https://www.youtube.com/watch?v=abcdefghijk",
        published_at=published,
        view_count=12,
        height_px=1080,
        yt_id="abcdefghijk",
    )
    mapping = library.youtube_library_map(session, channel="LTT")
    lib_id, height, views, iso = mapping["abcdefghijk"]
    assert lib_id == video.id
    assert height == 1080
    assert views == 12
    assert iso and iso.startswith("2020-05-01")
