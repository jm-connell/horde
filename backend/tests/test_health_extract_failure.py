"""``/api/health``'s last extract failure: when paused YouTube work resumes, and which video."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime

import pytest

from app.api import member_view
from app.models import DiscoveryVideo, KbChannel, KbVideo
from app.services import ytdlp_common

WATCH_URL = "https://www.youtube.com/watch?v=OG_qqunpIWM"


@pytest.fixture
def last_failure(monkeypatch):
    """Set what ``get_last_extract_failure`` returns (no module state left behind)."""

    def _set(kind: str = "rate_limit", **fields):
        failure = {
            "kind": kind,
            "message": "Rate limited by the source — wait and retry.",
            "at": "2026-11-30T02:48:06+00:00",
            "target": "youtube.com/watch?v=OG_qqunpIWM",
            "url": WATCH_URL,
            **fields,
        }
        monkeypatch.setattr(ytdlp_common, "get_last_extract_failure", lambda: failure)

    return _set


def _failure(client) -> dict:
    return client.get("/api/health").json()["youtube"]["last_extract_failure"]


def _seconds_until(iso: str) -> float:
    return (datetime.fromisoformat(iso) - datetime.now(UTC)).total_seconds()


def test_retry_at_is_the_latest_end_among_paused_youtube_work(
    app, client, last_failure
):
    last_failure()
    ctx = app.state.ctx

    assert _failure(client)["retry_at"] is None

    ctx.chat_replay.pause(10 * 60)
    ctx.comments.pause(60 * 60)
    ctx.discovery.paused_until = time.monotonic() + 30 * 60
    ctx.live.directory.paused_until = time.time() + 20 * 60
    assert _seconds_until(_failure(client)["retry_at"]) == pytest.approx(3600, abs=5)

    ctx.timedtext.block(2 * 60 * 60)
    assert _seconds_until(_failure(client)["retry_at"]) == pytest.approx(7200, abs=5)


def test_caption_spacing_is_not_a_pause(app, client, last_failure):
    from app.services.subtitle_retry import INTER_FETCH_SEC

    last_failure()
    app.state.ctx.timedtext.block(INTER_FETCH_SEC)

    assert _failure(client)["retry_at"] is None


def test_retry_at_only_for_failures_that_pause_work(app, client, last_failure):
    app.state.ctx.comments.pause(60 * 60)

    last_failure("bot")
    assert _failure(client)["retry_at"] is not None
    last_failure("unavailable")
    assert _failure(client)["retry_at"] is None


def test_title_and_channel_come_from_the_library(client, add_video, last_failure):
    add_video(title="Library title", channel="Library channel", yt_id="OG_qqunpIWM")
    last_failure(title="Caller title", channel="Caller channel")

    failure = _failure(client)
    assert failure["title"] == "Library title"
    assert failure["channel"] == "Library channel"
    assert failure["url"] == WATCH_URL
    assert failure["target"] == "youtube.com/watch?v=OG_qqunpIWM"


def test_title_and_channel_of_a_video_outside_the_library(
    client, session, last_failure
):
    channel = KbChannel(channel_url="https://www.youtube.com/@ask", channel_name="Ask")
    session.add(channel)
    session.commit()
    session.add(KbVideo(kb_channel_id=channel.id, yt_id="OG_qqunpIWM", title="Ask"))
    session.add(
        DiscoveryVideo(
            yt_id="abcdefghijk",
            url="https://www.youtube.com/watch?v=abcdefghijk",
            title="Recommended",
            channel="Someone",
        )
    )
    session.commit()

    last_failure()
    assert (_failure(client)["title"], _failure(client)["channel"]) == ("Ask", "Ask")

    last_failure(url="https://www.youtube.com/watch?v=abcdefghijk")
    failure = _failure(client)
    assert (failure["title"], failure["channel"]) == ("Recommended", "Someone")


def test_title_and_channel_fall_back_to_what_the_caller_passed(client, last_failure):
    last_failure(title="Caller title", channel="Caller channel")
    failure = _failure(client)
    assert (failure["title"], failure["channel"]) == ("Caller title", "Caller channel")

    last_failure()
    failure = _failure(client)
    assert failure["title"] is None and failure["channel"] is None


def test_record_extract_failure_keeps_the_callers_title_and_channel(monkeypatch):
    monkeypatch.setattr(ytdlp_common, "_last_extract_failure", None)
    ytdlp_common.record_extract_failure(
        "rate_limit", "limited", url=WATCH_URL, title="Clip", channel="Chan"
    )

    last = ytdlp_common.get_last_extract_failure()
    assert last is not None
    assert (last["title"], last["channel"]) == ("Clip", "Chan")
    assert last["url"] == WATCH_URL


def test_a_member_sees_when_work_resumes_but_not_which_video(
    app, client, member_client, add_video, last_failure
):
    add_video(title="Library title", channel="Library channel", yt_id="OG_qqunpIWM")
    last_failure()
    app.state.ctx.comments.pause(60 * 60)

    admin = _failure(client)
    member = _failure(member_client)

    assert admin["title"] == "Library title"
    assert member["kind"] == "rate_limit"
    assert member["retry_at"] is not None
    assert member["message"] == member_view.EXTRACT_ERROR
    for field in ("title", "channel", "target", "url"):
        assert member[field] is None
    assert "Library" not in str(member)


# --- What the Status row keeps --------------------------------------------------


def _record(exc_message: str, url: str = WATCH_URL) -> None:
    kind, message = ytdlp_common.classify_ytdlp_error(exc_message, url=url)
    ytdlp_common.record_extract_failure(kind, message, url=url)


@pytest.mark.parametrize(
    "outcome",
    [
        "ERROR: [youtube] QpHySOyP59g: Premieres in 7 minutes",
        "ERROR: [youtube] QpHySOyP59g: This live event will begin in 3 hours.",
        "ERROR: [youtube] QpHySOyP59g: Video unavailable. This video has been removed",
        "ERROR: [youtube] QpHySOyP59g: Join this channel to get access to "
        "members-only content like this video",
    ],
)
def test_a_videos_own_state_is_not_a_status_failure(client, monkeypatch, outcome):
    """Not out yet, removed or members-only says nothing about Horde reaching
    YouTube: the row keeps the last failure that does."""
    monkeypatch.setattr(ytdlp_common, "_last_extract_failure", None)
    _record("ERROR: [youtube] OG_qqunpIWM: Sign in to confirm you're not a bot")
    _record(outcome, url="https://www.youtube.com/watch?v=QpHySOyP59g")

    failure = _failure(client)
    assert failure["kind"] == "bot"
    assert failure["url"] == WATCH_URL


def test_a_video_with_nothing_to_play_is_still_a_status_failure(client, monkeypatch):
    """YouTube withholding formats from a blocked client looks like this too."""
    monkeypatch.setattr(ytdlp_common, "_last_extract_failure", None)
    _record("ERROR: [youtube] OG_qqunpIWM: Requested format is not available")

    assert _failure(client)["kind"] == "unavailable"


def test_a_failure_is_logged_with_the_task_that_hit_it(monkeypatch, caplog):
    monkeypatch.setattr(ytdlp_common, "_last_extract_failure", None)
    caplog.set_level(logging.DEBUG, logger=ytdlp_common.logger.name)

    def lookups() -> None:
        _record("ERROR: [youtube] OG_qqunpIWM: Sign in to confirm you're not a bot")
        _record("ERROR: [youtube] QpHySOyP59g: Premieres in 7 minutes")

    worker = threading.Thread(target=lookups, name="feed-enrich")
    worker.start()
    worker.join()

    failed, skipped = (r for r in caplog.records if r.threadName == "feed-enrich")
    assert failed.levelno == logging.INFO
    assert "feed-enrich" in failed.getMessage()
    assert "bot" in failed.getMessage()
    assert skipped.levelno == logging.DEBUG
    assert "Premieres in 7 minutes" in skipped.getMessage()
