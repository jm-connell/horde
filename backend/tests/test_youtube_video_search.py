"""Site-wide YouTube video search: URL builder, setting gate, mocked extract."""

from app.services.ytdlp_extract import (
    search_youtube_videos,
    youtube_search_fetch_n,
    youtube_video_search_url,
)


def test_youtube_asks_for_results_in_steps_of_80():
    # A page inside the first 80 reuses that fetch; the next page asks for 160.
    assert youtube_search_fetch_n(offset=0, limit=20) == 80
    assert youtube_search_fetch_n(offset=60, limit=20) == 80
    assert youtube_search_fetch_n(offset=80, limit=20) == 160
    assert youtube_video_search_url("t480", fetch_n=160) == "ytsearch160:t480"


def test_a_search_never_asks_youtube_for_more_than_200_results():
    assert youtube_search_fetch_n(offset=180, limit=20) == 200
    assert youtube_video_search_url("t480", fetch_n=999) == "ytsearch200:t480"


def test_search_skips_short_query(monkeypatch):
    called = {"n": 0}

    def boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("extract should not run")

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", boom)
    assert search_youtube_videos("t") == {"entries": [], "has_more": False}
    assert search_youtube_videos("  ") == {"entries": [], "has_more": False}
    assert called["n"] == 0


def test_search_skips_shorts_and_playlists(monkeypatch):
    def fake_extract(url, opts, **_kwargs):
        return {
            "entries": [
                {
                    "id": "t480mod1111",
                    "url": "https://www.youtube.com/watch?v=t480mod1111",
                    "title": "ThinkPad T480 mod guide",
                    "duration": 900,
                    "timestamp": 1725148800,
                    "uploader": "Notebook Repair",
                },
                {
                    "id": "PL5F19DCC0D1295768",
                    "url": "https://www.youtube.com/playlist?list=PL5F19DCC0D1295768",
                    "ie_key": "YoutubeTab",
                    "title": "ThinkPad playlist",
                },
                {
                    "id": "shorturl111",
                    "url": "https://www.youtube.com/shorts/shorturl111",
                    "title": "A reel",
                    "duration": 12,
                    "timestamp": 1756857600,
                },
            ],
        }

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", fake_extract)
    page = search_youtube_videos("t480")
    assert [h["id"] for h in page["entries"]] == ["t480mod1111"]
    assert page["has_more"] is False


def test_extract_failure_returns_empty(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("bot check")

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", boom)
    assert search_youtube_videos("t480") == {"entries": [], "has_more": False}


def _youtube_answers(monkeypatch, entries: list[dict]) -> list[str]:
    """YouTube's search answers with ``entries``; returns the searches asked."""
    asked: list[str] = []

    def fake_extract(url, opts, **_kwargs):
        asked.append(url)
        return {"entries": entries}

    monkeypatch.setattr("app.services.ytdlp_extract.extract_info_gated", fake_extract)
    return asked


def test_youtube_search_api_respects_setting(client, monkeypatch):
    asked = _youtube_answers(
        monkeypatch,
        [
            {
                "id": "t480mod1111",
                "url": "https://www.youtube.com/watch?v=t480mod1111",
                "title": "ThinkPad T480 mod guide",
                "duration": 900,
                "view_count": 120_000,
                "upload_date": "20240901",
                "uploader": "Notebook Repair",
                "channel": "Notebook Repair",
                "channel_url": "https://www.youtube.com/@NotebookRepair",
                "thumbnails": [
                    {"url": "https://i.ytimg.com/vi/t480mod1111/mqdefault.jpg"}
                ],
            },
            {"id": None, "title": "skip me"},
        ],
    )

    client.patch("/api/settings", json={"youtube_video_search": False})
    skipped = client.get("/api/youtube/search", params={"q": "t480 mod"})
    assert skipped.status_code == 200
    assert skipped.json()["entries"] == []
    assert skipped.json()["youtube_video_search_effective"] is False
    assert asked == []

    client.patch("/api/settings", json={"youtube_video_search": True})
    enabled = client.get("/api/youtube/search", params={"q": "t480 mod"})
    assert enabled.status_code == 200
    body = enabled.json()
    assert body["youtube_video_search_effective"] is True
    assert body["has_more"] is False
    [hit] = body["entries"]
    assert hit["id"] == "t480mod1111"
    assert hit["title"].startswith("ThinkPad")
    # Each result names its own channel.
    assert hit["channel"] == "Notebook Repair"
    assert hit["channel_url"] == "https://www.youtube.com/@NotebookRepair"
    assert hit["duration"] == 900
    assert hit["view_count"] == 120_000
    assert hit["published_at"].startswith("2024-09-01")
    assert not hit.get("published_label")
    assert hit["thumbnail_url"]
    assert hit["match_reason"]["source"] == "youtube"
    assert asked == ["ytsearch80:t480 mod"]


def test_youtube_search_api_pages_through_one_search(client, monkeypatch):
    _youtube_answers(
        monkeypatch,
        [
            {
                "id": f"t480pg{i:05d}",
                "url": f"https://www.youtube.com/watch?v=t480pg{i:05d}",
                "title": f"Result {i}",
                "duration": 90,
                "uploader": "Notebook Repair",
            }
            for i in range(25)
        ],
    )
    client.patch("/api/settings", json={"youtube_video_search": True})

    def page(offset: int) -> dict:
        resp = client.get(
            "/api/youtube/search", params={"q": "t480", "limit": 20, "offset": offset}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    first, second = page(0), page(20)
    assert first["has_more"] is True
    assert [e["title"] for e in first["entries"]] == [f"Result {i}" for i in range(20)]
    assert second["has_more"] is False
    assert [e["title"] for e in second["entries"]] == [
        f"Result {i}" for i in range(20, 25)
    ]


def test_youtube_search_api_rejects_short_query(client):
    resp = client.get("/api/youtube/search", params={"q": "t"})
    assert resp.status_code == 422
