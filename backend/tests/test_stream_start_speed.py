"""What makes a stream start sooner: a lighter lookup, small probes that do not
wait for stragglers, the interactive lane, and what is remembered between opens."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from app.api import preview
from app.services import stream_preview, ytdlp_common
from app.services.url_safety import UrlFetchError

URL = "https://www.youtube.com/watch?v=abcdefghijk"


def _join_probes() -> None:
    """Wait for probe threads a test left running (project rule: none outlive it)."""
    for thread in threading.enumerate():
        if thread.name.startswith(("preview-probe", "preview-prebuild")):
            thread.join(timeout=5)


# --- the probe ---------------------------------------------------------------


def _box(kind: bytes, payload: bytes) -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + kind + payload


def _mp4(segments: int) -> bytes:
    """An MP4 head: ftyp, moov, a sidx of ``segments`` 5 s entries, then media."""
    sidx = (
        bytes(4)  # version 0, flags
        + bytes(4)  # reference_ID
        + (1000).to_bytes(4, "big")  # timescale
        + bytes(8)  # earliest presentation time, first offset
        + bytes(2)
        + segments.to_bytes(2, "big")
        + b"".join(
            (1000).to_bytes(4, "big") + (5000).to_bytes(4, "big") + bytes(4)
            for _ in range(segments)
        )
    )
    return (
        _box(b"ftyp", b"dash" + bytes(12))
        + _box(b"moov", bytes(600))
        + _box(b"sidx", sidx)
        + _box(b"moof", bytes(64))
        + bytes(8 * 1024 * 1024)
    )


def _serve(monkeypatch, data: bytes) -> list[int]:
    asked: list[int] = []

    def fake(url, *, max_bytes, timeout, headers):
        asked.append(max_bytes)
        return SimpleNamespace(body=data[:max_bytes])

    monkeypatch.setattr(stream_preview, "fetch_bytes", fake)
    return asked


def test_a_probe_asks_for_a_few_kilobytes_not_a_quarter_megabyte(monkeypatch):
    data = _mp4(segments=40)
    asked = _serve(monkeypatch, data)
    init, index, sidx = stream_preview._probe_mp4_ranges(
        "https://x/v", {}, duration=200.0
    )
    assert asked == [8 * 1024 + 200 * 6]
    start = data.index(b"sidx") - 4
    assert init == f"0-{start - 1}"
    assert index == f"{start}-{start + 32 + 40 * 12 - 1}"
    assert sidx["duration_sec"] == 200.0
    # The bytes a player asks for first are kept for the media proxy.
    assert sidx["head"] == data[: start + 32 + 40 * 12]


def test_an_index_longer_than_the_window_is_asked_for_exactly(monkeypatch):
    """A long video cut into 1 s segments: the first window holds the start of
    the index, which says how long it is."""
    data = _mp4(segments=3000)
    asked = _serve(monkeypatch, data)
    _init, index, sidx = stream_preview._probe_mp4_ranges(
        "https://x/v", {}, duration=600.0
    )
    end = int(index.split("-")[1])
    assert asked == [8 * 1024 + 600 * 6, end + 1]
    assert len(sidx["boundaries"]) == 3001


def test_a_stalled_probe_request_is_tried_again(monkeypatch):
    data = _mp4(segments=4)
    calls = {"n": 0}

    def flaky(url, *, max_bytes, timeout, headers):
        calls["n"] += 1
        assert timeout == stream_preview._PREVIEW_PROBE_TIMEOUT_SEC
        if calls["n"] == 1:
            raise httpx.ReadTimeout("stalled")
        return SimpleNamespace(body=data[:max_bytes])

    monkeypatch.setattr(stream_preview, "fetch_bytes", flaky)
    stream_preview._probe_mp4_ranges("https://x/v", {}, duration=20.0)
    assert calls["n"] == 2


def test_a_refused_probe_is_not_asked_again(monkeypatch):
    """A 403 is the CDN's answer: no second try, no larger window."""
    calls = {"n": 0}

    def refused(url, *, max_bytes, timeout, headers):
        calls["n"] += 1
        raise UrlFetchError("Server answered 403", status=403)

    monkeypatch.setattr(stream_preview, "fetch_bytes", refused)
    with pytest.raises(RuntimeError, match="403"):
        stream_preview._probe_mp4_ranges("https://x/v", {}, duration=20.0)
    assert calls["n"] == 1


def _jobs() -> list[tuple[str, dict]]:
    video = [
        ("video", {"format_id": f"v{h}", "height": h, "_codec_family": "avc1"})
        for h in (1080, 720, 480, 360, 240, 144)
    ]
    return [*video, ("audio", {"format_id": "a"})]


def _rep(fmt: dict) -> dict:
    kind = "audio" if fmt["format_id"] == "a" else "video"
    return {"itag": fmt["format_id"], "kind": kind, "height": fmt.get("height")}


def test_the_manifest_does_not_wait_for_a_late_format_it_can_do_without(
    monkeypatch,
):
    release = threading.Event()

    def build(fmt, info, *, kind):
        if fmt["format_id"] == "v144":
            release.wait(5)
        return _rep(fmt)

    monkeypatch.setattr(stream_preview, "_build_representation", build)
    started = time.monotonic()
    late: list[dict] = []
    try:
        reps, errors = stream_preview._probe_representations(
            _jobs(), {}, on_late=late.append
        )
        assert time.monotonic() - started < 2
        assert errors == []
        assert set(reps) == {"v1080", "v720", "v480", "v360", "v240", "a"}
        assert late == []
    finally:
        release.set()
        _join_probes()
    # When it does answer, it is handed on.
    assert [rep["itag"] for rep in late] == ["v144"]


def test_a_late_format_joins_the_session_when_it_answers(monkeypatch):
    """Only the player that opened the video first can miss it."""
    release = threading.Event()

    def build(fmt, info, *, kind):
        if fmt["format_id"] == "v144":
            release.wait(5)
        return _rep(fmt)

    jobs = _jobs()
    monkeypatch.setattr(stream_preview, "_build_representation", build)
    monkeypatch.setattr(
        stream_preview,
        "_pick_adaptive_formats",
        lambda info: ([f for k, f in jobs if k == "video"], [jobs[-1][1]]),
    )
    try:
        entry = stream_preview._build_manifest_entry(URL, {"duration": 60})
        first = entry["formats"]
        assert "v144" not in first and len(first) == 6
    finally:
        release.set()
        _join_probes()
    assert "v144" in entry["formats"] and len(entry["formats"]) == 7
    # A manifest being written from the earlier dict is not disturbed.
    assert "v144" not in first


@pytest.mark.parametrize("late", ["v1080", "a"])
def test_a_late_format_the_player_needs_is_asked_for_again(monkeypatch, late):
    """The tallest video and the audio are waited for; a second try on a new
    connection usually overtakes the stalled one."""
    release = threading.Event()
    tries: list[str] = []
    lock = threading.Lock()

    def build(fmt, info, *, kind):
        with lock:
            tries.append(fmt["format_id"])
            first = tries.count(fmt["format_id"]) == 1
        if fmt["format_id"] == late and first:
            release.wait(5)
        return _rep(fmt)

    monkeypatch.setattr(stream_preview, "_build_representation", build)
    started = time.monotonic()
    try:
        reps, _errors = stream_preview._probe_representations(_jobs(), {})
        assert time.monotonic() - started < 2
    finally:
        release.set()
        _join_probes()
    assert late in reps and len(reps) == 7
    assert tries.count(late) == 2


def test_a_refresh_waits_for_every_format(monkeypatch):
    """The player may be on any of them: none is left out of a refreshed session."""
    release = threading.Event()
    tries: list[str] = []

    def build(fmt, info, *, kind):
        tries.append(fmt["format_id"])
        if fmt["format_id"] == "v144" and tries.count("v144") == 1:
            release.wait(5)
        return _rep(fmt)

    monkeypatch.setattr(stream_preview, "_build_representation", build)
    try:
        reps, _errors = stream_preview._probe_representations(
            _jobs(), {}, wait_for_all=True
        )
    finally:
        release.set()
        _join_probes()
    assert len(reps) == 7 and "v144" in reps


def test_quick_refusals_do_not_cut_a_working_probe_short(monkeypatch):
    """Failures are no measure of how long an answer takes: with most formats
    refused at once, the one that works is still waited for."""

    def build(fmt, info, *, kind):
        if fmt["format_id"] == "v240":
            time.sleep(0.4)
            return _rep(fmt)
        if fmt["format_id"] in ("v1080", "a"):
            return _rep(fmt)
        raise RuntimeError("refused")

    monkeypatch.setattr(stream_preview, "_build_representation", build)
    reps, errors = stream_preview._probe_representations(_jobs(), {})
    _join_probes()
    assert set(reps) == {"v1080", "a", "v240"}
    assert len(errors) == 4


def test_a_format_that_cannot_be_probed_is_reported_once(monkeypatch):
    def build(fmt, info, *, kind):
        if fmt["format_id"] == "v720":
            raise RuntimeError("no sidx")
        return _rep(fmt)

    monkeypatch.setattr(stream_preview, "_build_representation", build)
    reps, errors = stream_preview._probe_representations(_jobs(), {})
    _join_probes()
    assert "v720" not in reps and len(reps) == 6
    assert [str(e) for e in errors] == ["no sidx"]


# --- the lookup --------------------------------------------------------------

_VIDEO = {
    "format_id": "137",
    "url": "https://rr1.example/v",
    "protocol": "https",
    "ext": "mp4",
    "vcodec": "avc1.640028",
    "acodec": "none",
    "height": 1080,
}
_AUDIO = {
    "format_id": "140",
    "url": "https://rr1.example/a",
    "protocol": "https",
    "ext": "m4a",
    "vcodec": "none",
    "acodec": "mp4a.40.2",
}
_MUXED = {
    "format_id": "18",
    "url": "https://rr1.example/m",
    "protocol": "https",
    "ext": "mp4",
    "vcodec": "avc1.42001E",
    "acodec": "mp4a.40.2",
    "height": 360,
}


def _video_info(**extra) -> dict:
    return {
        "id": "abcdefghijk",
        "title": "A video",
        "duration": 60.0,
        "formats": [dict(_VIDEO), dict(_AUDIO), dict(_MUXED)],
        **extra,
    }


def test_a_youtube_stream_is_looked_up_without_its_manifests(monkeypatch):
    seen: dict = {}

    def gated(url, opts, **kw):
        seen.update(opts=opts, **kw)
        return _video_info()

    monkeypatch.setattr(stream_preview, "extract_info_gated", gated)
    stream_preview._extract_preview_info(URL)
    assert seen["opts"]["extractor_args"]["youtube"]["skip"] == ["hls", "dash"]
    assert "skip" not in seen["full_opts"]["extractor_args"]["youtube"]
    assert seen["needs_full"] is stream_preview._needs_manifests
    assert seen["cache_key"] == URL


def test_another_site_is_looked_up_once_in_full(monkeypatch):
    seen: dict = {}

    def gated(url, opts, **kw):
        seen.update(opts=opts, **kw)
        return _video_info()

    monkeypatch.setattr(stream_preview, "extract_info_gated", gated)
    stream_preview._extract_preview_info("https://vimeo.com/123456")
    assert "skip" not in seen["opts"]["extractor_args"]["youtube"]
    assert seen["full_opts"] is None and seen["needs_full"] is None


def test_a_video_known_to_be_live_is_looked_up_in_full_at_once(monkeypatch, tmp_dirs):
    """The first lookup learns it is live; later ones (a refresh of its
    addresses) skip the try that a live video cannot answer."""
    seen: list[dict] = []

    def gated(url, opts, **kw):
        seen.append({"opts": opts, **kw})
        return _video_info(is_live=True, live_status="is_live")

    monkeypatch.setattr(stream_preview, "extract_info_gated", gated)
    stream_preview._extract_preview_info(URL)
    stream_preview._extract_preview_info(URL, force=True)
    assert seen[0]["full_opts"] is not None
    assert seen[1]["full_opts"] is None
    assert "skip" not in seen[1]["opts"]["extractor_args"]["youtube"]


@pytest.mark.parametrize(
    ("info", "needed"),
    [
        (_video_info(), False),
        (_video_info(live_status="was_live"), False),
        (_video_info(is_live=True), True),
        (_video_info(live_status="post_live"), True),
        (_video_info(formats=[]), True),
        # Only a muxed file: the taller qualities must be in the manifests.
        (_video_info(formats=[dict(_MUXED)]), True),
        (_video_info(formats=[dict(_VIDEO)]), True),
        (
            _video_info(
                formats=[{"url": "https://x/a.m3u8", "protocol": "m3u8_native"}]
            ),
            True,
        ),
    ],
)
def test_only_a_video_without_its_stream_formats_needs_the_manifests(info, needed):
    assert stream_preview._needs_manifests(info) is needed


@pytest.fixture
def gate(monkeypatch):
    """A clean extract gate with yt-dlp stubbed; yields the list of extracts."""
    ytdlp_common._extract_held = False
    ytdlp_common._extract_waiters.clear()
    monkeypatch.setattr(ytdlp_common, "_info_cache", {})
    monkeypatch.setattr(ytdlp_common, "ensure_plugins_loaded", lambda: None)
    monkeypatch.setattr(ytdlp_common, "_last_extract_at", 0.0)
    monkeypatch.setattr(ytdlp_common, "_last_interactive_at", 0.0)
    monkeypatch.setattr(ytdlp_common, "_gate_extract_key", None)
    monkeypatch.setattr(
        ytdlp_common, "_interactive_lane", threading.BoundedSemaphore(1)
    )
    calls: list[dict] = []
    yield calls
    ytdlp_common._extract_held = False
    ytdlp_common._extract_holder = None
    ytdlp_common._extract_waiters.clear()


def test_a_light_lookup_that_falls_short_is_made_again_in_full(gate, monkeypatch):
    light, full = {"light": True}, {"light": False}

    def extract(url, opts):
        gate.append(opts)
        return {"id": "x", "live": opts["light"]}

    monkeypatch.setattr(ytdlp_common, "_ytdlp_extract", extract)
    info = ytdlp_common.extract_info_gated(
        URL, light, full_opts=full, needs_full=lambda i: i["live"]
    )
    assert info["live"] is False
    assert [opts["light"] for opts in gate] == [True, False]
    # Only the full answer was ever cached.
    assert ytdlp_common.cached_info(URL) == {"id": "x", "live": False}


@pytest.mark.parametrize(
    "message",
    [
        "ERROR: [youtube] abcdefghijk: No video formats found!",
        "ERROR: [youtube] abcdefghijk: Requested format is not available.",
    ],
)
def test_a_light_lookup_with_no_formats_is_made_again_in_full(
    gate, monkeypatch, message
):
    """What yt-dlp really does for a live broadcast read without its manifests:
    it raises instead of returning, so the error asks for the full lookup."""
    light, full = {"light": True}, {"light": False}

    def extract(url, opts):
        gate.append(opts)
        if opts["light"]:
            raise RuntimeError(message)
        return {"id": "x", "is_live": True}

    monkeypatch.setattr(ytdlp_common, "_ytdlp_extract", extract)
    info = ytdlp_common.extract_info_gated(
        URL, light, full_opts=full, needs_full=lambda i: False
    )
    assert info == {"id": "x", "is_live": True}
    assert [opts["light"] for opts in gate] == [True, False]


def test_another_error_from_a_light_lookup_is_not_retried_in_full(gate, monkeypatch):
    def extract(url, opts):
        gate.append(opts)
        raise RuntimeError("ERROR: [youtube] abcdefghijk: Video unavailable")

    monkeypatch.setattr(ytdlp_common, "_ytdlp_extract", extract)
    with pytest.raises(RuntimeError, match="unavailable"):
        ytdlp_common.extract_info_gated(
            URL, {"light": True}, full_opts={"light": False}, needs_full=bool
        )
    assert len(gate) == 1


def test_a_light_lookup_that_is_enough_is_the_only_one(gate, monkeypatch):
    monkeypatch.setattr(
        ytdlp_common, "_ytdlp_extract", lambda url, opts: gate.append(opts) or {}
    )
    ytdlp_common.extract_info_gated(
        URL, {"a": 1}, full_opts={"a": 2}, needs_full=lambda i: False
    )
    assert gate == [{"a": 1}]


def test_a_gated_stub_is_not_looked_up_a_second_time(gate, monkeypatch):
    """A members-only stub is for the cookie retry, not for a full anonymous one."""
    stub = {"id": "x", "availability": "subscriber_only", "formats": []}
    monkeypatch.setattr(
        ytdlp_common, "_ytdlp_extract", lambda url, opts: gate.append(opts) or stub
    )
    ytdlp_common.extract_info_gated(
        URL, {"a": 1}, full_opts={"a": 2}, needs_full=lambda i: True
    )
    assert gate == [{"a": 1}]


def _hold_gate(key: str) -> None:
    """Hold the gate as a background extract of ``key`` would."""
    ytdlp_common._acquire_extract_gate(
        ytdlp_common.EXTRACT_PRIORITY_BACKGROUND, url=key
    )
    ytdlp_common._gate_extract_key = key


def _let_go_of_gate() -> None:
    ytdlp_common._gate_extract_key = None
    ytdlp_common._release_extract_gate()


def test_a_video_being_opened_does_not_wait_for_a_background_lookup(gate, monkeypatch):
    monkeypatch.setattr(ytdlp_common, "_ytdlp_extract", lambda url, opts: {"id": "x"})
    _hold_gate("https://www.youtube.com/watch?v=someoneelse")
    done = threading.Event()

    def open_video() -> None:
        ytdlp_common.extract_info_gated(
            URL, {}, priority=ytdlp_common.EXTRACT_PRIORITY_INTERACTIVE
        )
        done.set()

    thread = threading.Thread(target=open_video)
    thread.start()
    try:
        assert done.wait(5), "the interactive extract waited for the gate"
    finally:
        _let_go_of_gate()
        thread.join(timeout=5)
    # The gate itself was never taken by it.
    assert ytdlp_common._extract_held is False


def test_a_video_being_opened_waits_for_its_own_warm_up(gate, monkeypatch):
    """The gate's holder is already making this extract: its answer is reused."""
    monkeypatch.setattr(
        ytdlp_common, "_ytdlp_extract", lambda url, opts: gate.append(url) or {}
    )
    _hold_gate(URL)
    done = threading.Event()

    def open_video() -> None:
        ytdlp_common.extract_info_gated(
            URL, {}, priority=ytdlp_common.EXTRACT_PRIORITY_INTERACTIVE
        )
        done.set()

    thread = threading.Thread(target=open_video)
    thread.start()
    try:
        assert not done.wait(0.3), "it should wait for the warm-up under way"
        ytdlp_common._cache_put(URL, {"id": "warmed"})
    finally:
        _let_go_of_gate()
        thread.join(timeout=5)
    assert done.is_set()
    assert gate == []  # answered from the warm-up's cache entry


def test_videos_opened_one_after_another_keep_their_distance(gate, monkeypatch):
    monkeypatch.setattr(ytdlp_common, "_ytdlp_extract", lambda url, opts: {"id": "x"})
    slept: list[float] = []
    monkeypatch.setattr(ytdlp_common.time, "sleep", slept.append)
    interactive = ytdlp_common.EXTRACT_PRIORITY_INTERACTIVE
    # A background extract just ended: the first open does not wait it out.
    monkeypatch.setattr(ytdlp_common, "_last_extract_at", time.time())
    ytdlp_common.extract_info_gated(URL, {}, cache_key="a", priority=interactive)
    assert slept == []
    ytdlp_common.extract_info_gated(URL, {}, cache_key="b", priority=interactive)
    assert len(slept) == 1
    assert 0 < slept[0] <= ytdlp_common._EXTRACT_MIN_INTERVAL_SEC


@pytest.mark.parametrize(
    ("key", "info", "ttl"),
    [
        (URL, _video_info(), ytdlp_common._INFO_CACHE_VIDEO_TTL_SEC),
        (
            URL,
            _video_info(live_status="was_live"),
            ytdlp_common._INFO_CACHE_VIDEO_TTL_SEC,
        ),
        (URL, _video_info(is_live=True), ytdlp_common._INFO_CACHE_TTL_SEC),
        (URL, _video_info(live_status="post_live"), ytdlp_common._INFO_CACHE_TTL_SEC),
        (URL, _video_info(formats=[]), ytdlp_common._INFO_CACHE_TTL_SEC),
        (URL, {"_type": "playlist", "entries": []}, ytdlp_common._INFO_CACHE_TTL_SEC),
        # A worker's own entry, which no click reads again.
        (f"catalog-desc:{URL}", _video_info(), ytdlp_common._INFO_CACHE_TTL_SEC),
    ],
)
def test_only_a_finished_videos_lookup_is_kept_for_long(key, info, ttl):
    assert ytdlp_common._info_ttl(key, info) == ttl


def test_a_short_lived_answer_is_not_dropped_as_it_is_stored(gate):
    """With the cache full of long-lived videos, a live or list answer used to
    be the soonest to expire, and so the one evicted: itself."""
    for n in range(ytdlp_common._INFO_CACHE_MAX):
        ytdlp_common._cache_put(
            f"https://www.youtube.com/watch?v=v{n:010d}", _video_info()
        )
    live_key = "https://www.youtube.com/watch?v=livelivelive"
    ytdlp_common._cache_put(live_key, _video_info(is_live=True))
    ytdlp_common._cache_put("yt-video-search:v2:cats:20", {"entries": []})
    assert ytdlp_common.cached_info(live_key) is not None
    assert ytdlp_common.cached_info("yt-video-search:v2:cats:20") is not None
    assert len(ytdlp_common._info_cache) == ytdlp_common._INFO_CACHE_MAX
    # The longest-held entries made room.
    assert (
        ytdlp_common.cached_info("https://www.youtube.com/watch?v=v0000000000") is None
    )


# --- what is remembered between opens ----------------------------------------


def test_a_finished_videos_details_are_read_once(monkeypatch, tmp_dirs):
    lookups: list[str] = []

    def info(url, **_kw):
        lookups.append(url)
        return _video_info()

    monkeypatch.setattr(stream_preview, "_extract_preview_info", info)
    first = stream_preview.extract_stream_preview_meta(URL)
    again = stream_preview.extract_stream_preview_meta(URL)
    assert lookups == [URL]
    assert again == first and again is not first


def test_a_live_broadcasts_details_are_read_every_time(monkeypatch, tmp_dirs):
    lookups: list[str] = []

    def info(url, **_kw):
        lookups.append(url)
        return _video_info(is_live=True, live_status="is_live")

    monkeypatch.setattr(stream_preview, "_extract_preview_info", info)
    stream_preview.extract_stream_preview_meta(URL)
    stream_preview.extract_stream_preview_meta(URL)
    assert len(lookups) == 2


def test_no_manifest_is_prebuilt_without_a_cached_lookup(monkeypatch):
    started: list[object] = []
    monkeypatch.setattr(stream_preview, "cached_info", lambda key: None)
    monkeypatch.setattr(
        stream_preview.threading, "Thread", lambda **kw: started.append(kw)
    )
    stream_preview.prebuild_manifest(URL)
    assert started == []


def test_a_manifest_is_prebuilt_from_a_cached_lookup(monkeypatch):
    built = threading.Event()
    monkeypatch.setattr(stream_preview, "cached_info", lambda key: _video_info())
    monkeypatch.setattr(
        stream_preview, "resolve_preview_manifest", lambda url: built.set()
    )
    stream_preview.prebuild_manifest("https://www.youtube.com/watch?v=prebuilt001")
    assert built.wait(5)
    _join_probes()
    # Its slot is free again.
    assert stream_preview._prebuild_slots.acquire(blocking=False)
    assert stream_preview._prebuild_slots.acquire(blocking=False)
    stream_preview._prebuild_slots.release()
    stream_preview._prebuild_slots.release()


# --- the media proxy ---------------------------------------------------------


@pytest.fixture
def held_head(client, monkeypatch):
    """A session whose format kept its first 1000 bytes; the CDN must not be asked."""
    head = bytes(range(250)) * 4

    def lookup(_token, _itag, *, refresh=False):
        return {
            "direct_url": "https://cdn.example/v.mp4",
            "http_headers": {},
            "content_type": "video/mp4",
            "extracted_at": 0.0,
            "head": head,
        }

    upstream: list[str] = []

    async def send(_client, _method, url, headers, *, stream=False):
        upstream.append(headers.get("Range", ""))
        return httpx.Response(
            206, content=b"media", headers={"content-range": "bytes 0-4/5"}
        )

    monkeypatch.setattr(stream_preview, "lookup_preview_media", lookup)
    monkeypatch.setattr(preview, "_send_validated", send)
    monkeypatch.setattr(preview, "get_preview_client", lambda: None)
    return head, upstream


def _media(client, range_header: str):
    return client.get(
        "/api/preview/media",
        params={"token": "t", "itag": "299"},
        headers={"Range": range_header},
    )


def test_a_formats_first_bytes_are_served_from_memory(client, held_head):
    head, upstream = held_head
    res = _media(client, "bytes=100-299")
    assert res.status_code == 206
    assert res.content == head[100:300]
    assert res.headers["content-range"] == "bytes 100-299/*"
    assert res.headers["content-type"] == "video/mp4"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert upstream == []


@pytest.mark.parametrize("range_header", ["bytes=900-1000", "bytes=1000-", "bytes=5-"])
def test_a_range_past_the_kept_bytes_goes_to_the_cdn(client, held_head, range_header):
    _head, upstream = held_head
    res = _media(client, range_header)
    assert res.status_code == 206
    assert res.content == b"media"
    assert upstream == [range_header]


# --- prod tuning: essentials asked twice, earlier prebuild, lookup steps ------


def test_the_formats_a_player_needs_are_asked_for_twice_from_the_start(
    monkeypatch,
):
    """A slow first answer for the audio or the tallest video is the common
    case on a busy link: the second try is already under way."""
    tries: list[str] = []
    lock = threading.Lock()

    def build(fmt, info, *, kind):
        with lock:
            tries.append(fmt["format_id"])
        return _rep(fmt)

    monkeypatch.setattr(stream_preview, "_build_representation", build)
    reps, errors = stream_preview._probe_representations(_jobs(), {})
    _join_probes()
    assert len(reps) == 7 and errors == []
    assert tries.count("v1080") == 2 and tries.count("a") == 2
    assert tries.count("v720") == 1

    tries.clear()
    stream_preview._probe_representations(_jobs(), {}, wait_for_all=True)
    _join_probes()
    assert sorted(tries) == sorted(fmt["format_id"] for _, fmt in _jobs())


def test_the_manifest_build_starts_when_the_lookup_is_in(monkeypatch, tmp_dirs):
    prebuilt: list[str] = []
    monkeypatch.setattr(stream_preview, "prebuild_manifest", prebuilt.append)
    monkeypatch.setattr(
        stream_preview, "_extract_preview_info", lambda url, **_kw: _video_info()
    )
    stream_preview.extract_stream_preview_meta(URL)
    assert prebuilt == [URL]
    # Remembered details mean no new lookup, so nothing to build from.
    stream_preview.extract_stream_preview_meta(URL)
    assert prebuilt == [URL]


def test_no_manifest_build_starts_for_a_live_broadcast(monkeypatch, tmp_dirs):
    prebuilt: list[str] = []
    monkeypatch.setattr(stream_preview, "prebuild_manifest", prebuilt.append)
    monkeypatch.setattr(
        stream_preview,
        "_extract_preview_info",
        lambda url, **_kw: _video_info(is_live=True, live_status="is_live"),
    )
    stream_preview.extract_stream_preview_meta(URL)
    assert prebuilt == []


def test_a_lookups_steps_are_logged_with_their_times(monkeypatch, caplog):
    def gated(url, opts, **kw):
        opts["logger"].debug("[youtube] abcdefghijk: Downloading webpage")
        opts["logger"].debug(
            "[youtube] abcdefghijk: Downloading visionos player API JSON"
        )
        opts["logger"].debug("not a step")
        return _video_info()

    monkeypatch.setattr(stream_preview, "extract_info_gated", gated)
    with caplog.at_level("INFO", logger=stream_preview.logger.name):
        stream_preview._extract_preview_info(URL)
    line = next(r.getMessage() for r in caplog.records if "lookup steps" in r.message)
    assert "Downloading webpage" in line and "player API JSON" in line
    assert "not a step" not in line and "done +" in line


def test_a_cached_lookup_logs_no_steps(monkeypatch, caplog):
    monkeypatch.setattr(
        stream_preview, "extract_info_gated", lambda url, opts, **kw: _video_info()
    )
    with caplog.at_level("INFO", logger=stream_preview.logger.name):
        stream_preview._extract_preview_info(URL)
    assert not [r for r in caplog.records if "lookup steps" in r.message]
