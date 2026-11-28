"""The stream-preview proxy never serves third-party bytes as a document or script.

The proxied media comes from whatever host yt-dlp handed back, and Horde serves it
from its own origin, so the upstream's Content-Type is not trusted: only audio and
video types pass, and every proxied reply is sandboxed and marked nosniff.
"""

from __future__ import annotations

import httpx
import pytest

from app.api import preview
from app.services import stream_preview

SANDBOX_CSP = "sandbox; default-src 'none'"
CDN = "https://cdn.example/v.mp4"


def _resolved(content_type: str = "video/mp4") -> dict:
    return {"direct_url": CDN, "http_headers": {}, "content_type": content_type}


@pytest.fixture
def upstream_type(client, monkeypatch):
    """The upstream answers with the content type the test puts in ``box``."""
    box = {"type": "video/mp4", "resolved": _resolved()}

    async def send(_client, _method, _url, _headers, *, stream=False):
        return httpx.Response(
            206,
            content=b"bytes",
            headers={"content-type": box["type"], "content-range": "bytes 0-4/5"},
        )

    monkeypatch.setattr(preview, "_send_validated", send)
    monkeypatch.setattr(preview, "get_preview_client", lambda: None)
    monkeypatch.setattr(
        stream_preview, "resolve_preview_stream", lambda *_a, **_k: box["resolved"]
    )
    monkeypatch.setattr(
        stream_preview, "lookup_preview_media", lambda *_a, **_k: box["resolved"]
    )
    return box


def _stream(client):
    return client.get(
        "/api/preview/stream",
        params={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
        headers={"Range": "bytes=0-4"},
    )


def _media(client, method: str = "get"):
    return getattr(client, method)(
        "/api/preview/media",
        params={"token": "t", "itag": "18"},
        headers={"Range": "bytes=0-4"},
    )


def _media_type(resp) -> str:
    return resp.headers["content-type"].split(";")[0].strip().lower()


def _assert_sandboxed(resp) -> None:
    assert resp.headers["content-security-policy"] == SANDBOX_CSP
    assert resp.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "hostile", ["text/html; charset=utf-8", "text/javascript", "image/svg+xml"]
)
@pytest.mark.parametrize("route", ["stream", "media", "media-head"])
def test_a_non_media_upstream_type_is_not_forwarded(
    client, upstream_type, hostile, route
):
    upstream_type["type"] = hostile
    if route == "stream":
        resp = _stream(client)
    else:
        resp = _media(client, "head" if route == "media-head" else "get")

    assert resp.status_code == 206
    # Horde's own resolved type, never the upstream's document or script type.
    assert _media_type(resp) == "video/mp4"
    _assert_sandboxed(resp)


def test_a_non_media_type_falls_back_to_octet_stream(client, upstream_type):
    upstream_type["type"] = "text/html"
    upstream_type["resolved"] = _resolved(content_type="text/html")

    resp = _media(client)

    assert _media_type(resp) == "application/octet-stream"
    _assert_sandboxed(resp)


@pytest.mark.parametrize("route", ["stream", "media", "media-head"])
def test_a_media_upstream_type_is_kept(client, upstream_type, route):
    upstream_type["type"] = "audio/webm; codecs=opus"
    if route == "stream":
        resp = _stream(client)
    else:
        resp = _media(client, "head" if route == "media-head" else "get")

    assert resp.status_code == 206
    assert _media_type(resp) == "audio/webm"
    _assert_sandboxed(resp)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("video/mp4", "video/mp4"),
        ("Video/WebM; codecs=vp9", "video/webm"),
        ("audio/mp4", "audio/mp4"),
        ("text/html", "video/mp4"),
        ("application/javascript", "video/mp4"),
        ("video/mp4\r\nX-Evil: 1", "video/mp4"),
        ("video/", "video/mp4"),
        ("", "video/mp4"),
        (None, "video/mp4"),
    ],
)
def test_media_content_type_allows_only_audio_and_video(value, expected):
    assert preview._media_content_type(value, "video/mp4") == expected
    assert preview._media_content_type("text/html", "text/plain") == (
        "application/octet-stream"
    )
