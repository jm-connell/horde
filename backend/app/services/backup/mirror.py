"""The ``media/`` mirror beside scheduled backups.

A scheduled backup in a video mode lists its files in the manifest and keeps them
here instead of inside the zip, so each run copies only what changed. A mirror file
is deleted only when no kept archive lists it, so restoring from any kept archive
finds every file it expects, even after a video was renamed or deleted. Horde marks
the mirror it made (``MIRROR_MARKER``) and never writes to or prunes a ``media/``
folder without that mark: it may be someone else's.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from collections.abc import Collection
from pathlib import Path

from ..fsutil import is_within
from .archive import BackupCancelled, MediaEntry, safe_media_path
from .errors import BackupInvalid
from .restore import MIRROR_DIR, inspect

logger = logging.getLogger(__name__)

__all__ = [
    "ARCHIVE_GLOB",
    "FOREIGN_MIRROR",
    "MIRROR_MARKER",
    "MirrorNotOwned",
    "foreign_mirror",
    "list_archives",
    "prune",
    "sync_mirror",
]

ARCHIVE_GLOB = "horde-backup-*.zip"
PART_SUFFIX = ".part"
_CHUNK = 1 << 20
#: Network shares keep modification times to the second or coarser.
_MTIME_SLACK_SEC = 2.0
MIRROR_MARKER = ".horde-backup-mirror"
FOREIGN_MIRROR = (
    "This folder already has a media folder that Horde didn't make. Horde keeps "
    "the video files of scheduled backups there and deletes the ones no backup "
    "needs, so choose another folder."
)


class MirrorNotOwned(Exception):
    """``media/`` beside the backups holds files Horde didn't put there."""

    def __init__(self) -> None:
        super().__init__(FOREIGN_MIRROR)


def _owned(root: Path) -> bool:
    return (root / MIRROR_MARKER).is_file()


def foreign_mirror(root: Path) -> bool:
    """True when ``root`` exists, holds something and lacks Horde's mark."""
    if not root.is_dir():
        return root.exists() or root.is_symlink()
    return not _owned(root) and any(root.iterdir())


def _claim(root: Path) -> None:
    if _owned(root):
        return
    if foreign_mirror(root):
        raise MirrorNotOwned
    root.mkdir(parents=True, exist_ok=True)
    (root / MIRROR_MARKER).write_text(
        "Horde keeps the video files of its scheduled backups here.\n"
    )


def list_archives(folder: Path) -> list[Path]:
    """The backups in ``folder``, oldest first (the time in the name sorts)."""
    return sorted(p for p in folder.glob(ARCHIVE_GLOB) if p.is_file())


def _unchanged(src: os.stat_result, dest: Path) -> bool:
    try:
        have = dest.stat()
    except FileNotFoundError:
        return False
    return (
        have.st_size == src.st_size
        and abs(have.st_mtime - src.st_mtime) <= _MTIME_SLACK_SEC
    )


def _copy(src: Path, dest: Path, stop: threading.Event) -> None:
    part = dest.with_name(dest.name + PART_SUFFIX)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with src.open("rb") as fin, part.open("wb") as fout:
            while chunk := fin.read(_CHUNK):
                if stop.is_set():
                    raise BackupCancelled
                fout.write(chunk)
        shutil.copystat(src, part)
        os.replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def sync_mirror(
    folder: Path, entries: list[MediaEntry], downloads: Path, stop: threading.Event
) -> int:
    """Copy each library file whose size or modification time differs from its
    mirror copy. Returns how many were copied. A file that left the library since
    the archive listed it is skipped (its earlier copy, if any, stays)."""
    root = folder / MIRROR_DIR
    if entries:
        _claim(root)
    copied = 0
    for entry in entries:
        if stop.is_set():
            raise BackupCancelled
        rel = safe_media_path(entry.file_path)
        if rel is None:
            continue
        src = downloads / rel
        dest = root / rel
        if not is_within(src, downloads) or not is_within(dest, root):
            logger.warning("backup mirror: skipping %r, it leaves its folder", rel)
            continue
        try:
            src_stat = src.stat()
        except FileNotFoundError:
            logger.info("backup mirror: %s left the library before it was copied", rel)
            continue
        if _unchanged(src_stat, dest):
            continue
        _copy(src, dest, stop)
        copied += 1
    return copied


def _referenced(archives: list[Path]) -> set[str] | None:
    """The mirror files the archives list, or None when one cannot be read."""
    wanted: set[str] = set()
    for archive in archives:
        try:
            manifest = inspect(archive)
        except BackupInvalid:
            logger.warning(
                "backup mirror: %s can't be read; nothing is removed from the "
                "mirror until it is fixed or deleted",
                archive,
                exc_info=True,
            )
            return None
        if not manifest.media_in_archive:
            wanted.update(entry.file_path for entry in manifest.media)
    return wanted


def _remove_empty_dirs(root: Path) -> None:
    for directory in sorted(
        (p for p in root.rglob("*") if p.is_dir() and not p.is_symlink()),
        key=lambda p: len(p.parts),
        reverse=True,
    ):
        try:
            directory.rmdir()
        except OSError:
            continue  # not empty: expected for most folders


def prune(
    folder: Path,
    keep: int,
    *,
    in_use: Collection[Path] = (),
    needed: Collection[str] = (),
) -> list[Path]:
    """Delete all but the newest ``keep`` backups, then every file in Horde's
    mirror that no kept backup lists. A backup in ``in_use`` (resolved paths: a
    restore still reads it) is kept whatever its age, and so is every mirror file
    in ``needed``. Returns the backups deleted."""
    archives = list_archives(folder)
    held = set(in_use)
    old = archives[:-keep] if keep > 0 else archives
    removed = [path for path in old if path.resolve() not in held]
    for path in removed:
        path.unlink(missing_ok=True)
    kept = [path for path in archives if path not in removed]
    root = folder / MIRROR_DIR
    if not _owned(root):
        return removed
    wanted = _referenced(kept)
    if wanted is None:
        return removed
    wanted.update(needed)
    dropped = 0
    for path in root.rglob("*"):
        if path.is_dir() and not path.is_symlink():
            continue
        rel = path.relative_to(root).as_posix()
        if rel != MIRROR_MARKER and rel not in wanted:
            path.unlink(missing_ok=True)
            dropped += 1
    _remove_empty_dirs(root)
    if removed or dropped:
        logger.info(
            "backup: removed %d old backups and %d mirror files", len(removed), dropped
        )
    return removed
