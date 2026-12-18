"""The restore report and queuing videos that did not come back
(``services/backup/report.py``)."""

from __future__ import annotations

import time

import pytest
from sqlalchemy import insert
from sqlmodel import col, select

from app.models import DownloadJob, JobStatus, Video, VideoStatus
from app.services.backup import report as report_svc
from app.services.backup.report import (
    preset_for_height,
    queue_missing,
    report,
    report_counts,
)
from app.services.pagination import PageRequest


@pytest.fixture
def enqueued(monkeypatch) -> list[int]:
    """Job ids handed to the download queue (which does not run here)."""
    ids: list[int] = []
    monkeypatch.setattr(report_svc, "enqueue_download", ids.append)
    return ids


def _missing(add_video, **fields) -> Video:
    return add_video(status=VideoStatus.missing, **fields)


def _job(session, video: Video, status: JobStatus, **fields) -> DownloadJob:
    job = DownloadJob(
        url=f"https://www.youtube.com/watch?v={video.youtube_id}",
        status=status,
        replace_video_id=video.id,
        **fields,
    )
    session.add(job)
    session.commit()
    return job


def _four(session, add_video) -> dict[str, Video]:
    videos = {
        "unrecoverable": _missing(add_video, file_path="imports/home movie.mp4"),
        "not_queued": _missing(add_video),
        "downloading": _missing(add_video),
        "failed": _missing(add_video),
    }
    add_video()  # on disk: not in the report
    _job(session, videos["downloading"], JobStatus.queued)
    _job(session, videos["failed"], JobStatus.queued)  # an older attempt
    _job(
        session,
        videos["failed"],
        JobStatus.error,
        error="Video unavailable",
        error_kind="unavailable",
    )
    return videos


def test_each_missing_video_gets_one_reason(session, add_video):
    videos = _four(session, add_video)

    items, next_cursor = report(session, reason=None, page=PageRequest(limit=50))

    assert next_cursor is None
    by_id = {item.video_id: item for item in items}
    assert {r: by_id[v.id].reason for r, v in videos.items()} == {r: r for r in videos}
    failed = by_id[videos["failed"].id]
    assert (failed.error, failed.error_kind) == ("Video unavailable", "unavailable")
    assert by_id[videos["not_queued"].id].error is None
    assert by_id[videos["not_queued"].id].size == videos["not_queued"].file_size
    assert report_counts(session) == {
        "unrecoverable": 1,
        "not_queued": 1,
        "downloading": 1,
        "failed": 1,
    }


def test_the_report_filters_by_reason_and_pages(session, add_video):
    for n in range(5):
        _missing(add_video, title=f"Gone {n}")
    _missing(add_video, file_path="imports/x.mp4", title="Import")

    first, cursor = report(session, reason="not_queued", page=PageRequest(limit=3))
    assert [i.title for i in first] == ["Gone 0", "Gone 1", "Gone 2"]
    assert cursor is not None
    page = PageRequest(limit=3, kind="offset", offset=3)
    rest, end = report(session, reason="not_queued", page=page)
    assert [i.title for i in rest] == ["Gone 3", "Gone 4"]
    assert end is None
    only, _ = report(session, reason="unrecoverable", page=PageRequest(limit=3))
    assert [i.title for i in only] == ["Import"]


def test_queue_all_skips_active_and_unrecoverable(session, add_video, enqueued):
    videos = _four(session, add_video)

    assert queue_missing(session, only_failed=False) == 1

    job = session.exec(
        select(DownloadJob).where(
            col(DownloadJob.replace_video_id) == videos["not_queued"].id
        )
    ).one()
    assert job.status == JobStatus.queued
    assert job.title_override == videos["not_queued"].title
    assert enqueued == [job.id]
    assert queue_missing(session, only_failed=False) == 0
    assert report_counts(session)["downloading"] == 2


def test_retry_failed_queues_only_failed(session, add_video, enqueued):
    videos = _four(session, add_video)

    assert queue_missing(session, only_failed=True) == 1

    newest = session.exec(
        select(DownloadJob)
        .where(col(DownloadJob.replace_video_id) == videos["failed"].id)
        .order_by(col(DownloadJob.id).desc())
    ).first()
    assert newest is not None and newest.status == JobStatus.queued
    assert len(enqueued) == 1
    assert report_counts(session) == {
        "unrecoverable": 1,
        "not_queued": 1,
        "downloading": 2,
        "failed": 0,
    }


def test_queued_jobs_ask_for_the_quality_the_video_had(session, add_video, enqueued):
    tall = _missing(add_video, height_px=1080)
    unknown = _missing(add_video)
    song = _missing(add_video, file_path="Alpha/Song [bbbbbbbbbbb].m4a")

    queue_missing(session, only_failed=False)

    presets = {
        job.replace_video_id: job.quality_preset
        for job in session.exec(select(DownloadJob)).all()
    }
    assert presets == {tall.id: "1080p", unknown.id: "best", song.id: "audio"}


def test_queue_all_handles_thousands_in_one_call(
    session, init_db, enqueued, monkeypatch
):
    def no_network(*_a, **_k):
        raise AssertionError("queuing must not reach YouTube")

    monkeypatch.setattr(
        "app.services.ytdlp_extract.extract_info", no_network, raising=False
    )
    rows = [
        {
            "title": f"Video {n}",
            "channel": "Alpha",
            "file_path": f"Alpha/Video {n} [{n:011d}].mp4",
            "status": VideoStatus.missing.name,
            "tags": "[]",
        }
        for n in range(3000)
    ]
    session.execute(insert(Video), rows)
    session.commit()

    started = time.monotonic()
    queued = queue_missing(session, only_failed=False)

    assert queued == 3000
    assert time.monotonic() - started < 10
    assert len(enqueued) == 3000
    assert len(set(enqueued)) == 3000


def test_preset_for_height():
    assert preset_for_height(None) == "best"
    assert preset_for_height(1080) == "1080p"
    assert preset_for_height(1440) == "1440p"
    assert preset_for_height(700) == "720p"
    assert preset_for_height(2160) == "2160p"
    assert preset_for_height(240) == "480p"


def test_redownload_route_uses_the_shared_job_builder(
    client, add_video, session, monkeypatch
):
    queued: list[int] = []
    monkeypatch.setattr("app.services.downloads.jobs.enqueue_download", queued.append)
    video = add_video(title="Original", channel="Chan")

    resp = client.post(
        f"/api/videos/{video.id}/redownload",
        json={"quality_preset": "720p", "normalize_volume": True},
    )

    assert resp.status_code == 200, resp.text
    job = session.exec(select(DownloadJob)).one()
    assert (job.title_override, job.channel_override) == ("Original", "Chan")
    assert (job.title, job.channel) == ("Original", "Chan")
    assert job.replace_video_id == video.id
    assert job.quality_preset == "720p"
    assert job.normalize_volume is True
    assert job.status == JobStatus.queued
    assert job.url == f"https://www.youtube.com/watch?v={video.youtube_id}"
    assert queued == [job.id]
