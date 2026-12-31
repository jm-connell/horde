"""GET /api/channels/avatar: a channel's profile picture from its YouTube page."""

from __future__ import annotations

import pytest

from app.context import current
from app.services import channel_avatar
from app.services.url_safety import FetchResult, UrlFetchError

CHANNEL = "https://www.youtube.com/@kilnworks"
AVATAR = "https://yt3.googleusercontent.com/abc_DEF-123=s900-c-k-c0x00ffffff-no-rj"


def _page(image: str, subscribers: str | None = None) -> bytes:
    #: Other channels are on the page too, with counts of their own.
    other = '{"label":"Glaze Lab @glazelab 1.72 million subscribers. Go to channel"}'
    header = (
        f'{{"accessibilityLabel":"{subscribers}, 6.2K videos"}}' if subscribers else ""
    )
    return (
        '<html><head><meta property="og:title" content="Kiln Works">'
        f'<meta property="og:image" content="{image}"></head>'
        f"<script>{other}{header}</script></html>"
    ).encode()


@pytest.fixture
def pages(monkeypatch):
    """The channel pages fetched (by URL), answered from ``pages.body``."""

    class Pages:
        body = _page(AVATAR)
        fail = False
        fetched: list[str] = []

    def fetch(url, **_kw):
        Pages.fetched.append(url)
        if Pages.fail:
            raise UrlFetchError("HTTP 500")
        return FetchResult(Pages.body, "text/html", url)

    Pages.fetched = []
    monkeypatch.setattr(channel_avatar, "fetch_bytes", fetch)
    return Pages


def test_avatar_is_read_once_and_sized_for_the_header(client, pages):
    first = client.get("/api/channels/avatar", params={"url": CHANNEL})
    assert first.status_code == 200, first.text
    assert first.json() == {
        "url": "https://yt3.googleusercontent.com/abc_DEF-123=s176-c-k-c0x00ffffff-no-rj",
        "subscriber_count": None,
    }
    again = client.get("/api/channels/avatar", params={"url": CHANNEL + "/"})
    assert again.json() == first.json()
    assert pages.fetched == ["https://www.youtube.com/@kilnworks"]


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("15.2 million subscribers", 15_200_000),
        ("225 thousand subscribers", 225_000),
        ("1.01 billion subscribers", 1_010_000_000),
        ("1,234 subscribers", 1234),
        ("1 subscriber", 1),
    ],
)
def test_the_same_page_says_how_many_subscribe(client, pages, text, count):
    pages.body = _page(AVATAR, text)
    body = client.get("/api/channels/avatar", params={"url": CHANNEL}).json()
    assert body["subscriber_count"] == count
    assert len(pages.fetched) == 1


def test_a_page_without_a_youtube_avatar_answers_null(client, pages):
    pages.body = _page("https://evil.example/tracker.png")
    body = client.get("/api/channels/avatar", params={"url": CHANNEL}).json()
    assert body == {"url": None, "subscriber_count": None}


def test_a_failed_read_answers_null(client, pages):
    pages.fail = True
    body = client.get("/api/channels/avatar", params={"url": CHANNEL}).json()
    assert body == {"url": None, "subscriber_count": None}


def test_only_youtube_channels_are_read(client, pages):
    resp = client.get("/api/channels/avatar", params={"url": "https://vimeo.com/x"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_url"
    assert pages.fetched == []


def test_a_failed_refresh_keeps_the_known_avatar(client, pages, monkeypatch):
    pages.body = _page(AVATAR, "71 subscribers")
    client.get("/api/channels/avatar", params={"url": CHANNEL})
    # A week later the page cannot be read: the picture stays.
    later = channel_avatar.time.time() + channel_avatar.FOUND_TTL_SEC + 1
    monkeypatch.setattr(channel_avatar.time, "time", lambda: later)
    pages.fail = True
    body = client.get("/api/channels/avatar", params={"url": CHANNEL}).json()
    assert body["url"] and "=s176" in body["url"]
    assert body["subscriber_count"] == 71
    assert len(pages.fetched) == 2


def test_after_a_restart_the_pictures_come_with_the_subscriptions(
    client, pages, monkeypatch
):
    monkeypatch.setattr("app.api.follows.fetch_live_page", lambda *a, **k: "")
    pages.body = _page(AVATAR, "71 thousand subscribers")
    followed = client.put(
        "/api/follows", json={"channel_url": CHANNEL, "channel_name": "Kiln Works"}
    )
    assert followed.status_code == 200, followed.text

    def listed():
        (sub,) = client.get("/api/channels/subscriptions").json()["items"]
        return sub["avatar_url"], sub["subscriber_count"]

    assert listed() == (None, None)
    known = client.get("/api/channels/avatar", params={"url": CHANNEL}).json()
    current().caches.clear()
    assert listed() == (known["url"], 71_000)
    assert len(pages.fetched) == 1
