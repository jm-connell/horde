"""Fill title/thumbnail/presets for cheap-enqueued download jobs."""

from __future__ import annotations

import logging
import queue

from sqlmodel import Session, select

from ..context import get_engine
from ..models import DownloadJob, JobOrigin, JobStatus
from .url_clean import youtube_thumbnail_url, youtube_video_id
from .workers import BackgroundWorker
from .ytdlp_common import EXTRACT_PRIORITY_BACKGROUND
from .ytdlp_extract import extract_preview, is_youtube_short_entry, is_youtube_short_url
from .ytdlp_formats import quality_from_preview

logger = logging.getLogger(__name__)

_pending: queue.Queue[int] = queue.Queue()
_STOP_SENTINEL = -1


def request_job_metadata(job_id: int | None) -> None:
    if job_id is None:
        return
    _pending.put(job_id)


def create_worker() -> BackgroundWorker:
    """The worker; call ``rehydrate_pending()`` once it is registered."""
    return BackgroundWorker(
        "job-metadata", _loop, on_stop=lambda: _pending.put(_STOP_SENTINEL)
    )


def rehydrate_pending() -> int:
    """Re-queue metadata fills lost on restart (the queue is in memory only)."""
    with Session(get_engine()) as session:
        ids = session.exec(
            select(DownloadJob.id).where(
                DownloadJob.status == JobStatus.queued,
                (DownloadJob.title == None)  # noqa: E711 - SQL IS NULL
                | (DownloadJob.title == "")
                | (DownloadJob.available_presets_json == None),  # noqa: E711 - SQL column comparison, not a Python truth test
            )
        ).all()
    for job_id in ids:
        request_job_metadata(job_id)
    if ids:
        logger.info("requeued metadata for %d queued download job(s)", len(ids))
    return len(ids)


def _loop(worker: BackgroundWorker) -> None:
    while not worker.stopping:
        try:
            job_id = _pending.get(timeout=1.0)
        except queue.Empty:
            continue
        if job_id < 0 or worker.stopping:
            continue
        try:
            _fill_job(job_id)
        except Exception:
            logger.debug("job metadata fill failed for %s", job_id, exc_info=True)


def _fill_job(job_id: int) -> None:
    from .downloads.progress import progress_store

    with Session(get_engine()) as session:
        job = session.get(DownloadJob, job_id)
        if job is None or job.status not in (JobStatus.queued, JobStatus.downloading):
            return
        url = job.url
        has_title = bool((job.title or "").strip())
        has_presets = bool(job.available_presets_json)
        requested = job.quality_preset or "best"
        # A video someone picked is downloaded even when it is a Short.
        drop_shorts = job.origin != JobOrigin.manual.value

    if drop_shorts and is_youtube_short_url(url):
        _drop_short(job_id, url)
        return

    if has_title and has_presets:
        return

    try:
        preview = extract_preview(url, priority=EXTRACT_PRIORITY_BACKGROUND)
    except Exception:
        logger.debug("job metadata extract failed for %s", job_id, exc_info=True)
        return

    if drop_shorts and is_youtube_short_entry(
        {
            **(preview if isinstance(preview, dict) else {}),
            "url": url,
            "webpage_url": url,
        }
    ):
        _drop_short(job_id, url)
        return

    if not isinstance(preview, dict) or preview.get("is_playlist"):
        return

    resolved, presets_json = quality_from_preview(requested, preview)
    yt_id = preview.get("id") or youtube_video_id(url)
    thumb = preview.get("thumbnail_url")
    if not thumb and yt_id:
        thumb = youtube_thumbnail_url(str(yt_id))

    with Session(get_engine()) as session:
        job = session.get(DownloadJob, job_id)
        if job is None or job.status not in (JobStatus.queued, JobStatus.downloading):
            return
        if not (job.title or "").strip():
            job.title = preview.get("title") or job.title
        if not (job.channel or "").strip():
            job.channel = preview.get("channel") or job.channel
        if not job.thumbnail_url and thumb:
            job.thumbnail_url = thumb
        if presets_json:
            job.available_presets_json = presets_json
        if (job.quality_preset or "best") == "best" and resolved != "best":
            job.quality_preset = resolved
        session.add(job)
        session.commit()
        session.refresh(job)
        snap_title = job.title_override or job.title
        snap_channel = job.channel_override or job.channel
        snap_thumb = job.thumbnail_url
        snap_preset = job.quality_preset

    progress_store.merge(
        job_id,
        {
            "title": snap_title,
            "channel": snap_channel,
            "thumbnail_url": snap_thumb,
            "quality_preset": snap_preset,
            "available_presets": preview.get("available_presets") or [],
        },
    )


def _drop_short(job_id: int, url: str) -> None:
    from .downloads.progress import progress_store
    from .downloads.queue import download_queue

    if download_queue.is_running(job_id):
        # The download makes the same check before it fetches anything, and
        # drops the job itself. Stopping it here would report "Cancelled".
        return
    download_queue.cancel_job(job_id)
    with Session(get_engine()) as session:
        job = session.get(DownloadJob, job_id)
        if job is None:
            progress_store[job_id] = {
                "status": "skipped",
                "reason": "shorts",
            }
            return
        if job.status in (JobStatus.queued, JobStatus.cancelled):
            session.delete(job)
            session.commit()
    progress_store[job_id] = {
        "status": "skipped",
        "reason": "shorts",
        "url": url,
    }
