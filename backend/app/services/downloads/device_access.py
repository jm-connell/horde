"""Who may see and fetch a device-destination download job.

A device job is a file staged on the server for one account's browser to save.
Its requester (``DownloadRequester``) and administrators always see it; anyone
else sees it while the requester shares downloads (``users.share_downloads``).
Every device job is recorded with a requester, so one without is left from an
account that was removed: nobody shares it any more, and only administrators see
it (to clear it). Library jobs are visible to everyone, automatic ones included.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlmodel import Session, col, select

from ...models import DownloadDestination, DownloadJob, DownloadRequester, User
from ..auth.accounts import AuthUser


def _is_device(job: DownloadJob) -> bool:
    return job.destination == DownloadDestination.device.value


def hidden_job_ids(
    session: Session, user: AuthUser, jobs: Iterable[DownloadJob]
) -> set[int]:
    """The ids among ``jobs`` that ``user`` may not see."""
    if user.is_admin:
        return set()
    if user.allowed is not None:
        # Parental controls: only the member's own jobs (they can start
        # downloads of allowed videos to their device, nothing else).
        ids = [j.id for j in jobs if j.id is not None]
        mine = set(
            session.exec(
                select(DownloadRequester.job_id).where(
                    col(DownloadRequester.job_id).in_(ids),
                    DownloadRequester.user_id == user.id,
                )
            ).all()
        )
        return {i for i in ids if i not in mine}
    device_ids = [j.id for j in jobs if j.id is not None and _is_device(j)]
    if not device_ids:
        return set()
    rows = session.exec(
        select(
            DownloadRequester.job_id, DownloadRequester.user_id, User.share_downloads
        )
        .join(User, col(User.id) == col(DownloadRequester.user_id))
        .where(col(DownloadRequester.job_id).in_(device_ids))
    ).all()
    return set(device_ids) - {
        job_id
        for job_id, requester_id, shares in rows
        if requester_id == user.id or shares
    }


def is_own_device_job(session: Session, user: AuthUser, job: DownloadJob) -> bool:
    """Whether ``user`` asked for this download to their device."""
    requester = session.get(DownloadRequester, job.id)
    return _is_device(job) and requester is not None and requester.user_id == user.id


def can_access(session: Session, user: AuthUser, job: DownloadJob) -> bool:
    return job.id not in hidden_job_ids(session, user, [job])
