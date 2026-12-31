"""Creating, retrying and re-qualifying download jobs, and finding duplicates."""

import threading
import time
from collections.abc import Iterable
from typing import Any

from sqlalchemy import bindparam, update
from sqlmodel import Session, col, select

from ...models import (
    DownloadDestination,
    DownloadJob,
    DownloadRequester,
    JobOrigin,
    JobStatus,
    Playlist,
    Video,
    require_id,
)
from .. import library
from ..auth.accounts import AuthUser
from ..url_clean import clean_url, youtube_video_id
from ..ytdlp_formats import (
    QUALITY_FORMATS,
    decode_available_presets,
    is_audio_preset,
    resolve_quality_preset,
)
from . import device_access
from .progress import progress_store
from .queue import download_queue, queue_rank
from .staging import cleanup_device_job_files

DUPLICATE_QUEUED = "already_queued"


DUPLICATE_DOWNLOADING = "already_downloading"


DUPLICATE_LIBRARY = "already_in_library"


DUPLICATE_MESSAGES = {
    DUPLICATE_QUEUED: "Already queued",
    DUPLICATE_DOWNLOADING: "Already downloading",
    DUPLICATE_LIBRARY: "Already in library",
}


def enqueue_download(job_id: int) -> None:
    download_queue.enqueue(job_id)


# Serialize create/retry so two clicks cannot insert two active rows.
job_mutate_lock = threading.Lock()


ACTIVE_JOB_STATUSES = (JobStatus.queued, JobStatus.downloading)


def find_active_job_for_identity(
    session: Session,
    url: str,
    user: AuthUser | None = None,
    *,
    destination: str | None = None,
) -> DownloadJob | None:
    """Queued/downloading job for the same YouTube id (or cleaned URL).

    With ``user``, another account's private device job does not count: to that
    user it does not exist. With ``destination``, only jobs saving there count.
    """
    yt_id = youtube_video_id(url)
    cleaned = clean_url(url, keep_playlist=False) or url
    query = select(DownloadJob).where(
        col(DownloadJob.status).in_(list(ACTIVE_JOB_STATUSES))
    )
    if yt_id:
        # Only rows that can match: a channel import checks thousands of links
        # against the thousands of jobs it has just queued.
        query = query.where(col(DownloadJob.url).contains(yt_id, autoescape=True))
    jobs = session.exec(query.order_by(col(DownloadJob.id).asc())).all()
    hidden = device_access.hidden_job_ids(session, user, jobs) if user else set()
    for job in jobs:
        if job.id in hidden or (destination and job.destination != destination):
            continue
        if job.clip_start_sec is not None:
            continue  # a clip is its own video, never the one at this URL
        other = job.url or ""
        if yt_id and youtube_video_id(other) == yt_id:
            return job
        if not yt_id and (clean_url(other, keep_playlist=False) or other) == cleaned:
            return job
    return None


def library_video_for_url(session: Session, url: str) -> Video | None:
    yt_id = youtube_video_id(url)
    if yt_id:
        return library.find_video_by_youtube_id(session, yt_id)
    cleaned = clean_url(url, keep_playlist=False)
    if not cleaned:
        return None
    return session.exec(select(Video).where(Video.source_url == cleaned)).first()


def classify_enqueue_duplicate(
    session: Session, url: str, user: AuthUser | None = None
) -> tuple[str, int | None] | None:
    """Return (code, existing_job_id) when this video must not be queued again.

    Jobs hidden from ``user`` (see ``find_active_job_for_identity``) are ignored.
    """
    active = find_active_job_for_identity(session, url, user)
    if active is not None:
        code = (
            DUPLICATE_DOWNLOADING
            if active.status == JobStatus.downloading
            else DUPLICATE_QUEUED
        )
        return code, active.id
    if library_video_for_url(session, url) is not None:
        return DUPLICATE_LIBRARY, None
    return None


def find_active_job(
    session: Session,
    url: str,
    destination: str,
    quality_preset: str,
    user: AuthUser | None = None,
) -> DownloadJob | None:
    """Return an already-queued/downloading job for the same video."""
    return find_active_job_for_identity(session, url, user)


def move_in_queue(session: Session, job_id: int, after_id: int | None) -> bool:
    """Put a waiting job right after another one, or first with None.

    The jobs trade the ranks they already have, so later ones still join at the
    end. False when either job is not waiting (any more).
    """
    with job_mutate_lock:
        rows = session.exec(
            select(DownloadJob.id, queue_rank())
            .where(DownloadJob.status == JobStatus.queued)
            .order_by(queue_rank())
        ).all()
        before = [job for job, _rank in rows]
        if job_id not in before or (after_id is not None and after_id not in before):
            return False
        if after_id == job_id:
            return True
        order = [job for job in before if job != job_id]
        order.insert(0 if after_id is None else order.index(after_id) + 1, job_id)
        moved = [
            {"job": job, "rank": rank}
            for job, (was, rank) in zip(order, rows, strict=True)
            if job != was
        ]
        if moved:
            # Only the rank: a job may be starting at this very moment.
            session.connection().execute(
                update(DownloadJob)
                .where(col(DownloadJob.id) == bindparam("job"))
                .values(queue_rank=bindparam("rank")),
                moved,
            )
            session.commit()
    return True


def _owners(session: Session, jobs: Iterable[DownloadJob]) -> dict[int, int]:
    """Whose each job is (job id -> user id): who asked for it, or whose playlist it
    is from. Automatic ones are nobody's."""
    requested_by = dict(
        session.exec(select(DownloadRequester.job_id, DownloadRequester.user_id)).all()
    )
    playlist_owner = dict(
        session.exec(select(Playlist.id, Playlist.owner_user_id)).all()
    )
    owners: dict[int, int] = {}
    for job in jobs:
        job_id = require_id(job)
        owner = requested_by.get(job_id)
        # An import also takes over jobs that were waiting already: those of somebody
        # else, and automatic ones, are not the playlist owner's.
        if owner is None and job.origin != JobOrigin.channel_autodownload.value:
            owner = playlist_owner.get(job.playlist_id)
        if owner is not None:
            owners[job_id] = owner
    return owners


def of_others(
    session: Session, user: AuthUser, jobs: Iterable[DownloadJob]
) -> set[int]:
    """The ids among ``jobs`` that are other people's (``_owners``)."""
    owners = _owners(session, jobs)
    return {job_id for job_id, owner in owners.items() if owner != user.id}


def _waiting_of(session: Session, user: AuthUser) -> list[DownloadJob]:
    """The waiting jobs this user may act on all at once.

    For an administrator, every one. Anybody else may not decide about other
    people's downloads: the ones they asked for and those of their own playlists.
    """
    waiting = list(
        session.exec(
            select(DownloadJob).where(DownloadJob.status == JobStatus.queued)
        ).all()
    )
    if user.is_admin:
        return waiting
    owners = _owners(session, waiting)
    return [job for job in waiting if owners.get(require_id(job)) == user.id]


def clear_finished(
    session: Session, user: AuthUser, *, everyone: bool = False
) -> tuple[int, int]:
    """Take finished, failed and cancelled jobs off the list: the user's own and those
    nobody asked for, or with ``everyone`` (an administrator) other people's too.

    Returns how many went, and how many of other people an administrator left.
    """
    finished = list(
        session.exec(
            select(DownloadJob).where(
                col(DownloadJob.status).in_(
                    [JobStatus.completed, JobStatus.error, JobStatus.cancelled]
                )
            )
        ).all()
    )
    hidden = device_access.hidden_job_ids(session, user, finished)
    others = of_others(session, user, finished)
    keep = hidden if everyone and user.is_admin else hidden | others
    cleared = [job for job in finished if job.id not in keep]
    for job in cleared:
        job_id = require_id(job)
        if job.destination == DownloadDestination.device.value:
            cleanup_device_job_files(job_id, job.device_file_path)
        progress_store.pop(job_id, None)
        session.delete(job)
    session.commit()
    left = len(finished) - len(cleared) if user.is_admin else 0
    return len(cleared), left


def change_waiting_quality(
    session: Session, requested_preset: str, user: AuthUser
) -> int:
    """Set the quality of every waiting job (``_waiting_of``); how many changed.

    A resolution is for videos: what waits as audio stays audio.
    """
    preset = (requested_preset or "").strip()
    if preset not in QUALITY_FORMATS:
        raise ValueError("Unknown quality preset")
    with job_mutate_lock:
        changed = []
        for job in _waiting_of(session, user):
            if is_audio_preset(job.quality_preset) and not is_audio_preset(preset):
                continue
            available = decode_available_presets(job.available_presets_json)
            resolved = resolve_quality_preset(preset, available)
            if resolved != job.quality_preset and not download_queue.is_running(
                require_id(job)
            ):
                changed.append({"job": require_id(job), "preset": resolved})
        if changed:
            # Only this column: a job may be starting at this very moment.
            session.connection().execute(
                update(DownloadJob)
                .where(col(DownloadJob.id) == bindparam("job"))
                .values(quality_preset=bindparam("preset")),
                changed,
            )
            session.commit()
    return len(changed)


def cancel_waiting(session: Session, user: AuthUser) -> int:
    """Take the waiting jobs (``_waiting_of``) off the queue; how many there were.

    They are deleted, not marked cancelled: they never ran, and hundreds of them
    would push the recent downloads out of the list.
    """
    with job_mutate_lock:
        download_queue.stop_filling(None if user.is_admin else user.id)
        waiting = _waiting_of(session, user)
        device_files = {
            require_id(job): job.device_file_path
            for job in waiting
            if job.destination == DownloadDestination.device.value
        }
        removed = download_queue.remove_waiting(
            session, [require_id(job) for job in waiting]
        )
    for job_id in device_files.keys() & set(removed):
        cleanup_device_job_files(job_id, device_files[job_id])
    return len(removed)


def prepare_job_retry(job: DownloadJob) -> None:
    """Reset a failed/cancelled job so it can run again. Caller must commit."""
    if job.destination == DownloadDestination.device.value and job.id is not None:
        cleanup_device_job_files(job.id, job.device_file_path)
    job.status = JobStatus.queued
    job.progress = 0.0
    job.error = None
    job.error_kind = None
    job.paused = download_queue.is_paused()
    job.device_file_path = None
    job.file_size = None
    if job.id is not None:
        progress_store[job.id] = _queued_snapshot(job)


def wait_until_job_not_running(job_id: int, timeout: float = 30.0) -> bool:
    """Block until the worker thread for job_id has exited."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not download_queue.is_running(job_id):
            return True
        time.sleep(0.1)
    return not download_queue.is_running(job_id)


def _queued_snapshot(job: DownloadJob) -> dict[str, Any]:
    return {
        "status": "queued",
        "progress": 0.0,
        "title": job.title_override or job.title,
        "channel": job.channel_override or job.channel,
        "destination": job.destination,
    }


def _changeable_job(session: Session, job_id: int, user: AuthUser) -> DownloadJob:
    job = session.get(DownloadJob, job_id)
    if job is None or not device_access.can_access(session, user, job):
        raise KeyError("Job not found")
    if job.status not in (JobStatus.queued, JobStatus.downloading):
        raise PermissionError("Job already finished")
    return job


def _save(session: Session, job: DownloadJob) -> DownloadJob:
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def _begin_restart(session: Session, job: DownloadJob, resolved: str) -> None:
    """Abort the running attempt and hold the job until the new preset is in place."""
    assert job.id is not None  # noqa: S101 - type narrowing; the row was committed above
    download_queue.request_quality_restart(job.id)
    job.quality_preset = resolved
    job.progress = 0.0
    job.error = None
    job.error_kind = None
    session.add(job)
    session.commit()
    progress_store[job.id] = _queued_snapshot(job)


def _abort_restart(session: Session, job_id: int, previous_preset: str) -> None:
    """The old attempt would not stop: put the previous preset back and release the job."""
    with job_mutate_lock:
        session.expire_all()
        job = session.get(DownloadJob, job_id)
        if job is not None and job.status == JobStatus.downloading:
            job.quality_preset = previous_preset
            _save(session, job)
        download_queue.release_job(job_id)


def _finish_restart(
    session: Session, job_id: int, resolved: str, previous_preset: str
) -> DownloadJob:
    """The old attempt has stopped: settle the row and queue the job again."""
    with job_mutate_lock:
        session.expire_all()
        job = session.get(DownloadJob, job_id)
        if job is None:
            download_queue.release_job(job_id)
            raise KeyError("Job not found")
        try:
            if job.status == JobStatus.completed:
                job.quality_preset = previous_preset
                return _save(session, job)
            job.quality_preset = resolved
            if job.status in (JobStatus.cancelled, JobStatus.error):
                prepare_job_retry(job)
            else:
                job.progress = 0.0
            _save(session, job)
        finally:
            download_queue.release_job(job_id)
        enqueue_download(require_id(job))
        return job


def change_job_quality(
    session: Session, job_id: int, requested_preset: str, user: AuthUser
) -> DownloadJob:
    """Change quality on a queued/downloading job. Restarts in-flight work silently.

    Another account's private job is "not found" (``KeyError``).
    """
    preset = (requested_preset or "").strip()
    if preset not in QUALITY_FORMATS:
        raise ValueError("Unknown quality preset")

    with job_mutate_lock:
        job = _changeable_job(session, job_id, user)
        available = decode_available_presets(job.available_presets_json)
        resolved = resolve_quality_preset(preset, available)
        if resolved == job.quality_preset:
            return job

        other = find_active_job(
            session,
            job.url,
            job.destination or DownloadDestination.library.value,
            resolved,
            user,
        )
        if other is not None and other.id != job.id:
            raise FileExistsError("Another download at that quality is already active")

        previous_preset = job.quality_preset
        running = download_queue.is_running(job.id) if job.id is not None else False
        if not (running or job.status == JobStatus.downloading):
            job.quality_preset = resolved
            return _save(session, job)
        _begin_restart(session, job, resolved)

    if not wait_until_job_not_running(job_id):
        _abort_restart(session, job_id, previous_preset)
        raise TimeoutError("Could not restart download")
    return _finish_restart(session, job_id, resolved, previous_preset)
