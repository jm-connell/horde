"""Tests for in-app stream preview helpers (no YouTube)."""

import threading
import time
from datetime import UTC, datetime

import pytest

from app.services import stream_preview
from app.services.ytdlp_common import MembersOnlyError


def test_published_at_reads_ytdlp_timestamp():
    assert stream_preview._published_at({"timestamp": 1_725_192_000}) == datetime(
        2024, 9, 1, 12, tzinfo=UTC
    )
    assert stream_preview._published_at({}) is None
    assert stream_preview._published_at({"timestamp": None}) is None
    assert stream_preview._published_at({"timestamp": "yesterday"}) is None
    assert stream_preview._published_at({"timestamp": 0}) is None


def test_resolve_preview_stream_force_bypasses_cache(monkeypatch):
    calls = {"n": 0}

    def fake_extract(url, *, force=False):
        calls["n"] += 1
        return {
            "formats": [
                {
                    "url": f"https://cdn.example/{calls['n']}.mp4",
                    "vcodec": "avc1",
                    "acodec": "mp4a",
                    "height": 720,
                    "ext": "mp4",
                    "tbr": 1000,
                    "http_headers": {"User-Agent": "test"},
                }
            ]
        }

    monkeypatch.setattr(stream_preview, "_extract_preview_info", fake_extract)
    stream_preview._preview_stream_cache.clear()
    url = "https://youtu.be/preview-cache-test"
    first = stream_preview.resolve_preview_stream(url)
    second = stream_preview.resolve_preview_stream(url)
    assert first["direct_url"] == second["direct_url"]
    assert calls["n"] == 1
    third = stream_preview.resolve_preview_stream(url, force=True)
    assert calls["n"] == 2
    assert third["direct_url"] != first["direct_url"]


URL = "https://youtu.be/build-once-test"


def _entry(token: str) -> dict:
    now = time.time()
    return {
        "token": token,
        "source_url": URL,
        "formats": {
            "299": {
                "direct_url": f"https://cdn.example/{token}.mp4",
                "http_headers": {},
                "content_type": "video/mp4",
            }
        },
        "extracted_at": now,
        "expires_at": now + 3600,
    }


@pytest.fixture
def builds(monkeypatch):
    """Empty manifest caches; ``_build_manifest_entry`` blocks until ``release``."""
    for name in (
        "_preview_manifest_by_url",
        "_preview_manifest_by_token",
        "_preview_refresh_inflight",
    ):
        monkeypatch.setattr(stream_preview, name, {})
    monkeypatch.setattr(
        stream_preview, "_extract_preview_info", lambda url, *, force=False: {}
    )
    state = {"calls": 0, "release": threading.Event(), "fail_first": False}

    def build(url, info, *, wait_for_all=False):
        state["calls"] += 1
        call = state["calls"]
        state["release"].wait(5)
        if state["fail_first"] and call == 1:
            raise RuntimeError("probe failed")
        return _entry(f"tok{call}")

    monkeypatch.setattr(stream_preview, "_build_manifest_entry", build)
    return state


def _resolve_in_threads(builds, count=2):
    """Start ``count`` resolves, let the second get under way, then release."""
    results: list = [None] * count

    def run(i):
        try:
            results[i] = stream_preview.resolve_preview_manifest(URL)
        except RuntimeError as exc:  # the failing build; PreviewRefreshError too
            results[i] = exc

    threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
    threads[0].start()
    deadline = time.monotonic() + 5
    while builds["calls"] < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    for t in threads[1:]:
        t.start()
    time.sleep(0.2)
    builds["release"].set()
    for t in threads:
        t.join(timeout=5)
    assert not any(t.is_alive() for t in threads)
    return results


def test_concurrent_resolves_build_once(builds):
    results = _resolve_in_threads(builds)

    assert builds["calls"] == 1
    assert [r["token"] for r in results] == ["tok1", "tok1"]
    media = stream_preview.lookup_preview_media("tok1", "299")
    assert media["direct_url"] == "https://cdn.example/tok1.mp4"


def test_a_waiter_builds_when_the_first_build_failed(builds):
    builds["fail_first"] = True

    first, second = _resolve_in_threads(builds)

    assert isinstance(first, RuntimeError)
    assert second["token"] == "tok2"
    assert builds["calls"] == 2


def test_waiting_for_a_stuck_build_gives_up(builds, monkeypatch):
    monkeypatch.setattr(stream_preview, "_PREVIEW_BUILD_FOLLOW_WAIT_SEC", 0.05)
    monkeypatch.setitem(
        stream_preview._preview_refresh_inflight, URL, threading.Event()
    )

    with pytest.raises(stream_preview.PreviewRefreshError) as caught:
        stream_preview.resolve_preview_manifest(URL)

    assert caught.value.retry_after == 5


def test_browsing_does_not_evict_the_stream_being_played(builds):
    """Warm-ups add manifests; the cache must not drop the one a player uses."""

    def entry(url: str, token: str) -> dict:
        return {**_entry(token), "source_url": url}

    playing = "https://youtu.be/playing"
    stream_preview._store_manifest_entry(playing, entry(playing, "playing"))
    for i in range(60):
        hovered = f"https://youtu.be/hovered-{i}"
        stream_preview._store_manifest_entry(hovered, entry(hovered, f"tok-{i}"))
        # The player keeps fetching segments of the stream it plays.
        stream_preview.lookup_preview_media("playing", "299")

    media = stream_preview.lookup_preview_media("playing", "299")
    assert media["direct_url"] == "https://cdn.example/playing.mp4"


def test_browsing_does_not_evict_a_paused_stream(builds):
    """A paused player fetches nothing, but its session must outlast warm-ups."""

    def entry(url: str, token: str) -> dict:
        return {**_entry(token), "source_url": url}

    paused = "https://youtu.be/paused"
    stream_preview._store_manifest_entry(paused, entry(paused, "paused"))
    stream_preview.lookup_preview_media("paused", "299")
    for i in range(60):
        hovered = f"https://youtu.be/hovered-{i}"
        stream_preview._store_manifest_entry(hovered, entry(hovered, f"tok-{i}"))

    media = stream_preview.lookup_preview_media("paused", "299")
    assert media["direct_url"] == "https://cdn.example/paused.mp4"


def _progressive(**extra):
    return {
        "url": "https://cdn.example/kids.mp4",
        "vcodec": "avc1",
        "acodec": "mp4a",
        "height": 360,
        "ext": "mp4",
        "tbr": 500,
        **extra,
    }


@pytest.fixture
def sleeps(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(stream_preview.time, "sleep", slept.append)
    stream_preview._preview_stream_cache.clear()
    yield slept
    stream_preview._preview_stream_cache.clear()


def test_a_progressive_url_says_when_it_starts_working(monkeypatch, sleeps):
    # YouTube's JS client (made-for-kids videos) hands out URLs that answer 403
    # until the pre-roll ads are over; yt-dlp says when (available_at). The
    # resolver passes that on instead of sleeping inside the preview semaphore.
    soon = time.time() + 3
    monkeypatch.setattr(
        stream_preview,
        "_extract_preview_info",
        lambda url, *, force=False: {"formats": [_progressive(available_at=soon)]},
    )
    entry = stream_preview.resolve_preview_stream("https://youtu.be/kids-wait-test")
    assert sleeps == []
    assert 2.5 < stream_preview.seconds_until_available(entry) <= 3


def test_waits_for_a_fresh_url_are_bounded():
    now = time.time()
    assert stream_preview.seconds_until_available({"available_at": now + 500}) == 60
    assert stream_preview.seconds_until_available({"available_at": now - 1}) == 0
    assert stream_preview.seconds_until_available({}) == 0


def test_the_stream_proxy_waits_before_its_first_fetch(client, monkeypatch):
    from fastapi.responses import Response

    resolved = {
        "direct_url": "https://cdn.example/v.mp4",
        "http_headers": {},
        "content_type": "video/mp4",
        "available_at": time.time() + 3,
    }
    asked: list[dict] = []
    order: list[str] = []

    def until(item):
        asked.append(item)
        order.append("wait")
        return 0.01

    async def proxy(request, entry, **_kw):
        order.append("fetch")
        return Response(b"ok", media_type="video/mp4")

    monkeypatch.setattr(
        stream_preview, "resolve_preview_stream", lambda url, *, force=False: resolved
    )
    monkeypatch.setattr(stream_preview, "seconds_until_available", until)
    monkeypatch.setattr("app.api.preview._proxy_upstream", proxy)
    resp = client.get(
        "/api/preview/stream",
        params={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert resp.status_code == 200
    assert asked == [resolved] and order == ["wait", "fetch"]


def test_adaptive_ranges_are_read_once_the_url_works(monkeypatch, sleeps):
    order: list[str] = []
    monkeypatch.setattr(stream_preview.time, "sleep", lambda s: order.append("wait"))

    def probe(direct, headers, *, duration=None):
        order.append("probe")
        sidx = {
            "timescale": 1000,
            "earliest_presentation_time": 0,
            "duration_sec": 10.0,
            "boundaries": [0.0, 10.0],
        }
        return "0-100", "101-200", sidx

    monkeypatch.setattr(stream_preview, "_probe_mp4_ranges", probe)
    fmt = {
        "url": "https://cdn.example/v.mp4",
        "format_id": "399",
        "vcodec": "av01.0.08M.08",
        "acodec": "none",
        "available_at": time.time() + 4,
    }
    stream_preview._build_representation(fmt, {}, kind="video")
    assert order == ["wait", "probe"]


def test_meta_background_lookups_wait_behind_interactive_ones(client, monkeypatch):
    """A hover warm-up nobody is waiting on must not hold up a video being opened."""
    from app.services import ytdlp_common

    url = "https://www.youtube.com/watch?v=warmupprio1"
    seen: list[int] = []

    def gated(target, opts, *, priority, **_kw):
        seen.append(priority)
        return {
            "id": "warmupprio1",
            "title": "A warmed video",
            "duration": 60.0,
            "webpage_url": target,
            "formats": [
                {
                    "format_id": "18",
                    "url": "https://rr1.googlevideo.com/v",
                    "height": 360,
                }
            ],
        }

    monkeypatch.setattr(stream_preview, "extract_info_gated", gated)
    assert client.get("/api/preview/meta", params={"url": url}).status_code == 200
    # Another video: the first one's details are remembered, so it is not read again.
    other = "https://www.youtube.com/watch?v=warmupprio2"
    res = client.get("/api/preview/meta", params={"url": other, "background": "true"})
    assert res.status_code == 200, res.text
    assert seen == [
        ytdlp_common.EXTRACT_PRIORITY_INTERACTIVE,
        ytdlp_common.EXTRACT_PRIORITY_DOWNLOAD,
    ]


@pytest.mark.parametrize(
    "fmt",
    [
        # yt-dlp's label for a manifest-backed format (an HLS or DASH playlist on
        # any host): the "url" is a playlist, not a media file. Only "http" and
        # "https" pass, so one other label stands for them all.
        _progressive(protocol="m3u8_native", url="https://other.example/x.m3u8"),
        _progressive(protocol="rtmp", url="rtmp://cdn.example/live"),
        # No protocol: judged by the URL itself.
        _progressive(url="https://other.example/master.m3u8"),
        _progressive(url="https://other.example/manifest.mpd?x=1"),
        _progressive(url="ftp://cdn.example/v.mp4"),
        _progressive(ext="m3u8"),
    ],
)
def test_progressive_pick_refuses_manifest_formats(fmt):
    assert stream_preview._pick_progressive_format({"formats": [fmt]}) is None


@pytest.mark.parametrize("protocol", ["https", "http", None])
def test_progressive_pick_accepts_a_plain_http_file(protocol):
    fmt = _progressive() if protocol is None else _progressive(protocol=protocol)
    assert stream_preview._pick_progressive_format({"formats": [fmt]}) is fmt


def test_progressive_pick_skips_manifests_for_a_real_file():
    hls = _progressive(protocol="m3u8_native", height=720, tbr=9000)
    mp4 = _progressive(protocol="https")
    assert stream_preview._pick_progressive_format({"formats": [hls, mp4]}) is mp4


def _adaptive_video(**extra):
    return {
        "url": "https://cdn.example/v.mp4",
        "format_id": "137",
        "ext": "mp4",
        "vcodec": "avc1.640028",
        "acodec": "none",
        "height": 1080,
        "protocol": "https",
        **extra,
    }


def test_adaptive_pick_refuses_non_http_protocols():
    videos, _audios = stream_preview._pick_adaptive_formats(
        {"formats": [_adaptive_video(protocol="m3u8_native")]}
    )
    assert videos == []


def test_adaptive_pick_keeps_an_https_file():
    videos, _audios = stream_preview._pick_adaptive_formats(
        {"formats": [_adaptive_video()]}
    )
    assert [v["format_id"] for v in videos] == ["137"]


def test_dash_manifest_escapes_attribute_values():
    import xml.etree.ElementTree as ET

    odd = "a\"b<c>&d'"
    rep = {
        "kind": "video",
        "itag": odd,
        "codecs": odd,
        "codec_family": "avc1",
        "mime_type": odd,
        "bandwidth": 1,
        "init_range": odd,
        "index_range": "1-2",
    }
    audio = {
        "kind": "audio",
        "itag": "140",
        "codecs": "mp4a.40.2",
        "lang": odd,
        "init_range": "0-1",
        "index_range": "1-2",
    }
    xml = stream_preview.build_dash_manifest(
        {"token": odd, "duration": 1.0, "formats": {"v": rep, "a": audio}}
    )

    root = ET.fromstring(xml)  # noqa: S314 - parsing our own generated manifest
    ns = {"m": "urn:mpeg:dash:schema:mpd:2011"}
    video_set, audio_set = root.findall("m:Period/m:AdaptationSet", ns)
    assert video_set.get("mimeType") == odd
    video_rep = video_set.find("m:Representation", ns)
    assert video_rep is not None
    assert video_rep.get("id") == odd
    assert video_rep.get("codecs") == odd
    base = video_rep.find("m:BaseURL", ns)
    assert base is not None and base.text is not None
    assert "itag=" in base.text
    assert audio_set.get("lang") == odd


def test_a_stalled_preview_lookup_is_given_up_on_sooner(monkeypatch):
    # yt-dlp's defaults wait 20 s for an unresponsive host and try a request
    # four times: somebody opening a video waited up to 80 s for an error.
    seen: dict = {}

    def gated(target: str, opts: dict, **kwargs):
        seen.update(opts)
        return {"id": "stalledlook", "title": "t", "formats": [{"url": "u"}]}

    monkeypatch.setattr(stream_preview, "extract_info_gated", gated)
    stream_preview._extract_preview_info("https://www.youtube.com/watch?v=stalledlook")
    assert seen["socket_timeout"] == 8
    assert seen["extractor_retries"] == 1


# --- a lookup that fails ---------------------------------------------------------


def _meta_with_lookup_error(client, monkeypatch, error: Exception):
    def lookup(url, **_kw):
        raise error

    monkeypatch.setattr(stream_preview, "_extract_preview_info", lookup)
    return client.get(
        "/api/preview/meta",
        params={"url": "https://www.youtube.com/watch?v=failedlook1"},
    )


@pytest.mark.parametrize(
    ("error", "status", "kind"),
    [
        # Nothing the user can retry into working: a 400 that says why.
        (MembersOnlyError("Members-only video"), 400, "members"),
        (
            RuntimeError("ERROR: [youtube] x: Sign in to confirm you're not a bot"),
            400,
            "bot",
        ),
        (RuntimeError("ERROR: [youtube] x: Video unavailable"), 400, "unavailable"),
        (RuntimeError("ERROR: HTTP Error 429: Too Many Requests"), 400, "rate_limit"),
        # YouTube could not be reached at all.
        (
            RuntimeError("ERROR: Temporary failure in name resolution"),
            502,
            "network",
        ),
        # Nothing Horde recognises: its own fault until shown otherwise.
        (RuntimeError("something nobody has seen before"), 500, "unknown"),
    ],
)
def test_a_failed_lookup_says_what_kind_of_failure_it_was(
    client, monkeypatch, error, status, kind
):
    resp = _meta_with_lookup_error(client, monkeypatch, error)
    assert resp.status_code == status
    body = resp.json()
    assert body["code"] == "extract_failed"
    assert body["extra"]["error_kind"] == kind
    assert body["detail"]


def test_a_playlist_link_cannot_be_streamed(client, monkeypatch):
    resp = _meta_with_lookup_error(
        client, monkeypatch, ValueError("Playlists cannot be preview-streamed")
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Playlists cannot be preview-streamed"
