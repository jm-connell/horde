"""``GET /api/live/{video_id}/chat``: a live broadcast's chat at the viewer's moment.

Only YouTube is faked (``live.open_live_chat`` / ``live.poll_live_chat``): the
route and the chat runtime behind it are the real ones.
"""

from __future__ import annotations

import pytest

from app.api import live as live_api
from app.services.chat_replay import live
from app.services.chat_replay.live import LivePoll
from app.services.chat_replay.parse import ChatItem
from app.services.chat_replay.youtube import ChatHandle, ChatReplayError
from app.services.comments.fetch import FAILED, LATER, RETRY, UNAVAILABLE

VID = "livevideo01"
URL = f"/api/live/{VID}/chat"
NOW = 1_763_740_900_000
#: When the broadcast's first message was sent: a minute ago.
T0 = NOW - 60_000


class FakeYouTube:
    """A live chat holding two messages, sent a minute and half a minute ago."""

    def __init__(self) -> None:
        self.opens: list[str] = []
        #: Raised by the next open instead of answering.
        self.error: ChatReplayError | None = None
        #: False for a broadcast with its chat turned off.
        self.has_chat = True

    def open(self, yt_id: str):
        self.opens.append(yt_id)
        if self.error is not None:
            raise self.error
        if not self.has_chat:
            return None, None, "is_live"
        handle = ChatHandle(
            yt_id=yt_id, api_key="k", context={}, headers={}, cookies=False
        )
        first = LivePoll(
            [
                ChatItem(id="a", offset_ms=T0, kind="text", author="Ada"),
                ChatItem(id="b", offset_ms=T0 + 30_000, kind="text", author="Bo"),
            ],
            [],
            "T1",
            10_000,
        )
        return handle, first, "is_live"

    def poll(self, handle, token, offset_ms):
        return LivePoll([], [], token, 10_000)


@pytest.fixture
def yt(monkeypatch, app):
    fake = FakeYouTube()
    monkeypatch.setattr(live, "open_live_chat", fake.open)
    monkeypatch.setattr(live, "poll_live_chat", fake.poll)
    monkeypatch.setattr(live_api, "now_ms", lambda: NOW)
    yield fake
    app.state.ctx.live_chat.stop_all()


class _Session:
    ended_at_ms: int | None = None

    def edge_lag_sec(self) -> float | None:
        return 6.0


def test_reads_at_the_viewers_moment(client, yt):
    # 45 s behind live: the second message has not been sent yet.
    resp = client.get(URL, params={"behind_ms": 45_000})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert [(i["id"], i["author"], i["offset_ms"]) for i in body["items"]] == [
        ("a", "Ada", T0)
    ]
    assert body["removed"] == []
    assert (body["next_after"], body["earliest_ms"], body["cutoff_ms"]) == (
        1,
        T0,
        NOW - 45_000,
    )
    # Caught up with live: what came after the message already shown.
    later = client.get(URL, params={"after": body["next_after"]}).json()
    assert [i["id"] for i in later["items"]] == ["b"]
    assert (later["next_after"], later["cutoff_ms"]) == (2, NOW)
    # Both reads came from the one buffer.
    assert yt.opens == [VID]


def test_a_broadcast_without_chat_is_200_none(client, yt):
    yt.has_chat = False
    resp = client.get(URL)
    assert resp.status_code == 200
    assert (resp.json()["status"], resp.json()["items"]) == ("none", [])


def test_an_unavailable_broadcast_is_200_unavailable(client, yt):
    yt.error = ChatReplayError(UNAVAILABLE)
    resp = client.get(URL)
    assert resp.status_code == 200
    assert (resp.json()["status"], resp.json()["items"]) == ("unavailable", [])


@pytest.mark.parametrize(
    ("status", "http", "code"),
    [
        (RETRY, 503, "youtube_rate_limited"),
        (LATER, 503, "youtube_unreachable"),
        (FAILED, 502, "chat_replay_unavailable"),
    ],
)
def test_failures_use_the_envelope(client, yt, status, http, code):
    yt.error = ChatReplayError(status)
    resp = client.get(URL)
    assert resp.status_code == http
    assert resp.json()["code"] == code


def test_ahead_reads_past_the_moment_but_reports_the_moment(client, yt):
    # The browser shows each message when the picture reaches it, so it asks
    # for what is due soon; cutoff_ms stays the moment being watched.
    body = client.get(URL, params={"behind_ms": 45_000, "ahead_ms": 20_000}).json()
    assert body["cutoff_ms"] == NOW - 45_000
    assert [i["id"] for i in body["items"]] == ["a", "b"]


def test_a_rate_limit_stops_every_chat_asking_youtube(client, yt):
    yt.error = ChatReplayError(RETRY)
    assert client.get(URL).status_code == 503
    yt.error = None
    other = client.get("/api/live/othervideo1/chat")
    assert other.status_code == 503
    assert other.json()["code"] == "youtube_rate_limited"
    assert yt.opens == [VID]


def test_bad_parameters(client, yt):
    assert client.get(URL, params={"behind_ms": -1}).status_code == 422
    assert client.get(URL, params={"after": -1}).status_code == 422
    assert client.get(URL, params={"ahead_ms": -1}).status_code == 422
    assert client.get(URL, params={"ahead_ms": 60_001}).status_code == 422
    assert yt.opens == []


def test_sign_in_required(anon_client):
    assert anon_client.get(URL).status_code == 401


def test_after_the_broadcast_ended_chat_follows_its_end(client, yt, monkeypatch):
    class Ended(_Session):
        ended_at_ms = NOW - 600_000

    monkeypatch.setattr(live_api, "_live_session", lambda video_id: Ended())
    body = client.get(URL, params={"behind_ms": 60_000}).json()
    assert body["cutoff_ms"] == NOW - 600_000 - 60_000 - 6000


def test_reads_do_not_wait_for_a_ytdlp_slot(client, yt, monkeypatch):
    from app.services import limits

    async def full(self):
        raise AssertionError("took a yt-dlp slot")

    monkeypatch.setattr(limits.YtdlpSlots, "slot", full)
    assert client.get(URL).status_code == 200


def test_a_restricted_member_gets_only_allowed_channels(
    client, member_client, member_user, add_video, yt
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
    assert yt.opens == ["kidsvideo01"]


def test_the_edge_lag_is_three_target_durations():
    """Of the video renditions: an audio-only rendition's longer segments do not
    move the edge the player sits at."""
    from types import SimpleNamespace

    from app.services.live.sessions import LiveSession

    video = SimpleNamespace(upstream=SimpleNamespace(audio=False), target_duration=2.0)
    audio = SimpleNamespace(upstream=SimpleNamespace(audio=True), target_duration=5.0)
    holder = SimpleNamespace(variants={"v": video, "a": audio})
    assert LiveSession.edge_lag_sec(holder) == 6.0  # type: ignore[arg-type]  # a stand-in with only the fields read
    assert LiveSession.edge_lag_sec(SimpleNamespace(variants={})) is None  # type: ignore[arg-type]  # a stand-in with only the fields read
