"""``/api/health``'s last extract failure: when paused YouTube work resumes, and which video."""

from __future__ import annotations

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
