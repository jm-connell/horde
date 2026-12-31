import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlmodel import Session, col, select

from ..auth import (
    STREAM_KEEPALIVE,
    StreamAuthGuard,
    current_user,
    ensure_permission,
    require_admin,
    require_permission,
)
from ..context import (
    AppContext,
    current,
    get_ctx,
    get_engine,
    get_paths,
    get_session,
)
from ..errors import CodedHTTPException, extraction_error
from ..models import (
    DownloadDestination,
    DownloadJob,
    DownloadRequester,
    JobStatus,
    Playlist,
    User,
    Video,
    require_id,
)
from ..openapi_responses import (
    EVENT_STREAM,
    FILE_DOWNLOAD,
    IMAGE_JPEG,
    RAW,
    SUBTITLES,
)
from ..parental_guard import NOT_ALLOWED
from ..schemas import (
    ClipCreate,
    DownloadBulkCreate,
    DownloadBulkResult,
    DownloadBulkSkip,
    DownloadCreate,
    DownloadJobRead,
    DownloadJobUpdate,
    DownloadMove,
    DownloadPreview,
    DownloadQualityUpdate,
    DownloadQueueStatus,
    DownloadsCancelled,
    DownloadsChanged,
    DownloadsCleared,
    SubscribePrompt,
    SubtitleTrack,
)
from ..services import follows, parental, playlists, ytdlp_extract, ytdlp_formats
from ..services.auth.accounts import AuthUser
from ..services.channel_catalog import skips as catalog_skips
from ..services.channel_catalog.runtime import is_youtube_channel_url
from ..services.downloads import clips, device_access
from ..services.downloads import jobs as download_jobs
from ..services.downloads import progress as download_progress
from ..services.downloads import staging as download_staging
from ..services.downloads.queue import download_queue, queue_rank
from ..services.downloads.subtitles import collect_subtitles
from ..services.limits import ExtractionGate, extraction_gate, ytdlp_slot
from ..services.paths import safe_filename
from ..services.playlist_listings import job_fields
from ..services.url_clean import (
    clean_url,
    is_playlist_only_url,
    youtube_thumbnail_url,
    youtube_video_id,
)
from ..services.url_safety import UnsafeUrlError, validate_public_url
from ..services.workers import shutdown_requested
from ..services.ytdlp_common import (
    ERROR_KIND_NETWORK,
    ERROR_KIND_UNKNOWN,
    EXTRACT_PRIORITY_DOWNLOAD,
    EXTRACT_PRIORITY_INTERACTIVE,
    MembersOnlyError,
    classify_ytdlp_error,
    http_detail_for_error,
)
from ..services.ytdlp_formats import (
    decode_available_presets,
    default_download_video_codec,
    normalize_video_codec,
)
from .private_file import ASK_EACH_TIME, private_file

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/downloads", tags=["downloads"])

QUALITY_PRESETS = list(ytdlp_formats.QUALITY_FORMATS.keys())

_CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    # Served as MP4: Chrome will not play a "video/quicktime" response.
    ".m4v": "video/mp4",
    ".mov": "video/mp4",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".opus": "audio/opus",
    ".ogg": "audio/ogg",
}


def _duplicate_error(code: str) -> CodedHTTPException:
    """409 whose ``code`` says why the link was refused (already_queued, ...)."""
    return CodedHTTPException(
        409, download_jobs.DUPLICATE_MESSAGES.get(code, "Already added"), code
    )


def _visible_job(session: Session, user: AuthUser, job_id: int) -> DownloadJob:
    """The job, or a 404 when it does not exist or is another account's private one."""
    job = session.get(DownloadJob, job_id)
    if job is None or not device_access.can_access(session, user, job):
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def _device_subtitles(job: DownloadJob) -> dict[str, Path]:
    """The subtitles kept with a finished device download, by language."""
    rel = (job.device_file_path or "").replace("\\", "/")
    if job.status != JobStatus.completed or not download_staging.is_device_staging_path(
        rel
    ):
        return {}
    downloads = get_paths().downloads
    return {
        track["lang"]: downloads / track["path"]
        for track in collect_subtitles(downloads / rel)
    }


def _subscribe_prompts(
    session: Session,
    user: AuthUser,
    jobs: list[DownloadJob],
    video_by_id: dict[int, Video],
) -> dict[int, SubscribePrompt]:
    """Finished downloads the caller queued from channels new to them, when the
    administrator chose to ask about new channels: job id -> its channel. A channel
    is on its newest download only."""
    if follows.new_channel_mode(user.is_admin, user.permissions) != "ask":
        return {}
    done = {
        require_id(j): j
        for j in jobs
        if j.status == JobStatus.completed and j.video_id in video_by_id
    }
    if not done:
        return {}
    mine = set(
        session.exec(
            select(DownloadRequester.job_id).where(
                DownloadRequester.user_id == user.id,
                col(DownloadRequester.job_id).in_(list(done)),
            )
        ).all()
    )
    known = follows.known_urls(session, user.id)
    out: dict[int, SubscribePrompt] = {}
    for job_id, job in sorted(done.items(), reverse=True):
        if job_id not in mine or job.video_id is None:
            continue
        video = video_by_id[job.video_id]
        url = follows.normalize_channel_url(video.channel_url or "")
        if (
            url
            and url not in known
            and is_youtube_channel_url(url)
            and not follows.is_known(session, user.id, url, video.channel)
        ):
            out[job_id] = SubscribePrompt(channel_url=url, channel_name=video.channel)
            known.add(url)
    return out


_Fetched = tuple[str, bool, float | None, float | None]


def _what_it_fetched(job: DownloadJob) -> _Fetched | None:
    """Finished downloads with the same value replace each other. A clip, or a copy
    for a device, leaves the library's video alone."""
    url = (job.url or "").strip()
    if not url:
        return None
    on_device = job.destination == DownloadDestination.device.value
    return url, on_device, job.clip_start_sec, job.clip_end_sec


def _enrich_jobs(
    session: Session, user: AuthUser, jobs: list[DownloadJob]
) -> list[DownloadJobRead]:
    """Attach video_missing / superseded flags for history UI.

    ``playlist_id`` is blanked when the playlist is somebody else's private one.
    """
    if not jobs:
        return []

    playlist_ids = {j.playlist_id for j in jobs if j.playlist_id is not None}
    seen_playlists: set[int] = set()
    if playlist_ids:
        seen_playlists = {
            require_id(p)
            for p in session.exec(
                select(Playlist).where(
                    col(Playlist.id).in_(playlist_ids),
                    playlists.visible_to(user),
                )
            ).all()
        }

    video_ids = {
        vid for j in jobs for vid in (j.video_id, j.replace_video_id) if vid is not None
    }
    existing: set[int] = set()
    height_by_video: dict[int, int | None] = {}
    video_by_id: dict[int, Video] = {}
    if video_ids:
        videos = session.exec(
            select(Video).where(col(Video.id).in_(list(video_ids)))
        ).all()
        for video in videos:
            if video.id is None:
                continue
            existing.add(video.id)
            height_by_video[video.id] = video.height_px
            video_by_id[video.id] = video
    prompts = _subscribe_prompts(session, user, jobs, video_by_id)

    # Newest completed job wins per video_id and per URL.
    latest_by_video: dict[int, int] = {}
    latest_by_url: dict[_Fetched, int] = {}
    for j in jobs:
        if j.status != JobStatus.completed:
            continue
        job_id = require_id(j)
        if j.video_id is not None:
            prev = latest_by_video.get(j.video_id)
            if prev is None or job_id > prev:
                latest_by_video[j.video_id] = job_id
        url_key = _what_it_fetched(j)
        if url_key:
            prev = latest_by_url.get(url_key)
            if prev is None or job_id > prev:
                latest_by_url[url_key] = job_id

    requesters = {
        job_id: (user_id, username)
        for job_id, user_id, username in session.exec(
            select(DownloadRequester.job_id, User.id, User.username)
            .join(User, col(User.id) == col(DownloadRequester.user_id))
            .where(col(DownloadRequester.job_id).in_([j.id for j in jobs]))
        ).all()
    }
    kept = set() if user.is_admin else download_jobs.of_others(session, user, jobs)
    lookups = current().lookups
    out: list[DownloadJobRead] = []
    for j in jobs:
        requester_id, requester = requesters.get(require_id(j), (None, None))
        mine = requester_id == user.id
        # Deleting a video nulls job.video_id (ON DELETE SET NULL); a finished
        # library job always had one, so a missing id means the video is gone.
        video_missing = (j.video_id is not None and j.video_id not in existing) or (
            j.video_id is None
            and j.status == JobStatus.completed
            and j.destination != DownloadDestination.device.value
        )
        superseded = False
        if j.status == JobStatus.completed:
            if j.video_id is not None and latest_by_video.get(j.video_id) != j.id:
                superseded = True
            url_key = _what_it_fetched(j)
            if url_key and latest_by_url.get(url_key) != j.id:
                superseded = True
        out.append(
            DownloadJobRead.model_validate(j).model_copy(
                update={
                    "playlist_id": j.playlist_id
                    if j.playlist_id in seen_playlists
                    else None,
                    "mine": mine,
                    "requested_by": requester if user.is_admin and not mine else None,
                    "may_remove": j.id not in kept,
                    "subtitles": [
                        SubtitleTrack(lang=lang) for lang in _device_subtitles(j)
                    ],
                    "video_missing": video_missing,
                    "looked_up": j.status != JobStatus.queued
                    or bool(j.available_presets_json)
                    or lookups.is_done(require_id(j)),
                    "superseded": superseded,
                    "subscribe_prompt": prompts.get(require_id(j)),
                    "held_reason": download_queue.held_reason(j.id)
                    if j.id is not None and j.status == JobStatus.queued
                    else None,
                    "available_presets": decode_available_presets(
                        j.available_presets_json
                    ),
                    "height_px": j.height_px
                    if j.height_px
                    else (
                        height_by_video.get(j.video_id)
                        if j.video_id is not None
                        else None
                    ),
                }
            )
        )
    return out


@router.get("/presets", response_model=list[str])
def list_presets():
    return QUALITY_PRESETS


@router.get(
    "/preview",
    response_model=DownloadPreview,
    dependencies=[Depends(require_permission("download")), Depends(ytdlp_slot)],
)
def preview_download(
    url: str,
    background: bool = False,
    gate: ExtractionGate = Depends(extraction_gate),
    ctx: AppContext = Depends(get_ctx),
):
    """Read a link's title, presets and sizes.

    ``background=true`` marks a lookup nobody is waiting on (a feed card's
    resolution badge): it queues behind the videos people are opening.
    """
    if not url.strip():
        raise HTTPException(status_code=400, detail="URL is required")
    validate_public_url(url)
    if ctx.e2e:
        # Let the download form render a preview without calling yt-dlp.
        return DownloadPreview(
            is_playlist=False,
            title="E2E preview clip",
            channel="Northwind",
            channel_url=None,
            thumbnail_url=None,
            entry_count=1,
            view_count=10,
            published_at=None,
            available_presets=["720p", "1080p"],
            preset_sizes={"720p": 1_000_000, "1080p": 4_000_000},
        )
    cleaned = clean_url(url, keep_playlist=True)
    try:
        # Not EXTRACT_PRIORITY_BACKGROUND: that waits behind catalog indexing for
        # up to 3x as long, holding one of the gate's few slots all the while.
        priority = (
            EXTRACT_PRIORITY_DOWNLOAD if background else EXTRACT_PRIORITY_INTERACTIVE
        )
        return gate.run(ytdlp_extract.extract_preview, cleaned, priority=priority)
    except HTTPException:
        raise  # 429 / 504 from the gate
    except MembersOnlyError as exc:
        raise extraction_error(
            400, http_detail_for_error(exc, prefix="Could not read link", url=cleaned)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        kind, _ = classify_ytdlp_error(exc, url=cleaned)
        detail = http_detail_for_error(exc, prefix="Could not read link", url=cleaned)
        if kind == ERROR_KIND_UNKNOWN:
            logger.exception("download preview extract failed for %r", url)
            raise extraction_error(500, detail) from exc
        if kind == ERROR_KIND_NETWORK:
            raise extraction_error(502, detail) from exc
        raise extraction_error(400, detail) from exc


def _queue_status() -> DownloadQueueStatus:
    hold = download_queue.space_hold()
    return DownloadQueueStatus(
        paused=download_queue.is_paused(),
        active_count=download_queue.active_count(),
        queued_count=download_queue.queued_count(),
        held_code=hold.code if hold else None,
        held_reason=hold.reason if hold else None,
    )


@router.get("/queue/status", response_model=DownloadQueueStatus)
def queue_status():
    return _queue_status()


@router.post(
    "/queue/pause",
    response_model=DownloadQueueStatus,
    dependencies=[Depends(require_admin)],
)
def pause_queue():
    download_queue.pause_all()
    return _queue_status()


@router.post(
    "/queue/resume",
    response_model=DownloadQueueStatus,
    dependencies=[Depends(require_admin)],
)
def resume_queue():
    download_queue.resume_all()
    return _queue_status()


# How often (in 0.4 s poll ticks) the queue stream re-checks which jobs are hidden
# from its caller, on top of checking whenever a job it has not seen appears.
_HIDDEN_RECHECK_TICKS = 10


def _hidden_from_stream(user: AuthUser, job_ids: set[int]) -> set[int]:
    """The ids among ``job_ids`` whose progress ``user`` must not receive."""
    with Session(get_engine()) as session:
        jobs = session.exec(
            select(DownloadJob).where(col(DownloadJob.id).in_(job_ids))
        ).all()
        return device_access.hidden_job_ids(session, user, jobs)


@router.get("/events", response_class=RAW, responses=EVENT_STREAM)
async def queue_events(
    request: Request, user: AuthUser = Depends(current_user)
) -> StreamingResponse:
    """One EventSource for the whole download queue (avoids HTTP/1.1 socket cap).

    Another account's private device downloads are left out.
    """

    guard = StreamAuthGuard.of(request)

    async def event_stream() -> AsyncGenerator[str]:
        last_payloads: dict[int, Any] = {}
        hidden: set[int] = set()
        checked: set[int] = set()
        ticks = 0
        while not shutdown_requested(request):
            alive = await guard.tick()
            if alive is False:
                break
            if alive:
                yield STREAM_KEEPALIVE
            items = list(download_progress.progress_store.items())
            ids = {job_id for job_id, _ in items}
            if (ids - checked) or ticks % _HIDDEN_RECHECK_TICKS == 0:
                hidden = await asyncio.to_thread(_hidden_from_stream, user, ids)
                checked = ids
            ticks += 1
            for job_id, snapshot in items:
                if not isinstance(snapshot, dict) or job_id in hidden:
                    continue
                if snapshot != last_payloads.get(job_id):
                    last_payloads[job_id] = snapshot
                    payload = {"job_id": job_id, **snapshot}
                    yield f"data: {json.dumps(payload)}\n\n"
            await asyncio.sleep(0.4)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _require_destination_permission(user: AuthUser, destination: str) -> None:
    """Saving to the library needs ``download``; to the caller's device, ``offline_download``."""
    ensure_permission(
        user, "offline_download" if destination == "device" else "download"
    )


@router.post("", response_model=DownloadJobRead)
def create_download(
    payload: DownloadCreate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    _require_destination_permission(
        user, payload.destination.value if payload.destination else "library"
    )
    if not payload.url.strip():
        raise HTTPException(status_code=400, detail="URL is required")
    validate_public_url(payload.url)
    if user.allowed is not None and not parental.stream_allowed(
        session, user.allowed, user.id, youtube_video_id(payload.url)
    ):
        # Parental controls: only an allowed channel's video, to the device.
        raise CodedHTTPException(403, NOT_ALLOWED, "channel_not_allowed")

    url = clean_url(payload.url, keep_playlist=False)
    destination = payload.destination.value if payload.destination else "library"
    playlist_id = payload.playlist_id
    if playlist_id is not None:
        # Somebody else's private playlist answers 404, like everywhere else.
        playlists.get_editable(session, user, playlist_id)
        if destination != "library":
            playlist_id = None

    if is_playlist_only_url(payload.url) or is_playlist_only_url(url):
        raise HTTPException(
            status_code=400,
            detail="Paste a playlist or channel link by itself to download its videos",
        )

    quality_preset = (payload.quality_preset or "best").strip() or "best"
    yt_id = youtube_video_id(url)
    thumb = youtube_thumbnail_url(yt_id) if yt_id else None

    from ..services.job_metadata import request_job_metadata

    with download_jobs.job_mutate_lock:
        dup = download_jobs.classify_enqueue_duplicate(session, url, user)
        if dup is not None:
            code, existing_id = dup
            if playlist_id is not None and existing_id is not None:
                active = session.get(DownloadJob, existing_id)
                if active is not None and active.destination == destination:
                    if active.playlist_id is None:
                        active.playlist_id = playlist_id
                        session.add(active)
                        session.commit()
                        session.refresh(active)
                    return _enrich_jobs(session, user, [active])[0]
            raise _duplicate_error(code)

        job = DownloadJob(
            url=url,
            quality_preset=quality_preset,
            status=JobStatus.queued,
            thumbnail_url=thumb,
            title_override=(payload.title_override or "").strip() or None,
            channel_override=(payload.channel_override or "").strip() or None,
            notes_pending=(payload.notes_pending or "").strip() or None,
            normalize_volume=payload.normalize_volume,
            video_codec=normalize_video_codec(
                payload.video_codec or default_download_video_codec()
            ),
            destination=destination,
            playlist_id=playlist_id,
            paused=download_queue.is_paused(),
        )
        session.add(job)
        if destination == "library":
            catalog_skips.clear_deleted(
                session, yt_id
            )  # asked for by hand: not "deleted" now
        session.commit()
        session.refresh(job)
        follows.record_requester(session, require_id(job), user.id)
        session.commit()

    request_job_metadata(job.id)
    download_jobs.enqueue_download(require_id(job))
    return _enrich_jobs(session, user, [job])[0]


def _clip_range(
    payload: ClipCreate, ctx: AppContext, yt_id: str
) -> tuple[float, float]:
    """The clip's start and end in seconds from the broadcast start."""
    if (
        payload.start_behind_live_sec is not None
        or payload.end_behind_live_sec is not None
    ):
        if payload.start_behind_live_sec is None or payload.end_behind_live_sec is None:
            raise CodedHTTPException(400, "Give both ends of the clip", "invalid_clip")
        live = ctx.live.sessions.get(yt_id)
        start = live.broadcast_seconds(payload.start_behind_live_sec) if live else None
        end = live.broadcast_seconds(payload.end_behind_live_sec) if live else None
        if start is None or end is None:
            raise CodedHTTPException(
                409, "Play the live stream before saving a clip of it", "live_not_open"
            )
        return start, end
    if payload.start_sec is None or payload.end_sec is None:
        raise CodedHTTPException(400, "Give both ends of the clip", "invalid_clip")
    return payload.start_sec, payload.end_sec


@router.post(
    "/clips",
    response_model=DownloadJobRead,
    dependencies=[Depends(require_permission("download"))],
)
def create_clip(
    payload: ClipCreate,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Queue a clip: part of a YouTube video saved as its own library video."""
    validate_public_url(payload.url)
    url = clean_url(payload.url, keep_playlist=False)
    yt_id = youtube_video_id(url)
    if not yt_id:
        raise CodedHTTPException(400, "Clips need a YouTube video link", "invalid_url")
    start, end = _clip_range(payload, get_ctx(request), yt_id)
    if end - start < 1:
        raise CodedHTTPException(
            400, "The clip must be at least a second long", "invalid_clip"
        )
    if end - start > clips.MAX_CLIP_SEC:
        raise CodedHTTPException(
            400,
            f"A clip can be at most {int(clips.MAX_CLIP_SEC // 3600)} hours long",
            "invalid_clip",
        )
    title = (payload.title or "").strip()
    with download_jobs.job_mutate_lock:
        job = DownloadJob(
            url=url,
            quality_preset=(payload.quality_preset or "best").strip() or "best",
            status=JobStatus.queued,
            thumbnail_url=youtube_thumbnail_url(yt_id),
            title=f"{title} {clips.clip_suffix(start, end)}" if title else None,
            video_codec=normalize_video_codec(default_download_video_codec()),
            destination="library",
            paused=download_queue.is_paused(),
            clip_start_sec=start,
            clip_end_sec=end,
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        follows.record_requester(session, require_id(job), user.id)
        session.commit()
    download_jobs.enqueue_download(require_id(job))
    return _enrich_jobs(session, user, [job])[0]


@router.post("/bulk", response_model=DownloadBulkResult)
def create_downloads_bulk(
    payload: DownloadBulkCreate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
):
    _require_destination_permission(user, payload.destination.value)
    """Enqueue URLs as individual jobs without blocking on metadata extract."""
    quality = (payload.quality_preset or "best").strip() or "best"
    destination = payload.destination.value if payload.destination else "library"
    codec = normalize_video_codec(payload.video_codec or default_download_video_codec())
    job_ids: list[int] = []
    skips: list[DownloadBulkSkip] = []
    seen_urls: set[str] = set()
    seen_ids: set[str] = set()
    listed = ctx.listings.videos()

    from ..services.job_metadata import request_job_metadata

    with download_queue.filling(user.id) as stop:
        for raw in payload.urls:
            if not raw.strip():
                continue
            try:
                validate_public_url(raw)
            except UnsafeUrlError:
                skips.append(DownloadBulkSkip(url=raw.strip(), reason="invalid_url"))
                continue
            if user.allowed is not None and not parental.stream_allowed(
                session, user.allowed, user.id, youtube_video_id(raw)
            ):
                # Parental controls: only an allowed channel's video.
                raise CodedHTTPException(403, NOT_ALLOWED, "channel_not_allowed")
            if is_playlist_only_url(raw):
                skips.append(DownloadBulkSkip(url=raw.strip(), reason="playlist"))
                continue
            url = clean_url(raw, keep_playlist=False)
            if not url:
                continue
            if is_playlist_only_url(url):
                skips.append(DownloadBulkSkip(url=url, reason="playlist"))
                continue
            yt_id = youtube_video_id(url)
            identity = yt_id or url
            if url in seen_urls or identity in seen_ids:
                skips.append(DownloadBulkSkip(url=url, reason="duplicate_in_paste"))
                continue
            seen_urls.add(url)
            seen_ids.add(identity)

            with download_jobs.job_mutate_lock:
                if stop.is_set():
                    break
                dup = download_jobs.classify_enqueue_duplicate(session, url, user)
                if dup is not None:
                    code, _existing = dup
                    skips.append(DownloadBulkSkip(url=url, reason=code))
                    continue
                job = DownloadJob(
                    url=url,
                    quality_preset=quality,
                    status=JobStatus.queued,
                    **job_fields(listed.get(raw.strip())),
                    thumbnail_url=youtube_thumbnail_url(yt_id) if yt_id else None,
                    normalize_volume=payload.normalize_volume,
                    video_codec=codec,
                    destination=destination,
                    paused=download_queue.is_paused(),
                )
                session.add(job)
                if destination == "library":
                    catalog_skips.clear_deleted(session, yt_id)
                session.commit()
                session.refresh(job)
                job_id = require_id(job)
                follows.record_requester(session, job_id, user.id)
                session.commit()
            request_job_metadata(job_id)
            download_jobs.enqueue_download(job_id)
            job_ids.append(job_id)

    # Read again: some may have been cancelled since.
    left = [session.get(DownloadJob, job_id) for job_id in job_ids]
    return DownloadBulkResult(
        jobs=_enrich_jobs(session, user, [job for job in left if job is not None]),
        skipped=len(skips),
        skips=skips,
        cancelled=stop.is_set(),
    )


@router.patch(
    "/{job_id}",
    response_model=DownloadJobRead,
    dependencies=[Depends(require_permission("download"))],
)
def update_job(
    job_id: int,
    payload: DownloadJobUpdate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    job = _visible_job(session, user, job_id)
    if job.status not in (JobStatus.queued, JobStatus.downloading):
        if job.status == JobStatus.completed and job.video_id:
            data = payload.model_dump(exclude_unset=True)
            if "notes_pending" in data:
                job.notes_pending = (data["notes_pending"] or "").strip() or None
                session.add(job)
                session.commit()
                session.refresh(job)
            return _enrich_jobs(session, user, [job])[0]
        raise HTTPException(
            status_code=409, detail="Job already finished; edit the video instead"
        )
    data = payload.model_dump(exclude_unset=True)
    if "title_override" in data:
        job.title_override = (data["title_override"] or "").strip() or None
    if "channel_override" in data:
        job.channel_override = (data["channel_override"] or "").strip() or None
    if "notes_pending" in data:
        job.notes_pending = (data["notes_pending"] or "").strip() or None
    session.add(job)
    session.commit()
    session.refresh(job)
    return _enrich_jobs(session, user, [job])[0]


@router.post(
    "/{job_id}/retry",
    response_model=DownloadJobRead,
    dependencies=[Depends(require_permission("download"))],
)
def retry_job(
    job_id: int,
    payload: DownloadJobUpdate | None = Body(default=None),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Requeue a failed/cancelled job. Extra clicks return the same active job."""
    data = (payload or DownloadJobUpdate()).model_dump(exclude_unset=True)
    with download_jobs.job_mutate_lock:
        job = _visible_job(session, user, job_id)
        if job.status == JobStatus.completed:
            raise HTTPException(status_code=409, detail="Job already finished")
        if job.status in (JobStatus.queued, JobStatus.downloading):
            return _enrich_jobs(session, user, [job])[0]
        if job.status not in (JobStatus.error, JobStatus.cancelled):
            raise HTTPException(status_code=409, detail="Job is not retryable")

        if "title_override" in data:
            job.title_override = (data["title_override"] or "").strip() or None
        if "channel_override" in data:
            job.channel_override = (data["channel_override"] or "").strip() or None
        if "notes_pending" in data:
            job.notes_pending = (data["notes_pending"] or "").strip() or None

        download_jobs.prepare_job_retry(job)
        session.add(job)
        session.commit()
        session.refresh(job)

    download_jobs.enqueue_download(require_id(job))
    return _enrich_jobs(session, user, [job])[0]


@router.post(
    "/{job_id}/quality",
    response_model=DownloadJobRead,
    dependencies=[Depends(require_permission("download"))],
)
def change_job_quality(
    job_id: int,
    payload: DownloadQualityUpdate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Change resolution on an active job. In-flight work is discarded and restarted."""
    try:
        job = download_jobs.change_job_quality(
            session, job_id, payload.quality_preset, user
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _enrich_jobs(session, user, [job])[0]


@router.post("/{job_id}/cancel", response_model=DownloadJobRead)
def cancel_job(
    job_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    job = _visible_job(session, user, job_id)
    # Who may save to their device may also stop their own download to it.
    if not (
        user.can("offline_download")
        and device_access.is_own_device_job(session, user, job)
    ):
        ensure_permission(user, "download")
    if job.status in (JobStatus.completed, JobStatus.cancelled):
        raise HTTPException(status_code=409, detail="Job already finished")
    was_downloading = job.status == JobStatus.downloading
    download_queue.cancel_job(job_id)
    if was_downloading:
        import time

        for _ in range(20):
            time.sleep(0.25)
            session.expire_all()
            current = session.get(DownloadJob, job_id)
            if current is None:
                raise HTTPException(status_code=404, detail="Job not found")
            job = current
            if job.status != JobStatus.downloading:
                break
    session.refresh(job)
    return _enrich_jobs(session, user, [job])[0]


@router.post(
    "/cancel-waiting",
    response_model=DownloadsCancelled,
    dependencies=[Depends(require_permission("download"))],
)
def cancel_waiting_jobs(
    session: Session = Depends(get_session), user: AuthUser = Depends(current_user)
):
    """Empty the queue (an administrator), or take one's own downloads off it."""
    return DownloadsCancelled(cancelled=download_jobs.cancel_waiting(session, user))


@router.post(
    "/waiting-quality",
    response_model=DownloadsChanged,
    dependencies=[Depends(require_permission("download"))],
)
def change_waiting_quality(
    payload: DownloadQualityUpdate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """One quality for all waiting downloads (a member: their own)."""
    try:
        changed = download_jobs.change_waiting_quality(
            session, payload.quality_preset, user
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DownloadsChanged(changed=changed)


@router.post(
    "/{job_id}/move",
    response_model=DownloadJobRead,
    dependencies=[Depends(require_permission("download"))],
)
def move_job(
    job_id: int,
    payload: DownloadMove,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Change when a waiting download gets its turn."""
    job = _visible_job(session, user, job_id)
    after = session.get(DownloadJob, payload.after_id) if payload.after_id else None
    # Another account's private download answers like one that is gone.
    hidden = after is not None and not device_access.can_access(session, user, after)
    if hidden or not download_jobs.move_in_queue(session, job_id, payload.after_id):
        raise CodedHTTPException(
            409, "The queue has changed, so nothing was moved", "queue_changed"
        )
    session.refresh(job)
    return _enrich_jobs(session, user, [job])[0]


@router.post(
    "/dismiss-finished",
    response_model=DownloadsCleared,
    dependencies=[Depends(require_permission("download"))],
)
def dismiss_finished_jobs(
    everyone: bool = False,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Remove completed, failed, and cancelled jobs from the list.

    Those other people asked for stay, unless an administrator says ``everyone``.
    """
    cleared, others = download_jobs.clear_finished(session, user, everyone=everyone)
    return DownloadsCleared(cleared=cleared, others=others)


@router.delete(
    "/{job_id}", status_code=204, dependencies=[Depends(require_permission("download"))]
)
def dismiss_job(
    job_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    job = _visible_job(session, user, job_id)
    if job.status not in (JobStatus.completed, JobStatus.error, JobStatus.cancelled):
        raise HTTPException(
            status_code=409,
            detail="Only finished jobs can be removed from the list",
        )
    # The list is everyone's, so this has the rule of clearing it.
    if not user.is_admin and download_jobs.of_others(session, user, [job]):
        raise CodedHTTPException(
            403,
            "Only who asked for this download, or an administrator, can remove it",
            "not_your_download",
        )
    if job.destination == DownloadDestination.device.value:
        download_staging.cleanup_device_job_files(require_id(job), job.device_file_path)
    session.delete(job)
    session.commit()
    download_progress.progress_store.pop(job_id, None)
    return Response(status_code=204)


@router.get("", response_model=list[DownloadJobRead])
def list_jobs(
    session: Session = Depends(get_session), user: AuthUser = Depends(current_user)
):
    active = list(
        session.exec(
            select(DownloadJob)
            .where(
                col(DownloadJob.status).in_([JobStatus.queued, JobStatus.downloading])
            )
            .order_by(queue_rank())
        ).all()
    )
    recent = list(
        session.exec(
            select(DownloadJob)
            .where(
                col(DownloadJob.status).in_(
                    [JobStatus.completed, JobStatus.error, JobStatus.cancelled]
                )
            )
            .order_by(col(DownloadJob.created_at).desc())
            .limit(40)
        ).all()
    )
    seen = {job.id for job in active}
    jobs = active + [job for job in recent if job.id not in seen]
    hidden = device_access.hidden_job_ids(session, user, jobs)
    return _enrich_jobs(session, user, [job for job in jobs if job.id not in hidden])


@router.get("/{job_id}", response_model=DownloadJobRead)
def get_job(
    job_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    return _enrich_jobs(session, user, [_visible_job(session, user, job_id)])[0]


@router.get(
    "/{job_id}/file",
    response_class=RAW,
    responses=FILE_DOWNLOAD,
    dependencies=[Depends(require_permission("offline_download"))],
)
def download_device_file(
    job_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Serve an ephemeral device-destination download as a browser attachment.

    Another account's download is a 404 unless that account shares its downloads,
    and so is one of an account that was removed. Administrators get every one.
    """
    job = _visible_job(session, user, job_id)
    if job.destination != DownloadDestination.device.value:
        raise HTTPException(status_code=409, detail="Job is not a device download")
    if job.status != JobStatus.completed or not job.device_file_path:
        raise HTTPException(status_code=409, detail="File not ready")

    rel = job.device_file_path.replace("\\", "/")
    if not download_staging.is_device_staging_path(rel):
        raise HTTPException(status_code=404, detail="File not found")

    path = (get_paths().downloads / rel).resolve()
    try:
        path.relative_to(get_paths().downloads.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="File not found") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    title = (job.title_override or job.title or path.stem).strip() or "video"
    filename = f"{safe_filename(title)}{path.suffix.lower()}"
    content_type = _CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
    # Its owner may stop sharing it, or another account use this browser next.
    return FileResponse(
        path, media_type=content_type, filename=filename, headers=ASK_EACH_TIME
    )


@router.get(
    "/{job_id}/thumbnail",
    response_class=RAW,
    responses={**IMAGE_JPEG, 404: {"description": "No thumbnail"}},
    dependencies=[Depends(require_permission("offline_download"))],
)
def device_thumbnail(
    job_id: int,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """The picture of a finished device-destination download, kept with its file.

    The app cannot read it from the site itself: its CSP allows no such request.
    """
    _visible_job(session, user, job_id)
    path = download_staging.device_thumbnail_path(job_id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No thumbnail")
    return private_file(request, path, "image/jpeg")


@router.get(
    "/{job_id}/subtitles/{lang}",
    response_class=RAW,
    responses=SUBTITLES,
    dependencies=[Depends(require_permission("offline_download"))],
)
def device_subtitles(
    job_id: int,
    lang: str,
    request: Request,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Subtitles of a finished device-destination download, kept with its file."""
    path = _device_subtitles(_visible_job(session, user, job_id)).get(lang)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Subtitle not found")
    return private_file(request, path, "text/vtt")


_TERMINAL_STATUSES = (JobStatus.completed, JobStatus.error, JobStatus.cancelled)
# Re-check the database this often (in poll ticks) so a stream cannot outlive a job
# whose final progress snapshot was never published.
_JOB_STATUS_RECHECK_TICKS = 10


def _job_status(job_id: int, user: AuthUser | None = None) -> JobStatus | None:
    """The job's status; ``None`` if it is gone (or hidden from ``user``)."""
    with Session(get_engine()) as session:
        job = session.get(DownloadJob, job_id)
        if job is None or (
            user is not None and not device_access.can_access(session, user, job)
        ):
            return None
        return job.status


@router.get("/{job_id}/events", response_class=RAW, responses=EVENT_STREAM)
async def job_events(
    job_id: int, request: Request, user: AuthUser = Depends(current_user)
) -> StreamingResponse:
    """Progress stream for one job: 404 for an unknown job, closes once it finishes."""
    if await asyncio.to_thread(_job_status, job_id, user) is None:
        raise HTTPException(status_code=404, detail="Job not found")

    guard = StreamAuthGuard.of(request)

    async def event_stream() -> AsyncGenerator[str]:
        last_payload = None
        ticks = 0
        while not shutdown_requested(request):
            alive = await guard.tick()
            if alive is False:
                break
            if alive:
                yield STREAM_KEEPALIVE
            snapshot = download_progress.progress_store.get(job_id)
            if snapshot is not None and snapshot != last_payload:
                last_payload = snapshot
                yield f"data: {json.dumps(snapshot)}\n\n"
                if snapshot.get("status") in {"completed", "error", "cancelled"}:
                    break
            if ticks % _JOB_STATUS_RECHECK_TICKS == 0:
                status = await asyncio.to_thread(_job_status, job_id)
                if status is None or status in _TERMINAL_STATUSES:
                    if last_payload is None and status is not None:
                        yield f"data: {json.dumps({'status': status.value})}\n\n"
                    break
            ticks += 1
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
