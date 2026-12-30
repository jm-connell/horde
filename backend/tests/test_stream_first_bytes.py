"""A stream's first requests (init segment, index, first segment) are answered
from bytes the server asked the CDN for before the player did.

Only the edges are faked: the yt-dlp lookup and the CDN (``_send_validated``),
which serves two real MP4 layouts by byte range.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.api import preview
from app.services import stream_first_bytes, stream_preview
from app.services.limits import YtdlpSlots
from app.services.ytdlp_ranges import LISTED_KEY

URL = "https://www.youtube.com/watch?v=firstbytes1"
OTHER = "https://www.youtube.com/watch?v=firstbytes2"
PHONE = {"User-Agent": "A phone"}


def _box(kind: bytes, payload: bytes) -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + kind + payload


def _mp4(segments: list[int], *, seconds: int = 5) -> tuple[bytes, dict[str, Any]]:
    """A file of media segments of these sizes, and what YouTube lists for it."""
    init = _box(b"ftyp", b"dash" + bytes(12)) + _box(b"moov", bytes(600))
    sidx = _box(
        b"sidx",
        bytes(8)  # version, flags, reference_ID
        + (1000).to_bytes(4, "big")  # timescale
        + bytes(8)  # earliest presentation time, first offset
        + bytes(2)
        + len(segments).to_bytes(2, "big")
        + b"".join(
            size.to_bytes(4, "big") + (seconds * 1000).to_bytes(4, "big") + bytes(4)
            for size in segments
        ),
    )
    media = b"".join(bytes([65 + n]) * size for n, size in enumerate(segments))
    listed = {
        "init": f"0-{len(init) - 1}",
        "index": f"{len(init)}-{len(init) + len(sidx) - 1}",
        "duration": float(len(segments) * seconds),
    }
    return init + sidx + media, listed


VIDEO, VIDEO_LISTED = _mp4([900, 700, 800])
AUDIO, AUDIO_LISTED = _mp4([90, 70, 80])


def _segment(listed: dict[str, Any], sizes: list[int], n: int) -> str:
    start = int(listed["index"].split("-")[1]) + 1 + sum(sizes[:n])
    return f"bytes={start}-{start + sizes[n] - 1}"


class Cdn:
    def __init__(self) -> None:
        #: (format, Range) of every request that reached the CDN.
        self.asked: list[tuple[str, str]] = []
        self.status = 206

    def info(self, url: str, **_kw: Any) -> dict[str, Any]:
        video = url.rsplit("=", 1)[1]

        def fmt(itag: str, family: str, height: int) -> dict[str, Any]:
            return {
                "format_id": itag,
                "url": f"https://cdn.example/{video}/{itag}",
                "protocol": "https",
                "ext": "mp4",
                "vcodec": {"avc1": "avc1.640028", "av01": "av01.0.08M.08"}[family],
                "acodec": "none",
                "width": height * 16 // 9,
                "height": height,
                LISTED_KEY: VIDEO_LISTED,
            }

        return {
            "id": video,
            "title": "A video",
            "duration": 15.0,
            "live_status": "not_live",
            "formats": [
                fmt("137", "avc1", 1080),
                fmt("136", "avc1", 720),
                fmt("399", "av01", 1080),
                {
                    "format_id": "140",
                    "url": f"https://cdn.example/{video}/140",
                    "protocol": "https",
                    "ext": "m4a",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    LISTED_KEY: AUDIO_LISTED,
                },
            ],
        }

    async def send(self, _client, _method, url, headers, *, stream=False):
        itag = url.rsplit("/", 1)[1]
        self.asked.append((itag, headers["Range"]))
        if self.status != 206:
            return httpx.Response(self.status, content=b"")
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", headers["Range"])
        assert match is not None
        start, end = int(match[1]), int(match[2])
        body = (AUDIO if itag == "140" else VIDEO)[start : end + 1]
        return httpx.Response(
            206,
            content=body,
            headers={
                "content-type": "video/mp4",
                "content-range": f"bytes {start}-{end}/9999",
            },
        )


@pytest.fixture
def cdn(client, monkeypatch) -> Cdn:
    fake = Cdn()
    infos: dict[str, dict[str, Any]] = {}

    def lookup(url: str, **kw: Any) -> dict[str, Any]:
        infos[url] = fake.info(url, **kw)
        return infos[url]

    monkeypatch.setattr(stream_preview, "_extract_preview_info", lookup)
    monkeypatch.setattr(stream_preview, "cached_info", infos.get)
    monkeypatch.setattr(stream_preview, "_preview_manifest_by_url", {})
    monkeypatch.setattr(stream_preview, "_preview_manifest_by_token", {})
    monkeypatch.setattr(preview, "_require_video_url", lambda url: url)
    monkeypatch.setattr(preview, "_send_validated", fake.send)
    monkeypatch.setattr(preview, "get_preview_client", lambda: None)
    return fake


def _settle() -> None:
    """Wait until every early request is over (they run apart from requests)."""
    first = preview._first_bytes()

    def busy() -> bool:
        parts = [p for f in first._files.values() for p in (f.task, f.head, f.segment)]
        tasks = [getattr(p, "_task", p) for p in parts if p is not None]
        return bool(first._tasks) or not all(t.done() for t in tasks)

    _wait_for(lambda: not busy())


def _wait_for(true: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not true():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def _open(
    client, url: str = URL, *, background: bool = False, settle: bool = True, **kw: Any
) -> None:
    res = client.get(
        "/api/preview/meta", params={"url": url, "background": background}, **kw
    )
    assert res.status_code == 200, res.text
    if settle:
        _settle()


def _token(client, url: str = URL, **kw: Any) -> str:
    mpd = client.get("/api/preview/manifest", params={"url": url}, **kw).text
    found = re.search(r"token=([\w-]+)", mpd)
    assert found is not None
    _settle()
    return found[1]


def _media(client, token: str, itag: str, range_header: str, **kw: Any) -> bytes:
    headers = {"Range": range_header, **kw.pop("headers", {})}
    res = client.get(
        "/api/preview/media", params={"token": token, "itag": itag}, headers=headers
    )
    assert res.status_code == 206, res.text
    return res.content


def _play(client, url: str, itag: str, **kw: Any) -> None:
    """What a player does first: the file's index and init segment."""
    token = _token(client, url, **kw)
    _media(client, token, itag, f"bytes={VIDEO_LISTED['index']}", **kw)
    _media(client, token, itag, f"bytes={VIDEO_LISTED['init']}", **kw)


def test_the_audio_a_player_asks_for_first_is_already_there(client, cdn):
    _open(client)
    before = list(cdn.asked)
    token = _token(client)
    first = _segment(AUDIO_LISTED, [90, 70, 80], 0)
    init_end = int(AUDIO_LISTED["init"].split("-")[1])
    assert (
        _media(client, token, "140", f"bytes={AUDIO_LISTED['init']}")
        == (AUDIO[: init_end + 1])
    )
    assert _media(client, token, "140", first) == b"A" * 90
    # The CDN was asked once for each part, before the player was.
    assert cdn.asked == before
    assert [r for itag, r in cdn.asked if itag == "140"] == [
        f"bytes=0-{AUDIO_LISTED['index'].split('-')[1]}",
        first,
    ]


def test_the_video_a_device_started_on_last_time_is_already_there(client, cdn):
    _open(client, OTHER)
    _play(client, OTHER, "136")
    cdn.asked.clear()

    _open(client)
    first = _segment(VIDEO_LISTED, [900, 700, 800], 0)
    assert ("136", first) in cdn.asked
    # Nothing is asked for in the qualities it is not expected to play.
    assert {itag for itag, _ in cdn.asked} == {"136", "140"}
    before = list(cdn.asked)
    token = _token(client)
    assert _media(client, token, "136", first) == b"A" * 900
    assert cdn.asked == before


def test_each_kind_of_device_has_its_own_starting_quality(client, cdn):
    _open(client, OTHER)
    _play(client, OTHER, "399")
    _open(client, OTHER, headers=PHONE)
    cdn.asked.clear()
    # Not AV1, which only the first device was seen to play.
    _open(client, headers=PHONE)
    assert {itag for itag, _ in cdn.asked} == {"137", "140"}
    cdn.asked.clear()
    _open(client, "https://www.youtube.com/watch?v=firstbytes3")
    assert {itag for itag, _ in cdn.asked} == {"399", "140"}


def test_a_later_quality_switch_is_not_where_the_next_stream_starts(client, cdn):
    _open(client, OTHER)
    token = _token(client, OTHER)
    _media(client, token, "136", f"bytes={VIDEO_LISTED['init']}")
    _media(client, token, "137", f"bytes={VIDEO_LISTED['init']}")
    cdn.asked.clear()
    _open(client)
    assert {itag for itag, _ in cdn.asked} == {"136", "140"}


def test_a_hover_fetches_no_media(client, cdn):
    """A warm-up is for a video nobody has opened: its index at most."""
    _open(client, background=True)
    _token(client)
    assert sorted(cdn.asked) == [
        ("137", f"bytes=0-{VIDEO_LISTED['index'].split('-')[1]}"),
        ("140", f"bytes=0-{AUDIO_LISTED['index'].split('-')[1]}"),
    ]


def test_a_stream_resumes_from_the_segment_that_is_there(client, cdn, monkeypatch):
    monkeypatch.setattr(
        preview.stream_history, "stream_resume_position", lambda *_a: 6.0
    )
    _open(client)
    second = _segment(AUDIO_LISTED, [90, 70, 80], 1)
    assert ("140", second) in cdn.asked
    before = list(cdn.asked)
    assert _media(client, _token(client), "140", second) == b"B" * 70
    assert cdn.asked == before


def test_another_part_of_the_file_goes_to_the_cdn(client, cdn):
    _open(client)
    token = _token(client)
    third = _segment(AUDIO_LISTED, [90, 70, 80], 2)
    assert _media(client, token, "140", third) == b"C" * 80
    assert cdn.asked[-1] == ("140", third)


def test_a_segment_is_kept_for_its_one_request(client, cdn):
    _open(client)
    token = _token(client)
    first = _segment(AUDIO_LISTED, [90, 70, 80], 0)
    _media(client, token, "140", first)
    asked = len(cdn.asked)
    assert _media(client, token, "140", first) == b"A" * 90
    assert len(cdn.asked) == asked + 1


def test_a_cdn_that_refuses_the_early_request_changes_nothing(client, cdn):
    cdn.status = 500
    _open(client)
    token = _token(client)
    cdn.status = 206
    first = _segment(AUDIO_LISTED, [90, 70, 80], 0)
    assert _media(client, token, "140", first) == b"A" * 90
    init = f"bytes={AUDIO_LISTED['init']}"
    assert len(_media(client, token, "140", init)) == int(init.split("-")[1]) + 1
    assert cdn.asked[-2:] == [("140", first), ("140", init)]


def test_an_answer_that_is_not_the_part_asked_for_is_not_used(client, cdn, monkeypatch):
    async def whole_file(_client, _method, url, headers, *, stream=False):
        cdn.asked.append((url.rsplit("/", 1)[1], headers["Range"]))
        return httpx.Response(200, content=AUDIO)

    monkeypatch.setattr(preview, "_send_validated", whole_file)
    _open(client)
    token = _token(client)
    monkeypatch.setattr(preview, "_send_validated", cdn.send)
    first = _segment(AUDIO_LISTED, [90, 70, 80], 0)
    assert _media(client, token, "140", first) == b"A" * 90


# --- while it is still on its way --------------------------------------------

REP: dict[str, Any] = {
    "itag": "140",
    "kind": "audio",
    "mime_type": "audio/mp4",
    "direct_url": "https://cdn.example/x/140",
    "http_headers": {},
    "index_range": AUDIO_LISTED["index"],
}


def _session() -> dict[str, Any]:
    return {"token": "t", "formats": {"140": dict(REP)}}


def _first_segment() -> tuple[int, int]:
    start, end = _segment(AUDIO_LISTED, [90, 70, 80], 0)[6:].split("-")
    return int(start), int(end)


def _run(scenario) -> None:
    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_a_segment_is_passed_on_as_it_comes_in():
    """The player reads the first half while the CDN is still sending."""
    second_half = asyncio.Event()

    async def get(_url, _headers, start, end):
        body = AUDIO[start : end + 1]
        yield body[:40]
        if start > 0:
            await second_half.wait()
        yield body[40:]

    async def scenario():
        first = stream_first_bytes.FirstBytes()
        first.start(_session(), "", get, position=0.0)
        await asyncio.sleep(0.01)
        reading = await first.segment("t", "140", *_first_segment())
        assert reading is not None
        assert await anext(reading) == b"A" * 40
        second_half.set()
        assert b"".join([chunk async for chunk in reading]) == b"A" * 50
        first.close()

    _run(scenario)


def test_a_player_that_stops_reading_ends_the_early_request():
    ended = asyncio.Event()

    async def get(_url, _headers, start, end):
        try:
            yield AUDIO[start : end + 1][: 40 if start else None]
            if start > 0:
                await asyncio.Event().wait()
        finally:
            if start > 0:
                ended.set()

    async def scenario():
        first = stream_first_bytes.FirstBytes()
        first.start(_session(), "", get, position=0.0)
        await asyncio.sleep(0.01)
        reading = await first.segment("t", "140", *_first_segment())
        assert reading is not None
        await anext(reading)
        await reading.aclose()
        await ended.wait()

    _run(scenario)


@pytest.mark.parametrize("part", ["head", "segment"])
def test_a_stalled_early_request_is_given_up_once(monkeypatch, part):
    """The player waits for it a moment, not again for the next request, and the
    stalled one is ended rather than left competing with the player's own."""
    monkeypatch.setattr(stream_first_bytes, "WAIT_SEC", 0.05)
    ended = asyncio.Event()

    async def get(_url, _headers, start, end):
        try:
            if part == "head" or start > 0:
                await asyncio.Event().wait()
            yield AUDIO[start : end + 1]
        finally:
            if part == "head" or start > 0:
                ended.set()

    async def scenario():
        first = stream_first_bytes.FirstBytes()
        first.start(_session(), "", get, position=0.0)
        await asyncio.sleep(0.01)
        ask = first.head if part == "head" else first.segment
        span = (0, 100) if part == "head" else _first_segment()
        assert await ask("t", "140", *span) is None
        await ended.wait()
        # Forgotten: the next request does not wait for it again.
        assert not first._files
        assert await ask("t", "140", *span) is None

    _run(scenario)


def test_a_segment_that_breaks_off_is_an_error_not_a_short_answer():
    async def get(_url, _headers, start, end):
        yield AUDIO[start : end + 1][: 40 if start else None]
        if start > 0:
            await asyncio.sleep(0.02)
            raise ValueError("the CDN hung up")

    async def scenario():
        first = stream_first_bytes.FirstBytes()
        first.start(_session(), "", get, position=0.0)
        await asyncio.sleep(0.01)
        reading = await first.segment("t", "140", *_first_segment())
        assert reading is not None
        with pytest.raises(RuntimeError, match="early"):
            async for _ in reading:
                pass
        first.close()

    _run(scenario)


def test_what_was_fetched_is_forgotten_after_a_while(monkeypatch):
    monkeypatch.setattr(stream_first_bytes, "KEEP_SEC", 0.5)

    async def get(_url, _headers, start, end):
        yield AUDIO[start : end + 1]

    async def scenario():
        first = stream_first_bytes.FirstBytes()
        first.start(_session(), "", get, position=0.0)
        assert first._files
        while first._files:  # ``_run`` gives up on it after 10 s
            await asyncio.sleep(0.02)

    _run(scenario)


def test_an_opened_video_holds_no_lookup_slot_while_the_cdn_answers(
    client, cdn, app, monkeypatch
):
    """The slots are few, and the player's own media requests need them."""
    release = asyncio.Event()

    async def held(_client, _method, url, headers, *, stream=False):
        await release.wait()
        return await cdn.send(_client, _method, url, headers, stream=stream)

    monkeypatch.setattr(preview, "_send_validated", held)
    monkeypatch.setattr(app.state, "ytdlp_slots", YtdlpSlots(1, wait_sec=0.2))
    _open(client, settle=False)
    _wait_for(lambda: bool(preview._first_bytes()._files))
    _open(client, OTHER, settle=False)  # a 429 if the first still had the slot
    client.portal.call(release.set)
    _settle()


# --- what a probe kept -------------------------------------------------------


def test_an_index_that_is_only_partly_here_is_asked_for(client, cdn):
    """A long VP9 file's index can run past the probe's window: the part that
    is held must not be sent as if it were all of it."""
    session = _token_session(client)
    rep = stream_preview._preview_manifest_by_token[session]["formats"]["137"]
    cut = int(VIDEO_LISTED["init"].split("-")[1]) + 1
    rep["head"] = VIDEO[:cut]
    preview._first_bytes()._files.clear()
    index = VIDEO_LISTED["index"]
    start, end = (int(n) for n in index.split("-"))
    assert _media(client, session, "137", f"bytes={index}") == VIDEO[start : end + 1]
    assert _token(client) == session
    assert _media(client, session, "137", f"bytes={index}") == VIDEO[start : end + 1]


def _token_session(client) -> str:
    _open(client)
    return _token(client)


def test_a_refreshed_session_does_not_say_where_the_next_one_starts(
    client, cdn, monkeypatch
):
    """Its player is in the middle of a video, at whatever quality it reached."""
    token = _token_session(client)
    _media(client, token, "136", f"bytes={VIDEO_LISTED['init']}")
    monkeypatch.setattr(
        stream_preview,
        "_probe_mp4_ranges",
        lambda *_a, **_k: ("0-1", "2-3", {**_SIDX, "head": b"head"}),
    )
    stream_preview.resolve_preview_manifest(URL, force=True)
    assert stream_preview.lookup_preview_media(token, "137")["started_on"] is None


_SIDX = {
    "timescale": 1,
    "earliest_presentation_time": 0,
    "duration_sec": 15.0,
    "boundaries": [],
}


# --- the connections it uses -------------------------------------------------


async def _serve_ranges(reader, writer) -> None:
    """A CDN on a real socket: any range, 20 KB at a time."""
    try:
        while True:
            request = (await reader.readuntil(b"\r\n\r\n")).decode()
            start, end = (
                int(n) for n in re.search(r"bytes=(\d+)-(\d+)", request).groups()
            )
            size = end - start + 1
            writer.write(
                f"HTTP/1.1 206 Partial Content\r\nContent-Length: {size}\r\n"
                f"Content-Range: bytes {start}-{end}/9999999\r\n\r\n".encode()
            )
            for sent in range(0, size, 20_000):
                writer.write(b"x" * min(20_000, size - sent))
                await writer.drain()
                await asyncio.sleep(0.001)
    except asyncio.IncompleteReadError, ConnectionError:
        pass
    finally:
        writer.close()


async def _read_all(early) -> None:
    assert sum([len(chunk) async for chunk in early.read()]) == early.size


async def _leave_midway(early) -> None:
    reading = early.read()
    await anext(reading)
    await reading.aclose()


async def _cancel_again_and_again(early) -> None:
    await early.begun()
    for _ in range(4):
        early.cancel()
        await asyncio.sleep(0)


async def _cancel_at_once(early) -> None:
    early.cancel()
    assert await early.whole() is None  # and nobody waits for it for ever


async def _cancel_as_it_ends(early) -> None:
    await early.whole()
    early.cancel()


@pytest.mark.parametrize(
    "use",
    [
        _read_all,
        _leave_midway,
        _cancel_again_and_again,
        _cancel_at_once,
        _cancel_as_it_ends,
    ],
)
def test_every_early_request_gives_its_connection_back(monkeypatch, use):
    """The media proxy has a few connections for everybody: one kept per start
    leaves none after a while, and then no stream plays until a restart."""

    async def scenario():
        server = await asyncio.start_server(_serve_ranges, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        limits = httpx.Limits(max_connections=2, max_keepalive_connections=2)
        # A lost connection is one waited for in vain; to open one takes a busy
        # Windows machine more than a second.
        timeout = httpx.Timeout(20.0, pool=1.0)
        async with httpx.AsyncClient(limits=limits, timeout=timeout) as pool:

            async def send(_client, method, url, headers, *, stream):
                request = pool.build_request(method, url, headers=headers)
                return await pool.send(request, stream=stream)

            monkeypatch.setattr(preview, "_send_validated", send)
            monkeypatch.setattr(preview, "get_preview_client", lambda: None)
            rep = {"direct_url": f"http://127.0.0.1:{port}/", "http_headers": {}}
            for _ in range(5):
                await use(stream_first_bytes._Early(rep, preview._get_range, 0, 99_999))
            await asyncio.sleep(0.05)
            # Both connections still serve (a lost one would time out here).
            for _ in range(2):
                await asyncio.gather(
                    *(
                        send(
                            None,
                            "GET",
                            rep["direct_url"],
                            {"Range": "bytes=0-9"},
                            stream=False,
                        )
                        for _ in range(2)
                    )
                )
        server.close()

    _run(scenario)
