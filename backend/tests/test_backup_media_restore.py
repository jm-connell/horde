"""Copying a backup's video files back after a restore
(``services/backup/media_restore.py``)."""

from __future__ import annotations

import errno
import io
import os
import shutil
import threading
import time
from pathlib import Path

from restore_helpers import active, backup_of_a, restart, stage
from sqlmodel import Session, select

from app.models import Video, VideoStatus
from app.services import activity
from app.services.backup import media_restore
from app.services.backup.media_restore import create_worker, run_media_restore
from app.services.backup.restore import (
    PENDING_MEDIA_FILE,
    RESTORE_DIR,
    last_restore,
    load_prepared,
    prepare,
    sweep_unused,
    upload_dir,
)
from app.services.backup.state import MediaRestoreProgress

_OLD = 1_000_000_000


def _pending(b) -> Path:
    return b.paths.data / RESTORE_DIR / PENDING_MEDIA_FILE


def _progress() -> MediaRestoreProgress:
    return MediaRestoreProgress(total=0, done=0, failed=0, current=None)


def _run(b, stop: threading.Event | None = None) -> MediaRestoreProgress:
    progress = _progress()
    with active(b):
        run_media_restore(b.paths, b.engine, progress, stop or threading.Event())
    return progress


def _statuses(b) -> dict[str, VideoStatus]:
    with Session(b.engine) as s:
        return {v.file_path: v.status for v in s.exec(select(Video)).all()}


def _two_videos(add_video) -> None:
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 3000)
    add_video(file_path="imports/b.mp4", write_file=True, file_bytes=b"B" * 5000)


def test_files_from_the_archive_land_and_their_rows_turn_ready(
    init_db, add_video, tmp_path, install_b
):
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 3000)
    stage(backup_of_a(init_db, tmp_path, "all"), install_b)
    restart(install_b)
    assert _statuses(install_b) == {"imports/a.mp4": VideoStatus.missing}
    assert _pending(install_b).is_file()

    progress = _run(install_b)

    landed = install_b.paths.downloads / "imports/a.mp4"
    assert landed.read_bytes() == b"A" * 3000
    assert not landed.with_name("a.mp4.restore-part").exists()
    assert _statuses(install_b) == {"imports/a.mp4": VideoStatus.ready}
    assert not _pending(install_b).exists()
    assert (progress.total, progress.done, progress.failed) == (1, 1, 0)
    assert progress.current is None
    report = last_restore(install_b.paths)
    assert report is not None and report.media_pending == 0


def test_files_come_from_the_mirror_for_a_scheduled_backup(
    init_db, add_video, tmp_path, install_b
):
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 3000)
    folder = tmp_path / "backups"
    (folder / "media" / "imports").mkdir(parents=True)
    archive = backup_of_a(
        init_db,
        tmp_path,
        "unrecoverable",
        archive=folder / "horde-backup.zip",
        media_in_archive=False,
    )
    shutil.copy(init_db["downloads"] / "imports/a.mp4", folder / "media/imports/a.mp4")
    stage(archive, install_b)
    restart(install_b)

    progress = _run(install_b)

    assert (install_b.paths.downloads / "imports/a.mp4").read_bytes() == b"A" * 3000
    assert _statuses(install_b) == {"imports/a.mp4": VideoStatus.ready}
    assert (progress.done, progress.failed) == (1, 0)
    assert archive.exists()
    assert (folder / "media/imports/a.mp4").exists()


def test_an_uploaded_archive_is_deleted_after_its_media_are_copied(
    init_db, add_video, tmp_path, install_b
):
    add_video(file_path="imports/a.mp4", write_file=True)
    archive = backup_of_a(init_db, tmp_path, "all")
    stage(archive, install_b, delete_archive_after=True)
    restart(install_b)
    assert archive.exists()

    _run(install_b)

    assert not archive.exists()
    assert (install_b.paths.downloads / "imports/a.mp4").exists()


def test_stopping_part_way_resumes_without_recopying(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    _two_videos(add_video)
    stage(backup_of_a(init_db, tmp_path, "all"), install_b)
    restart(install_b)
    stop = threading.Event()
    copy = media_restore._copy_entry

    def copy_then_stop(*args, **kwargs):
        result = copy(*args, **kwargs)
        stop.set()
        return result

    monkeypatch.setattr(media_restore, "_copy_entry", copy_then_stop)
    first = _run(install_b, stop)

    a = install_b.paths.downloads / "imports/a.mp4"
    b = install_b.paths.downloads / "imports/b.mp4"
    assert a.exists() and not b.exists()
    assert (first.total, first.done) == (2, 1)
    assert _pending(install_b).is_file()
    assert _statuses(install_b)["imports/a.mp4"] == VideoStatus.ready
    assert _statuses(install_b)["imports/b.mp4"] == VideoStatus.missing
    os.utime(a, (_OLD, _OLD))
    monkeypatch.setattr(media_restore, "_copy_entry", copy)

    second = _run(install_b)

    assert a.stat().st_mtime == _OLD
    assert b.read_bytes() == b"B" * 5000
    assert (second.total, second.done, second.failed) == (2, 2, 0)
    assert not _pending(install_b).exists()
    assert set(_statuses(install_b).values()) == {VideoStatus.ready}


def test_a_full_disk_stops_the_copy_and_keeps_the_rest_for_the_next_start(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    _two_videos(add_video)
    stage(backup_of_a(init_db, tmp_path, "all"), install_b)
    restart(install_b)
    real_open = media_restore._Source.open

    class FullDisk(io.RawIOBase):
        def readinto(self, _buffer) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

    def open_member(self, rel: str):
        return FullDisk() if rel == "imports/b.mp4" else real_open(self, rel)

    monkeypatch.setattr(media_restore._Source, "open", open_member)

    progress = _run(install_b)

    assert progress.error is not None and "disk is full" in progress.error
    assert (progress.done, progress.failed) == (1, 0)
    b = install_b.paths.downloads / "imports/b.mp4"
    assert not b.exists() and not b.with_name("b.mp4.restore-part").exists()
    assert _statuses(install_b)["imports/b.mp4"] == VideoStatus.missing
    assert _pending(install_b).is_file()
    report = last_restore(install_b.paths)
    assert report is not None and report.media_pending == 2
    monkeypatch.setattr(media_restore._Source, "open", real_open)

    assert _run(install_b).error is None
    assert b.read_bytes() == b"B" * 5000
    assert set(_statuses(install_b).values()) == {VideoStatus.ready}


def test_an_existing_identical_file_is_not_overwritten(
    init_db, add_video, tmp_path, install_b
):
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 3000)
    stage(backup_of_a(init_db, tmp_path, "all"), install_b)
    existing = install_b.paths.downloads / "imports/a.mp4"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"A" * 3000)
    os.utime(existing, (_OLD, _OLD))
    restart(install_b)

    progress = _run(install_b)

    assert existing.stat().st_mtime == _OLD
    assert (progress.done, progress.failed) == (1, 0)
    assert not _pending(install_b).exists()


def test_a_destination_that_escapes_the_library_is_refused(
    init_db, add_video, tmp_path, install_b
):
    add_video(file_path="imports/a.mp4", write_file=True)
    stage(backup_of_a(init_db, tmp_path, "all"), install_b)
    restart(install_b)
    outside = tmp_path / "outside"
    outside.mkdir()
    (install_b.paths.downloads / "imports").symlink_to(outside)

    progress = _run(install_b)

    assert list(outside.iterdir()) == []
    assert (progress.done, progress.failed) == (0, 1)
    assert _statuses(install_b) == {"imports/a.mp4": VideoStatus.missing}
    assert not _pending(install_b).exists()


def test_a_file_missing_from_the_mirror_leaves_its_video_not_on_disk(
    init_db, add_video, tmp_path, install_b
):
    _two_videos(add_video)
    folder = tmp_path / "backups"
    (folder / "media" / "imports").mkdir(parents=True)
    archive = backup_of_a(
        init_db, tmp_path, "all", archive=folder / "b.zip", media_in_archive=False
    )
    shutil.copy(init_db["downloads"] / "imports/b.mp4", folder / "media/imports")
    stage(archive, install_b)
    restart(install_b)

    progress = _run(install_b)

    assert (progress.total, progress.done, progress.failed) == (2, 1, 1)
    assert _statuses(install_b) == {
        "imports/a.mp4": VideoStatus.missing,
        "imports/b.mp4": VideoStatus.ready,
    }
    assert not _pending(install_b).exists()


def test_a_backup_that_is_gone_is_retried_at_the_next_start(
    init_db, add_video, tmp_path, install_b
):
    add_video(file_path="imports/a.mp4", write_file=True)
    archive = backup_of_a(init_db, tmp_path, "all")
    stage(archive, install_b)
    restart(install_b)
    archive.rename(tmp_path / "elsewhere.zip")

    progress = _run(install_b)

    assert progress.error is not None and "backup" in progress.error
    assert progress.done == 0
    assert _pending(install_b).is_file()

    (tmp_path / "elsewhere.zip").rename(archive)
    assert _run(install_b).done == 1


def test_the_worker_exists_only_while_files_are_pending(
    init_db, add_video, tmp_path, install_b
):
    assert create_worker(install_b) is None
    add_video(file_path="imports/a.mp4", write_file=True)
    stage(backup_of_a(init_db, tmp_path, "all"), install_b)
    restart(install_b)

    worker = create_worker(install_b)
    assert worker is not None and worker.name == "backup-media-restore"
    # Running from the moment the worker exists, so nothing is queued to
    # download in the moment before its thread starts.
    created = install_b.backup.media_progress
    assert created is not None and created.running
    with active(install_b):
        worker.start()
        deadline = time.monotonic() + 10
        while worker.is_alive and time.monotonic() < deadline:
            time.sleep(0.02)
        assert worker.stop(1)

    assert worker.healthy
    progress = install_b.backup.media_progress
    assert progress is not None and progress.done == 1
    assert not progress.running
    assert (install_b.paths.downloads / "imports/a.mp4").exists()
    finished = [
        t for t in activity.snapshot()["recent"] if t["kind"] == "restore_media"
    ]
    assert finished[0]["status"] == "completed"
    assert (finished[0]["done"], finished[0]["total"]) == (1, 1)


def test_the_boot_cleanup_keeps_an_uploaded_backup_until_its_files_are_copied(
    init_db, add_video, tmp_path, install_b
):
    """Uploads wait in ``.horde-staging/restore/``, which the download staging
    reaper must leave alone: the restart that applies a restore runs it before
    the files are copied back."""
    from app.services.temp_sweep import run_boot_cleanup

    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 3000)
    upload = upload_dir(install_b.paths) / "upload-1.zip"
    upload.parent.mkdir(parents=True)
    stage(
        backup_of_a(init_db, tmp_path, "all", archive=upload),
        install_b,
        delete_archive_after=True,
    )
    restart(install_b)

    with active(install_b):
        run_boot_cleanup()
        sweep_unused(install_b.paths)

    assert upload.is_file()
    _run(install_b)
    assert (install_b.paths.downloads / "imports/a.mp4").read_bytes() == b"A" * 3000
    assert not upload.exists()


def test_a_restore_not_started_before_a_restart_is_given_up(init_db, tmp_path):
    """Uploads and staged data nothing will read are removed at startup; a
    checked restore that was not started is one of them (choose it again)."""
    paths = init_db["ctx"].paths
    folder = upload_dir(paths)
    folder.mkdir(parents=True)
    upload = backup_of_a(init_db, tmp_path, archive=folder / "upload-prepared.zip")
    prepared = prepare(upload, None, paths=paths, delete_archive_after=True)
    in_place = backup_of_a(init_db, tmp_path)  # a backup in a folder: never deleted
    stray = folder / "upload-stray.zip"
    stray.write_bytes(b"cut off by a crash")

    sweep_unused(paths)

    assert not upload.exists()
    assert not stray.exists()
    assert not prepared.staged_dir.exists()
    assert load_prepared(paths, prepared.id) is None
    from_folder = prepare(in_place, None, paths=paths, delete_archive_after=False)
    sweep_unused(paths)
    assert in_place.is_file()
    assert not from_folder.staged_dir.exists()
