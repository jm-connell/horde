"""In-app YouTube stream preview (progressive proxy + adaptive DASH)."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from anyio import from_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from sqlmodel import Session
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..auth import current_user
from ..context import current, get_session
from ..errors import CodedHTTPException, extraction_error
from ..openapi_responses import (
    DASH_MANIFEST,
    RAW,
    SUBTITLES,
    VIDEO_STREAM,
)
from ..parental_guard import NOT_ALLOWED, stream_guard
from ..schemas import (
    ChannelFeedEntry,
    NextPartRead,
    StreamPreviewMeta,
    StreamRelatedPage,
)
from ..services import (
    desktop_status,
    library,
    next_part,
    parental,
    stream_preview,
    stream_related,
)
from ..services.auth.accounts import AuthUser
from ..services.discovery import history as stream_history
from ..services.discovery.other_interests import Viewer
from ..services.limits import ExtractionGate, extraction_gate, ytdlp_slot
from ..services.pagination import InvalidCursor, offset_cursor, parse_cursor
from ..services.stream_first_bytes import FirstBytes
from ..services.url_clean import _youtube_video_id, clean_url, youtube_video_id
from ..services.url_safety import (
    MAX_REDIRECTS,
    REDIRECT_STATUSES,
    check_url,
    pinned_async_transport,
    validate_public_url,
    without_credentials,
)
from ..services.ytdlp_common import (
    ERROR_KIND_NETWORK,
    ERROR_KIND_UNKNOWN,
    EXTRACT_PRIORITY_DOWNLOAD,
    EXTRACT_PRIORITY_INTERACTIVE,
    MembersOnlyError,
    classify_ytdlp_error,
    http_detail_for_error,
)

router = APIRouter(prefix="/api/preview", tags=["preview"])
logger = logging.getLogger(__name__)

_CHUNK = 512 * 1024
_CACHE_CONTROL = "private, max-age=1800, immutable"

#: Proxied media is whatever host yt-dlp pointed at, served from Horde's own
#: origin. These keep a browser from ever running it as a page or a script: no
#: sniffing, and a sandboxed document with nothing allowed if one is opened
#: directly. The security-headers middleware keeps a header a route already set.
_PROXY_SECURITY_HEADERS = {
    "Content-Security-Policy": "sandbox; default-src 'none'",
    "X-Content-Type-Options": "nosniff",
}
_MEDIA_SUBTYPE = re.compile(r"[a-z0-9][a-z0-9.+-]*")


def _audio_video_type(value: str | None) -> str | None:
    """``value``'s bare media type when it is ``audio/*`` or ``video/*``."""
    if not value:
        return None
    major, _, minor = value.split(";", 1)[0].strip().lower().partition("/")
    if major in ("audio", "video") and _MEDIA_SUBTYPE.fullmatch(minor):
        return f"{major}/{minor}"
    return None


def _media_content_type(upstream: str | None, resolved: str | None) -> str:
    """The Content-Type for proxied media: never the upstream's, unless it is media.

    The upstream's type when it is audio or video, else the type Horde resolved
    for the format, else ``application/octet-stream``. Parameters are dropped.
    """
    return (
        _audio_video_type(upstream)
        or _audio_video_type(resolved)
        or "application/octet-stream"
    )


#: A stream's caption track is fetched from YouTube once for the player and
#: the AI features alike: its caption endpoint rate-limits quickly.
_VTT_CACHE_TTL_SEC = 1800
_VTT_CACHE_MAX = 32
#: After YouTube rate-limits a stream's captions, background caption work
#: (library retries, Ask indexing) holds off this long so the viewer's next
#: try can get through.
_TIMEDTEXT_BLOCK_SEC = 120

_preview_client: httpx.AsyncClient | None = None


def _vtt_cache() -> dict[tuple[str, str], tuple[float, bytes]]:
    """Fetched caption tracks, by ``(url, lang)``: ``(fetched at, body)``.

    Only touched on the event loop, so it needs no lock.
    """
    cache: dict[tuple[str, str], tuple[float, bytes]] = current().caches.setdefault(
        "preview_vtt", {}
    )
    return cache


#: What the list under a live stream was made from is kept this long for its
#: next pages, for so many streams.
_LIVE_LIST_TTL_SEC = 30 * 60
_LIVE_LISTS_MAX = 32


def _live_lists() -> dict[str, tuple[float, dict[str, Any], list[ChannelFeedEntry]]]:
    """By a live stream's URL: ``(when, its details, its channel's other live
    streams)``. Only touched on the event loop, so it needs no lock."""
    lists: dict[str, tuple[float, dict[str, Any], list[ChannelFeedEntry]]] = (
        current().caches.setdefault("live_related", {})
    )
    return lists


async def _listed_from(
    request: Request, cleaned: str, youtube_id: str, *, next_page: bool
) -> tuple[dict[str, Any], list[ChannelFeedEntry]]:
    """What a video's related list is made from: its details, and for a live
    stream its channel's other ones. YouTube is asked about a live stream each
    time it is opened, but not for the next pages of its list."""
    lists = _live_lists()
    if next_page and (kept := lists.get(cleaned)) is not None:
        at, meta, live_now = kept
        if time.monotonic() - at < _LIVE_LIST_TTL_SEC:
            return meta, live_now
    known = await run_in_threadpool(stream_related.downloaded_meta, youtube_id)
    if known is not None:
        return known, []
    try:
        meta = await _in_ytdlp_thread(
            request, stream_preview.extract_stream_preview_meta, cleaned
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise preview_extraction_error(exc, cleaned) from exc
    if not meta.get("is_live"):
        lists.pop(cleaned, None)
        return meta, []
    channel_url = str(meta.get("channel_url") or "")
    live_now = (
        await _in_ytdlp_thread(request, stream_related.live_now_on_channel, channel_url)
        if channel_url
        else []
    )
    if len(lists) >= _LIVE_LISTS_MAX:
        del lists[min(lists, key=lambda key: lists[key][0])]
    lists[cleaned] = (time.monotonic(), meta, live_now)
    return meta, live_now


def get_preview_client() -> httpx.AsyncClient:
    if _preview_client is None:
        raise RuntimeError("Preview HTTP client is not initialized")
    return _preview_client


async def init_preview_client() -> None:
    global _preview_client
    if _preview_client is not None:
        return
    _preview_client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=20.0, write=10.0, pool=10.0),
        # Connects only to checked public addresses (and ignores HTTP(S)_PROXY).
        transport=pinned_async_transport(
            httpx.Limits(
                max_connections=32,
                max_keepalive_connections=16,
                keepalive_expiry=60.0,
            )
        ),
        follow_redirects=False,  # redirects are followed by _send_validated
    )


async def close_preview_client() -> None:
    global _preview_client
    client = _preview_client
    _preview_client = None
    _first_bytes().close()
    if client is not None:
        await client.aclose()


def _require_video_url(url: str) -> str:
    cleaned = clean_url(url, keep_playlist=False)
    if not cleaned.strip():
        raise HTTPException(status_code=400, detail="URL is required")
    # DNS lookup blocks briefly; the async routes call this through to_thread.
    validate_public_url(cleaned)
    return cleaned


async def _send_validated(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    headers: dict[str, str],
    *,
    stream: bool,
) -> httpx.Response:
    """Send a request to a URL an extractor returned, checking every hop.

    yt-dlp can return any URL for a page it was pointed at, and CDNs redirect, so
    each URL (the first and every redirect target) must pass the same public-address
    check as user-supplied URLs. The preview client connects through
    ``url_safety.PinnedNetworkBackend``, which checks the addresses it actually
    connects to, so DNS cannot answer the check and the connection differently.
    Raises UnsafeUrlError (HTTP 400) for a refused address, and httpx.ConnectError
    for a name that does not resolve: that is an upstream failure (a DNS blip on a
    CDN host), which callers answer with 502 or retry, never a connection.

    The headers (with a format's cookies) belong to the first URL's origin: once a
    redirect leaves it (scheme, host or port), Cookie and authorization headers
    are dropped, as browsers and httpx do.
    """
    first_origin: tuple[str, str, int] | None = None
    for _hop in range(MAX_REDIRECTS + 1):
        checked = await run_in_threadpool(check_url, url)
        if first_origin is None:
            first_origin = checked.origin
        elif checked.origin != first_origin:
            headers = without_credentials(headers)
        request = client.build_request(method, checked.url, headers=headers)
        if not checked.addresses:
            raise httpx.ConnectError("Could not resolve that host", request=request)
        response = await client.send(request, stream=stream)
        if response.status_code not in REDIRECT_STATUSES:
            return response
        location = response.headers.get("location")
        if stream:
            await response.aclose()
        if not location:
            raise HTTPException(
                status_code=502, detail="Upstream redirect had no target"
            )
        url = urljoin(checked.url, location)
    raise HTTPException(status_code=502, detail="Upstream redirected too many times")


async def _open_upstream(
    client: httpx.AsyncClient,
    direct_url: str,
    headers: dict[str, str],
) -> httpx.Response:
    return await _send_validated(client, "GET", direct_url, headers, stream=True)


async def _close_upstream(upstream: httpx.Response | None) -> None:
    if upstream is None:
        return
    try:
        await upstream.aclose()
    except Exception:
        logger.debug(
            "closing the upstream preview response failed",
            exc_info=True,
        )


async def _in_ytdlp_thread(request: Request, fn, *args, **kwargs):
    """Run blocking yt-dlp work off the event loop, holding a yt-dlp slot.

    The async routes below cannot simply call the extractors: they block for seconds.
    The slot (see ``services/limits.py``) keeps those worker threads to a bounded few.
    """
    async with request.app.state.ytdlp_slots.slot():
        return await run_in_threadpool(fn, *args, **kwargs)


def _reresolve_preview(
    *,
    allow_refresh: tuple[str, str] | None = None,
    stream_url: str | None = None,
    refused_at: float | None = None,
) -> dict:
    """Re-extract CDN URLs after a 401/403. Raises HTTPException on failure."""
    if allow_refresh is not None:
        token, itag = allow_refresh
        logger.warning("Refreshing preview media token=%s itag=%s", token[:8], itag)
        try:
            return stream_preview.lookup_preview_media(
                token, itag, refresh=True, refused_at=refused_at
            )
        except stream_preview.PreviewRefreshError as exc:
            logger.warning("Preview media refresh failed: %s", exc)
            raise HTTPException(
                status_code=503,
                detail=str(exc),
                headers={"Retry-After": str(exc.retry_after)},
            ) from exc
        except Exception as exc:
            logger.warning("Could not refresh preview media: %s", exc)
            raise HTTPException(
                status_code=502,
                detail=f"Could not refresh preview media: {exc}",
            ) from exc
    assert stream_url is not None  # noqa: S101 - type narrowing; unreachable otherwise
    logger.warning("Refreshing preview stream url=%s", stream_url[:80])
    try:
        return stream_preview.resolve_preview_stream(stream_url, force=True)
    except Exception as exc:
        logger.warning("Could not refresh preview stream: %s", exc)
        raise HTTPException(
            status_code=502,
            detail=f"Could not refresh preview stream: {exc}",
        ) from exc


def _media_client(direct_url: str) -> str:
    """The YouTube client a media address was issued to (its ``c`` parameter)."""
    values = parse_qs(urlparse(direct_url).query).get("c")
    return values[0] if values else "unknown"


def _log_rejected(
    status: int, resolved: dict, request: Request, allow_refresh: tuple[str, str] | None
) -> None:
    """One line saying what the upstream refused, to read an incident from."""
    extracted_at = float(resolved.get("extracted_at") or 0)
    logger.warning(
        "Upstream rejected preview media: status=%s itag=%s client=%s "
        "address_age=%s range=%s",
        status,
        allow_refresh[1] if allow_refresh else "progressive",
        _media_client(str(resolved.get("direct_url") or "")),
        f"{time.time() - extracted_at:.0f}s" if extracted_at else "unknown",
        request.headers.get("range") or "-",
    )


async def _refresh_rejected(
    request: Request,
    refused: dict,
    *,
    allow_refresh: tuple[str, str] | None = None,
    stream_url: str | None = None,
) -> dict:
    """Fresh media addresses after the upstream refused those in ``refused``.

    Only the request that runs the refresh takes a yt-dlp slot. The others
    wait for it in a worker thread: holding slots while they waited left none
    for anything else, so every other YouTube lookup answered 429.
    """
    started = time.monotonic()
    refused_at = float(refused.get("extracted_at") or 0)
    waits_for_another = allow_refresh is not None and await run_in_threadpool(
        stream_preview.media_refresh_in_flight, allow_refresh[0]
    )
    if waits_for_another:
        resolved: dict = await run_in_threadpool(
            _reresolve_preview,
            allow_refresh=allow_refresh,
            stream_url=stream_url,
            refused_at=refused_at,
        )
    else:
        resolved = await _in_ytdlp_thread(
            request,
            _reresolve_preview,
            allow_refresh=allow_refresh,
            stream_url=stream_url,
            refused_at=refused_at,
        )
    if allow_refresh and float(resolved.get("extracted_at") or 0) <= refused_at:
        logger.info("Preview media request got the refused addresses again")
        return resolved
    logger.info(
        "Preview media request got fresh addresses after %.1fs (itag=%s client=%s, %s)",
        time.monotonic() - started,
        allow_refresh[1] if allow_refresh else "progressive",
        _media_client(str(resolved.get("direct_url") or "")),
        "waited for another request's refresh"
        if waits_for_another
        else "ran the refresh",
    )
    return resolved


async def _proxy_upstream(
    request: Request,
    resolved: dict,
    *,
    allow_refresh: tuple[str, str] | None = None,
    stream_url: str | None = None,
) -> StreamingResponse:
    """Proxy a CDN media URL with Range support.

    If allow_refresh is (token, itag) and upstream returns 403, refresh once.
    Progressive /stream uses stream_url the same way.
    """
    client = get_preview_client()
    upstream_headers = dict(resolved.get("http_headers") or {})
    range_header = request.headers.get("range")
    if range_header:
        upstream_headers["Range"] = range_header

    upstream: httpx.Response | None = None
    try:
        upstream = await _open_upstream(
            client, resolved["direct_url"], upstream_headers
        )
    except httpx.HTTPError as exc:
        logger.warning("Upstream stream open failed: %s", exc)
        raise HTTPException(
            status_code=502, detail=f"Upstream stream failed: {exc}"
        ) from exc

    can_refresh = allow_refresh is not None or stream_url is not None
    # Expired / PO-token-doomed CDN URL — re-resolve once and retry.
    if upstream.status_code in (401, 403) and can_refresh:
        _log_rejected(upstream.status_code, resolved, request, allow_refresh)
        await _close_upstream(upstream)
        upstream = None
        resolved = await _refresh_rejected(
            request, resolved, allow_refresh=allow_refresh, stream_url=stream_url
        )
        upstream_headers = dict(resolved.get("http_headers") or {})
        if range_header:
            upstream_headers["Range"] = range_header
        try:
            upstream = await _open_upstream(
                client, resolved["direct_url"], upstream_headers
            )
        except httpx.HTTPError as exc:
            logger.warning("Upstream stream retry failed: %s", exc)
            raise HTTPException(
                status_code=502, detail=f"Upstream stream failed: {exc}"
            ) from exc

    assert upstream is not None  # noqa: S101 - type narrowing; the retry loop always sets it

    if upstream.status_code >= 400:
        try:
            detail = (await upstream.aread())[:200]
        except Exception:
            logger.debug("could not read the upstream error body", exc_info=True)
            detail = b""
        status = upstream.status_code
        await _close_upstream(upstream)
        logger.warning(
            "Upstream returned %s: %r (client=%s)",
            status,
            detail,
            _media_client(str(resolved.get("direct_url") or "")),
        )
        raise HTTPException(
            status_code=502,
            detail=f"Upstream returned {status}: {detail!r}",
        )

    status = upstream.status_code
    # Range requested but upstream ignored it — do not forward a full body with
    # wrong offsets (Shaka's MP4 parser would desync).
    if range_header and status == 200:
        await _close_upstream(upstream)
        logger.warning("Upstream ignored Range header; refusing full-body reply")
        raise HTTPException(
            status_code=502,
            detail="Upstream ignored Range request",
        )
    if status not in (200, 206):
        await _close_upstream(upstream)
        raise HTTPException(status_code=502, detail=f"Unexpected status {status}")

    out_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": _CACHE_CONTROL,
        "Content-Type": _media_content_type(
            upstream.headers.get("content-type"), resolved.get("content_type")
        ),
        **_PROXY_SECURITY_HEADERS,
    }
    # Content-Length is left out of the progressive stream: a mid-stream upstream
    # failure should produce a truncated connection rather than a
    # length-violating response. An adaptive player needs it for each segment:
    # changing quality, it goes on with the segment under way unless more of it
    # is left than the other quality's weighs. A failure there ends the
    # connection early either way, and the player asks again.
    length = upstream.headers.get("content-length")
    if (
        allow_refresh is not None
        and length
        and "content-encoding" not in upstream.headers
    ):
        out_headers["Content-Length"] = length
    content_range = upstream.headers.get("content-range")
    if content_range:
        out_headers["Content-Range"] = content_range

    stream_upstream = upstream

    async def iter_bytes() -> AsyncIterator[bytes]:
        try:
            async for chunk in stream_upstream.aiter_bytes(chunk_size=_CHUNK):
                if chunk:
                    yield chunk
        finally:
            await _close_upstream(stream_upstream)

    return StreamingResponse(
        iter_bytes(),
        status_code=status,
        headers=out_headers,
        media_type=out_headers["Content-Type"],
        background=BackgroundTask(_close_upstream, stream_upstream),
    )


_BYTE_RANGE = re.compile(r"bytes=(\d+)-(\d+)")


def _first_bytes() -> FirstBytes:
    found: FirstBytes = current().caches.setdefault("stream_first_bytes", FirstBytes())
    return found


def _device(request: Request) -> str:
    """What tells one kind of player from another: the qualities they start on
    differ by what they decode."""
    return request.headers.get("user-agent", "")[:300]


async def _get_range(
    url: str, headers: dict[str, str], start: int, end: int
) -> AsyncGenerator[bytes]:
    """Bytes ``start`` to ``end`` of a CDN file, as they come in; raises unless
    the CDN sends exactly those."""
    response = await _send_validated(
        get_preview_client(),
        "GET",
        url,
        {**headers, "Range": f"bytes={start}-{end}"},
        stream=True,
    )
    left = end - start + 1
    try:
        sent = response.headers.get("content-range", "")
        if response.status_code != 206 or not sent.startswith(f"bytes {start}-{end}/"):
            raise ValueError(f"Upstream answered {response.status_code} {sent!r}")
        async for chunk in response.aiter_bytes():
            left -= len(chunk)
            if left < 0:
                break
            yield chunk
    finally:
        await _close_upstream(response)
    if left != 0:
        raise ValueError("Upstream sent another part of the file")


def _spawn_first_bytes(url: str, device: str, position: float) -> None:
    first = _first_bytes()
    first.spawn(_fetch_first_bytes(first, url, device, position))


async def _fetch_first_bytes(
    first: FirstBytes, url: str, device: str, position: float
) -> None:
    """Ask the CDN for what the player of ``url``, just opened, will ask for."""
    try:
        session = await run_in_threadpool(stream_preview.manifest_without_lookup, url)
        if session is not None:
            first.start(session, device, _get_range, position=position)
    except Exception:
        # The player's own requests report what is wrong.
        logger.debug("could not fetch a stream's first bytes", exc_info=True)


async def _held_media(
    range_header: str | None, token: str, itag: str, resolved: dict
) -> Response | None:
    """The answer to a Range request for bytes the server already has or has
    asked for (a file's init segment, index and first segment), else None.

    Those are the first requests a player makes, and this way they cost it no
    round trip to the CDN. The file's full length is not known here, so the
    Content-Range says ``/*``.
    """
    match = _BYTE_RANGE.fullmatch((range_header or "").strip())
    if match is None:
        return None
    start, end = int(match.group(1)), int(match.group(2))
    if start > end:
        return None
    head = resolved.get("head")
    if isinstance(head, bytes) and end < len(head):
        content: bytes | None = head[start : end + 1]
    else:
        content = await _first_bytes().head(token, itag, start, end)
    out_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": _CACHE_CONTROL,
        "Content-Range": f"bytes {start}-{end}/*",
        **_PROXY_SECURITY_HEADERS,
    }
    media_type = _media_content_type(None, resolved.get("content_type"))
    if content is not None:
        return Response(content, 206, out_headers, media_type)
    segment = await _first_bytes().segment(token, itag, start, end)
    if segment is None:
        return None
    out_headers["Content-Length"] = str(end - start + 1)
    return StreamingResponse(segment, 206, out_headers, media_type)


async def _head_upstream(
    request: Request,
    resolved: dict,
    *,
    allow_refresh: tuple[str, str] | None = None,
) -> Response:
    """HEAD proxy for adaptive media (CORS/preflight and player probes)."""
    client = get_preview_client()
    upstream_headers = dict(resolved.get("http_headers") or {})
    range_header = request.headers.get("range")
    if range_header:
        upstream_headers["Range"] = range_header

    try:
        resp = await _send_validated(
            client, "HEAD", resolved["direct_url"], upstream_headers, stream=False
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"Upstream HEAD failed: {exc}"
        ) from exc

    if resp.status_code in (401, 403) and allow_refresh is not None:
        _log_rejected(resp.status_code, resolved, request, allow_refresh)
        resolved = await _refresh_rejected(
            request, resolved, allow_refresh=allow_refresh
        )
        upstream_headers = dict(resolved.get("http_headers") or {})
        if range_header:
            upstream_headers["Range"] = range_header
        try:
            resp = await _send_validated(
                client, "HEAD", resolved["direct_url"], upstream_headers, stream=False
            )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502, detail=f"Upstream HEAD failed: {exc}"
            ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"Upstream returned {resp.status_code}",
        )

    out_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": _CACHE_CONTROL,
        "Content-Type": _media_content_type(
            resp.headers.get("content-type"), resolved.get("content_type")
        ),
        **_PROXY_SECURITY_HEADERS,
    }
    content_length = resp.headers.get("content-length")
    if content_length:
        out_headers["Content-Length"] = content_length
    content_range = resp.headers.get("content-range")
    if content_range:
        out_headers["Content-Range"] = content_range

    return Response(
        status_code=resp.status_code if resp.status_code in (200, 206) else 200,
        headers=out_headers,
    )


def preview_extraction_error(exc: Exception, cleaned: str) -> StarletteHTTPException:
    """The HTTP error for a failed yt-dlp read of the stream ``cleaned``."""
    if isinstance(exc, MembersOnlyError):
        return extraction_error(
            400,
            http_detail_for_error(exc, prefix="Could not load preview", url=cleaned),
        )
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    kind, _ = classify_ytdlp_error(exc, url=cleaned)
    detail = http_detail_for_error(exc, prefix="Could not load preview", url=cleaned)
    if kind == ERROR_KIND_UNKNOWN:
        logger.error("stream preview meta failed for %r", cleaned, exc_info=exc)
        return extraction_error(500, detail)
    if kind == ERROR_KIND_NETWORK:
        return extraction_error(502, detail)
    return extraction_error(400, detail)


@router.get(
    "/meta", response_model=StreamPreviewMeta, dependencies=[Depends(ytdlp_slot)]
)
def preview_meta(
    request: Request,
    url: str = Query(...),
    background: bool = False,
    session: Session = Depends(get_session),
    gate: ExtractionGate = Depends(extraction_gate),
    user: AuthUser = Depends(current_user),
):
    """A stream's details for the watch page.

    ``background=true`` marks a lookup nobody is waiting on yet (a hover
    warm-up): it queues behind the videos people are opening.
    """
    cleaned = _require_video_url(url)
    # Not EXTRACT_PRIORITY_BACKGROUND: that waits behind catalog indexing.
    priority = EXTRACT_PRIORITY_DOWNLOAD if background else EXTRACT_PRIORITY_INTERACTIVE
    try:
        meta = gate.run(
            stream_preview.extract_stream_preview_meta, cleaned, priority=priority
        )
    except HTTPException:
        raise  # 429 / 504 from the gate
    except Exception as exc:
        raise preview_extraction_error(exc, cleaned) from exc
    try:
        # Parental controls: another channel's video is refused, an allowed
        # one's later requests (manifest, media, ...) pass.
        parental.check_stream_meta(
            user.allowed, user.id, youtube_video_id(cleaned) or meta.get("id"), meta
        )
    except parental.Restricted as exc:
        raise CodedHTTPException(403, NOT_ALLOWED, "channel_not_allowed") from exc
    if parental.learn_addresses(session, *meta.get("channel_urls") or ()):
        session.commit()

    library_video_id = None
    resume_sec = 0.0
    yt_id = meta.get("id")
    if not yt_id:
        yt_id = _youtube_video_id(urlparse(cleaned))
    if yt_id:
        existing = library.find_video_by_youtube_id(session, str(yt_id))
        # Not one the member may not open: the stream plays instead.
        if existing is not None and parental.video_allowed(user.allowed, existing):
            library_video_id = existing.id
        elif not meta.get("is_live"):
            resume_sec = stream_history.stream_resume_position(
                session, user.id, str(yt_id)
            )

    if not (background or meta.get("is_live") or library_video_id is not None):
        # Not a background task of this response: that would hold its yt-dlp slot
        # and database connection until the CDN has answered.
        from_thread.run_sync(_spawn_first_bytes, cleaned, _device(request), resume_sec)

    return StreamPreviewMeta(
        id=meta.get("id"),
        title=meta.get("title"),
        channel=meta.get("channel"),
        channel_url=meta.get("channel_url"),
        thumbnail_url=meta.get("thumbnail_url"),
        description=meta.get("description"),
        duration=meta.get("duration"),
        view_count=meta.get("view_count"),
        published_at=meta.get("published_at"),
        source_url=meta.get("source_url"),
        preview_height=meta.get("preview_height"),
        library_video_id=library_video_id,
        available_presets=meta.get("available_presets") or [],
        subtitles=meta.get("subtitles") or [],
        is_live=bool(meta.get("is_live")),
        was_live=bool(meta.get("was_live")),
        live_status=meta.get("live_status"),
        storyboard=meta.get("storyboard"),
        resume_sec=resume_sec,
    )


async def fetch_preview_vtt(request: Request, cleaned: str, lang: str) -> bytes:
    """The WebVTT caption track ``lang`` of the (validated) stream ``cleaned``.

    Raises ``HTTPException`` (404 no such track, 502 upstream failure).
    """
    cache = _vtt_cache()
    cached = cache.get((cleaned, lang))
    if cached is not None and time.monotonic() - cached[0] < _VTT_CACHE_TTL_SEC:
        return cached[1]
    try:
        resolved = await _in_ytdlp_thread(
            request, stream_preview.resolve_preview_subtitle, cleaned, lang
        )
    except HTTPException:
        raise  # 429 from the slot
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Could not load preview subtitles: {exc}"
        ) from exc

    client = get_preview_client()
    headers = dict(resolved.get("http_headers") or {})

    try:
        resp = await _send_validated(
            client, "GET", resolved["direct_url"], headers, stream=False
        )
    except httpx.HTTPError as exc:
        logger.warning("Upstream subtitle fetch failed: %s", exc)
        raise HTTPException(
            status_code=502, detail=f"Upstream subtitle failed: {exc}"
        ) from exc

    if resp.status_code in (401, 403, 404):
        logger.info(
            "Refreshing preview subtitle url=%s lang=%s status=%s",
            cleaned[:80],
            lang,
            resp.status_code,
        )
        try:
            resolved = await _in_ytdlp_thread(
                request,
                stream_preview.resolve_preview_subtitle,
                cleaned,
                lang,
                force=True,
            )
        except HTTPException:
            raise
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Could not refresh preview subtitles: {exc}",
            ) from exc
        headers = dict(resolved.get("http_headers") or {})
        try:
            resp = await _send_validated(
                client, "GET", resolved["direct_url"], headers, stream=False
            )
        except httpx.HTTPError as exc:
            logger.warning("Upstream subtitle retry failed: %s", exc)
            raise HTTPException(
                status_code=502, detail=f"Upstream subtitle failed: {exc}"
            ) from exc

    if resp.status_code >= 400:
        logger.warning(
            "Upstream subtitle returned %s: %r",
            resp.status_code,
            resp.content[:200],
        )
        if resp.status_code == 429:
            current().timedtext.block(_TIMEDTEXT_BLOCK_SEC)
        raise HTTPException(
            status_code=502,
            detail=f"Upstream returned {resp.status_code}",
        )

    body = resp.content
    # Strip a UTF-8 BOM if present so the WEBVTT check is reliable.
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]
    if not body.lstrip().startswith(b"WEBVTT"):
        logger.warning("Upstream subtitle was not WEBVTT (prefix=%r)", body[:40])
        raise HTTPException(status_code=502, detail="Upstream subtitle was not WEBVTT")
    if len(cache) >= _VTT_CACHE_MAX:
        del cache[min(cache, key=lambda key: cache[key][0])]
    cache[(cleaned, lang)] = (time.monotonic(), body)
    return body


@router.get(
    "/related",
    response_model=StreamRelatedPage,
    dependencies=[Depends(stream_guard)],
)
async def preview_related(
    request: Request,
    url: str = Query(..., max_length=4000),
    limit: int = Query(24, ge=1, le=48),
    cursor: str | None = None,
    user: AuthUser = Depends(current_user),
):
    """Library and indexed-channel videos related to a stream, or to a
    downloaded video (whose page goes on with these after its downloads)."""
    cleaned = await run_in_threadpool(_require_video_url, url)
    try:
        page = parse_cursor(
            cursor, limit=limit, sort="related", order="desc", kind="offset"
        )
    except InvalidCursor as exc:
        raise CodedHTTPException(400, str(exc), "invalid_cursor") from exc
    youtube_id = youtube_video_id(cleaned)
    if youtube_id is None:
        return StreamRelatedPage(items=[])
    meta, live_now = await _listed_from(
        request, cleaned, youtube_id, next_page=bool(cursor)
    )
    items = await run_in_threadpool(
        stream_related.related_for_stream,
        youtube_id,
        meta,
        Viewer(user.id, current().discovery, user.allowed),
        limit=page.fetch,
        offset=page.offset,
        may_embed=user.can("use_ai"),
        live_now=live_now,
    )
    more = len(items) > limit
    return StreamRelatedPage(
        items=items[:limit],
        next_cursor=offset_cursor(
            sort="related", order="desc", offset=page.offset + limit
        )
        if more
        else None,
    )


@router.get(
    "/next-part", response_model=NextPartRead, dependencies=[Depends(stream_guard)]
)
def preview_next_part(
    url: str = Query(..., max_length=4000),
    session: Session = Depends(get_session),
    _user: AuthUser = Depends(current_user),
):
    """The channel's next upload when it clearly continues this stream's series.

    For "autoplay the next part" when a stream ends. Read from the channel's
    index only (nothing is fetched), so an unindexed channel has none.
    """
    youtube_id = youtube_video_id(url)
    found = next_part.find_stream_next_part(session, youtube_id) if youtube_id else None
    if found is None:
        return NextPartRead()
    return NextPartRead(
        entry=found.to_entry(), reason=found.reason, numbered=found.numbered
    )


@router.get(
    "/subtitles",
    response_class=RAW,
    responses=SUBTITLES,
    dependencies=[Depends(stream_guard)],
)
async def preview_subtitles(
    request: Request,
    url: str = Query(...),
    lang: str = Query("en"),
):
    """Proxy an English (or requested) WebVTT caption track for stream preview."""
    cleaned = await run_in_threadpool(_require_video_url, url)
    body = await fetch_preview_vtt(request, cleaned, lang)

    return Response(
        content=body,
        media_type="text/vtt",
        headers={"Cache-Control": _CACHE_CONTROL, **_PROXY_SECURITY_HEADERS},
    )


# One handler serves both verbs. HEAD stays out of the schema so the OpenAPI
# document has a single operation id (api_route would emit it twice and warn).
@router.head(
    "/manifest",
    include_in_schema=False,
    dependencies=[Depends(stream_guard), Depends(ytdlp_slot)],
)
@router.get(
    "/manifest",
    response_class=RAW,
    responses=DASH_MANIFEST,
    dependencies=[Depends(stream_guard), Depends(ytdlp_slot)],
)
def preview_manifest(request: Request, url: str = Query(...)):
    """DASH MPD for adaptive high-res preview streaming."""
    cleaned = _require_video_url(url)
    try:
        session = stream_preview.resolve_preview_manifest(cleaned)
        xml = stream_preview.build_dash_manifest(session)
    except Exception as exc:
        logger.exception("preview manifest failed for %r", cleaned)
        raise extraction_error(
            400,
            http_detail_for_error(
                exc, prefix="Could not build preview manifest", url=cleaned
            ),
        ) from exc

    headers = {"Cache-Control": "no-store"}
    if request.method == "HEAD":
        # Shaka / browsers probe with HEAD; body is omitted by the server.
        headers["Content-Length"] = str(len(xml.encode("utf-8")))
        return Response(
            status_code=200,
            media_type="application/dash+xml",
            headers=headers,
        )

    # The player reads the manifest first: meanwhile, its files' indexes and a
    # warm connection to the CDN for the segments that follow.
    from_thread.run_sync(_first_bytes().start, session, _device(request), _get_range)
    return Response(content=xml, media_type="application/dash+xml", headers=headers)


@router.get(
    "/media",
    response_class=RAW,
    responses=VIDEO_STREAM,
    dependencies=[Depends(desktop_status.track_media)],
)
async def preview_media(
    request: Request,
    token: str = Query(...),
    itag: str = Query(...),
):
    """Proxy an adaptive format segment/byte-range by opaque token."""
    if not token.strip() or not itag.strip():
        raise HTTPException(status_code=400, detail="token and itag are required")
    try:
        resolved = await _in_ytdlp_thread(
            request, stream_preview.lookup_preview_media, token, itag
        )
    except HTTPException:
        raise  # 429 from the slot
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except stream_preview.PreviewRefreshError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Could not open preview media: {exc}"
        ) from exc

    if resolved.get("started_on") is not None:
        _first_bytes().started(_device(request), token, itag, resolved["started_on"])
    held = await _held_media(request.headers.get("range"), token, itag, resolved)
    if held is not None:
        return held
    return await _proxy_upstream(request, resolved, allow_refresh=(token, itag))


@router.head("/media", response_class=RAW, responses=VIDEO_STREAM)
async def preview_media_head(
    request: Request,
    token: str = Query(...),
    itag: str = Query(...),
):
    if not token.strip() or not itag.strip():
        raise HTTPException(status_code=400, detail="token and itag are required")
    try:
        resolved = await _in_ytdlp_thread(
            request, stream_preview.lookup_preview_media, token, itag
        )
    except HTTPException:
        raise  # 429 from the slot
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except stream_preview.PreviewRefreshError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Could not open preview media: {exc}"
        ) from exc

    return await _head_upstream(request, resolved, allow_refresh=(token, itag))


@router.get(
    "/stream",
    response_class=RAW,
    responses=VIDEO_STREAM,
    dependencies=[Depends(stream_guard)],
)
async def preview_stream(request: Request, url: str = Query(...)):
    """Legacy progressive (<=720p) proxy — kept as fallback."""
    cleaned = await run_in_threadpool(_require_video_url, url)
    try:
        resolved = await _in_ytdlp_thread(
            request, stream_preview.resolve_preview_stream, cleaned
        )
    except HTTPException:
        raise  # 429 from the slot
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Could not open preview stream: {exc}"
        ) from exc

    delay = stream_preview.seconds_until_available(resolved)
    if delay > 0:
        await asyncio.sleep(delay)
    return await _proxy_upstream(request, resolved, stream_url=cleaned)
