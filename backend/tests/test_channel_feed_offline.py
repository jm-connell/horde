"""A channel page read while YouTube cannot be reached."""

from __future__ import annotations

from typing import Any

import pytest
import yt_dlp

from app.services import ytdlp_extract

URL = "https://www.youtube.com/@offline"


@pytest.mark.parametrize(
    "message",
    [
        "ERROR: [youtube:tab] @offline: Unable to download API page: "
        "<urllib3.connection.HTTPSConnection object>: Failed to resolve "
        "'www.youtube.com' ([Errno -3] Temporary failure in name resolution)",
        "ERROR: [youtube:tab] @offline: HTTP Error 429: Too Many Requests",
    ],
)
def test_it_is_an_error_and_not_a_channel_without_videos(client, monkeypatch, message):
    """yt-dlp logs the failure and returns nothing (``ignoreerrors``). That was kept
    for five minutes as the channel's list."""
    monkeypatch.setattr(ytdlp_extract, "_feed_cache", {})
    offline = [True]

    def extract_info(ydl: Any, url: str, **_kw: Any) -> dict[str, Any] | None:
        if offline[0]:
            ydl.params["logger"].error(message)
            return None
        entry = {"id": "abcdefghijk", "title": "Back", "url": f"{URL}/x"}
        return {"channel": "Offline", "entries": [entry]}

    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", extract_info)
    ask = {"url": URL, "tab": "streams"}
    failed = client.get("/api/channels/feed", params=ask)
    assert failed.json().get("code") == "channel_feed_unavailable", failed.text
    offline[0] = False
    assert len(client.get("/api/channels/feed", params=ask).json()["entries"]) == 1
