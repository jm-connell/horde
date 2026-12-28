"""The first bytes of a stream, asked for before its player asks.

A player starts a stream with the index and init segment of the audio and of
one video quality, then the first segment of each: requests that wait for one
another, every one a round trip to the CDN. The server knows they are coming as
soon as the video's lookup is in, while the page has yet to hear of it, so it
asks for them then (``FirstBytes.start``) and the media proxy answers from what
comes back, also while it is still coming in (``head`` and ``segment``).

It can only help: whatever is missing, stalled, refused or not what the player
turns out to want goes to the CDN as any other media request does.

Everything here runs on the event loop, so nothing needs a lock.
"""

from __future__ import annotations

import asyncio
import logging
from bisect import bisect_right
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Coroutine
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any

import anyio

from . import stream_preview

logger = logging.getLogger(__name__)

#: Reads bytes ``start`` to ``end`` (inclusive) of a URL, as they come in;
#: raises unless it gets exactly those.
Get = Callable[[str, dict[str, str], int, int], AsyncGenerator[bytes]]

#: How long what was fetched is kept for a player that has not asked for it.
KEEP_SEC = 30.0
#: The longest a player's request waits for a file's index, or for the first
#: bytes of a segment. The CDN now and then stalls one answer for seconds, and
#: a second request usually overtakes it: the player's own.
WAIT_SEC = 1.0
#: A first segment larger than this is left to the player: a wrong guess at
#: the quality would cost too much.
MAX_SEGMENT_BYTES = 4 * 1024 * 1024
#: The quality expected of a device that has not played a stream yet: every
#: browser plays H.264, and starts at 1080p unless its line is slow.
DEFAULT_START = ("avc1", 1080)
#: Kinds of device remembered (by User-Agent).
MAX_DEVICES = 64


class _Early:
    """Part of a file, on its way from the CDN or here."""

    def __init__(self, rep: dict[str, Any], get: Get, start: int, end: int) -> None:
        self.span = (start, end)
        self.size = end - start + 1
        self._data = bytearray()
        self._over = False
        self._changed = asyncio.Event()
        self._scope = anyio.CancelScope()
        self._task = asyncio.create_task(self._load(rep, get))

    async def _load(self, rep: dict[str, Any], get: Get) -> None:
        try:
            with self._scope:
                chunks = get(rep["direct_url"], rep["http_headers"], *self.span)
                async with aclosing(chunks):
                    async for chunk in chunks:
                        self._data += chunk
                        self._changed.set()
        except Exception:
            logger.debug("early request for a stream's bytes failed", exc_info=True)
        finally:
            self._over = True
            self._changed.set()

    async def _until(self, length: int) -> bool:
        """Wait for ``length`` bytes; False when the request ended before."""
        while len(self._data) < length:
            if self._over:
                return False
            self._changed.clear()
            await self._changed.wait()
        return True

    async def begun(self) -> bool:
        return await self._until(1)

    async def whole(self) -> bytes | None:
        return bytes(self._data) if await self._until(self.size) else None

    async def read(self) -> AsyncIterator[bytes]:
        """The bytes, each as soon as it is here. Whoever stops reading (a player
        that changed quality) ends the request too."""
        sent = 0
        try:
            while sent < self.size:
                if not await self._until(sent + 1):
                    raise RuntimeError("The CDN ended a stream's segment early")
                chunk = bytes(self._data[sent:])
                sent += len(chunk)
                yield chunk
        finally:
            self.cancel()

    def cancel(self) -> None:
        """End the request, if it has not ended by itself.

        Through its scope, never ``Task.cancel``: a request that is over still
        gives its connection back to the proxy's pool, and httpcore protects
        that step from the one but not from the other. A connection lost there
        is lost until the server restarts, and there are few.
        """
        self._scope.cancel()


@dataclass
class _File:
    """What was asked for of one format of a session."""

    video: bool
    head: _Early | None = None
    segment: _Early | None = None
    task: asyncio.Task[None] | None = None

    def cancel(self) -> None:
        for part in (self.task, self.head, self.segment):
            if part is not None:
                part.cancel()


class FirstBytes:
    def __init__(self) -> None:
        self._files: dict[tuple[str, str], _File] = {}
        #: The (codec family, height) each kind of device last started on.
        self._starts: dict[str, tuple[str, int]] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def spawn(self, work: Coroutine[Any, Any, None]) -> None:
        """Run ``work`` apart from the request that asked for it."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def close(self) -> None:
        """Stop everything under way (the server shuts down)."""
        for task in list(self._tasks):
            task.cancel()
        for key in list(self._files):
            self._drop(key)

    def started(
        self, device: str, token: str, itag: str, quality: tuple[str, int]
    ) -> None:
        """``device`` starts a session on the video format ``itag``: its next one
        most likely starts at this ``quality`` too. Another format fetched on a
        wrong guess is not needed any more."""
        self._starts.pop(device, None)
        self._starts[device] = quality
        if len(self._starts) > MAX_DEVICES:
            del self._starts[next(iter(self._starts))]
        for key, file in list(self._files.items()):
            if key[0] == token and key[1] != itag and file.video:
                self._drop(key)

    def start(
        self,
        session: dict[str, Any],
        device: str,
        get: Get,
        *,
        position: float | None = None,
    ) -> None:
        """Ask for what ``device`` will want first of a manifest session.

        The index and init segment, and with ``position`` (where playback will
        begin, in seconds) the segment there: that one only for a video somebody
        has opened. Either way the proxy is left with a warm connection to the
        CDN for each file.
        """
        for rep in self._expected(session, device):
            key = (str(session["token"]), str(rep["itag"]))
            known = self._files.get(key)
            if known is not None and (position is None or known.segment is not None):
                continue
            file = _File(
                video=rep["kind"] == "video", head=known.head if known else None
            )
            file.task = asyncio.create_task(self._fetch(file, rep, get, position))
            self._files[key] = file
            asyncio.get_running_loop().call_later(KEEP_SEC, self._expire, key, file)

    async def head(self, token: str, itag: str, start: int, end: int) -> bytes | None:
        """Bytes ``start`` to ``end`` of a file whose index is on its way, None
        when they are not among those or do not come soon."""
        file = self._files.get((token, itag))
        if file is None or file.head is None or end > file.head.span[1]:
            return None
        try:
            async with asyncio.timeout(WAIT_SEC):
                head = await file.head.whole()
        except TimeoutError:
            self._drop((token, itag))
            return None
        return None if head is None else head[start : end + 1]

    async def segment(
        self, token: str, itag: str, start: int, end: int
    ) -> AsyncIterator[bytes] | None:
        """Bytes ``start`` to ``end`` when they are the segment asked for early.

        It is given out once, to the player that asked first: None after that,
        and when the CDN has not begun to send it.
        """
        file = self._files.get((token, itag))
        if file is None or file.segment is None or file.segment.span != (start, end):
            return None
        early = file.segment
        try:
            async with asyncio.timeout(WAIT_SEC):
                begun = await early.begun()
        except TimeoutError:
            self._drop((token, itag))
            return None
        if not begun or file.segment is not early:
            return None
        file.segment = None
        return early.read()

    def _drop(self, key: tuple[str, str]) -> None:
        file = self._files.pop(key, None)
        if file is not None:
            file.cancel()

    def _expire(self, key: tuple[str, str], file: _File) -> None:
        if self._files.get(key) is file:
            self._drop(key)

    def _expected(self, session: dict[str, Any], device: str) -> list[dict[str, Any]]:
        """The formats ``device`` will play: the audio and one video quality."""
        reps = list((session.get("formats") or {}).values())
        family, height = self._starts.get(device, DEFAULT_START)
        videos = [r for r in reps if r["kind"] == "video"]
        same = [r for r in videos if r["codec_family"] == family] or videos
        fits = [r for r in same if (r.get("height") or 0) <= height]
        best = max(fits, key=lambda r: r.get("height") or 0, default=None)
        return [r for r in reps if r["kind"] == "audio"] + ([best] if best else [])

    async def _fetch(
        self, file: _File, rep: dict[str, Any], get: Get, position: float | None
    ) -> None:
        index_start, index_end = (int(n) for n in rep["index_range"].split("-"))
        head: bytes | None = rep.get("head")
        # A probe keeps what its window held, which may end inside the index.
        if head is None or len(head) <= index_end:
            if index_end >= stream_preview.HEAD_MAX_BYTES:
                return
            file.head = file.head or _Early(rep, get, 0, index_end)
            head = await file.head.whole()
            if head is None:
                return
            # Kept with the session: the proxy finds it there from now on.
            rep["head"] = head
        elif position is None:
            # Nothing to fetch: one byte opens the connection for what follows.
            file.head = _Early(rep, get, 0, 0)
        if position is None or rep["mime_type"] == "video/webm":
            return  # a WebM file's index is not read here
        span = _segment_at(head, index_start, index_end, position)
        if span is not None and span[1] - span[0] < MAX_SEGMENT_BYTES:
            file.segment = _Early(rep, get, *span)


def _segment_at(
    head: bytes, index_start: int, index_end: int, position: float
) -> tuple[int, int] | None:
    """The byte range of the media segment at ``position`` seconds, read from
    the file's index; None when it is not in there."""
    try:
        sidx = stream_preview.parse_sidx(head, index_start)
    except RuntimeError, IndexError:
        logger.debug("a stream's index could not be read", exc_info=True)
        return None
    sizes: list[int] = sidx["sizes"]
    at = bisect_right(sidx["boundaries"], position) - 1
    if not 0 <= at < len(sizes) or sizes[at] <= 0:
        return None
    start = index_end + 1 + int(sidx["first_offset"]) + sum(sizes[:at])
    return start, start + sizes[at] - 1
