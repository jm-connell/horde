"""``GET /api/live/{video_id}/chat``: a live broadcast's chat at the viewer's moment."""

from __future__ import annotations

import pytest

from app.api import live as live_api
from app.services.chat_replay.live_runtime import LiveChatPage, LiveChatRuntime
from app.services.chat_replay.parse import ChatItem
from app.services.chat_replay.youtube import ChatReplayError
from app.services.comments.fetch import FAILED, LATER, RETRY

VID = "livevideo01"
URL = f"/api/live/{VID}/chat"
NOW = 1_763_740_900_000


@pytest.fixture
def reads(monkeypatch):
    seen: list[tuple] = []

    def read(self, yt_id, cutoff_ms, after, limit=300, ahead_ms=0):
        seen.append((yt_id, cutoff_ms, after, ahead_ms))
        item = ChatItem(id="a", offset_ms=NOW - 5000, kind="text", author="Ada")
        return LiveChatPage("ok", [item], ["gone"], 7, NOW - 60_000)

    monkeypatch.setattr(LiveChatRuntime, "read", read)
    monkeypatch.setattr(live_api, "now_ms", lambda: NOW)
    return seen


class _Session:
    ended_at_ms: int | None = None

    def edge_lag_sec(self) -> float | None:
        return 6.0


def test_reads_at_the_viewers_moment(client, reads):
    resp = client.get(URL, params={"behind_ms": 60_000, "after": 3})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert [i["id"] for i in body["items"]] == ["a"]
    assert body["removed"] == ["gone"]
    assert (body["next_after"], body["earliest_ms"], body["cutoff_ms"]) == (
        7,
        NOW - 60_000,
        NOW - 60_000,
    )
    assert reads == [(VID, NOW - 60_000, 3, 0)]


def test_the_players_edge_lag_is_allowed_for(client, reads, monkeypatch):
    monkeypatch.setattr(live_api, "_live_session", lambda video_id: _Session())
    body = client.get(URL).json()
    assert body["cutoff_ms"] == NOW - 6000
    assert reads == [(VID, NOW - 6000, 0, 0)]


@pytest.mark.parametrize(
    ("status", "http", "code"),
    [
        (RETRY, 503, "youtube_rate_limited"),
        (LATER, 503, "youtube_unreachable"),
        (FAILED, 502, "chat_replay_unavailable"),
    ],
)
def test_failures_use_the_envelope(client, monkeypatch, status, http, code):
    def boom(self, *args, **kwargs):
        raise ChatReplayError(status)

    monkeypatch.setattr(LiveChatRuntime, "read", boom)
    resp = client.get(URL)
    assert resp.status_code == http
    assert resp.json()["code"] == code


def test_ahead_reads_past_the_moment_but_reports_the_moment(client, reads):
    # The browser shows each message when the picture reaches it, so it asks
    # for what is due soon; cutoff_ms stays the moment being watched.
    body = client.get(URL, params={"behind_ms": 60_000, "ahead_ms": 20_000}).json()
    assert body["cutoff_ms"] == NOW - 60_000
    assert reads == [(VID, NOW - 60_000, 0, 20_000)]


def test_bad_parameters(client, reads):
    assert client.get(URL, params={"behind_ms": -1}).status_code == 422
    assert client.get(URL, params={"after": -1}).status_code == 422
    assert client.get(URL, params={"ahead_ms": -1}).status_code == 422
    assert client.get(URL, params={"ahead_ms": 60_001}).status_code == 422
    assert reads == []


def test_sign_in_required(anon_client):
    assert anon_client.get(URL).status_code == 401


def test_the_edge_lag_is_three_target_durations():
    from types import SimpleNamespace

    from app.services.live.sessions import LiveSession

    video = SimpleNamespace(upstream=SimpleNamespace(audio=False), target_duration=2.0)
    audio = SimpleNamespace(upstream=SimpleNamespace(audio=True), target_duration=5.0)
    holder = SimpleNamespace(variants={"v": video, "a": audio})
    assert LiveSession.edge_lag_sec(holder) == 6.0  # type: ignore[arg-type]  # a stand-in with only the fields read
    assert LiveSession.edge_lag_sec(SimpleNamespace(variants={})) is None  # type: ignore[arg-type]  # a stand-in with only the fields read


def test_after_the_broadcast_ended_chat_follows_its_end(client, reads, monkeypatch):
    class Ended(_Session):
        ended_at_ms = NOW - 600_000

    monkeypatch.setattr(live_api, "_live_session", lambda video_id: Ended())
    body = client.get(URL, params={"behind_ms": 60_000}).json()
    assert body["cutoff_ms"] == NOW - 600_000 - 60_000 - 6000


def test_reads_do_not_wait_for_a_ytdlp_slot(client, reads, monkeypatch):
    from app.services import limits

    async def full(self):
        raise AssertionError("took a yt-dlp slot")

    monkeypatch.setattr(limits.YtdlpSlots, "slot", full)
    assert client.get(URL).status_code == 200


def test_a_restricted_member_gets_only_allowed_channels(
    client, member_client, member_user, add_video, reads
):
    kids_url = "https://www.youtube.com/@kidscraft"
    add_video(channel="Kids Craft", channel_url=kids_url, yt_id="kidsvideo01")
    add_video(
        channel="Night Frights",
        channel_url="https://www.youtube.com/@nightfrights",
        yt_id="otherviden1",
    )
    resp = client.put(
        f"/api/users/{member_user.id}/allowed-channels",
        json={"channels": [{"url": kids_url, "name": "Kids Craft"}]},
    )
    assert resp.status_code == 200, resp.text
    assert member_client.get("/api/live/otherviden1/chat").status_code == 403
    assert member_client.get("/api/live/kidsvideo01/chat").status_code == 200
