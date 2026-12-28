"""Background fill of cheap-enqueued download jobs."""

import threading
import time

from sqlmodel import Session

from app.models import DownloadJob, JobStatus
from app.services import job_metadata
from app.services.downloads import progress
from app.services.job_metadata import AHEAD, BACK_OFF_SEC, SPACING_SEC, JobLookups


def test_fill_job_writes_title_and_resolves_best(init_db, monkeypatch):
    def fake_preview(url, *, priority=2):
        return {
            "id": "dQw4w9WgXcQ",
            "title": "Filled Title",
            "channel": "Filled Chan",
            "thumbnail_url": "https://example.com/t.jpg",
            "is_playlist": False,
            "available_presets": ["2160p", "1080p", "720p"],
        }

    monkeypatch.setattr(job_metadata, "extract_preview", fake_preview)
    with Session(init_db["engine"]) as session:
        job = DownloadJob(
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            quality_preset="best",
            status=JobStatus.queued,
        )
        session.add(job)
        session.commit()
        job_id = job.id

    job_metadata._fill_job(job_id)
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, job_id)
        assert job.title == "Filled Title"
        assert job.channel == "Filled Chan"
        assert job.quality_preset == "2160p"
    snap = progress.progress_store[job_id]
    assert snap["title"] == "Filled Title"
    assert snap["available_presets"][0] == "2160p"


def test_fill_job_drops_automatic_shorts(init_db, monkeypatch):
    def fake_preview(url, *, priority=2):
        return {
            "id": "shortsidxxx",
            "title": "A #shorts clip",
            "duration": 12,
            "is_playlist": False,
        }

    monkeypatch.setattr(job_metadata, "extract_preview", fake_preview)
    with Session(init_db["engine"]) as session:
        job = DownloadJob(
            url="https://www.youtube.com/watch?v=shortsidxxx",
            quality_preset="best",
            status=JobStatus.queued,
            origin="playlist_sync",
        )
        session.add(job)
        session.commit()
        job_id = job.id

    job_metadata._fill_job(job_id)
    with Session(init_db["engine"]) as session:
        assert session.get(DownloadJob, job_id) is None
    assert progress.progress_store[job_id]["status"] == "skipped"
    assert progress.progress_store[job_id]["reason"] == "shorts"


def test_worker_fills_queued_job(init_db, monkeypatch):
    done = threading.Event()

    def fake_preview(url, *, priority=2):
        done.set()
        return {
            "id": "dQw4w9WgXcQ",
            "title": "From Worker",
            "channel": "Chan",
            "is_playlist": False,
            "available_presets": ["1080p"],
        }

    monkeypatch.setattr(job_metadata, "extract_preview", fake_preview)
    with Session(init_db["engine"]) as session:
        job = DownloadJob(
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            quality_preset="best",
            status=JobStatus.queued,
        )
        session.add(job)
        session.commit()
        job_id = job.id

    worker = job_metadata.create_worker()
    worker.start()
    try:
        job_metadata.request_job_metadata(job_id)
        assert done.wait(timeout=5)
        # `done` is already set here, so waiting on it would not pause between polls.
        for _ in range(50):
            with Session(init_db["engine"]) as session:
                job = session.get(DownloadJob, job_id)
                if job and job.title == "From Worker":
                    break
            time.sleep(0.1)
        with Session(init_db["engine"]) as session:
            job = session.get(DownloadJob, job_id)
            assert job.title == "From Worker"
    finally:
        assert worker.stop(timeout=5)


def _queue(init_db, count: int, **fields) -> list[int]:
    with Session(init_db["engine"]) as session:
        jobs = [
            DownloadJob(
                url=f"https://www.youtube.com/watch?v=q{n:010d}",
                status=JobStatus.queued,
                **{"title": f"Video {n}", **fields},
            )
            for n in range(count)
        ]
        session.add_all(jobs)
        session.commit()
        return [job.id for job in jobs]


def _take(init_db, lookups: JobLookups, now: float) -> tuple[int | None, float]:
    with Session(init_db["engine"]) as session:
        job_id, wait = lookups.next(session, now)
    if job_id is not None:
        lookups.finish(job_id, now, blocked=False)
    return job_id, wait


def test_the_front_of_the_queue_is_looked_up_first_then_one_at_a_time(init_db):
    ids = _queue(init_db, AHEAD + 3)
    lookups = JobLookups()
    now = 1000.0
    assert [_take(init_db, lookups, now)[0] for _ in range(AHEAD)] == ids[:AHEAD]
    # The rest only trickles, so a whole channel does not look like a robot.
    assert _take(init_db, lookups, now) == (None, SPACING_SEC)
    assert _take(init_db, lookups, now + 10) == (None, SPACING_SEC - 10)
    assert _take(init_db, lookups, now + SPACING_SEC)[0] == ids[AHEAD]
    assert _take(init_db, lookups, now + SPACING_SEC)[0] is None

    # What moves up to the front does not wait.
    with Session(init_db["engine"]) as session:
        for job_id in ids[:2]:
            session.delete(session.get(DownloadJob, job_id))
        session.commit()
    assert _take(init_db, lookups, now + SPACING_SEC)[0] == ids[AHEAD + 1]


def test_a_download_without_a_title_does_not_wait_behind_a_channel(init_db):
    _queue(init_db, AHEAD + 50)
    lookups = JobLookups()
    for _ in range(AHEAD):
        _take(init_db, lookups, 1000.0)
    (single,) = _queue(init_db, 1, title=None)
    assert _take(init_db, lookups, 1000.0)[0] == single


def test_jobs_that_are_known_or_done_are_not_looked_up(init_db):
    _queue(init_db, 1, available_presets_json='["1080p"]')
    with Session(init_db["engine"]) as session:
        session.add(DownloadJob(url="https://x.invalid/a", status=JobStatus.completed))
        session.commit()
    assert _take(init_db, JobLookups(), 1000.0)[0] is None


def test_lookups_pause_when_youtube_objects(init_db):
    first, second = _queue(init_db, 2)
    lookups = JobLookups()
    with Session(init_db["engine"]) as session:
        assert lookups.next(session, 1000.0)[0] == first
        lookups.finish(first, 1000.0, blocked=True)
        assert lookups.next(session, 1001.0) == (None, BACK_OFF_SEC - 1)
        # Then the same one again: it was not looked up.
        assert lookups.next(session, 1000.0 + BACK_OFF_SEC)[0] == first
        lookups.finish(first, 3000.0, blocked=False)
        assert lookups.next(session, 3000.0)[0] == second


def test_a_failed_lookup_says_whether_youtube_objects(init_db, monkeypatch):
    (job_id,) = _queue(init_db, 1)
    errors = [
        RuntimeError("HTTP Error 429: Too Many Requests"),
        RuntimeError("Sign in to confirm you're not a bot"),
        RuntimeError("This video is private"),
    ]

    def fail(url, *, priority=2):
        raise errors.pop(0)

    monkeypatch.setattr(job_metadata, "extract_preview", fail)
    assert [job_metadata._fill_job(job_id) for _ in range(3)] == [True, True, False]


def test_the_queue_tells_which_downloads_are_looked_up(client, init_db, monkeypatch):
    from app.context import current

    waiting, failed, known = (
        *_queue(init_db, 2),
        *_queue(init_db, 1, available_presets_json='["1080p"]'),
    )
    current().lookups.finish(failed, 0.0, blocked=False)
    listed = {j["id"]: j["looked_up"] for j in client.get("/api/downloads").json()}
    assert listed == {waiting: False, failed: True, known: True}
