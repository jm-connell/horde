"""Live streams: who is live among the user's follows, and the HLS proxy.

The player loads ``/api/live/{video_id}/master.m3u8``. Variant playlists
(``v/{key}.m3u8``) and segments (``seg/{key}/{sq}.ts``) are relative to it and
answered by the video's ``LiveSession`` (``services/live/sessions.py``), which
keeps the upstream YouTube URLs fresh and adds the DVR window.
"""

from __future__ import annotations

import gzip
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import Response, StreamingResponse
from sqlmodel import Session
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .. import e2e_mode
from ..auth import current_user
from ..config import LIVE_POLL_SEC
from ..context import current, get_ctx, get_session
from ..errors import CodedHTTPException
from ..openapi_responses import RAW, media_response
from ..parental_guard import NOT_ALLOWED, stream_guard
from ..schemas import (
    ChannelLiveResponse,
    ChatReplayItem,
    LiveChannelRead,
    LiveChatRead,
    LiveListResponse,
    LiveVariantRead,
    LiveVariantsRead,
    LiveViewersRead,
)
from ..services import desktop_status, follows, stream_preview
from ..services.auth.accounts import AuthUser
from ..services.chat_replay.youtube import ChatReplayError
from ..services.comments.fetch import LATER, RETRY
from ..services.live import extract as live_extract
from ..services.live.directory import (
    RATE_LIMIT_BACKOFF_SEC,
    STALE_LIVE_SEC,
    ChannelLiveState,
    LiveCheck,
    LiveDirectory,
    also_live,
    check_channel,
    record_check,
)
from ..services.live.page import LiveBroadcast
from ..services.live.sessions import (
    LiveNotAvailable,
    LiveSegmentMissing,
    LiveSession,
    LiveUpstreamError,
)
from ..services.url_safety import UnsafeUrlError, UrlFetchError
from ..services.ytdlp_common import (
    ERROR_KIND_BOT,
    ERROR_KIND_POT,
    ERROR_KIND_RATE_LIMIT,
    classify_ytdlp_error,
)
from ..services.ytdlp_extract import is_youtube_url
from .preview import _send_validated, get_preview_client

router = APIRouter(
    prefix="/api/live", tags=["live"], dependencies=[Depends(stream_guard)]
)
logger = logging.getLogger(__name__)

HLS_PLAYLIST = media_response(
    "application/vnd.apple.mpegurl", description="HLS playlist"
)
TS_SEGMENT = media_response("video/mp2t", description="MPEG-TS media segment")
AAC_SEGMENT = media_response("audio/aac", description="Packed AAC audio segment")
WEBM_SEGMENT = media_response("video/webm", description="WebM (VP9) media segment")
_PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
_CHUNK = 256 * 1024
#: Failures that pause live checks, as a 429 on a ``/live`` page does.
_PUSHBACK_KINDS = frozenset({ERROR_KIND_RATE_LIMIT, ERROR_KIND_BOT, ERROR_KIND_POT})

VideoId = Path(..., pattern=r"^[A-Za-z0-9_-]{11}$")
#: A channel page re-checks its ``/live`` page at most this often.
CHANNEL_CHECK_FRESH_SEC = 120.0
#: How long a ``/variants`` request waits for the 1440p/2160p lookup: longer
#: than that lookup runs when YouTube stalls it, not as long as a busy queue.
VARIANTS_WAIT_SEC = 20.0
VariantKey = Path(..., pattern=r"^[A-Za-z0-9_-]{1,40}$")


@router.get("", response_model=LiveListResponse)
def live_now(
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Followed channels that are live right now (from the background checks, which
    run while somebody asks for this)."""
    followed = follows.live_urls(session, user.id)
    live = get_ctx(request).live
    live.look(user.id)
    directory = live.directory
    checking = (
        LIVE_POLL_SEC > 0
        and time.time() >= directory.paused_until
        and not e2e_mode.enabled()
        and directory.catching_up(followed, LIVE_POLL_SEC)
    )
    items: list[LiveChannelRead] = []
    seen: set[str] = set()
    for state in directory.live(followed):
        item = _live_read(state)
        if item is None or item.video_id in seen:
            continue
        if user.allowed is not None and not user.allowed.allows(
            item.channel_url, item.channel_name
        ):
            continue
        seen.add(item.video_id)
        items.append(item)
    return LiveListResponse(items=items, enabled=LIVE_POLL_SEC > 0, checking=checking)


def _take_in(
    session: Session,
    directory: LiveDirectory,
    channel_url: str,
    name: str | None,
    found: LiveCheck,
) -> None:
    """Keep what a channel page's check found. For a followed channel it may be the
    first to see a broadcast somebody wants to be told about."""
    if channel_url in follows.all_followed_urls(session):
        record_check(directory, channel_url, name, found)
    else:
        directory.record(channel_url, name, found.broadcast, found.last_live_at)


def _live_read(state: ChannelLiveState) -> LiveChannelRead | None:
    if state.broadcast is None:
        return None
    return _broadcast_read(state, state.broadcast)


def _broadcast_read(state: ChannelLiveState, b: LiveBroadcast) -> LiveChannelRead:
    return LiveChannelRead(
        channel_url=state.channel_url,
        channel_name=state.channel_name,
        video_id=b.video_id,
        title=b.title,
        game=b.game,
        viewers=b.viewers,
        started_at=b.started_at,
        thumbnail_url=b.thumbnail_url,
        watch_url=f"https://www.youtube.com/watch?v={b.video_id}",
    )


@router.get("/channel", response_model=ChannelLiveResponse)
async def channel_live(
    request: Request,
    url: str = Query(..., max_length=2048, description="The channel's URL"),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Whether one channel is live right now, and with which broadcasts (for its
    channel page).

    Answered from the background checks when they are recent (followed
    channels), otherwise by reading the channel's ``/live`` page once. A live
    channel's other broadcasts come from its Live tab, the cached read the
    channel page's own Live tab makes. Nothing is fetched while live checks are
    off (``HORDE_LIVE_POLL_SEC=0``) or paused after YouTube pushed back.
    """
    channel_url = follows.normalize_channel_url(url)
    if not channel_url or not is_youtube_url(channel_url):
        raise CodedHTTPException(400, "Not a YouTube channel URL", "invalid_url")
    if user.allowed is not None and channel_url not in user.allowed.urls:
        # Parental controls (``stream_guard`` leaves this route to check).
        raise CodedHTTPException(403, NOT_ALLOWED, "channel_not_allowed")
    directory = get_ctx(request).live.directory
    state = directory.get(channel_url)
    now = time.time()
    fresh = state is not None and now - state.checked_at < max(
        CHANNEL_CHECK_FRESH_SEC, float(LIVE_POLL_SEC)
    )
    may_fetch = (
        LIVE_POLL_SEC > 0 and now >= directory.paused_until and not e2e_mode.enabled()
    )
    if not fresh and may_fetch:
        name = state.channel_name if state else None
        try:
            async with request.app.state.ytdlp_slots.slot():
                found = await run_in_threadpool(check_channel, channel_url)
        except UrlFetchError as exc:
            directory.record_failure(channel_url, name)
            if "429" in str(exc):
                directory.paused_until = time.time() + RATE_LIMIT_BACKOFF_SEC
                logger.warning(
                    "YouTube rate-limited live checks; pausing them for %s minutes",
                    RATE_LIMIT_BACKOFF_SEC // 60,
                )
            else:
                logger.debug("live check failed for %s", channel_url, exc_info=True)
        except UnsafeUrlError:
            directory.record_failure(channel_url, name)
            logger.debug("live check refused for %s", channel_url, exc_info=True)
        except Exception:
            # The page fallback runs yt-dlp, which fails in its own ways.
            directory.record_failure(channel_url, name)
            logger.warning("live check failed for %s", channel_url, exc_info=True)
        else:
            await run_in_threadpool(
                _take_in, session, directory, channel_url, name, found
            )
        state = directory.get(channel_url)
    if state is None or time.time() - state.confirmed_at > STALE_LIVE_SEC:
        # Never confirmed, or failed checks kept an old answer too long.
        return ChannelLiveResponse(live=None)
    if state.broadcast is None:
        return ChannelLiveResponse(live=None)
    live = _broadcast_read(state, state.broadcast)
    others: tuple[LiveBroadcast, ...] = ()
    if may_fetch and time.time() >= directory.paused_until:
        try:
            async with request.app.state.ytdlp_slots.slot():
                others = await run_in_threadpool(
                    also_live, channel_url, state.broadcast
                )
        except Exception as exc:
            # Only the other stages are lost; the main broadcast stands.
            kind, _ = classify_ytdlp_error(exc, url=channel_url)
            if kind in _PUSHBACK_KINDS:
                directory.paused_until = time.time() + RATE_LIMIT_BACKOFF_SEC
                logger.warning(
                    "YouTube pushed back on a Live tab read (%s); pausing live "
                    "checks for %s minutes",
                    kind,
                    RATE_LIMIT_BACKOFF_SEC // 60,
                )
            else:
                logger.warning(
                    "could not read the Live tab of %s", channel_url, exc_info=True
                )
    return ChannelLiveResponse(
        live=live,
        broadcasts=[live, *(_broadcast_read(state, b) for b in others)],
    )


# --- HLS proxy -----------------------------------------------------------------


async def _fetch(url: str, headers: dict[str, str], stream: bool) -> httpx.Response:
    return await _send_validated(
        get_preview_client(), "GET", url, headers, stream=stream
    )


def _resolver(request: Request):
    """The stream's own lookup, timed with its queueing: a viewer waits for it
    before the first playlist, and nothing else says where a slow start went."""
    app = request.app

    async def resolve(url: str, force: bool) -> dict[str, Any]:
        started = time.monotonic()
        async with app.state.ytdlp_slots.slot():
            info = await run_in_threadpool(
                stream_preview._extract_preview_info, url, force=force
            )
        logger.info(
            "live stream lookup took %.1f s: %s", time.monotonic() - started, url
        )
        return info

    return resolve


def _taller_resolver(request: Request):
    """The 1440p/2160p lookup, or None without a JavaScript runtime. The session
    runs it behind the stream's start and on every URL refresh."""
    if not live_extract.enabled():
        return None
    app = request.app

    async def resolve(url: str, force: bool) -> list[dict[str, Any]]:
        started = time.monotonic()
        async with app.state.ytdlp_slots.slot():
            taller = await run_in_threadpool(
                live_extract.extract_tall_formats, url, force=force
            )
        logger.info(
            "live 1440p/2160p lookup took %.1f s: %s", time.monotonic() - started, url
        )
        return taller

    return resolve


async def _session(request: Request, video_id: str) -> LiveSession:
    manager = get_ctx(request).live.sessions
    try:
        return await manager.open(
            video_id,
            fetcher=_fetch,
            resolver=_resolver(request),
            taller_resolver=_taller_resolver(request),
        )
    except LiveNotAvailable as exc:
        raise CodedHTTPException(409, str(exc), "not_live") from exc
    except CodedHTTPException:
        raise
    except Exception as exc:
        logger.warning("could not open live stream %s", video_id, exc_info=True)
        raise CodedHTTPException(
            502, "Could not load the live stream", "live_upstream"
        ) from exc


async def _playlist(request: Request, body: str) -> Response:
    """A playlist, gzipped when the client accepts it.

    A DVR playlist lists thousands of segments and is re-read every few
    seconds; its repetitive lines shrink about tenfold. A long one is
    compressed off the event loop.
    """
    headers = {"Cache-Control": "no-store", "Vary": "Accept-Encoding"}
    data = body.encode()
    if len(data) > 2048 and "gzip" in request.headers.get("accept-encoding", ""):
        if len(data) > 64 * 1024:
            data = await run_in_threadpool(gzip.compress, data, 5)
        else:
            data = gzip.compress(data, compresslevel=5)
        headers["Content-Encoding"] = "gzip"
    return Response(content=data, media_type=_PLAYLIST_TYPE, headers=headers)


@router.get("/{video_id}/master.m3u8", response_class=RAW, responses=HLS_PLAYLIST)
async def live_master(request: Request, video_id: str = VideoId):
    session = await _session(request, video_id)
    return await _playlist(request, session.master())


@router.get("/{video_id}/variants", response_model=LiveVariantsRead)
async def live_variants(request: Request, video_id: str = VideoId):
    """The video qualities the master playlist lists, answered once the lookup of
    the 1440p and 2160p ones is over (or after 20 seconds, with ``settled``
    false). The stream itself does not wait for that lookup, so a player asks
    here whether to load the playlist again.
    """
    session = await _session(request, video_id)
    settled = await session.taller_settled(VARIANTS_WAIT_SEC)
    return LiveVariantsRead(
        settled=settled,
        variants=[
            LiveVariantRead(width=v.upstream.info.width, height=v.upstream.info.height)
            for v in session.variants.values()
            if not v.upstream.audio
        ],
    )


@router.get("/{video_id}/v/{key}.m3u8", response_class=RAW, responses=HLS_PLAYLIST)
async def live_media_playlist(
    request: Request, video_id: str = VideoId, key: str = VariantKey
):
    session = await _session(request, video_id)
    try:
        return await _playlist(request, await session.media(key))
    except KeyError as exc:
        raise CodedHTTPException(404, "Unknown stream variant", "not_found") from exc
    except (LiveUpstreamError, httpx.HTTPError) as exc:
        logger.warning("live playlist %s/%s failed: %s", video_id, key, exc)
        raise CodedHTTPException(
            502, "The live stream did not answer", "live_upstream"
        ) from exc


async def _close(resp: httpx.Response) -> None:
    try:
        await resp.aclose()
    except Exception:
        logger.debug("closing a live segment response failed", exc_info=True)


async def _segment(
    request: Request, video_id: str, key: str, sq: int, media_type: str
) -> StreamingResponse:
    session = await _session(request, video_id)
    try:
        upstream = await session.segment(key, sq)
    except KeyError as exc:
        raise CodedHTTPException(404, "Unknown stream variant", "not_found") from exc
    except LiveSegmentMissing as exc:
        raise CodedHTTPException(404, str(exc), "segment_gone") from exc
    except (LiveUpstreamError, httpx.HTTPError) as exc:
        logger.warning("live segment %s/%s/%s failed: %s", video_id, key, sq, exc)
        raise CodedHTTPException(
            502, "The live stream did not answer", "live_upstream"
        ) from exc

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes(chunk_size=_CHUNK):
                if chunk:
                    yield chunk
        finally:
            await _close(upstream)

    return StreamingResponse(
        body(),
        media_type=media_type,
        # A segment number always names the same media.
        headers={"Cache-Control": "private, max-age=3600"},
        background=BackgroundTask(_close, upstream),
    )


@router.get(
    "/{video_id}/seg/{key}/{sq}.ts",
    response_class=RAW,
    responses=TS_SEGMENT,
    dependencies=[Depends(desktop_status.track_media)],
)
async def live_segment(
    request: Request,
    video_id: str = VideoId,
    key: str = VariantKey,
    sq: int = Path(..., ge=0),
):
    return await _segment(request, video_id, key, sq, "video/mp2t")


@router.get(
    "/{video_id}/seg/{key}/{sq}.aac",
    response_class=RAW,
    responses=AAC_SEGMENT,
    dependencies=[Depends(desktop_status.track_media)],
)
async def live_audio_segment(
    request: Request,
    video_id: str = VideoId,
    key: str = VariantKey,
    sq: int = Path(..., ge=0),
):
    """A segment of the separate audio rendition (packed AAC with an ID3 timestamp)."""
    return await _segment(request, video_id, key, sq, "audio/aac")


# One handler serves both verbs; HEAD stays out of the schema (one operation id).
@router.head("/{video_id}/seg/{key}/{sq}.webm", include_in_schema=False)
@router.get(
    "/{video_id}/seg/{key}/{sq}.webm",
    response_class=RAW,
    responses=WEBM_SEGMENT,
    dependencies=[Depends(desktop_status.track_media)],
)
async def live_webm_segment(
    request: Request,
    video_id: str = VideoId,
    key: str = VariantKey,
    sq: int = Path(..., ge=0),
):
    """A segment of a 1440p or 2160p variant (VP9 in WebM, which HLS cannot name).

    The player asks for the type with HEAD once; that answers without fetching
    the segment.
    """
    if request.method == "HEAD":
        session = await _session(request, video_id)
        if key not in session.variants:
            raise CodedHTTPException(404, "Unknown stream variant", "not_found")
        return Response(media_type="video/webm")
    return await _segment(request, video_id, key, sq, "video/webm")


# --- live chat -------------------------------------------------------------


def now_ms() -> int:
    return int(time.time() * 1000)


def _live_session(video_id: str) -> LiveSession | None:
    return current().live.sessions.get(video_id)


# No yt-dlp slot: one small JSON request, at most every 15 seconds a broadcast.
@router.get("/{video_id}/viewers", response_model=LiveViewersRead)
def live_viewers(request: Request, video_id: str = VideoId):
    """How many are watching a live broadcast now (``viewers: null`` once it is
    not live). Read from YouTube at most every 15 seconds per broadcast and
    shared by every viewer; while YouTube cannot be asked (it pushed back, or a
    read failed) the last background live check's count stands in.
    """
    live = get_ctx(request).live
    may_fetch = not e2e_mode.enabled() and time.time() >= live.directory.paused_until
    count = live.viewers.read(video_id, may_fetch=may_fetch)
    if count.known:
        return LiveViewersRead(viewers=count.viewers)
    return LiveViewersRead(viewers=live.directory.viewers_of(video_id))


# No yt-dlp slot: a read is a look at memory; only a first open reaches YouTube.
@router.get("/{video_id}/chat", response_model=LiveChatRead)
def live_chat(
    video_id: str = VideoId,
    behind_ms: int = Query(0, ge=0, le=86_400_000),
    after: int = Query(0, ge=0),
    ahead_ms: int = Query(0, ge=0, le=60_000),
    user: AuthUser = Depends(current_user),
):
    """A live broadcast's chat at the moment being watched (``behind_ms`` behind
    the player's live edge), after ``after``. ``ahead_ms`` also returns what is
    due that much later, so the page can show each message when the picture
    reaches it; ``cutoff_ms`` stays the moment being watched. Read from YouTube
    once per broadcast for every viewer; kept in memory, never saved.
    """
    if user.hide_comments:
        # Parental controls: as for a broadcast without a chat.
        return LiveChatRead(status="none", cutoff_ms=now_ms() - behind_ms)
    session = _live_session(video_id)
    lag = session.edge_lag_sec() if session is not None else None
    # After the broadcast ended the player's live edge stops at its end, so
    # the moment being watched counts back from there, not from now.
    ended_at = session.ended_at_ms if session is not None else None
    cutoff_ms = (ended_at or now_ms()) - behind_ms - int((lag or 0) * 1000)
    try:
        page = current().live_chat.read(video_id, cutoff_ms, after, ahead_ms=ahead_ms)
    except ChatReplayError as exc:
        if exc.status == RETRY:
            raise CodedHTTPException(
                503,
                "YouTube is limiting requests; try again later",
                "youtube_rate_limited",
            ) from exc
        if exc.status == LATER:
            raise CodedHTTPException(
                503, "Could not reach YouTube; try again later", "youtube_unreachable"
            ) from exc
        raise CodedHTTPException(
            502, "Could not load the live chat from YouTube", "chat_replay_unavailable"
        ) from exc
    return LiveChatRead(
        status=page.status,
        items=[ChatReplayItem.model_validate(asdict(i)) for i in page.items],
        removed=page.removed,
        next_after=page.next_after,
        earliest_ms=page.earliest_ms,
        cutoff_ms=cutoff_ms,
    )
