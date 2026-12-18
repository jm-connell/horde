"""Scheduled backups to a folder and their media mirror
(``services/backup/schedule.py``, ``services/backup/mirror.py``)."""

from __future__ import annotations

import os
import re
import sqlite3
import stat
import threading
import time
import zipfile
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from restore_helpers import active, restart, stage
from sqlmodel import Session, select

from app import main
from app.models import Video, VideoStatus
from app.services import activity, app_settings
from app.services.backup import mirror, schedule
from app.services.backup.archive import FORMAT_VERSION, Manifest, MediaEntry
from app.services.backup.media_restore import run_media_restore
from app.services.backup.mirror import prune, sync_mirror
from app.services.backup.restore import inspect
from app.services.backup.schedule import (
    BackupBusy,
    BackupDirError,
    BackupSettings,
    backup_due,
    create_worker,
    load_settings,
    run_backup,
    save_settings,
)
from app.services.backup.state import MediaRestoreProgress


def _at(m: int = 10, d: int = 15, hour: int = 5, minute: int = 0) -> datetime:
    return datetime(2026, m, d, hour, minute).astimezone()


def _settings(**changes) -> BackupSettings:
    base = BackupSettings(
        enabled=True,
        dir="/unused",
        frequency="daily",
        hour=4,
        keep=7,
        media="none",
        passphrase="",
    )
    return replace(base, **changes)


def _zips(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.glob("horde-backup-*.zip"))


def test_defaults_come_from_the_environment(monkeypatch, init_db):
    monkeypatch.setenv("HORDE_BACKUP_HOUR", "2")
    monkeypatch.setenv("HORDE_BACKUP_KEEP", "3")
    monkeypatch.delenv("HORDE_BACKUP_ENABLED", raising=False)
    paths = init_db["ctx"].paths

    settings = load_settings(paths)

    assert settings == BackupSettings(
        enabled=True,
        dir=str(init_db["data"] / "backups"),
        frequency="daily",
        hour=2,
        keep=3,
        media="none",
        passphrase="",
    )
    monkeypatch.setenv("HORDE_BACKUP_ENABLED", "0")
    assert load_settings(paths).enabled is False

    save_settings(paths, replace(settings, hour=6, enabled=True))
    assert load_settings(paths).hour == 6
    assert load_settings(paths).enabled is True


def test_saved_values_are_kept_in_range(init_db):
    paths = init_db["ctx"].paths
    saved = save_settings(paths, replace(load_settings(paths), hour=99, keep=0))
    assert (saved.hour, saved.keep) == (23, 1)
    assert load_settings(paths) == saved


def test_due_daily_and_weekly():
    daily = _settings()
    yesterday = _at(d=14, hour=6)
    assert not backup_due(daily, yesterday, _at(hour=3, minute=59))
    assert backup_due(daily, yesterday, _at(hour=4))
    assert not backup_due(daily, _at(hour=4, minute=1), _at(hour=23))

    weekly = _settings(frequency="weekly")
    assert not backup_due(weekly, _at(d=9), _at(hour=5))
    assert backup_due(weekly, _at(d=8), _at(hour=5))
    assert not backup_due(weekly, _at(d=8), _at(hour=3))

    assert backup_due(daily, None, _at(hour=5))
    assert not backup_due(daily, None, _at(hour=3))
    assert not backup_due(_settings(enabled=False), None, _at(hour=5))


def test_a_run_writes_an_archive_and_prunes_to_keep(init_db, add_video):
    ctx = init_db["ctx"]
    add_video(title="Keep me")
    save_settings(ctx.paths, replace(load_settings(ctx.paths), keep=2))
    folder = init_db["data"] / "backups"
    assert folder.is_dir()  # saving checked that Horde can write there
    nightly = folder / "horde-nightly-20261001.db"
    nightly.write_bytes(b"old")
    pre = folder / "horde-pre-0001-to-0002-20260101T000000Z.db"
    pre.write_bytes(b"pre")

    results = [run_backup(ctx, reason="scheduled", now=_at(d=day)) for day in (1, 2, 3)]

    assert all(r.ok for r in results)
    assert _zips(folder) == [
        "horde-backup-20261002-050000.zip",
        "horde-backup-20261003-050000.zip",
    ]
    assert results[2].path == str(folder / "horde-backup-20261003-050000.zip")
    assert (
        results[2].size == (folder / "horde-backup-20261003-050000.zip").stat().st_size
    )
    assert not list(folder.glob("*.part"))
    assert nightly.exists() and pre.exists()
    assert ctx.backup.last == results[2]
    assert ctx.backup.running is None
    manifest = inspect(folder / "horde-backup-20261003-050000.zip")
    assert manifest.counts["videos"] == 1


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_an_archive_is_readable_by_horde_s_user_only(init_db, monkeypatch):
    """It holds password hashes, the secret key and API keys. Where the folder
    (a network share, say) refuses the mode, the backup is still written."""
    ctx = init_db["ctx"]

    first = run_backup(ctx, reason="manual", now=_at(d=1))

    assert first.ok and first.path is not None
    assert stat.S_IMODE(Path(first.path).stat().st_mode) == 0o600

    def refused(_fd: int, _mode: int) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(schedule.os, "fchmod", refused)
    assert run_backup(ctx, reason="manual", now=_at(d=2)).ok


def test_a_failed_run_leaves_no_part_and_notifies(init_db, monkeypatch):
    ctx = init_db["ctx"]
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        ctx.notifier, "emit", lambda event, payload, **_k: sent.append((event, payload))
    )

    def broken(out, **_kwargs):
        out.write(b"PK partial")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(schedule, "write_archive", broken)

    result = run_backup(ctx, reason="scheduled", now=_at())

    assert result.ok is False
    assert result.error is not None and "No space left" in result.error
    assert result.path is None
    folder = init_db["data"] / "backups"
    assert not list(folder.glob("*.part")) and not list(folder.glob("*.zip"))
    assert [event for event, _ in sent] == ["backup_failed"]
    assert "No space left" in sent[0][1]["error"]
    assert ctx.backup.last == result
    failed = [t for t in activity.snapshot()["recent"] if t["kind"] == "backup"]
    assert failed[0]["status"] == "failed"


def test_leftover_part_files_from_earlier_runs_are_removed(init_db):
    ctx = init_db["ctx"]
    folder = init_db["data"] / "backups"
    folder.mkdir()
    stale = folder / "horde-backup-20261001-040000.zip.part"
    stale.write_bytes(b"half")
    other = folder / "mine.zip.part"
    other.write_bytes(b"not ours")

    run_backup(ctx, reason="manual", now=_at())

    assert not stale.exists()
    assert other.exists()


def test_a_video_mode_mirrors_the_files_and_lists_them(init_db, add_video):
    ctx = init_db["ctx"]
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 700)
    save_settings(ctx.paths, replace(load_settings(ctx.paths), media="unrecoverable"))

    result = run_backup(ctx, reason="manual", now=_at())

    assert result.ok and result.path is not None
    folder = init_db["data"] / "backups"
    assert (folder / "media/imports/a.mp4").read_bytes() == b"A" * 700
    manifest = inspect(Path(result.path))
    assert manifest.media_in_archive is False
    assert [m.file_path for m in manifest.media] == ["imports/a.mp4"]
    assert "media/imports/a.mp4" not in zipfile.ZipFile(result.path).namelist()


def test_a_run_keeps_the_backup_a_restore_still_copies_from(
    init_db, add_video, tmp_path, install_b
):
    """Restored onto a new install, the schedule (restored with the data) runs
    while the video files are still being copied back: it must not prune the
    archive they come from, nor the mirror files they are read from."""
    a = init_db["ctx"]
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 3000)
    nas = tmp_path / "nas"
    save_settings(
        a.paths,
        replace(load_settings(a.paths), dir=str(nas), keep=1, media="unrecoverable"),
    )
    source = run_backup(a, reason="scheduled", now=_at(d=1))
    assert source.ok and source.path is not None
    stage(Path(source.path), install_b)
    restart(install_b)

    with active(install_b):
        assert load_settings(install_b.paths).dir == str(nas)
        later = run_backup(install_b, reason="scheduled", now=_at(d=2))
        assert later.ok
        assert _zips(nas) == [
            "horde-backup-20261001-050000-videos.zip",
            "horde-backup-20261002-050000-videos.zip",
        ]
        assert (nas / "media/imports/a.mp4").is_file()
        progress = MediaRestoreProgress(total=0, done=0, failed=0, current=None)
        run_media_restore(
            install_b.paths, install_b.engine, progress, threading.Event()
        )

    assert (progress.done, progress.failed) == (1, 0)
    assert (install_b.paths.downloads / "imports/a.mp4").read_bytes() == b"A" * 3000


def test_mirror_copies_of_videos_not_on_disk_are_kept(init_db, add_video):
    """A video shown "not on disk" is in no new backup's file list; its mirror
    copy may be the only one left, so pruning keeps it."""
    ctx = init_db["ctx"]
    subs = '[{"lang":"en","path":"imports/a.en.vtt","auto":false}]'
    add_video(file_path="imports/a.mp4", subtitles=subs, write_file=True)
    (init_db["downloads"] / "imports/a.en.vtt").write_text("WEBVTT")
    save_settings(
        ctx.paths, replace(load_settings(ctx.paths), keep=1, media="unrecoverable")
    )
    assert run_backup(ctx, reason="scheduled", now=_at(d=1)).ok
    (init_db["downloads"] / "imports/a.mp4").unlink()
    (init_db["downloads"] / "imports/a.en.vtt").unlink()
    with Session(init_db["engine"]) as session:
        video = session.exec(select(Video)).one()
        video.status = VideoStatus.missing
        session.add(video)
        session.commit()

    for day in (2, 3):
        assert run_backup(ctx, reason="scheduled", now=_at(d=day)).ok

    folder = init_db["data"] / "backups"
    assert _zips(folder) == ["horde-backup-20261003-050000-videos.zip"]
    assert (folder / "media/imports/a.mp4").is_file()
    assert (folder / "media/imports/a.en.vtt").is_file()


def _manifest_archive(folder: Path, name: str, media: list[str]) -> Path:
    manifest = Manifest(
        format=FORMAT_VERSION,
        horde_version="test",
        schema_revision=None,
        created_at=datetime.now(UTC),
        mode="unrecoverable",
        data_dir="/data",
        counts={},
        media=[MediaEntry(p, 1) for p in media],
        media_in_archive=False,
        encryption=None,
    )
    path = folder / name
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", manifest.to_json())
    return path


def test_mirror_copies_only_changed_files_and_prunes_by_reference(tmp_path):
    downloads = tmp_path / "downloads"
    folder = tmp_path / "backups"
    (downloads / "a").mkdir(parents=True)
    folder.mkdir()
    (downloads / "a/x.mp4").write_bytes(b"x" * 100)
    (downloads / "a/y.mp4").write_bytes(b"y" * 200)
    x, y = MediaEntry("a/x.mp4", 100), MediaEntry("a/y.mp4", 200)
    never = threading.Event()

    assert sync_mirror(folder, [x, y], downloads, never) == 2
    assert sync_mirror(folder, [x, y], downloads, never) == 0
    (downloads / "a/y.mp4").write_bytes(b"Y" * 300)
    assert sync_mirror(folder, [x, MediaEntry("a/y.mp4", 300)], downloads, never) == 1
    assert (folder / "media/a/y.mp4").read_bytes() == b"Y" * 300
    assert not list((folder / "media").rglob("*.part"))

    older = _manifest_archive(
        folder, "horde-backup-20261001-040000-videos.zip", ["a/x.mp4", "a/y.mp4"]
    )
    _manifest_archive(folder, "horde-backup-20261002-040000-videos.zip", ["a/x.mp4"])

    assert prune(folder, 2) == []
    assert (folder / "media/a/y.mp4").exists()

    assert prune(folder, 1) == [older]
    assert not older.exists()
    assert not (folder / "media/a/y.mp4").exists()
    assert (folder / "media/a/x.mp4").exists()


def test_a_kept_archive_that_cannot_be_read_stops_mirror_pruning(tmp_path):
    folder = tmp_path / "backups"
    (folder / "media").mkdir(parents=True)
    (folder / "media/kept.mp4").write_bytes(b"k")
    _manifest_archive(folder, "horde-backup-20261001-040000-videos.zip", [])
    (folder / "horde-backup-20261002-040000-videos.zip").write_bytes(b"not a zip")

    prune(folder, 2)

    assert (folder / "media/kept.mp4").exists()


def test_prune_leaves_a_media_folder_horde_did_not_make(tmp_path):
    folder = tmp_path / "nas"
    (folder / "media/movies").mkdir(parents=True)
    (folder / "media/movies/film.mkv").write_bytes(b"film")
    _manifest_archive(folder, "horde-backup-20261001-040000.zip", [])

    prune(folder, 7)

    assert (folder / "media/movies/film.mkv").read_bytes() == b"film"


def test_sync_mirror_refuses_a_media_folder_horde_did_not_make(tmp_path):
    downloads = tmp_path / "downloads"
    folder = tmp_path / "nas"
    downloads.mkdir()
    (downloads / "x.mp4").write_bytes(b"x")
    (folder / "media/movies").mkdir(parents=True)
    (folder / "media/movies/film.mkv").write_bytes(b"film")

    with pytest.raises(mirror.MirrorNotOwned):
        sync_mirror(folder, [MediaEntry("x.mp4", 1)], downloads, threading.Event())

    assert not (folder / "media/x.mp4").exists()


def test_a_folder_with_someone_elses_media_folder_is_refused(init_db, tmp_path):
    paths = init_db["ctx"].paths
    folder = tmp_path / "nas"
    (folder / "media/movies").mkdir(parents=True)
    (folder / "media/movies/film.mkv").write_bytes(b"film")

    with pytest.raises(BackupDirError, match="media"):
        schedule.check_dir(paths, str(folder))


def test_a_folder_whose_media_folder_holds_horde_s_folders_is_refused(
    init_db, tmp_path
):
    paths = init_db["ctx"].paths
    srv = tmp_path / "srv"
    # An empty library, so only the overlap (not foreign files) can refuse it.
    (srv / "media").mkdir(parents=True)
    library_is_media = replace(paths, downloads=srv / "media")
    data_in_media = replace(paths, data=srv / "media/data")

    with pytest.raises(BackupDirError, match="library"):
        schedule.check_dir(library_is_media, str(srv))
    with pytest.raises(BackupDirError, match="data folder"):
        schedule.check_dir(data_in_media, str(srv))
    assert not (srv / "media" / mirror.MIRROR_MARKER).exists()


def test_a_run_rechecks_a_stored_folder_inside_the_library(init_db, add_video):
    ctx = init_db["ctx"]
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 10)
    inside = init_db["downloads"] / "bk"
    # Stored without the check, as a restored settings file would be.
    app_settings.save(
        {"backup": {**asdict(load_settings(ctx.paths)), "dir": str(inside)}}
    )

    result = run_backup(ctx, reason="manual", now=_at())

    assert not result.ok
    assert "library" in (result.error or "")
    assert not inside.exists()


def test_a_run_does_not_create_a_missing_backup_folder(init_db, tmp_path):
    """A folder from another machine (a restore) or an unmounted share: the run
    says so instead of filling the local disk."""
    ctx = init_db["ctx"]
    gone = tmp_path / "unmounted" / "backups"
    app_settings.save(
        {"backup": {**asdict(load_settings(ctx.paths)), "dir": str(gone)}}
    )

    result = run_backup(ctx, reason="manual", now=_at())

    assert not result.ok
    assert str(gone) in (result.error or "")
    assert not gone.exists()


def test_unwritable_dir_is_refused_with_a_reason(init_db, tmp_path):
    paths = init_db["ctx"].paths
    current = load_settings(paths)
    blocker = tmp_path / "a-file"
    blocker.write_text("x")

    with pytest.raises(BackupDirError) as raised:
        save_settings(paths, replace(current, dir=str(blocker / "backups")))
    assert str(raised.value)

    with pytest.raises(BackupDirError, match="full path"):
        save_settings(paths, replace(current, dir="relative/backups"))
    with pytest.raises(BackupDirError, match="library"):
        save_settings(paths, replace(current, dir=str(init_db["downloads"] / "bk")))

    # Root can write to a read-only directory; Windows ignores a folder's mode.
    if os.name != "nt" and os.geteuid() != 0:
        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        try:
            with pytest.raises(BackupDirError):
                save_settings(paths, replace(current, dir=str(locked)))
        finally:
            locked.chmod(0o700)
    assert load_settings(paths) == current


def test_a_folder_inside_the_data_folder_must_be_the_backups_one(init_db):
    """Elsewhere in the data folder, a backup would hold the earlier ones (in
    thumbnails/, say) or a restore would move them aside with the data."""
    paths = init_db["ctx"].paths
    current = load_settings(paths)
    data = init_db["data"]

    for inside in (data, data / "thumbnails", data / "restore" / "previous"):
        with pytest.raises(BackupDirError, match="data folder"):
            save_settings(paths, replace(current, dir=str(inside)))
    assert load_settings(paths) == current

    nested = save_settings(paths, replace(current, dir=str(data / "backups" / "b")))
    assert nested.dir == str(data / "backups" / "b")


def test_busy_lock_refuses_a_second_run(init_db):
    ctx = init_db["ctx"]
    with ctx.backup.lock, pytest.raises(BackupBusy):
        run_backup(ctx, reason="manual")


def test_encrypted_scheduled_backup_uses_the_saved_passphrase(init_db):
    ctx = init_db["ctx"]
    save_settings(ctx.paths, replace(load_settings(ctx.paths), passphrase="pw"))

    result = run_backup(ctx, reason="scheduled", now=_at())

    assert result.ok and result.path is not None
    assert inspect(Path(result.path)).encryption is not None
    assert "data.enc" in zipfile.ZipFile(result.path).namelist()


def test_metrics_report_the_newest_scheduled_archive(init_db, client):
    ctx = init_db["ctx"]

    def sample() -> int:
        text = client.get("/api/metrics").text
        found = re.search(r"^horde_last_backup_timestamp_seconds (\d+)$", text, re.M)
        assert found is not None
        return int(found.group(1))

    assert sample() == 0
    run_backup(ctx, reason="manual", now=_at(d=1))
    newest = run_backup(ctx, reason="manual", now=_at(d=2))
    assert newest.path is not None
    assert sample() == int(Path(newest.path).stat().st_mtime)


def test_metrics_treat_an_archive_that_cannot_be_read_as_none(
    init_db, client, monkeypatch
):
    """Pruned (or its share gone) between listing and reading: not a failed scrape."""
    monkeypatch.setattr(
        schedule, "newest_archive", lambda _paths: init_db["data"] / "gone.zip"
    )

    resp = client.get("/api/metrics")

    assert resp.status_code == 200
    assert re.search(r"^horde_last_backup_timestamp_seconds 0$", resp.text, re.M)


def test_a_backup_can_run_while_other_threads_write(init_db):
    ctx = init_db["ctx"]
    stop = threading.Event()
    wrote_one = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        n = 0
        try:
            while not stop.is_set():
                n += 1
                with Session(init_db["engine"]) as session:
                    session.add(
                        Video(title=f"v{n}", channel="C", file_path=f"C/v{n}.mp4")
                    )
                    session.commit()
                wrote_one.set()
        except Exception as exc:  # noqa: BLE001 - handed to the main thread below
            errors.append(exc)

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        assert wrote_one.wait(10), "the writer never committed a row"
        result = run_backup(ctx, reason="manual", now=_at())
    finally:
        stop.set()
        thread.join(10)
    assert not errors
    assert result.ok and result.path is not None
    copy = init_db["data"] / "copy.db"
    copy.write_bytes(zipfile.ZipFile(result.path).read("horde.db"))
    with sqlite3.connect(copy) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("SELECT count(*) FROM videos").fetchone()[0] > 0
    conn.close()


def test_the_worker_writes_a_due_backup_and_stops_promptly(init_db):
    ctx = init_db["ctx"]
    worker = create_worker(
        ctx, clock=lambda: _at(hour=6), startup_delay=0, interval=0.05
    )
    worker.start()
    folder = init_db["data"] / "backups"
    deadline = time.monotonic() + 10
    while not _zips(folder) and time.monotonic() < deadline:
        time.sleep(0.02)
    started = time.monotonic()
    assert worker.stop(timeout=5)
    assert time.monotonic() - started < 2
    assert _zips(folder) == ["horde-backup-20261015-060000.zip"]
    assert worker.name == "nightly-backup"


def test_failure_backs_off_an_hour(init_db, monkeypatch):
    ctx = init_db["ctx"]
    attempts = []

    def failing(*_a, **_k):
        attempts.append(1)
        raise OSError("disk full")

    monkeypatch.setattr(schedule, "write_archive", failing)
    monkeypatch.setattr(ctx.notifier, "emit", lambda *_a, **_k: None)
    worker = create_worker(
        ctx,
        clock=lambda: _at(hour=6),
        startup_delay=0,
        interval=0.01,
        retry_after=30,
    )
    worker.start()
    time.sleep(0.3)
    assert worker.stop(timeout=5)
    assert len(attempts) == 1


def test_the_worker_prunes_replaced_data_once_a_day(init_db, monkeypatch):
    ctx = init_db["ctx"]
    calls: list[datetime] = []
    monkeypatch.setattr(schedule, "prune_previous", lambda _p, now: calls.append(now))
    save_settings(ctx.paths, replace(load_settings(ctx.paths), enabled=False))
    worker = create_worker(
        ctx, clock=lambda: _at(hour=6), startup_delay=0, interval=0.01
    )
    worker.start()
    time.sleep(0.3)
    assert worker.stop(timeout=5)
    assert len(calls) == 1
    assert not _zips(init_db["data"] / "backups")


def test_lifespan_registers_the_backup_worker_even_when_disabled(init_db, monkeypatch):
    monkeypatch.setattr("app.services.ytdlp_common.ensure_plugins_loaded", lambda: None)
    monkeypatch.setenv("HORDE_BACKUP_ENABLED", "0")
    with TestClient(main.app) as client:
        names = {w.name for w in client.app.state.workers.workers}
    assert "nightly-backup" in names


def test_stopping_cancels_a_run_part_way(init_db, add_video, monkeypatch):
    ctx = init_db["ctx"]
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 700)
    save_settings(ctx.paths, replace(load_settings(ctx.paths), media="all"))
    stop = threading.Event()
    real = mirror.sync_mirror

    def stop_then_sync(*args, **kwargs):
        stop.set()
        return real(*args, **kwargs)

    monkeypatch.setattr(schedule, "sync_mirror", stop_then_sync)
    sent: list[str] = []
    monkeypatch.setattr(
        ctx.notifier, "emit", lambda event, *_a, **_k: sent.append(event)
    )

    result = run_backup(ctx, reason="manual", now=_at(), stop=stop)

    assert result.ok is False
    assert result.error is not None and "stopped" in result.error
    assert sent == []
    folder = init_db["data"] / "backups"
    assert not _zips(folder) and not list(folder.glob("*.part"))
