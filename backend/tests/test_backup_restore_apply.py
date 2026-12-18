"""Applying a staged restore at the next start (``services/backup/restore.py``).

Each test makes a backup of install A (the ``init_db`` fixture), then restores it
into install B (the ``install_b`` fixture) with ``restore_helpers``.
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from restore_helpers import active as _active
from restore_helpers import backup_of_a as _backup_of_a
from restore_helpers import restart as _restart
from restore_helpers import stage as _stage
from sqlmodel import Session, col, select

from app import context
from app.database import init_db as migrate
from app.models import (
    DownloadJob,
    JobStatus,
    ModelTestKind,
    ModelTestRun,
    ModelTestStatus,
    MonitoringToken,
    Playlist,
    PlaylistItem,
    TrashEntry,
    UserInvite,
    UserSession,
    UserVideoState,
    Video,
    VideoStatus,
)
from app.services import app_settings
from app.services.auth import accounts, invites, monitoring_token, passwords
from app.services.backup import restore
from app.services.backup.restore import (
    apply_pending,
    finish_pending,
    last_restore,
    mark_answered,
    prepare,
    prune_previous,
    start,
    undo_swapped,
)
from app.services.backup.schedule import load_settings, save_settings
from app.services.paths import TRASH_DIR_NAME


def _restore(
    init_db, tmp_path: Path, b: context.AppContext, mode: str = "none"
) -> None:
    _stage(_backup_of_a(init_db, tmp_path, mode), b)
    _restart(b)


def _alice(session: Session):
    return accounts.create_user(session, "alice", "pw-alice-123", is_admin=True)


def test_restore_brings_back_accounts_settings_history_and_playlists(
    init_db, add_video, session, tmp_path, install_b
):
    alice = _alice(session)
    video = add_video(write_file=True)
    playlist = Playlist(name="Faves", owner_user_id=alice.id)
    session.add(playlist)
    session.commit()
    session.add(PlaylistItem(playlist_id=playlist.id, video_id=video.id))
    session.add(
        UserVideoState(
            user_id=alice.id,
            video_id=video.id,
            position_sec=42.0,
            last_watched_at=datetime.now(UTC),
        )
    )
    session.commit()
    app_settings.save({"progress_expiry_days": 30})

    _restore(init_db, tmp_path, install_b)

    with _active(install_b), Session(install_b.engine) as s:
        user = accounts.get_by_username(s, "alice")
        assert user is not None
        assert passwords.verify_password("pw-alice-123", user.password_hash)
        assert [p.name for p in s.exec(select(Playlist)).all()] == ["Faves"]
        assert [i.video_id for i in s.exec(select(PlaylistItem)).all()] == [video.id]
        state = s.exec(select(UserVideoState)).one()
        assert state.position_sec == 42.0
        assert app_settings.load()["progress_expiry_days"] == 30
    report = last_restore(install_b.paths)
    assert report is not None and report.error is None
    assert report.counts["users"] == 1
    assert not (install_b.paths.data / "restore" / "pending.json").exists()


def test_model_test_files_come_with_the_backup(init_db, tmp_path, install_b):
    """Model test reports are named by run id: they must come with the restored
    runs, not stay behind as another install's reports under the same ids."""
    report = Path("model-tests") / "runs" / "1.json"
    (init_db["data"] / report).parent.mkdir(parents=True)
    (init_db["data"] / report).write_text('{"from": "A"}')
    (install_b.paths.data / report).parent.mkdir(parents=True)
    (install_b.paths.data / report).write_text('{"from": "B"}')

    _restore(init_db, tmp_path, install_b)

    assert (install_b.paths.data / report).read_text() == '{"from": "A"}'
    previous = install_b.paths.data / "restore" / "previous"
    assert (previous / report).read_text() == '{"from": "B"}'


def test_sessions_and_unfinished_downloads_are_dropped(
    init_db, session, tmp_path, install_b
):
    alice = _alice(session)
    session.add(
        UserSession(
            user_id=alice.id,
            token_hash="x" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    )
    session.add(
        DownloadJob(url="https://youtu.be/aaaaaaaaaaa", status=JobStatus.queued)
    )
    session.add(
        DownloadJob(url="https://youtu.be/bbbbbbbbbbb", status=JobStatus.downloading)
    )
    session.add(
        DownloadJob(url="https://youtu.be/ccccccccccc", status=JobStatus.completed)
    )
    session.commit()

    _restore(init_db, tmp_path, install_b)

    with Session(install_b.engine) as s:
        assert s.exec(select(UserSession)).all() == []
        assert [j.status for j in s.exec(select(DownloadJob)).all()] == [
            JobStatus.completed
        ]


def test_credentials_revoked_since_the_backup_do_not_come_back(
    init_db, session, tmp_path, install_b
):
    """Revoking the monitoring token or an invite deletes its row, so a restored
    one may be one revoked since the backup: neither comes back. An invite
    already used stays, as the record of who joined."""
    alice = _alice(session)
    monitoring_token.create(session)
    invites.create(session, alice.id, granted=None, label="unused")
    used, _token = invites.create(session, alice.id, granted=None, label="used")
    used.used_at = datetime.now(UTC)
    session.add(used)
    session.commit()

    _restore(init_db, tmp_path, install_b)

    with Session(install_b.engine) as s:
        assert s.exec(select(MonitoringToken)).all() == []
        assert [i.label for i in s.exec(select(UserInvite)).all()] == ["used"]


def test_model_tests_left_to_run_are_ended(init_db, session, tmp_path, install_b):
    """Like unfinished downloads: a model test queued or running when the backup
    was made would run on its own after the restore, spending money."""
    for status in (
        ModelTestStatus.queued,
        ModelTestStatus.running,
        ModelTestStatus.done,
    ):
        session.add(ModelTestRun(kind=ModelTestKind.test_set, status=status))
    session.commit()

    _restore(init_db, tmp_path, install_b)

    with Session(install_b.engine) as s:
        runs = s.exec(select(ModelTestRun).order_by(col(ModelTestRun.id))).all()
    assert [r.status for r in runs] == [
        ModelTestStatus.cancelled,
        ModelTestStatus.cancelled,
        ModelTestStatus.done,
    ]
    assert runs[0].error == restore.STOPPED_BY_RESTORE
    assert runs[0].finished_at is not None and runs[2].error is None


def test_videos_without_files_become_missing_and_files_present_stay_ready(
    init_db, add_video, tmp_path, install_b
):
    here = add_video(write_file=True)
    gone = add_video(write_file=True)
    copy = install_b.paths.downloads / here.file_path
    copy.parent.mkdir(parents=True)
    shutil.copy(init_db["downloads"] / here.file_path, copy)

    _restore(init_db, tmp_path, install_b)

    with Session(install_b.engine) as s:
        assert s.get(Video, here.id).status == VideoStatus.ready
        assert s.get(Video, gone.id).status == VideoStatus.missing
    report = last_restore(install_b.paths)
    assert report is not None and report.missing == 1


def test_thumbnail_paths_are_rewritten_to_this_data_dir(
    init_db, add_video, session, tmp_path, install_b
):
    thumbs = init_db["data"] / "thumbnails"
    thumbs.mkdir(exist_ok=True)
    for name in ("1.jpg", "2.jpg", "playlist_1.jpg"):
        (thumbs / name).write_bytes(b"jpeg")
    first = add_video(
        thumbnail_path=str(thumbs / "1.jpg"),
        sprite_path=str(init_db["data"] / "sprites" / "1.jpg"),
    )
    second = add_video(thumbnail_path="C:\\Users\\x\\Horde\\data\\thumbnails\\2.jpg")
    gone_thumb = add_video(thumbnail_path=str(thumbs / "404.jpg"))
    session.add(Playlist(name="P", cover_path=str(thumbs / "playlist_1.jpg")))
    session.commit()

    _restore(init_db, tmp_path, install_b)

    b_thumbs = install_b.paths.thumbnails
    with Session(install_b.engine) as s:
        row = s.get(Video, first.id)
        assert row.thumbnail_path == str(b_thumbs / "1.jpg")
        assert Path(row.thumbnail_path).is_file()
        assert row.sprite_path is None
        assert s.get(Video, second.id).thumbnail_path == str(b_thumbs / "2.jpg")
        assert s.get(Video, gone_thumb.id).thumbnail_path is None
        cover = s.exec(select(Playlist)).one().cover_path
        assert cover == str(b_thumbs / "playlist_1.jpg")


def test_a_backup_folder_inside_the_data_folder_moves_with_it(
    init_db, tmp_path, install_b
):
    a = init_db["ctx"].paths
    save_settings(a, replace(load_settings(a), dir=str(a.data / "backups" / "nightly")))

    _restore(init_db, tmp_path, install_b)

    with _active(install_b):
        moved = load_settings(install_b.paths).dir
    assert moved == str(install_b.paths.data / "backups" / "nightly")


def test_a_second_restore_drops_the_first_ones_files_to_copy(
    init_db, add_video, tmp_path, install_b
):
    """Otherwise the copy-back puts the first backup's videos into the second
    backup's library."""
    add_video(file_path="imports/a.mp4", write_file=True, file_bytes=b"A" * 10)
    _restore(init_db, tmp_path, install_b, mode="unrecoverable")
    to_copy = install_b.paths.data / "restore" / "pending-media.json"
    assert to_copy.is_file()

    _restore(init_db, tmp_path, install_b)  # without videos

    assert not to_copy.exists()


def test_trash_entries_without_a_folder_are_dropped(
    init_db, session, tmp_path, install_b
):
    for folder in ("kept", "lost"):
        session.add(
            TrashEntry(folder=folder, video_id=90, title=folder, relative_path="x.mp4")
        )
    session.commit()
    (install_b.paths.downloads / TRASH_DIR_NAME / "kept").mkdir(parents=True)

    _restore(init_db, tmp_path, install_b)

    with Session(install_b.engine) as s:
        assert [e.folder for e in s.exec(select(TrashEntry)).all()] == ["kept"]


def test_restore_over_existing_media_keeps_unknown_files(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    add_video()
    unknown = install_b.paths.downloads / "Other" / "x.mp4"
    unknown.parent.mkdir(parents=True)
    unknown.write_bytes(b"\x00" * 512)

    _restore(init_db, tmp_path, install_b)

    assert unknown.is_file()
    from app.services import scanner

    monkeypatch.setattr(scanner, "probe_is_playable", lambda _path: True)
    with _active(install_b):
        scanner.ingest_media_file(
            Session(install_b.engine), unknown, require_stable=False
        )
    with Session(install_b.engine) as s:
        found = s.exec(select(Video).where(Video.file_path == "Other/x.mp4")).one()
        assert found.needs_review is True


def test_a_failed_swap_rolls_back_and_reports(
    init_db, tmp_path, install_b, monkeypatch
):
    original_db = (install_b.paths.data / "horde.db").read_bytes()
    (install_b.paths.data / "secret_key").write_bytes(b"B" * 32)
    (init_db["data"] / "secret_key").write_bytes(b"A" * 32)
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    real_move = restore._move

    def failing(src: Path, dest: Path) -> None:
        if src.name == "secret_key" and "staged-" in str(src):
            raise OSError("disk on fire")
        real_move(src, dest)

    monkeypatch.setattr(restore, "_move", failing)

    with _active(install_b):
        apply_pending(install_b.paths)

    data = install_b.paths.data
    assert (data / "horde.db").read_bytes() == original_db
    assert (data / "secret_key").read_bytes() == b"B" * 32
    report = last_restore(install_b.paths)
    assert report is not None and report.error is not None
    assert "disk on fire" in report.error
    assert not (data / "restore" / "pending.json").exists()
    assert not list((data / "restore").glob("staged-*"))


def test_a_swap_cut_short_by_a_crash_is_undone_and_redone(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    add_video()
    (install_b.paths.data / "secret_key").write_bytes(b"B" * 32)
    (init_db["data"] / "secret_key").write_bytes(b"A" * 32)
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    real_move = restore._move

    class Crash(BaseException):
        """Stands in for the process being killed part way through the swap."""

    def crashing(src: Path, dest: Path) -> None:
        if src.name == "secret_key" and "staged-" in str(src):
            raise Crash
        real_move(src, dest)

    monkeypatch.setattr(restore, "_move", crashing)
    with _active(install_b), pytest.raises(Crash):
        apply_pending(install_b.paths)
    monkeypatch.setattr(restore, "_move", real_move)

    _restart(install_b)

    assert (install_b.paths.data / "secret_key").read_bytes() == b"A" * 32
    with Session(install_b.engine) as s:
        assert len(s.exec(select(Video)).all()) == 1
    report = last_restore(install_b.paths)
    assert report is not None and report.error is None


def test_a_swap_cut_short_after_a_folder_moved_aside_is_undone(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    """Killed between moving the live ``thumbnails/`` aside and moving the
    backup's in: the next start's ``paths.ensure()`` makes an empty one, which
    the undo must not try to move onto the backup's (not empty) folder."""
    add_video()
    (init_db["data"] / "thumbnails").mkdir(exist_ok=True)
    (init_db["data"] / "thumbnails" / "a.jpg").write_bytes(b"A")
    install_b.paths.thumbnails.mkdir()
    (install_b.paths.thumbnails / "b.jpg").write_bytes(b"B")
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    real_move = restore._move

    class Crash(BaseException):
        """Stands in for the process being killed part way through the swap."""

    def crashing(src: Path, dest: Path) -> None:
        if src.name == "thumbnails" and "staged-" in str(src):
            raise Crash
        real_move(src, dest)

    monkeypatch.setattr(restore, "_move", crashing)
    with _active(install_b), pytest.raises(Crash):
        apply_pending(install_b.paths)
    monkeypatch.setattr(restore, "_move", real_move)

    _restart(install_b)

    assert (install_b.paths.thumbnails / "a.jpg").read_bytes() == b"A"
    assert (
        install_b.paths.data / "restore" / "previous" / "thumbnails" / "b.jpg"
    ).read_bytes() == b"B"
    report = last_restore(install_b.paths)
    assert report is not None and report.error is None


def test_an_undo_of_a_cut_short_swap_that_fails_once_starts_on_the_old_data(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    """The undo of a swap cut short is handled like any failed swap: a move
    that fails is retried once, then the restore is given up with its reason
    instead of stopping the start."""
    add_video()
    (install_b.paths.data / "secret_key").write_bytes(b"B" * 32)
    (init_db["data"] / "secret_key").write_bytes(b"A" * 32)
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    real_move = restore._move

    class Crash(BaseException):
        """Stands in for the process being killed part way through the swap."""

    def crashing(src: Path, dest: Path) -> None:
        if src.name == "secret_key" and "staged-" in str(src):
            raise Crash
        real_move(src, dest)

    monkeypatch.setattr(restore, "_move", crashing)
    with _active(install_b), pytest.raises(Crash):
        apply_pending(install_b.paths)
    failures = [OSError(5, "Input/output error")]

    def flaky(src: Path, dest: Path) -> None:
        if failures:
            raise failures.pop()
        real_move(src, dest)

    monkeypatch.setattr(restore, "_move", flaky)
    with _active(install_b):
        install_b.paths.ensure()
        assert apply_pending(install_b.paths) is False

    assert (install_b.paths.data / "secret_key").read_bytes() == b"B" * 32
    report = last_restore(install_b.paths)
    assert report is not None and report.error is not None
    assert "Input/output error" in report.error


def test_finish_is_resumable_after_a_crash(init_db, add_video, tmp_path, install_b):
    add_video()
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    with _active(install_b):
        apply_pending(install_b.paths)
        install_b.engine.dispose()
        migrate(install_b.engine)
        finish_pending(install_b.engine, install_b.paths)
        first = last_restore(install_b.paths)
        finish_pending(install_b.engine, install_b.paths)

    assert last_restore(install_b.paths) == first


def test_previous_state_is_kept_then_pruned_after_7_days(init_db, tmp_path, install_b):
    original_db = (install_b.paths.data / "horde.db").read_bytes()
    _restore(init_db, tmp_path, install_b)
    previous = install_b.paths.data / "restore" / "previous"
    assert (previous / "horde.db").read_bytes() == original_db

    report = last_restore(install_b.paths)
    assert report is not None
    assert prune_previous(install_b.paths, report.at + timedelta(days=6)) is False
    assert previous.is_dir()
    assert prune_previous(install_b.paths, report.at + timedelta(days=8)) is True
    assert not previous.exists()


def test_previous_state_is_kept_while_a_restore_is_unfinished(
    init_db, tmp_path, install_b, monkeypatch
):
    """An earlier restore's report must not date the data this one replaced:
    while the new restore is not finished, nothing in ``previous/`` goes."""
    _restore(init_db, tmp_path, install_b)
    earlier = last_restore(install_b.paths)
    assert earlier is not None
    original_db = (install_b.paths.data / "horde.db").read_bytes()
    (tmp_path / "second").mkdir()
    _stage(_backup_of_a(init_db, tmp_path / "second"), install_b)

    def failing(*_args, **_kwargs):
        raise RuntimeError("fix-up failed")

    monkeypatch.setattr(restore, "_fix_up", failing)
    _restart(install_b)
    previous = install_b.paths.data / "restore" / "previous"
    assert (previous / "horde.db").read_bytes() == original_db

    assert prune_previous(install_b.paths, earlier.at + timedelta(days=30)) is False
    assert (previous / "horde.db").read_bytes() == original_db


def test_the_finished_dialog_is_answered_once(init_db, tmp_path, install_b):
    _restore(init_db, tmp_path, install_b)
    report = last_restore(install_b.paths)
    assert report is not None and report.answered is False

    mark_answered(install_b.paths)

    report = last_restore(install_b.paths)
    assert report is not None and report.answered is True


def test_lifespan_applies_a_pending_restore_before_init_db(init_db, monkeypatch):
    from app import main

    calls: list[str] = []
    real_init = main.init_db
    monkeypatch.setattr(main, "apply_pending", lambda _paths: calls.append("apply"))
    monkeypatch.setattr(
        main, "init_db", lambda engine: (calls.append("init_db"), real_init(engine))
    )
    monkeypatch.setattr(
        main, "finish_pending", lambda _engine, _paths: calls.append("finish")
    )
    monkeypatch.setattr("app.services.ytdlp_common.ensure_plugins_loaded", lambda: None)

    with TestClient(main.app):
        pass

    assert calls == ["apply", "init_db", "finish"]


def test_a_restored_database_that_will_not_open_is_undone(init_db, tmp_path, install_b):
    original_db = (install_b.paths.data / "horde.db").read_bytes()
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    with _active(install_b):
        apply_pending(install_b.paths)

        assert undo_swapped(install_b.paths, "migration exploded") is True
        assert undo_swapped(install_b.paths, "again") is False

    assert (install_b.paths.data / "horde.db").read_bytes() == original_db
    report = last_restore(install_b.paths)
    assert report is not None and report.error == "migration exploded"
    assert not (install_b.paths.data / "restore" / "pending.json").exists()


def test_an_undo_keeps_live_data_it_cannot_put_back(init_db, tmp_path, install_b):
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    with _active(install_b):
        assert apply_pending(install_b.paths) is True
        shutil.rmtree(install_b.paths.data / "restore" / "previous")

        assert undo_swapped(install_b.paths, "migration exploded") is False

    assert (install_b.paths.data / "horde.db").is_file()


def test_an_undo_cut_short_is_finished_at_the_next_start(
    init_db, add_video, tmp_path, install_b, monkeypatch
):
    add_video()  # only in A: B's own data has no video
    (install_b.paths.data / "secret_key").write_bytes(b"B" * 32)
    _stage(_backup_of_a(init_db, tmp_path), install_b)
    real_move = restore._move

    class Crash(BaseException):
        """Stands in for the process being killed part way through the undo."""

    def crashing(src: Path, dest: Path) -> None:
        if src.name == "secret_key" and "previous" in src.parts:
            raise Crash
        real_move(src, dest)

    with _active(install_b):
        apply_pending(install_b.paths)
        install_b.engine.dispose()
        monkeypatch.setattr(restore, "_move", crashing)
        with pytest.raises(Crash):
            undo_swapped(install_b.paths, "migration exploded")
        monkeypatch.setattr(restore, "_move", real_move)

    _restart(install_b)

    assert (install_b.paths.data / "secret_key").read_bytes() == b"B" * 32
    with Session(install_b.engine) as s:
        assert s.exec(select(Video)).all() == []
    report = last_restore(install_b.paths)
    assert report is not None and report.error == "migration exploded"


def test_a_later_start_does_not_undo_a_restore_left_swapped(
    init_db, tmp_path, monkeypatch
):
    """A restore whose finish failed stays "swapped" while Horde runs on it: an
    unrelated failure at a later start must neither roll it back nor delete it."""
    from app import main

    paths = init_db["ctx"].paths
    archive = _backup_of_a(init_db, tmp_path)
    start(
        paths,
        prepare(archive, None, paths=paths, delete_archive_after=False),
        requested_by="alice",
    )
    init_db["engine"].dispose()  # a start is a new process: nothing holds it
    apply_pending(paths)  # an earlier start, whose finish then failed
    restored = (paths.data / "horde.db").read_bytes()

    def failing(engine) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(main, "init_db", failing)
    monkeypatch.setattr("app.services.ytdlp_common.ensure_plugins_loaded", lambda: None)

    with pytest.raises(RuntimeError, match="disk full"), TestClient(main.app):
        pass

    assert (paths.data / "horde.db").read_bytes() == restored
    assert (paths.data / "restore" / "previous" / "horde.db").is_file()


def test_lifespan_puts_the_old_data_back_when_init_db_fails_on_a_restore(
    init_db, add_video, session, tmp_path, monkeypatch
):
    from app import main

    add_video()
    archive = _backup_of_a(init_db, tmp_path)
    paths = init_db["ctx"].paths
    start(
        paths,
        prepare(archive, None, paths=paths, delete_archive_after=False),
        requested_by="alice",
    )
    add_video()  # only in the live data, not in the backup
    real_init = main.init_db
    calls: list[str] = []

    def init_once_failing(engine) -> None:
        calls.append("init_db")
        if len(calls) == 1:
            raise RuntimeError("cannot upgrade")
        real_init(engine)

    monkeypatch.setattr(main, "init_db", init_once_failing)
    monkeypatch.setattr("app.services.ytdlp_common.ensure_plugins_loaded", lambda: None)
    # A start is a new process: the test's own session must not hold horde.db
    # open while the restore swaps it (Windows refuses to move an open file).
    session.close()
    init_db["engine"].dispose()  # the app starts on an engine of its own

    with TestClient(main.app):
        pass

    assert calls == ["init_db", "init_db"]
    with Session(init_db["engine"]) as s:
        assert len(s.exec(select(Video)).all()) == 2
    report = last_restore(paths)
    assert report is not None and "cannot upgrade" in (report.error or "")


def test_request_restart_takes_the_graceful_shutdown_path(monkeypatch):
    """SIGTERM raised in the process reaches uvicorn's handler on every platform.
    ``os.kill`` of our own pid would be ``TerminateProcess`` on Windows (the
    desktop app): no lifespan shutdown at all."""
    import os
    import signal

    from app.services.backup.restore import request_restart

    raised: list[int] = []
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(signal, "raise_signal", raised.append)
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append((pid, sig)))

    request_restart()

    assert raised == [signal.SIGTERM]
    assert killed == []
