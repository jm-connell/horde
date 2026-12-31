"""Videos whose file is not on disk (``VideoStatus.missing``), as a restore leaves them."""

from __future__ import annotations

import os

from sqlmodel import select

from app.models import DownloadJob, Video, VideoStatus
from app.services.paths import effective_source_url


def test_effective_source_url_uses_the_source_then_the_file_name_id():
    assert (
        effective_source_url(
            Video(title="t", file_path="x.mp4", source_url=" https://x.test/v ")
        )
        == "https://x.test/v"
    )
    assert (
        effective_source_url(Video(title="t", file_path="A/2024/T [abcdefghijk].mp4"))
        == "https://www.youtube.com/watch?v=abcdefghijk"
    )
    assert effective_source_url(Video(title="t", file_path="imports/clip.mp4")) is None


def test_library_lists_missing_videos_and_filters_them(client, add_video):
    ready = add_video(title="Here")
    gone = add_video(title="Gone", status=VideoStatus.missing)

    every = client.get("/api/videos").json()["items"]
    assert {v["id"]: v["status"] for v in every} == {
        ready.id: "ready",
        gone.id: "missing",
    }

    only = client.get("/api/videos", params={"missing": "true"}).json()["items"]
    assert [v["id"] for v in only] == [gone.id]


def test_continue_watching_skips_missing_videos(
    client, add_video, set_watch, admin_user
):
    started = add_video(title="Started", duration_sec=600.0)
    gone = add_video(title="Gone", status=VideoStatus.missing, duration_sec=600.0)
    set_watch(admin_user, started, 60.0)
    set_watch(admin_user, gone, 60.0)

    items = client.get("/api/videos", params={"continue_watching": "true"}).json()[
        "items"
    ]
    assert [v["id"] for v in items] == [started.id]


def test_streaming_a_missing_video_is_404_video_file_missing(client, add_video):
    gone = add_video(status=VideoStatus.missing)

    res = client.get(f"/api/videos/{gone.id}/stream")

    assert res.status_code == 404
    assert res.json()["code"] == "video_file_missing"


def test_streaming_a_file_gone_from_disk_says_so_and_changes_nothing(
    client, add_video, session, init_db
):
    """Moved, renamed or deleted outside Horde: the player tells it by the code.
    A drive that is only not mounted looks the same, so the row stays as it is."""
    video = add_video(file_path="A/2024/T.mp4")
    path = init_db["downloads"] / video.file_path
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\x00" * 64)
    url = f"/api/videos/{video.id}/stream"
    assert client.get(url, headers={"Range": "bytes=0-0"}).status_code == 206

    path.rename(path.with_name("Renamed.mp4"))
    res = client.get(url, headers={"Range": "bytes=0-0"})

    assert res.status_code == 404
    assert res.json()["code"] == "video_file_missing"
    session.expire_all()
    row = session.get(Video, video.id)
    assert row is not None and row.status == VideoStatus.ready

    path.with_name("Renamed.mp4").rename(path)
    assert client.get(url, headers={"Range": "bytes=0-0"}).status_code == 206


def test_redownload_of_a_missing_video_queues_a_replace_job(client, add_video, session):
    gone = add_video(
        file_path="A/2024/T [abcdefghijk].mp4",
        status=VideoStatus.missing,
    )

    res = client.post(
        f"/api/videos/{gone.id}/redownload", json={"quality_preset": "best"}
    )

    assert res.status_code == 200
    jobs = session.exec(select(DownloadJob)).all()
    assert [j.replace_video_id for j in jobs] == [gone.id]


def test_caption_retry_waits_for_a_missing_file(add_video, session):
    from app.services.subtitle_retry import captions_fetch_allowed, next_due_video

    gone = add_video(
        source_url="https://youtu.be/abcdefghijk",
        subtitles_pending=True,
        status=VideoStatus.missing,
    )

    assert next_due_video(session) is None
    assert captions_fetch_allowed(gone) is False


def test_ai_jobs_for_a_missing_video_wait(add_video, session):
    from app.models import AiJob, AiJobKind
    from app.services.ai import worker as ai_worker

    gone = add_video(status=VideoStatus.missing)
    session.add(AiJob(kind=AiJobKind.embed_video, video_id=gone.id))
    session.commit()

    assert ai_worker._next_job(session, llm_ok=True, embed_ok=True) is None

    gone.status = VideoStatus.ready
    session.add(gone)
    session.commit()
    job = ai_worker._next_job(session, llm_ok=True, embed_ok=True)
    assert job is not None and job.video_id == gone.id


def test_a_polling_scan_finds_a_missing_video_s_file(init_db, add_video, session):
    from app.services.scanner import scan_once

    gone = add_video(
        file_path="A/2024/T [abcdefghijk].mp4",
        status=VideoStatus.missing,
        file_size=None,
    )
    media = init_db["downloads"] / gone.file_path
    media.parent.mkdir(parents=True)
    media.write_bytes(b"\x00" * 512)
    old = media.stat().st_mtime - 3600
    os.utime(media, (old, old))  # settled, as the scanner's stability check wants

    scan_once(blocking=True)

    session.expire_all()
    row = session.get(Video, gone.id)
    assert row is not None and row.status == VideoStatus.ready
    assert row.file_size == 512
    assert len(session.exec(select(Video)).all()) == 1


def test_orphan_cleanup_keeps_a_missing_review_row(init_db, add_video, session):
    from app.services.scanner import cleanup_orphans

    waiting = add_video(needs_review=True, status=VideoStatus.missing).id
    stale = add_video(needs_review=True).id

    assert cleanup_orphans() == 1

    session.expire_all()
    assert session.get(Video, waiting) is not None
    assert session.get(Video, stale) is None
