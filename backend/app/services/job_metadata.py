"""Look queued downloads up: their title, thumbnail and qualities.

A whole channel in the queue is thousands of lookups, and YouTube takes that many in
a row for a robot. So only the front of the queue is looked up at once; the rest
follows slowly, in queue order.
"""

from __future__ import annotations

import logging
import threading
import time

from sqlmodel import Session, col, select

from ..context import current, get_engine
from ..models import DownloadJob, JobOrigin, JobStatus
from .playlist_listings import job_fields
from .url_clean import youtube_thumbnail_url, youtube_video_id
from .workers import BackgroundWorker
from .ytdlp_common import (
    ERROR_KIND_BOT,
    ERROR_KIND_RATE_LIMIT,
    EXTRACT_PRIORITY_BACKGROUND,
    classify_ytdlp_error,
)
from .ytdlp_extract import extract_preview, is_youtube_short_entry, is_youtube_short_url
from .ytdlp_formats import quality_from_preview

logger = logging.getLogger(__name__)

#: Downloads at the front of the queue that are looked up without waiting.
AHEAD = 20
#: Between two lookups further back: 120 an hour, which leaves YouTube's patience
#: for the downloads themselves.
SPACING_SEC = 30.0
#: After a rate limit or a bot check.
BACK_OFF_SEC = 900.0
#: The queue is read again at least this often.
_IDLE_SEC = 60.0


class JobLookups:
    """Which queued download is looked up next, and when."""

    def __init__(self) -> None:
        self.wake = threading.Event()
        self._lock = threading.Lock()
        #: Looked up, with or without success, since the start.
        self._done: set[int] = set()
        self._last_at: float | None = None
        self._blocked_until = 0.0

    def is_done(self, job_id: int) -> bool:
        with self._lock:
            return job_id in self._done

    def next(self, session: Session, now: float) -> tuple[int | None, float]:
        """The job to look up now, or None and the seconds until one may be."""
        from .downloads.queue import queue_rank

        rows = session.exec(
            select(
                DownloadJob.id, DownloadJob.title, DownloadJob.available_presets_json
            )
            .where(
                col(DownloadJob.status).in_([JobStatus.queued, JobStatus.downloading])
            )
            .order_by(queue_rank())
        ).all()
        with self._lock:
            self._done &= {job_id for job_id, _title, _presets in rows if job_id}
            if now < self._blocked_until:
                return None, self._blocked_until - now
            pending = [
                (place, job_id, bool(title))
                for place, (job_id, title, presets) in enumerate(rows)
                if job_id is not None
                and not (title and presets)
                and job_id not in self._done
            ]
            if not pending:
                return None, _IDLE_SEC
            front = [job_id for place, job_id, _titled in pending if place < AHEAD]
            if front:
                return front[0], 0.0
            # Just added on their own: the page has nothing to call them by yet.
            untitled = [job_id for _place, job_id, titled in pending if not titled]
            if untitled and len(untitled) <= AHEAD:
                return untitled[0], 0.0
            due = 0.0 if self._last_at is None else self._last_at + SPACING_SEC
            if now < due:
                return None, due - now
            return pending[0][1], 0.0

    def finish(self, job_id: int, now: float, *, blocked: bool) -> None:
        with self._lock:
            self._last_at = now
            if blocked:
                self._blocked_until = now + BACK_OFF_SEC
            else:
                self._done.add(job_id)


def request_job_metadata(job_id: int | None) -> None:
    """A download was queued: see whether it is to be looked up now."""
    if job_id is not None:
        current().lookups.wake.set()


def create_worker() -> BackgroundWorker:
    """The worker. It reads the queue itself, so nothing is lost on a restart."""
    lookups = current().lookups
    return BackgroundWorker("job-metadata", _loop, on_stop=lookups.wake.set)


def _loop(worker: BackgroundWorker) -> None:
    lookups = current().lookups
    while True:
        # Cleared before the check: a stop in between would be slept through.
        lookups.wake.clear()
        if worker.stopping:
            return
        try:
            with Session(get_engine()) as session:
                job_id, wait = lookups.next(session, time.monotonic())
        except Exception:
            logger.warning("could not read the queue for lookups", exc_info=True)
            job_id, wait = None, _IDLE_SEC
        if job_id is None:
            lookups.wake.wait(min(wait, _IDLE_SEC))
            continue
        blocked = False
        try:
            blocked = _fill_job(job_id)
        except Exception:
            logger.debug("job metadata fill failed for %s", job_id, exc_info=True)
        lookups.finish(job_id, time.monotonic(), blocked=blocked)
        if blocked:
            logger.info("lookups of queued downloads pause: YouTube objects")
        else:
            _tell_looked_up(job_id)


def _tell_looked_up(job_id: int) -> None:
    from .downloads.progress import progress_store

    if (progress_store.get(job_id) or {}).get("status") != "skipped":
        progress_store.merge(job_id, {"looked_up": True})


def _fill_job(job_id: int) -> bool:
    """Look one job up. True when YouTube refused, and not only this video."""
    from .downloads.progress import progress_store

    with Session(get_engine()) as session:
        job = session.get(DownloadJob, job_id)
        if job is None or job.status not in (JobStatus.queued, JobStatus.downloading):
            return False
        url = job.url
        has_title = bool((job.title or "").strip())
        has_presets = bool(job.available_presets_json)
        requested = job.quality_preset or "best"
        # A video someone picked is downloaded even when it is a Short.
        drop_shorts = job.origin != JobOrigin.manual.value

    if drop_shorts and is_youtube_short_url(url):
        _drop_short(job_id, url)
        return False

    if has_title and has_presets:
        return False

    try:
        preview = extract_preview(url, priority=EXTRACT_PRIORITY_BACKGROUND)
    except Exception as exc:
        logger.debug("job metadata extract failed for %s", job_id, exc_info=True)
        kind, _message = classify_ytdlp_error(exc, url=url)
        return kind in (ERROR_KIND_RATE_LIMIT, ERROR_KIND_BOT)

    if drop_shorts and is_youtube_short_entry(
        {
            **(preview if isinstance(preview, dict) else {}),
            "url": url,
            "webpage_url": url,
        }
    ):
        _drop_short(job_id, url)
        return False

    if not isinstance(preview, dict) or preview.get("is_playlist"):
        return False

    resolved, presets_json = quality_from_preview(requested, preview)
    yt_id = preview.get("id") or youtube_video_id(url)
    thumb = preview.get("thumbnail_url")
    if not thumb and yt_id:
        thumb = youtube_thumbnail_url(str(yt_id))

    with Session(get_engine()) as session:
        job = session.get(DownloadJob, job_id)
        if job is None or job.status not in (JobStatus.queued, JobStatus.downloading):
            return False
        if not (job.title or "").strip():
            job.title = preview.get("title") or job.title
        if not (job.channel or "").strip():
            job.channel = preview.get("channel") or job.channel
        if not job.thumbnail_url and thumb:
            job.thumbnail_url = thumb
        if presets_json:
            job.available_presets_json = presets_json
        for field, value in job_fields(preview).items():
            if getattr(job, field) is None and value is not None:
                setattr(job, field, value)
        if (job.quality_preset or "best") == "best" and resolved != "best":
            job.quality_preset = resolved
        session.add(job)
        session.commit()
        session.refresh(job)
        snap_title = job.title_override or job.title
        snap_channel = job.channel_override or job.channel
        snap_thumb = job.thumbnail_url
        snap_preset = job.quality_preset
        facts = {
            "view_count": job.view_count,
            "duration_sec": job.duration_sec,
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        }

    progress_store.merge(
        job_id,
        {
            "title": snap_title,
            "channel": snap_channel,
            "thumbnail_url": snap_thumb,
            "quality_preset": snap_preset,
            "available_presets": preview.get("available_presets") or [],
            **facts,
        },
    )
    return False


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
