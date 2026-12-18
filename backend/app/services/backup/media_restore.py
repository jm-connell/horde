"""Copy a restored backup's video files back into ``DOWNLOADS_DIR``.

``finish_pending`` leaves the list in ``restore/pending-media.json``; this job runs
in the background after that start, so a large restore does not hold the server
down. It reads the archive, or for a scheduled backup the ``media/`` mirror beside
it. Each file is written under a temporary name and then renamed, so a file at its
final path is complete: a stopped run resumes by skipping the files already there.
A file that is already in the library is never overwritten.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from ...context import AppContext, Paths
from ...models import Video, VideoStatus
from .. import activity
from ..fsutil import is_within
from ..workers import BackgroundWorker
from .archive import MEDIA_PREFIX, MediaEntry, safe_media_path
from .restore import MIRROR_DIR, PENDING_MEDIA_FILE, mark_media_copied, restore_dir
from .state import MediaRestoreProgress

logger = logging.getLogger(__name__)

__all__ = ["WORKER_NAME", "create_worker", "files_still_needed", "run_media_restore"]

WORKER_NAME = "backup-media-restore"
PART_SUFFIX = ".restore-part"
_CHUNK = 1 << 20


class _Stopped(Exception):
    """A stop was requested in the middle of a file."""


class _Unavailable(Exception):
    """The backup cannot be read at all (moved, deleted, a share not mounted)."""


class _DiskFull(Exception):
    pass


@dataclass(frozen=True)
class _Pending:
    archive: Path
    media_in_archive: bool
    entries: list[MediaEntry]
    delete_archive_after: bool


def _pending_path(paths: Paths) -> Path:
    return restore_dir(paths) / PENDING_MEDIA_FILE


def _read_pending(paths: Paths) -> _Pending:
    raw = json.loads(_pending_path(paths).read_text(encoding="utf-8"))
    entries = []
    for item in raw["entries"]:
        rel = safe_media_path(item["file_path"])
        if rel is None:
            raise ValueError(f"unsafe media path {item['file_path']!r}")
        entries.append(MediaEntry(rel, int(item["size"])))
    return _Pending(
        archive=Path(raw["archive"]),
        media_in_archive=bool(raw["media_in_archive"]),
        entries=entries,
        delete_archive_after=bool(raw["delete_archive_after"]),
    )


def files_still_needed(paths: Paths, folder: Path) -> set[str]:
    """The files the copy-back has yet to read from the mirror in ``folder``."""
    try:
        pending = _read_pending(paths)
    except FileNotFoundError:
        return set()
    except OSError, KeyError, TypeError, ValueError:
        logger.warning(
            "the list of video files to copy back is unreadable", exc_info=True
        )
        return set()
    if pending.media_in_archive or pending.archive.resolve().parent != folder.resolve():
        return set()
    return {entry.file_path for entry in pending.entries}


class _Source:
    """The files of one backup: members of its zip, or files in its mirror."""

    def __init__(self, pending: _Pending) -> None:
        self._zip: zipfile.ZipFile | None = None
        self._mirror = pending.archive.parent / MIRROR_DIR
        if pending.media_in_archive:
            try:
                self._zip = zipfile.ZipFile(pending.archive)
            except (OSError, zipfile.BadZipFile) as exc:
                raise _Unavailable(
                    f"The backup {pending.archive} can't be read ({exc}). Put it "
                    "back and restart Horde to copy the video files."
                ) from exc
        elif not self._mirror.is_dir():
            raise _Unavailable(
                f"The backup's video folder {self._mirror} isn't there. Make it "
                "available and restart Horde to copy the video files."
            )

    def open(self, rel: str) -> IO[bytes]:
        if self._zip is not None:
            try:
                return self._zip.open(MEDIA_PREFIX + rel)
            except KeyError as exc:
                raise FileNotFoundError(rel) from exc
        path = self._mirror / rel
        if not is_within(path, self._mirror):
            raise FileNotFoundError(rel)
        return path.open("rb")

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()


def _copy_entry(
    source: _Source, entry: MediaEntry, downloads: Path, stop: threading.Event
) -> bool:
    """Put one file in place. True when it is there (copied or already present)."""
    dest = downloads / entry.file_path
    if not is_within(dest, downloads):
        logger.warning(
            "restore: not copying %s, it would land outside DOWNLOADS_DIR",
            entry.file_path,
        )
        return False
    if dest.exists():
        return True
    part = dest.with_name(dest.name + PART_SUFFIX)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with source.open(entry.file_path) as src, part.open("wb") as out:
            while chunk := src.read(_CHUNK):
                if stop.is_set():
                    raise _Stopped
                out.write(chunk)
        os.replace(part, dest)
    except _Stopped:
        part.unlink(missing_ok=True)
        raise
    except FileNotFoundError:
        part.unlink(missing_ok=True)
        logger.warning("restore: %s is not in the backup", entry.file_path)
        return False
    except (OSError, zipfile.BadZipFile) as exc:
        part.unlink(missing_ok=True)
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            raise _DiskFull from exc
        logger.warning("restore: could not copy %s", entry.file_path, exc_info=True)
        return False
    return True


def _mark_ready(engine: Engine, file_path: str, dest: Path) -> None:
    with Session(engine) as session:
        rows = session.exec(
            select(Video).where(
                col(Video.file_path) == file_path,
                col(Video.status) == VideoStatus.missing,
            )
        ).all()
        for video in rows:
            video.status = VideoStatus.ready
            video.file_size = dest.stat().st_size
            session.add(video)
        session.commit()


def _copy_all(
    paths: Paths,
    engine: Engine,
    pending: _Pending,
    progress: MediaRestoreProgress,
    stop: threading.Event,
    task: activity.ActivityHandle,
) -> bool:
    """Copy every file. False when it stopped early (``progress.error`` says why
    unless a stop was requested)."""
    try:
        source = _Source(pending)
    except _Unavailable as exc:
        progress.error = str(exc)
        return False
    try:
        for entry in pending.entries:
            if stop.is_set():
                return False
            progress.current = entry.file_path
            try:
                placed = _copy_entry(source, entry, paths.downloads, stop)
            except _Stopped:
                return False
            except _DiskFull:
                progress.error = (
                    "The library disk is full. Free some space and restart Horde "
                    "to copy the rest of the video files."
                )
                return False
            if placed:
                _mark_ready(engine, entry.file_path, paths.downloads / entry.file_path)
                progress.done += 1
            else:
                progress.failed += 1
            task.update(done=progress.done + progress.failed)
    finally:
        source.close()
    return True


def run_media_restore(
    paths: Paths, engine: Engine, progress: MediaRestoreProgress, stop: threading.Event
) -> None:
    """Copy the files ``pending-media.json`` lists, then remove that list (and an
    uploaded archive). Stopping, or a backup that can't be read, leaves the list
    for the next start."""
    try:
        pending = _read_pending(paths)
    except FileNotFoundError:
        return
    except OSError, KeyError, TypeError, ValueError:
        logger.exception("the list of video files to copy back is unreadable")
        progress.error = "The list of video files to copy back is damaged."
        return
    progress.total = len(pending.entries)
    progress.done = progress.failed = 0
    progress.error = None
    task = activity.start(
        "restore_media", "Restoring video files", total=progress.total
    )
    try:
        finished = _copy_all(paths, engine, pending, progress, stop, task)
    except Exception as exc:
        logger.exception("copying the restored video files failed")
        progress.error = f"Copying the video files failed: {exc}"
        finished = False
    finally:
        progress.current = None
    if not finished:
        if progress.error:
            logger.warning("restore: video files not all copied: %s", progress.error)
            task.finish("failed", error=progress.error)
        else:
            task.finish("cancelled")
        return
    # The list goes first: a crash before the archive is deleted only leaves a
    # stray upload, never a list that points at a deleted archive.
    _pending_path(paths).unlink(missing_ok=True)
    if pending.delete_archive_after:
        pending.archive.unlink(missing_ok=True)
    mark_media_copied(paths)
    logger.info(
        "restore: %d video files copied back, %d could not be",
        progress.done,
        progress.failed,
    )
    task.finish(
        "completed",
        detail=f"{progress.failed} not copied" if progress.failed else None,
    )


def create_worker(ctx: AppContext) -> BackgroundWorker | None:
    """The copy job, or None when no restore left files to copy."""
    if not _pending_path(ctx.paths).is_file():
        return None

    progress = MediaRestoreProgress(
        total=0, done=0, failed=0, current=None, running=True
    )
    ctx.backup.media_progress = progress

    def run(worker: BackgroundWorker) -> None:
        try:
            run_media_restore(ctx.paths, ctx.engine, progress, worker.stop_event)
        finally:
            progress.running = False

    return BackgroundWorker(WORKER_NAME, run)
