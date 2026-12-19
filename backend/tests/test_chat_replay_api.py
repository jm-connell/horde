"""``GET /api/chat-replay/youtube/{youtube_id}``: chat replay around a position.

Only YouTube is faked (``youtube.open_chat`` / ``youtube.fetch_chunk``): the
route, the service and its caches are the real ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import pytest

from app.services.chat_replay import youtube
from app.services.chat_replay.parse import ChatItem, ChatRun
from app.services.chat_replay.youtube import ChatHandle, ChatReplayError, Chunk, Opened
from app.services.comments.fetch import FAILED, LATER, RETRY, UNAVAILABLE

YT = "abcdefghijk"
URL = f"/api/chat-replay/youtube/{YT}"
ITEM = ChatItem(
    id="paid-1",
    offset_ms=7_200_500,
    kind="paid",
    author="Bo",
    badges=["member"],
    runs=[
        ChatRun(text="great "),
        ChatRun(emoji_url="https://yt3.ggpht.com/w", emoji_alt=":w:"),
    ],
    amount="$5.00",
    color="#1de9b6",
)
ITEM_JSON = {
    "id": "paid-1",
    "offset_ms": 7_200_500,
    "kind": "paid",
    "author": "Bo",
    "badges": ["member"],
    "runs": [
        {"text": "great ", "emoji_url": None, "emoji_alt": None},
        {"text": None, "emoji_url": "https://yt3.ggpht.com/w", "emoji_alt": ":w:"},
    ],
    "amount": "$5.00",
    "color": "#1de9b6",
    "sticker_url": None,
    "sticker_alt": None,
    "header": None,
}
#: The chat's first chunk, which opening it already brings.
FIRST = Chunk(
    items=[
        ChatItem(id="a", offset_ms=1_000, kind="text", author="Ada"),
        ChatItem(id="b", offset_ms=65_000, kind="text", author="Ada"),
    ],
    replay_token="REPLAY",
    seek_token="SEEK",
    end_ms=65_000,
)


@dataclass
class FakeYouTube:
    """A past stream's chat: ``opens`` and ``fetches`` are what YouTube was asked."""

    opens: list[str] = field(default_factory=list)
    fetches: list[tuple[str, int]] = field(default_factory=list)
    #: Raised by the next open instead of answering.
    error: ChatReplayError | None = None
    #: False for a video without a chat replay.
    has_chat: bool = True

    def open_chat(self, yt_id: str) -> Opened:
        self.opens.append(yt_id)
        if self.error is not None:
            raise self.error
        if not self.has_chat:
            return Opened("was_live", None, None)
        handle = ChatHandle(
            yt_id=yt_id,
            api_key="k",
            context={},
            headers={},
            cookies=False,
            seek_token="SEEK",
        )
        return Opened("was_live", handle, FIRST)

    def fetch_chunk(self, handle: ChatHandle, token: str, offset_ms: int) -> Chunk:
        """One message at the position asked for, so a test can tell which
        token and position reached YouTube from the page it gets back."""
        self.fetches.append((token, offset_ms))
        return Chunk(
            items=[replace(ITEM, id=f"{token}@{offset_ms}", offset_ms=offset_ms)],
            replay_token=f"NEXT-{offset_ms}",
            seek_token="SEEK2",
            end_ms=offset_ms + 30_000,
        )


@pytest.fixture
def yt(monkeypatch) -> FakeYouTube:
    fake = FakeYouTube()
    monkeypatch.setattr(youtube, "open_chat", fake.open_chat)
    monkeypatch.setattr(youtube, "fetch_chunk", fake.fetch_chunk)
    return fake


def test_reads_at_a_position(client, yt):
    resp = client.get(URL, params={"at_ms": 7_200_000})
    assert resp.status_code == 200, resp.text
    # One jump, with the seek token the chat opened with.
    assert resp.json() == {
        "status": "ok",
        "items": [{**ITEM_JSON, "id": "SEEK@7200000", "offset_ms": 7_200_000}],
        "next_cursor": "7230000~NEXT-7200000",
    }


def test_no_position_reads_from_the_start(client, yt):
    body = client.get(URL).json()
    assert [i["id"] for i in body["items"]] == ["a", "b"]
    assert body["next_cursor"] == "65000~REPLAY"


def test_a_position_in_the_first_chunk_needs_no_request(client, yt):
    body = client.get(URL, params={"at_ms": 30_000}).json()
    assert body["status"] == "ok"
    assert [i["id"] for i in body["items"]] == ["a", "b"]
    assert yt.opens == [YT] and yt.fetches == []


def test_continues_from_the_cursor_a_page_handed_out(client, yt):
    cursor = client.get(URL).json()["next_cursor"]
    resp = client.get(URL, params={"cursor": cursor})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # The replay token from the cursor, from a little before the last message.
    assert [i["id"] for i in body["items"]] == ["REPLAY@60000"]
    assert body["next_cursor"] == "90000~NEXT-60000"
    # The same stretch again is answered from memory.
    assert client.get(URL, params={"cursor": cursor}).json() == body
    assert yt.fetches == [("REPLAY", 60_000)]


def test_a_video_without_chat_replay_is_200_none(client, yt):
    yt.has_chat = False
    resp = client.get(URL)
    assert resp.status_code == 200
    assert resp.json() == {"status": "none", "items": [], "next_cursor": None}


def test_an_unavailable_video_is_200_unavailable(client, yt):
    yt.error = ChatReplayError(UNAVAILABLE)
    resp = client.get(URL)
    assert resp.status_code == 200
    assert resp.json() == {"status": "unavailable", "items": [], "next_cursor": None}


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"at_ms": 1, "cursor": "1~T"}, "invalid_request"),
        ({"cursor": "not a cursor"}, "invalid_cursor"),
        ({"cursor": "1~" + "a" * 5000}, "invalid_cursor"),
    ],
)
def test_bad_requests(client, yt, params, code):
    resp = client.get(URL, params=params)
    assert resp.status_code == 422
    assert resp.json()["code"] == code
    assert yt.opens == []


@pytest.mark.parametrize("at_ms", [-1, 86_400_001])
def test_positions_out_of_range(client, yt, at_ms):
    assert client.get(URL, params={"at_ms": at_ms}).status_code == 422
    assert yt.opens == []


def test_bad_youtube_id(client, yt):
    resp = client.get("/api/chat-replay/youtube/short")
    assert resp.status_code == 422
    assert resp.json()["code"] == "invalid_youtube_id"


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

    other = member_client.get("/api/chat-replay/youtube/otherviden1")
    assert other.status_code == 403
    assert other.json()["code"] == "channel_not_allowed"
    assert member_client.get("/api/chat-replay/youtube/kidsvideo01").status_code == 200
    assert yt.opens == ["kidsvideo01"]


def test_requires_sign_in(anon_client):
    assert anon_client.get(URL).status_code == 401


def test_a_cursor_with_any_base64_token_is_accepted(client, yt):
    resp = client.get(URL, params={"cursor": "65000~ab+cd/ef=="})
    assert resp.status_code == 200, resp.text
    assert [i["id"] for i in resp.json()["items"]] == ["ab+cd/ef==@60000"]
