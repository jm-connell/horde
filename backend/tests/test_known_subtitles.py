"""Subtitles of a download to a device, fetched with what its lookup already said."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app.services.downloads.subtitles import collect_subtitles, write_known_subtitles


def _media(tmp_dirs, name: str) -> Path:
    media = tmp_dirs["downloads"] / "_device" / "1" / name
    media.parent.mkdir(parents=True)
    media.write_bytes(b"video")
    return media


@pytest.fixture
def caption_server():
    """A site's caption files; ``asked`` is every request it got."""
    asked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            body = b"WEBVTT\n\n00:00.000 --> 00:01.000\nhello\n"
            self.send_response(429 if "refused" in self.path else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    thread.join()
    server.server_close()


def _downloaded_info(base: str, **captions) -> dict:
    """What yt-dlp hands back for a video it has just downloaded."""
    return {
        "id": "devicesubs1",
        "title": "Clip",
        "ext": "mp4",
        "extractor": "youtube",
        "extractor_key": "Youtube",
        "webpage_url": f"{base}/watch?v=devicesubs1",
        "formats": [
            {"format_id": "18", "url": f"{base}/video.mp4", "ext": "mp4"},
        ],
        "requested_downloads": [{"filepath": "/nowhere/Clip.mp4"}],
        "requested_subtitles": None,
        "__post_extractor": lambda: None,
        **captions,
    }


def test_known_subtitles_cost_one_request(tmp_dirs, tmp_path, caption_server):
    base, asked = caption_server
    media = _media(tmp_dirs, "Clip [devicesubs1].mp4")
    info = _downloaded_info(
        base,
        automatic_captions={
            "en": [
                {"url": f"{base}/en?fmt=vtt", "ext": "vtt"},
                # A dub's captions translated back: never these.
                {"url": f"{base}/dub?fmt=vtt&tlang=en", "ext": "vtt"},
            ],
            "es": [{"url": f"{base}/es?fmt=vtt", "ext": "vtt"}],
        },
    )

    write_known_subtitles(media, info)

    assert asked == ["/en?fmt=vtt"]
    assert [t["lang"] for t in collect_subtitles(media)] == ["en"]
    assert "hello" in (media.parent / "Clip [devicesubs1].en.vtt").read_text()
    # The caller goes on with it: the file's own facts come from there.
    assert len(info["automatic_captions"]["en"]) == 2


def test_without_known_subtitles_nothing_is_asked(tmp_dirs, caption_server):
    base, asked = caption_server
    media = _media(tmp_dirs, "Clip [devicesubs1].mp4")
    write_known_subtitles(media, _downloaded_info(base))
    # Refused captions do not fail the download they belong to.
    refused = {"en": [{"url": f"{base}/refused", "ext": "vtt"}]}
    write_known_subtitles(media, _downloaded_info(base, subtitles=refused))
    assert set(asked) == {"/refused"}
    assert collect_subtitles(media) == []
