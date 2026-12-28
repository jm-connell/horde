"""``/api/preview/manifest`` and ``/api/preview/media``: playing a video that is
not downloaded, from the manifest to its media, and what happens when YouTube
stops accepting the addresses a session was built with.

Only the edges are faked: the yt-dlp lookup (``_extract_preview_info``), the
probe of a format's first bytes and the CDN (``_send_validated``).
"""

from __future__ import annotations

import threading
import time
import xml.etree.ElementTree as ET
from typing import Any

import httpx
import pytest

from app.api import preview
from app.services import stream_preview, ytdlp_common
from app.services.ytdlp_ranges import LISTED_KEY

VID = "manifestvid"
URL = f"https://www.youtube.com/watch?v={VID}"
NS = {"m": "urn:mpeg:dash:schema:mpd:2011"}


class FakeYouTube:
    """Every lookup hands out addresses of a new generation (``/g1/``, ``/g2/``);
    the CDN refuses the generations in ``refused`` with a 403."""

    def __init__(self) -> None:
        #: ``force`` of each lookup, in order.
        self.lookups: list[bool] = []
        #: Whether each was made with YouTube's JS client.
        self.js_lookups: list[bool] = []
        self.refused: set[int] = set()
        #: Raised by lookups from now on.
        self.lookup_error: Exception | None = None
        #: The CDN's answer to every media request, when set.
        self.cdn_status: int | None = None
        #: (method, url, Range) of each CDN request.
        self.requests: list[tuple[str, str, str | None]] = []

    def info(
        self, url: str, *, force: bool = False, js: bool = False, **_kw: Any
    ) -> dict[str, Any]:
        self.lookups.append(force)
        self.js_lookups.append(js)
        if self.lookup_error is not None:
            raise self.lookup_error
        gen = len(self.lookups)
        return {
            "id": VID,
            "title": "A video",
            "duration": 10.0,
            "formats": [
                {
                    "format_id": "137",
                    "url": f"https://cdn.example/g{gen}/video.mp4",
                    "protocol": "https",
                    "ext": "mp4",
                    "vcodec": "avc1.640028",
                    "acodec": "none",
                    "width": 1920,
                    "height": 1080,
                    "fps": 30,
                    "tbr": 4000,
                },
                {
                    "format_id": "140",
                    "url": f"https://cdn.example/g{gen}/audio.m4a",
                    "protocol": "https",
                    "ext": "m4a",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    "abr": 128,
                },
            ],
        }

    async def send(self, _client, method, url, headers, *, stream=False):
        self.requests.append((method, url, headers.get("Range")))
        gen = int(url.split("/g")[1].split("/")[0])
        if gen in self.refused:
            return httpx.Response(403, content=b"")
        if self.cdn_status is not None:
            return httpx.Response(self.cdn_status, content=b"whole file")
        return httpx.Response(
            206,
            content=url.encode(),
            headers={"content-type": "video/mp4", "content-range": "bytes 0-4/5"},
        )


@pytest.fixture
def yt(client, monkeypatch):
    for name in (
        "_preview_manifest_by_url",
        "_preview_manifest_by_token",
        "_preview_refresh_inflight",
        "_preview_refreshed_at",
        "_preview_refresh_attempts",
    ):
        monkeypatch.setattr(stream_preview, name, {})
    fake = FakeYouTube()

    def probe(direct, headers, *, duration=None):
        sidx = {
            "timescale": 1000,
            "earliest_presentation_time": 0,
            "duration_sec": 10.0,
            "boundaries": [0.0, 5.0, 10.0],
        }
        return "0-739", "740-999", sidx

    monkeypatch.setattr(stream_preview, "_extract_preview_info", fake.info)
    monkeypatch.setattr(stream_preview, "_probe_mp4_ranges", probe)
    monkeypatch.setattr(preview, "_send_validated", fake.send)
    monkeypatch.setattr(preview, "get_preview_client", lambda: None)
    yield fake
    for thread in threading.enumerate():
        if thread.name.startswith("preview-probe"):
            thread.join(timeout=5)
            assert not thread.is_alive()


def _manifest(client) -> ET.Element:
    resp = client.get("/api/preview/manifest", params={"url": URL})
    assert resp.status_code == 200, resp.text
    return ET.fromstring(resp.text)  # noqa: S314 - parsing our own generated manifest


def _base_urls(mpd: ET.Element) -> dict[str, str]:
    """Each representation's media address, by format id."""
    out: dict[str, str] = {}
    for rep in mpd.iterfind("m:Period/m:AdaptationSet/m:Representation", NS):
        base = rep.find("m:BaseURL", NS)
        assert base is not None and base.text
        out[str(rep.get("id"))] = base.text
    return out


def _media(client, base_url: str, method: str = "get"):
    return getattr(client, method)(base_url, headers={"Range": "bytes=1000-1004"})


def test_the_manifest_lists_each_format_behind_the_media_proxy(client, yt):
    resp = client.get("/api/preview/manifest", params={"url": URL})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/dash+xml")
    assert resp.headers["cache-control"] == "no-store"
    mpd = ET.fromstring(resp.text)  # noqa: S314 - parsing our own generated manifest
    assert mpd.get("mediaPresentationDuration") == "PT10.000S"
    video, audio = mpd.findall("m:Period/m:AdaptationSet", NS)
    assert (video.get("contentType"), audio.get("contentType")) == ("video", "audio")
    rep = video.find("m:Representation", NS)
    assert rep is not None
    assert (rep.get("id"), rep.get("codecs"), rep.get("height")) == (
        "137",
        "avc1.640028",
        "1080",
    )
    segment_base = rep.find("m:SegmentBase", NS)
    assert segment_base is not None and segment_base.get("indexRange") == "740-999"
    # No YouTube address reaches the browser: media goes through the proxy.
    assert "cdn.example" not in resp.text
    bases = _base_urls(mpd)
    assert set(bases) == {"137", "140"}
    assert all(url.startswith("/api/preview/media?token=") for url in bases.values())

    media = _media(client, bases["137"])
    assert media.status_code == 206
    assert media.content == b"https://cdn.example/g1/video.mp4"
    assert media.headers["content-range"] == "bytes 0-4/5"
    assert _media(client, bases["140"]).content == b"https://cdn.example/g1/audio.m4a"
    assert ("GET", "https://cdn.example/g1/video.mp4", "bytes=1000-1004") in yt.requests


def test_a_second_manifest_request_is_the_same_session(client, yt):
    first = _base_urls(_manifest(client))
    assert _base_urls(_manifest(client)) == first
    assert yt.lookups == [False]


def test_a_manifest_head_says_its_length_and_sends_no_body(client, yt):
    body = client.get("/api/preview/manifest", params={"url": URL}).content
    resp = client.head("/api/preview/manifest", params={"url": URL})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/dash+xml")
    assert int(resp.headers["content-length"]) == len(body)
    assert resp.content == b""


def test_a_video_that_cannot_be_looked_up_has_no_manifest(client, yt):
    yt.lookup_error = RuntimeError("ERROR: [youtube] manifestvid: Video unavailable")
    resp = client.get("/api/preview/manifest", params={"url": URL})
    assert resp.status_code == 400
    assert resp.json()["code"] == "extract_failed"


def test_a_refused_address_is_looked_up_again_and_the_session_plays_on(client, yt):
    bases = _base_urls(_manifest(client))
    yt.refused = {1}  # YouTube stopped accepting the first lookup's addresses

    media = _media(client, bases["137"])
    assert media.status_code == 206
    assert media.content == b"https://cdn.example/g2/video.mp4"
    assert yt.lookups == [False, True]
    # The player's other format is served from the fresh addresses, with no
    # lookup of its own, and the manifest still names the same session.
    assert _media(client, bases["140"]).content == b"https://cdn.example/g2/audio.m4a"
    assert _base_urls(_manifest(client)) == bases
    assert yt.lookups == [False, True]


def test_a_refused_head_request_is_looked_up_again_too(client, yt):
    bases = _base_urls(_manifest(client))
    yt.refused = {1}
    resp = _media(client, bases["137"], "head")
    assert resp.status_code == 206
    assert resp.headers["content-range"] == "bytes 0-4/5"
    assert yt.lookups == [False, True]
    assert yt.requests[-1][:2] == ("HEAD", "https://cdn.example/g2/video.mp4")


def test_fresh_addresses_that_are_refused_too_are_a_502(client, yt):
    bases = _base_urls(_manifest(client))
    yt.refused = {1, 2}
    resp = _media(client, bases["137"])
    assert resp.status_code == 502
    assert "403" in resp.json()["detail"]
    assert yt.lookups == [False, True]  # one refresh, not a loop


def test_new_addresses_that_are_refused_too_are_replaced_at_once(
    client, yt, monkeypatch
):
    """YouTube refuses the media of some lookups, now and then two in a row. The
    second one's addresses used to be handed out for ten seconds more, to a player
    that got a 403 for each: a stream stood still for 35 s (2026-12-27)."""
    monkeypatch.setattr(ytdlp_common, "YTDLP_JS_RUNTIME", "deno")
    bases = _base_urls(_manifest(client))
    yt.refused = {1, 2}
    assert _media(client, bases["137"]).status_code == 502
    again = _media(client, bases["137"])
    assert (again.status_code, again.content) == (
        206,
        b"https://cdn.example/g3/video.mp4",
    )
    assert yt.lookups == [False, True, True]
    # YouTube's JS client first: its addresses are not the ones refused.
    assert yt.js_lookups == [False, True, False]


@pytest.mark.parametrize(
    ("error", "lookups"),
    [("n challenge solving failed", 2), ("HTTP Error 429: Too Many Requests", 1)],
)
def test_a_js_client_that_fails_is_replaced_unless_youtube_objects(
    client, yt, monkeypatch, error, lookups
):
    monkeypatch.setattr(ytdlp_common, "YTDLP_JS_RUNTIME", "deno")
    bases = _base_urls(_manifest(client))
    yt.refused = {1}
    lookup = stream_preview._extract_preview_info

    def js_fails(url: str, *, js: bool = False, **kw: Any) -> dict[str, Any]:
        found = lookup(url, js=js, **kw)
        if js:
            raise RuntimeError(f"ERROR: [youtube] {error}")
        return found

    monkeypatch.setattr(stream_preview, "_extract_preview_info", js_fails)
    answer = _media(client, bases["137"]).status_code
    assert len(yt.lookups) == 1 + lookups
    assert answer == (206 if lookups == 2 else 503)


def test_a_video_refused_every_time_is_not_looked_up_without_end(client, yt):
    bases = _base_urls(_manifest(client))
    yt.refused = set(range(1, 100))
    for _ in range(10):
        assert _media(client, bases["137"]).status_code == 502
    assert len(yt.lookups) == 1 + 3


def test_a_late_refusal_of_replaced_addresses_asks_youtube_nothing(client, yt):
    """The audio and the video are refused together: one refresh serves both."""
    bases = _base_urls(_manifest(client))
    refused_at = stream_preview._preview_manifest_by_url[URL]["extracted_at"]
    yt.refused = {1}
    assert _media(client, bases["137"]).status_code == 206
    token = bases["140"].split("token=")[1].split("&")[0]
    found = stream_preview.lookup_preview_media(
        token, "140", refresh=True, refused_at=refused_at
    )
    assert "/g2/" in found["direct_url"]
    assert yt.lookups == [False, True]


def test_a_failing_refresh_says_when_to_try_again_then_gives_up(client, yt):
    bases = _base_urls(_manifest(client))
    yt.refused = {1}
    yt.lookup_error = RuntimeError("ERROR: [youtube] HTTP Error 429")
    for _ in range(3):
        resp = _media(client, bases["137"])
        assert resp.status_code == 503
        assert resp.headers["retry-after"] == "15"
    assert yt.lookups == [False, True, True, True]
    # Three failed tries: YouTube is not asked again for this request.
    resp = _media(client, bases["137"])
    assert resp.status_code == 503
    assert resp.headers["retry-after"] == "30"
    assert len(yt.lookups) == 4


def test_an_unknown_session_or_format_is_a_404(client, yt):
    bases = _base_urls(_manifest(client))
    # What the manifest itself asks for (its formats' indexes) is not theirs.
    before = list(yt.requests)
    unknown = client.get("/api/preview/media", params={"token": "nope", "itag": "137"})
    assert unknown.status_code == 404
    token = bases["137"].split("token=")[1].split("&")[0]
    other = client.get("/api/preview/media", params={"token": token, "itag": "999"})
    assert other.status_code == 404
    assert (
        client.head(
            "/api/preview/media", params={"token": "nope", "itag": "137"}
        ).status_code
        == 404
    )
    blank = client.get("/api/preview/media", params={"token": " ", "itag": "137"})
    assert blank.status_code == 400
    # None of them reached the CDN.
    assert yt.requests == before


def test_a_cdn_that_ignores_the_range_is_not_passed_on(client, yt):
    """A whole file in answer to a byte range would be read by the player as
    the bytes it asked for."""
    bases = _base_urls(_manifest(client))
    yt.cdn_status = 200
    resp = _media(client, bases["137"])
    assert resp.status_code == 502
    assert "Range" in resp.json()["detail"]


@pytest.mark.parametrize("status", [404, 500])
def test_a_cdn_error_is_a_502(client, yt, status):
    bases = _base_urls(_manifest(client))
    yt.cdn_status = status
    resp = _media(client, bases["137"])
    assert resp.status_code == 502
    assert str(status) in resp.json()["detail"]
    assert _media(client, bases["137"], "head").status_code == 502
    assert yt.lookups == [False]  # not a refusal: nothing to look up again


# --- a manifest built from what YouTube listed (nothing was asked of the CDN) ---


@pytest.fixture
def listed(yt, monkeypatch):
    """YouTube lists the byte ranges, and the CDN refuses probes as it refuses
    the player: by the generation of the address."""
    looked_up = yt.info

    def info(url: str, **kw: Any) -> dict[str, Any]:
        found = looked_up(url, **kw)
        for fmt in found["formats"]:
            fmt[LISTED_KEY] = {"init": "0-739", "index": "740-999", "duration": 10.0}
        return found

    probed: list[str] = []
    probe = stream_preview._probe_mp4_ranges

    def refusing(direct, headers, *, duration=None):
        probed.append(direct)
        if int(direct.split("/g")[1].split("/")[0]) in yt.refused:
            raise RuntimeError("Server answered 403")
        return probe(direct, headers, duration=duration)

    monkeypatch.setattr(stream_preview, "_extract_preview_info", info)
    monkeypatch.setattr(stream_preview, "_probe_mp4_ranges", refusing)
    monkeypatch.setattr(stream_preview, "_PREVIEW_REFRESH_DEBOUNCE_SEC", 0.0)
    return probed


def test_a_stream_refused_from_the_start_plays_once_the_cdn_takes_it(
    client, yt, listed
):
    """Nobody asked the CDN before the player did. Its refusals must not be
    remembered for as long as a good session is kept (hours)."""
    yt.refused = set(range(1, 100))
    bases = _base_urls(_manifest(client))
    assert listed == []
    answers = [_media(client, bases["137"]).status_code for _ in range(5)]
    assert answers == [503, 503, 503, 503, 404]
    # Opened again while it is still refused: found out at once, as before.
    assert client.get("/api/preview/manifest", params={"url": URL}).status_code == 400

    yt.refused = set()
    bases = _base_urls(_manifest(client))
    assert _media(client, bases["137"]).status_code == 206


def test_after_a_refusal_other_videos_are_probed_for_a_while(client, yt, listed):
    yt.refused = {1, 2}
    bases = _base_urls(_manifest(client))
    assert _media(client, bases["137"]).status_code == 503
    listed.clear()
    other = f"{URL}x"
    assert client.get("/api/preview/manifest", params={"url": other}).status_code == 200
    assert listed != []


def test_a_playing_stream_survives_failed_refreshes_near_its_expiry(client, yt, listed):
    """Its addresses are renewed ahead of time; while they still work, failing to
    get new ones is no reason to stop it."""
    bases = _base_urls(_manifest(client))
    session = stream_preview._preview_manifest_by_url[URL]
    session["expires_at"] = time.time() + 60
    yt.lookup_error = RuntimeError("YouTube is not answering")
    for _ in range(5):
        assert _media(client, bases["137"]).status_code == 206


def test_a_format_refused_on_one_video_is_not_promised_on_the_next(
    client, yt, listed, monkeypatch
):
    """The refresh works, without the format the CDN refuses."""
    refusing = stream_preview._probe_mp4_ranges

    def no_video(direct, headers, *, duration=None):
        if "video" in direct:
            raise RuntimeError("Server answered 403")
        return refusing(direct, headers, duration=duration)

    lookup = stream_preview._extract_preview_info

    def with_a_second_quality(url: str, **kw: Any) -> dict[str, Any]:
        found = lookup(url, **kw)
        lower = {**found["formats"][0], "format_id": "136", "height": 720}
        lower["url"] = lower["url"].replace("video.mp4", "lower.mp4")
        found["formats"].append(lower)
        return found

    monkeypatch.setattr(stream_preview, "_extract_preview_info", with_a_second_quality)
    monkeypatch.setattr(stream_preview, "_probe_mp4_ranges", no_video)
    yt.refused = {1}
    bases = _base_urls(_manifest(client))
    assert set(bases) == {"137", "136", "140"}
    assert _media(client, bases["137"]).status_code == 502
    other = client.get("/api/preview/manifest", params={"url": f"{URL}y"})
    assert set(_base_urls(ET.fromstring(other.text))) == {"136", "140"}  # noqa: S314 - parsing our own generated manifest
