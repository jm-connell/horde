"""Direct YouTube channel search: URL builder, enablement, mocked extract."""

from app.services.ytdlp_extract import (
    channel_search_url,
    is_youtube_url,
    search_youtube_channel_videos,
)

LTT = "https://www.youtube.com/@LinusTechTips"


def test_channel_search_url_uses_search_tab():
    assert (
        channel_search_url(LTT, "paint")
        == "https://www.youtube.com/@LinusTechTips/search?query=paint"
    )
    assert (
        channel_search_url(f"{LTT}/videos", "wifi fix")
        == "https://www.youtube.com/@LinusTechTips/search?query=wifi%20fix"
    )


def test_is_youtube_url():
    assert is_youtube_url(LTT) is True
    assert is_youtube_url("https://youtube.com/channel/UCabc") is True
    assert is_youtube_url("https://vimeo.com/foo") is False
    assert is_youtube_url("") is False
    assert is_youtube_url("https://m.youtube.com/@x") is True
    assert is_youtube_url("youtu.be/abc") is True
    # The host must be YouTube's, not merely contain it.
    assert is_youtube_url("https://notyoutube.com/@x") is False
    assert is_youtube_url("https://youtube.com.evil.example/@x") is False
    assert is_youtube_url("https://evil.example/?u=youtube.com") is False
    assert is_youtube_url("https://youtube.com@evil.example/") is False
    assert is_youtube_url("https://[bad") is False


def test_search_skips_short_query_and_non_youtube(monkeypatch):
    called = {"n": 0}

    def boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("extract should not run")

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", boom)
    assert search_youtube_channel_videos(LTT, "p") == []
    assert search_youtube_channel_videos("https://vimeo.com/foo", "paint") == []
    assert called["n"] == 0


def test_search_skips_shorts_and_playlists(monkeypatch):
    def fake_extract(url, opts, **_kwargs):
        return {
            "uploader": "Linus Tech Tips",
            "entries": [
                {
                    "id": "paintfix111",
                    "url": "https://www.youtube.com/watch?v=paintfix111",
                    "title": "I painted his House to Fix his WiFi",
                    "duration": 1234,
                    "timestamp": 1725148800,
                    "view_count": 9,
                },
                {
                    "id": "PL5F19DCC0D1295768",
                    "url": "https://www.youtube.com/playlist?list=PL5F19DCC0D1295768",
                    "ie_key": "YoutubeTab",
                    "title": "My Personal Rig Upgrade 2012",
                },
                {
                    "id": "shortwatch1",
                    "url": "https://www.youtube.com/watch?v=shortwatch1",
                    "title": "CLEAN YOUR GPU (in 10 steps) #SHORTS",
                    "duration": 26,
                    "timestamp": 1662163200,
                },
                {
                    "id": "shorturl111",
                    "url": "https://www.youtube.com/shorts/shorturl111",
                    "title": "A reel",
                    "duration": 12,
                    "timestamp": 1756857600,
                },
                {
                    "id": "submin2024a",
                    "url": "https://www.youtube.com/watch?v=submin2024a",
                    "title": "creators give tech hot takes",
                    "duration": 45,
                    "timestamp": 1756857600,
                },
                {
                    "id": "oldshort55s",
                    "url": "https://www.youtube.com/watch?v=oldshort55s",
                    "title": "The New Background for the Tech Tips Room",
                    "duration": 55,
                    "timestamp": 1283472000,
                },
            ],
        }

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", fake_extract)
    hits = search_youtube_channel_videos(LTT, "paint")
    assert [h["id"] for h in hits] == ["paintfix111", "oldshort55s"]
    assert hits[0]["published_at"]
    assert hits[1]["published_at"]


def test_extract_failure_returns_empty(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("bot check")

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", boom)
    assert search_youtube_channel_videos(LTT, "paint") == []


def _youtube_answers(monkeypatch, entries: list[dict]) -> list[str]:
    """YouTube's channel search answers with ``entries``; returns the URLs asked."""
    asked: list[str] = []

    def fake_extract(url, opts, **_kwargs):
        asked.append(url)
        return {"uploader": "Linus Tech Tips", "entries": entries}

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", fake_extract)
    return asked


def _youtube_search(client) -> dict:
    resp = client.get(
        "/api/channels/youtube-search",
        params={"url": LTT, "channel": "Linus Tech Tips", "q": "paint"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_youtube_search_api_respects_setting(client, monkeypatch):
    asked = _youtube_answers(
        monkeypatch,
        [
            {
                "id": "paintfix111",
                "url": "https://www.youtube.com/watch?v=paintfix111",
                "title": "I painted his House to Fix his WiFi",
                "duration": 1234,
                "view_count": 9_000_000,
                "upload_date": "20240901",
                "thumbnails": [
                    {"url": "https://i.ytimg.com/vi/paintfix111/mqdefault.jpg"}
                ],
            },
            {"id": None, "title": "skip me"},
        ],
    )

    client.patch("/api/settings", json={"direct_youtube_search": False})
    skipped = _youtube_search(client)
    assert skipped["entries"] == []
    assert skipped["direct_youtube_search_effective"] is False
    assert asked == []

    client.patch("/api/settings", json={"direct_youtube_search": True})
    body = _youtube_search(client)
    assert body["direct_youtube_search_effective"] is True
    [hit] = body["entries"]
    assert hit["id"] == "paintfix111"
    assert hit["title"].startswith("I painted")
    assert hit["channel"] == "Linus Tech Tips"
    assert hit["duration"] == 1234
    assert hit["view_count"] == 9_000_000
    assert hit["thumbnail_url"]
    assert hit["match_reason"]["source"] == "youtube"
    # A real upload date is a calendar day, with no "ago" label.
    assert hit["published_at"].startswith("2024-09-01")
    assert not hit.get("published_label")
    # The channel's own search tab was asked, once.
    [url] = asked
    assert "/@LinusTechTips/search?query=paint" in url


def test_youtube_search_api_passes_relative_published_label(client, monkeypatch):
    """Without an upload date the timestamp is only roughly right: shown as "ago"."""
    _youtube_answers(
        monkeypatch,
        [
            {
                "id": "oldpaint111",
                "url": "https://www.youtube.com/watch?v=oldpaint111",
                "title": "Old paint video",
                "timestamp": 1388534400,
                "view_count": 100,
            }
        ],
    )
    client.patch("/api/settings", json={"direct_youtube_search": True})
    [hit] = _youtube_search(client)["entries"]
    assert hit["published_label"].endswith("ago")
    assert hit["published_at"].startswith("2014-01-01")


def _set_pref(client, value: bool | None, *, url: str = LTT):
    return client.patch(
        "/api/channels/catalog/youtube-search",
        json={"url": url, "channel": "Linus Tech Tips", "direct_youtube_search": value},
    )


def test_youtube_search_pref_patch(client):
    client.patch("/api/settings", json={"direct_youtube_search": False})
    on = _set_pref(client, True)
    assert on.status_code == 200
    assert on.json()["direct_youtube_search"] is True
    assert on.json()["direct_youtube_search_effective"] is True

    off = _set_pref(client, False)
    assert off.json()["direct_youtube_search"] is False
    assert off.json()["direct_youtube_search_effective"] is False

    # Null: the channel follows the server-wide setting again.
    inherit = _set_pref(client, None)
    assert inherit.json()["direct_youtube_search"] is None
    assert inherit.json()["direct_youtube_search_effective"] is False
    client.patch("/api/settings", json={"direct_youtube_search": True})
    assert _set_pref(client, None).json()["direct_youtube_search_effective"] is True

    status = client.get("/api/channels/catalog/status").json()
    assert status["direct_youtube_search"] is True
    hit = next(
        c for c in status["catalogs"] if "linustechtips" in c["channel_url"].lower()
    )
    assert hit["direct_youtube_search"] is None
    assert hit["direct_youtube_search_effective"] is True


def test_youtube_search_pref_is_for_youtube_channels_only(client):
    resp = _set_pref(client, True, url="https://vimeo.com/foo")
    assert resp.status_code == 400
    status = client.get("/api/channels/catalog/status").json()
    assert status["catalogs"] == []
