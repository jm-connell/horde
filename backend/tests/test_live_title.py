"""A live stream's title is shown as published, without yt-dlp's date stamp."""

import sys
import types

import pytest

from app.services import ytdlp_common as yc
from app.services.downloads import progress

STAMPED = {
    "id": "live1",
    "title": "CS2 Major Day 3 2026-11-29 02:44",
    "fulltitle": "CS2 Major Day 3",
    "is_live": True,
}


def test_plain_title_drops_the_live_stamp():
    assert yc.plain_title(STAMPED) == "CS2 Major Day 3"


@pytest.mark.parametrize(
    "info",
    [
        # Not stamped by yt-dlp: a title that happens to end in a date stays.
        {"title": "Recap 2026-11-29 02:44"},
        {"title": "Recap 2026-11-29 02:44", "fulltitle": "Recap 2026-11-29 02:44"},
        # fulltitle is something else entirely.
        {"title": "Stream 2026-11-29 02:44", "fulltitle": "Other"},
        # More than the stamp was added.
        {"title": "Stream 2026-11-29 02:44 extra", "fulltitle": "Stream"},
    ],
)
def test_plain_title_leaves_other_titles(info):
    assert yc.plain_title(info) == info["title"]


class _LiveYDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def extract_info(self, url, download=False):
        return dict(STAMPED)


def test_gated_extract_returns_the_plain_live_title(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=_LiveYDL)
    )
    monkeypatch.setattr(yc, "ensure_plugins_loaded", lambda: None)
    monkeypatch.setattr(yc, "_EXTRACT_MIN_INTERVAL_SEC", 0)
    url = "https://www.youtube.com/watch?v=live1"
    yc._info_cache.pop(url, None)
    try:
        info = yc.extract_info_gated(url, {}, cookie_retry=False)
    finally:
        yc._info_cache.pop(url, None)
    assert info["title"] == "CS2 Major Day 3"


def test_download_card_shows_the_plain_live_title():
    tracker = progress.DownloadProgress()
    snap = tracker.apply(
        {
            "status": "downloading",
            "downloaded_bytes": 1_000,
            "total_bytes": 10_000,
            "info_dict": dict(STAMPED),
        }
    )
    assert snap is not None
    assert snap["title"] == "CS2 Major Day 3"
