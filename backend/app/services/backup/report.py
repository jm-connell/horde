"""Which restored videos are not on disk, why, and queuing them again.

The report is computed live, with no table of its own: every ``missing`` video
with its newest replace job (``download_jobs.replace_video_id``). Each gets one
reason. **Queue all** and **Retry failed** create replace jobs through the same
builder as the per-video redownload route.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, get_args

from sqlalchemy import func
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from ...config import AUDIO_EXTENSIONS
from ...models import DownloadJob, JobStatus, Video, VideoStatus, require_id
from ..downloads.jobs import enqueue_download, job_mutate_lock
from ..pagination import PageRequest, offset_cursor
from ..paths import effective_source_url, redownload_url
from ..ytdlp_formats import (
    PRESET_MAX_HEIGHT,
    default_download_video_codec,
    normalize_video_codec,
)

logger = logging.getLogger(__name__)

__all__ = [
    "REASONS",
    "Reason",
    "ReportItem",
    "ReportTotals",
    "new_replace_job",
    "preset_for_height",
    "queue_missing",
    "report",
    "report_counts",
    "report_totals",
]

Reason = Literal["unrecoverable", "not_queued", "downloading", "failed"]
#: The order the report lists them in.
REASONS: tuple[Reason, ...] = get_args(Reason)
DEFAULT_PRESET = "best"
REPORT_SORT = "restore-report"

_ACTIVE = (JobStatus.queued, JobStatus.downloading)
#: Ids per ``IN (...)``: well under SQLite's bound-parameter limit.
_IN_CHUNK = 900


@dataclass(frozen=True)
class ReportItem:
    video_id: int
    title: str
    channel: str | None
    reason: Reason
    error: str | None
    error_kind: str | None
    size: int | None


@dataclass(frozen=True)
class _Row:
    item: ReportItem
    height_px: int | None
    file_path: str


def _reason(source: str | None, status: JobStatus | None) -> Reason:
    if status in _ACTIVE:
        return "downloading"
    if status == JobStatus.error:
        return "failed"
    if source is None:
        return "unrecoverable"
    return "not_queued"


def _rows(session: Session) -> list[_Row]:
    """Every missing video with its reason, in report order."""
    newest = (
        select(
            col(DownloadJob.replace_video_id).label("video_id"),
            func.max(col(DownloadJob.id)).label("job_id"),
        )
        .where(col(DownloadJob.replace_video_id).is_not(None))
        .group_by(col(DownloadJob.replace_video_id))
        .subquery()
    )
    query = (
        sa_select(
            col(Video.id),
            col(Video.title),
            col(Video.channel),
            col(Video.file_size),
            col(Video.source_url),
            col(Video.file_path),
            col(Video.height_px),
            col(DownloadJob.status),
            col(DownloadJob.error),
            col(DownloadJob.error_kind),
        )
        .where(col(Video.status) == VideoStatus.missing)
        .outerjoin(newest, newest.c.video_id == col(Video.id))
        .outerjoin(DownloadJob, col(DownloadJob.id) == newest.c.job_id)
    )
    rows = []
    for (
        video_id,
        title,
        channel,
        size,
        source_url,
        file_path,
        height,
        status,
        error,
        error_kind,
    ) in session.execute(query).all():
        reason = _reason(redownload_url(source_url, file_path), status)
        failed = reason == "failed"
        item = ReportItem(
            video_id=video_id,
            title=title,
            channel=channel,
            reason=reason,
            error=error if failed else None,
            error_kind=error_kind if failed else None,
            size=size,
        )
        rows.append(_Row(item, height, file_path))
    rows.sort(
        key=lambda r: (
            REASONS.index(r.item.reason),
            r.item.title.casefold(),
            r.item.video_id,
        )
    )
    return rows


def report(
    session: Session, *, reason: Reason | None, page: PageRequest
) -> tuple[list[ReportItem], str | None]:
    """One page of the report (offset paging), optionally of one reason."""
    items = [
        r.item for r in _rows(session) if reason is None or r.item.reason == reason
    ]
    start = page.offset if page.kind == "offset" else 0
    chunk = items[start : start + page.fetch]
    next_cursor = None
    if len(chunk) > page.limit:
        chunk = chunk[: page.limit]
        next_cursor = offset_cursor(
            sort=REPORT_SORT, order=reason or "all", offset=start + page.limit
        )
    return chunk, next_cursor


@dataclass(frozen=True)
class ReportTotals:
    counts: dict[Reason, int]
    #: The known file sizes added up (a video whose size is unknown adds 0).
    sizes: dict[Reason, int]


def report_totals(session: Session) -> ReportTotals:
    counts: dict[Reason, int] = dict.fromkeys(REASONS, 0)
    sizes: dict[Reason, int] = dict.fromkeys(REASONS, 0)
    for row in _rows(session):
        counts[row.item.reason] += 1
        sizes[row.item.reason] += row.item.size or 0
    return ReportTotals(counts, sizes)


def report_counts(session: Session) -> dict[Reason, int]:
    return report_totals(session).counts


def preset_for_height(height_px: int | None) -> str:
    """The quality preset nearest the video's old height (the lower one on a
    tie); the default when the height is unknown."""
    if not height_px or height_px <= 0:
        return DEFAULT_PRESET
    sized = [(h, name) for name, h in PRESET_MAX_HEIGHT.items() if h is not None]
    return min(sized, key=lambda hn: (abs(hn[0] - height_px), hn[0]))[1]


def _preset_for(row: _Row) -> str:
    if PurePosixPath(row.file_path).suffix.lower() in AUDIO_EXTENSIONS:
        return "audio"
    return preset_for_height(row.height_px)


def new_replace_job(
    video: Video, *, quality_preset: str, normalize_volume: bool, video_codec: str
) -> DownloadJob:
    """A queued job that downloads ``video`` again into its row. The old file, if
    any, stays until the new one is in place. ``ValueError`` when the video has
    no source to download from."""
    source_url = effective_source_url(video)
    if source_url is None:
        raise ValueError(f"video {video.id} has no source URL")
    return DownloadJob(
        url=source_url,
        quality_preset=quality_preset,
        status=JobStatus.queued,
        title=video.title,
        channel=video.channel,
        title_override=video.title,
        channel_override=video.channel,
        normalize_volume=normalize_volume,
        video_codec=video_codec,
        replace_video_id=require_id(video),
    )


def queue_missing(session: Session, *, only_failed: bool) -> int:
    """Queue a download of every video not queued yet (or, with ``only_failed``,
    of every one whose last attempt failed). Returns how many were queued."""
    wanted: Reason = "failed" if only_failed else "not_queued"
    codec = normalize_video_codec(default_download_video_codec())
    with job_mutate_lock:
        rows = [r for r in _rows(session) if r.item.reason == wanted]
        presets = {r.item.video_id: _preset_for(r) for r in rows}
        wanted_ids = list(presets)
        jobs = []
        for start in range(0, len(wanted_ids), _IN_CHUNK):
            chunk = wanted_ids[start : start + _IN_CHUNK]
            for video in session.exec(select(Video).where(col(Video.id).in_(chunk))):
                jobs.append(
                    new_replace_job(
                        video,
                        quality_preset=presets[require_id(video)],
                        normalize_volume=False,
                        video_codec=codec,
                    )
                )
        session.add_all(jobs)
        session.flush()
        ids = [require_id(job) for job in jobs]
        session.commit()
    for job_id in ids:
        enqueue_download(job_id)
    if ids:
        logger.info("queued %d restored videos to download again", len(ids))
    return len(ids)
