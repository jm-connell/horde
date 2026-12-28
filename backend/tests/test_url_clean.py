"""Tests for URL normalization."""

import json
from pathlib import Path

import pytest

from app.services.url_clean import (
    clean_url,
    is_playlist_only_url,
    is_playlist_url,
    youtube_video_id,
)


def test_youtu_be_to_watch():
    assert clean_url("https://youtu.be/dQw4w9WgXcQ") == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_shorts_and_embed():
    assert clean_url("https://www.youtube.com/shorts/dQw4w9WgXcQ") == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )
    assert clean_url("https://www.youtube.com/embed/dQw4w9WgXcQ") == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_strips_tracking_params():
    url = (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=abc&feature=share"
        "&utm_source=twitter"
    )
    assert clean_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_keep_playlist():
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLtest&si=x"
    assert clean_url(url, keep_playlist=True) == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLtest"
    )
    assert clean_url(url, keep_playlist=False) == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_playlist_only_url():
    url = "https://www.youtube.com/playlist?list=PLtest&si=noise"
    assert clean_url(url, keep_playlist=True) == (
        "https://www.youtube.com/playlist?list=PLtest"
    )
    assert is_playlist_only_url(url) is True
    assert (
        is_playlist_only_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLtest")
        is False
    )
    assert is_playlist_only_url("https://youtu.be/dQw4w9WgXcQ") is False


# One list for both implementations; frontend/src/clipboard.test.ts runs it too.
URL_CASES = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "youtubeCollectionUrls.cases.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("url", URL_CASES["collections"])
def test_playlist_and_channel_pages_are_collections(url):
    # #277: a channel must never become one queue job (the runner would walk the
    # whole channel). It goes through the playlist import, one job per video.
    assert is_playlist_only_url(url) is True


@pytest.mark.parametrize("url", URL_CASES["others"])
def test_single_videos_and_other_pages_are_not_collections(url):
    # A channel's /live page is the one video being broadcast.
    assert is_playlist_only_url(url) is False


def test_youtube_video_id():
    assert youtube_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube_video_id("https://vimeo.com/123") is None


def test_is_playlist_url():
    assert is_playlist_url("https://www.youtube.com/watch?v=x&list=PLtest")
    assert not is_playlist_url("https://www.youtube.com/watch?v=x")
    assert not is_playlist_url("https://example.com/?list=x")


def test_empty_and_schemeless_unchanged():
    assert clean_url("") == ""
    assert clean_url("   ") == ""
    assert clean_url("not-a-url") == "not-a-url"
