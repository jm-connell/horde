"""``GET /api/stats/summary``: library, queue and system numbers for dashboards.

Aggregates only (counts, sums, sizes, flags): no titles, channel names or user
names, because the monitoring token reads this. Built from the same services as
the Storage panel (``library_usage``), the queue status, ``/api/ready`` and the
metrics, plus a few ``COUNT``/``SUM`` queries, then kept for ``TTL_SEC`` so a
dashboard polling every few seconds costs one build per window. The YouTube
state is read from memory (the workers' back-offs, the last failed request). The thumbnail
folder is the one thing measured by walking the disk; its size is kept for
``THUMBNAIL_TTL_SEC``.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psutil
from fastapi import FastAPI
from sqlalchemy import and_, case, distinct, func
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from ..context import AppContext
from ..models import (
    AiJob,
    AiJobStatus,
    DownloadJob,
    JobStatus,
    KbVideo,
    UserWatchTime,
    Video,
    utcnow,
)
from ..response_schemas import StatsSummary
from . import app_settings, follows, updates
from .backup import schedule as backup_schedule
from .extract_failure import youtube_resume_at
from .health import build_readiness, health_cache
from .knowledge import captions
from .library_usage import library_usage, thumbnail_bytes
from .ytdlp_common import cookie_configured, get_last_extract_failure

logger = logging.getLogger(__name__)

TTL_SEC = 20.0
THUMBNAIL_TTL_SEC = 10 * 60.0


class SummaryCache:
    """The last summary and the thumbnail folder size. One per app (``app.state``)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._summary: StatsSummary | None = None
        self._summary_at = 0.0
        self._thumbnails: int | None = None
        self._thumbnails_at = 0.0

    def get(self, app: FastAPI, ctx: AppContext) -> StatsSummary:
        # One build at a time: pollers that arrive together share it.
        with self._lock:
            now = self._clock()
            if self._summary is None or now - self._summary_at >= TTL_SEC:
                if (
                    self._thumbnails is None
                    or now - self._thumbnails_at >= THUMBNAIL_TTL_SEC
                ):
                    self._thumbnails = thumbnail_bytes()
                    self._thumbnails_at = now
                self._summary = build_summary(app, ctx, self._thumbnails)
                self._summary_at = now
            return self._summary


def summary_cache(app: FastAPI) -> SummaryCache:
    cache = getattr(app.state, "stats_summary_cache", None)
    if cache is None:
        cache = app.state.stats_summary_cache = SummaryCache()
    return cache


def _disk(path: Path) -> tuple[int, int] | None:
    """Free and total bytes of the volume holding ``path``."""
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        logger.debug("disk usage unavailable for %s", path, exc_info=True)
        return None
    return usage.free, usage.total


def _library(session: Session, thumbnails: int) -> dict[str, Any]:
    usage = library_usage(session, thumbnails=thumbnails)
    now = utcnow()
    shown = col(Video.needs_review) == False  # noqa: E712 - SQL column comparison, not a Python truth test
    added = col(Video.added_at)

    def shown_count(*conditions: Any) -> Any:
        """How many shown videos meet ``conditions`` (in the one pass over ``videos``)."""
        return func.coalesce(func.sum(case((and_(shown, *conditions), 1))), 0)

    # One pass: the shown videos' channels, running time and recent additions,
    # and the downloads still waiting in Review.
    # SQLAlchemy's select: SQLModel's is typed for up to four columns.
    channels, duration, added_24h, added_7d, review_pending = session.execute(
        sa_select(
            func.count(distinct(case((shown, col(Video.channel))))),
            func.coalesce(func.sum(case((shown, col(Video.duration_sec)))), 0),
            shown_count(added >= now - timedelta(days=1)),
            shown_count(added >= now - timedelta(days=7)),
            func.coalesce(func.sum(case((shown, 0), else_=1)), 0),
        )
    ).one()
    return {
        "video_count": usage.video_count,
        "review_pending": int(review_pending or 0),
        "channel_count": int(channels),
        "total_duration_seconds": int(duration or 0),
        "video_bytes": usage.video_bytes,
        "total_bytes": usage.total_bytes,
        "trash_bytes": usage.trash_bytes,
        "added_24h": int(added_24h),
        "added_7d": int(added_7d),
    }


def _downloads(session: Session, ctx: AppContext) -> dict[str, Any]:
    queue = ctx.download_queue
    hold = queue.space_hold()
    failed = session.scalar(
        select(func.count(col(DownloadJob.id))).where(
            col(DownloadJob.status) == JobStatus.error
        )
    )
    completed_24h = session.scalar(
        select(func.count(col(DownloadJob.id)))
        .join(Video, col(Video.id) == col(DownloadJob.video_id))
        .where(
            col(DownloadJob.status) == JobStatus.completed,
            col(Video.added_at) >= utcnow() - timedelta(days=1),
        )
    )
    return {
        "active": queue.active_count(),
        "queued": queue.queued_count(),
        "failed": int(failed or 0),
        "completed_24h": int(completed_24h or 0),
        "paused": queue.is_paused(),
        "held_code": hold.code if hold else None,
    }


def _watch(session: Session) -> dict[str, Any]:
    seconds, finished = session.exec(
        select(
            func.coalesce(func.sum(col(UserWatchTime.seconds)), 0),
            func.coalesce(func.sum(col(UserWatchTime.finished)), 0),
        ).where(col(UserWatchTime.hour_start) >= utcnow() - timedelta(days=7))
    ).one()
    return {"watch_seconds_7d": int(seconds), "videos_finished_7d": int(finished)}


def _ai(session: Session) -> dict[str, Any]:
    jobs = dict(
        session.exec(
            select(col(AiJob.status), func.count())
            .where(col(AiJob.status).in_([AiJobStatus.queued, AiJobStatus.running]))
            .group_by(col(AiJob.status))
        ).all()
    )
    indexed = session.scalar(
        select(func.count(col(KbVideo.id))).where(
            col(KbVideo.fetch_status) == captions.FETCHED
        )
    )
    return {
        "jobs_queued": int(jobs.get(AiJobStatus.queued, 0)),
        "jobs_running": int(jobs.get(AiJobStatus.running, 0)),
        "videos_indexed": int(indexed or 0),
    }


def _process() -> tuple[int, int | None]:
    """Seconds since this process started, and its resident memory."""
    try:
        proc = psutil.Process()
        return max(0, int(time.time() - proc.create_time())), proc.memory_info().rss
    except psutil.Error:
        logger.debug("process start time or memory unavailable", exc_info=True)
        return 0, None


def _youtube(app: FastAPI, ctx: AppContext) -> dict[str, Any]:
    resume = youtube_resume_at(ctx)
    now = datetime.now(UTC)
    failure = get_last_extract_failure()
    failure_age = None
    if failure is not None:
        try:
            at = datetime.fromisoformat(str(failure.get("at")))
            failure_age = max(0, int((now - at).total_seconds()))
        except ValueError:
            logger.debug("unreadable extract failure time %r", failure.get("at"))
    pot = health_cache(app).pot_status()
    pot_status = pot.get("status") if pot else None
    return {
        "paused": resume is not None,
        "paused_seconds_left": max(0, int((resume - now).total_seconds()))
        if resume
        else 0,
        "last_failure_kind": failure.get("kind") if failure else None,
        "last_failure_age_seconds": failure_age,
        "cookies_configured": cookie_configured(),
        "pot_provider_up": None
        if pot_status in (None, "pending")
        else pot_status == "ok",
    }


def _system(app: FastAPI, ctx: AppContext) -> dict[str, Any]:
    cache = health_cache(app)
    readiness = build_readiness(app, ctx.engine, cache.head_revision)
    try:
        latest = backup_schedule.newest_archive(ctx.paths)
    except app_settings.SettingsError, OSError:
        logger.debug("the newest backup is unavailable for the summary", exc_info=True)
        latest = None
    backup_age = None
    if latest is not None:
        try:
            backup_age = max(0, int(time.time() - latest.stat().st_mtime))
        except OSError:
            logger.debug("could not stat %s", latest, exc_info=True)
    uptime, rss = _process()
    return {
        "version": updates.current_version(cache.git_sha),
        "update_available": updates.cached_update_available(),
        "uptime_seconds": uptime,
        "memory_rss_bytes": rss,
        "storage_warning": bool(getattr(app.state, "storage_warning", None)),
        "ready": readiness.ready,
        "workers_down": sum(1 for ok in readiness.workers.values() if not ok),
        "last_backup_age_seconds": backup_age,
    }


def build_summary(app: FastAPI, ctx: AppContext, thumbnails: int) -> StatsSummary:
    """Every number, computed now (``SummaryCache.get`` is the cached way in)."""
    downloads_disk = _disk(ctx.paths.downloads)
    data_disk = _disk(ctx.paths.data)
    live = ctx.live
    with Session(ctx.engine) as session:
        library = _library(session, thumbnails)
        downloads = _downloads(session, ctx)
        followed = len(follows.all_followed_urls(session))
        watch = _watch(session)
        ai = _ai(session)
    return StatsSummary.model_validate(
        {
            "library": library,
            "disk": {
                "downloads_free_bytes": downloads_disk[0] if downloads_disk else None,
                "downloads_total_bytes": downloads_disk[1] if downloads_disk else None,
                "data_free_bytes": data_disk[0] if data_disk else None,
            },
            "downloads": downloads,
            "live": {
                "followed_channels": followed,
                "live_now": len(live.directory.live()),
                "recording_now": len(live.sessions.sessions()),
            },
            "watch": watch,
            "ai": ai,
            "youtube": _youtube(app, ctx),
            "system": _system(app, ctx),
            "generated_at": utcnow(),
        }
    )
