"""Restore a backup: check it and stage it now, swap it in at the next start.

``prepare`` reads an archive (an upload, or a file in the scheduled-backup
folder), refuses anything that is not a well-formed Horde backup, and copies its
data part into ``DATA_DIR/restore/staged-<id>/``, decrypted when the backup has a
passphrase. The passphrase is used there and kept nowhere. Video files stay
where they are (in the archive or the mirror beside it) until the media worker
copies them back after the restart.

Checks, in order, before any file is trusted:

1. member names: relative, no ``..``, no links, only the top-level names a
   backup has;
2. the manifest;
3. free space on ``DATA_DIR`` for the data part;
4. extract (or decrypt) into the staged folder;
5. the staged database: ``quick_check``, a revision this Horde knows (or none,
   from before Alembic), and every library path inside ``DOWNLOADS_DIR``;
6. row counts for the confirmation;
7. which listed video files are present.

A failure removes the staged folder.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import signal
import sqlite3
import stat
import tempfile
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import IO, Any

from sqlalchemy import delete, update
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from ...context import Paths
from ...migrations.runner import known_revision
from ...models import (
    DownloadJob,
    JobStatus,
    ModelTestRun,
    ModelTestStatus,
    MonitoringToken,
    Playlist,
    TrashEntry,
    UserInvite,
    UserSession,
    Video,
    VideoStatus,
    utcnow,
)
from .. import app_settings
from ..fsutil import is_within
from ..paths import (
    RESTORE_UPLOAD_DIR_NAME,
    STAGING_DIR_NAME,
    TRASH_DIR_NAME,
    redownload_url,
)
from .archive import (
    DATA_DIRS,
    DATA_FILES,
    DB_MEMBER,
    ENCRYPTED_MEMBER,
    MANIFEST_NAME,
    MEDIA_PREFIX,
    Manifest,
    safe_media_path,
)
from .crypto import EncryptionInfo, decrypt_to
from .errors import BackupInvalid, BackupTooNew, WrongPassphrase
from .state import SETTINGS_KEY

__all__ = [
    "RESTORE_DIR",
    "BackupInvalid",
    "BackupTooNew",
    "FoundBackup",
    "LastRestore",
    "Prepared",
    "WrongPassphrase",
    "apply_pending",
    "archives_in_use",
    "discard_prepared",
    "finish_pending",
    "inspect",
    "last_restore",
    "load_prepared",
    "mark_answered",
    "mark_media_copied",
    "prepare",
    "prune_previous",
    "request_restart",
    "scan_folder",
    "start",
    "sweep_unused",
    "undo_swapped",
    "upload_dir",
]

logger = logging.getLogger(__name__)

RESTORE_DIR = "restore"
#: A scheduled backup's video files live in this folder beside the archives.
MIRROR_DIR = "media"
PREPARED_FILE = "prepared.json"
PENDING_FILE = "pending.json"
_STAGED_PREFIX = "staged-"
_INNER_ZIP = "data.zip"

_DATA_TOP_FILES = frozenset({DB_MEMBER, *DATA_FILES})
_DATA_TOP_DIRS = frozenset(DATA_DIRS)
_OUTER_TOP_FILES = _DATA_TOP_FILES | {MANIFEST_NAME, ENCRYPTED_MEMBER}
_OUTER_TOP_DIRS = _DATA_TOP_DIRS | {MEDIA_PREFIX.rstrip("/")}
#: What a damaged zip raises while it is read.
_ZIP_ERRORS = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError)
_SPACE_MARGIN = 1.1


@dataclass
class FoundBackup:
    path: Path
    manifest: Manifest
    size: int


@dataclass
class Prepared:
    id: str
    archive: Path
    manifest: Manifest
    #: ``videos``, ``users``, ``playlists`` and ``unrecoverable``, from the database.
    counts: dict[str, int]
    media_found: int
    media_missing: int
    staged_dir: Path
    #: An upload Horde saved for this restore: delete it once it is no longer needed.
    delete_archive_after: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "archive": str(self.archive),
            "manifest": json.loads(self.manifest.to_json()),
            "counts": self.counts,
            "media_found": self.media_found,
            "media_missing": self.media_missing,
            "staged_dir": str(self.staged_dir),
            "delete_archive_after": self.delete_archive_after,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Prepared:
        return cls(
            id=str(raw["id"]),
            archive=Path(raw["archive"]),
            manifest=Manifest.from_json(json.dumps(raw["manifest"]).encode()),
            counts={str(k): int(v) for k, v in raw["counts"].items()},
            media_found=int(raw["media_found"]),
            media_missing=int(raw["media_missing"]),
            staged_dir=Path(raw["staged_dir"]),
            delete_archive_after=bool(raw["delete_archive_after"]),
        )


def restore_dir(paths: Paths) -> Path:
    return paths.data / RESTORE_DIR


def upload_dir(paths: Paths) -> Path:
    """Where uploaded backups wait: on the media volume, usually the large one."""
    return paths.downloads / STAGING_DIR_NAME / RESTORE_UPLOAD_DIR_NAME


def _open_zip(archive: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(archive)
    except _ZIP_ERRORS as exc:
        raise BackupInvalid("This file is not a zip file, or it is damaged") from exc


def _read_manifest(zf: zipfile.ZipFile) -> Manifest:
    try:
        raw = zf.read(MANIFEST_NAME)
    except KeyError as exc:
        raise BackupInvalid(
            "This file is not a Horde backup (it has no manifest.json)"
        ) from exc
    except _ZIP_ERRORS as exc:
        raise BackupInvalid("The backup's manifest is damaged") from exc
    return Manifest.from_json(raw)


def inspect(archive: Path) -> Manifest:
    """The manifest of ``archive``; ``BackupInvalid`` when it is not a backup."""
    with _open_zip(archive) as zf:
        return _read_manifest(zf)


def scan_folder(folder: Path) -> list[FoundBackup]:
    """Backups directly in ``folder``, newest first. Reads only."""
    try:
        candidates = sorted(p for p in folder.glob("*.zip") if p.is_file())
    except OSError:
        logger.warning("cannot list backups in %s", folder, exc_info=True)
        return []
    found = []
    for path in candidates:
        try:
            found.append(FoundBackup(path, inspect(path), path.stat().st_size))
        except BackupInvalid, OSError:
            logger.debug("%s is not a readable Horde backup", path, exc_info=True)
    return sorted(found, key=lambda f: f.manifest.created_at, reverse=True)


def _member_path(
    info: zipfile.ZipInfo, files: frozenset[str], dirs: frozenset[str]
) -> PurePosixPath:
    """The member's relative path, after refusing anything a backup never holds."""
    name = info.filename
    if stat.S_ISLNK(info.external_attr >> 16):
        raise BackupInvalid(
            f"The backup holds a link ({name}), which Horde never writes"
        )
    rel = safe_media_path(name.rstrip("/"))
    if rel is None:
        raise BackupInvalid(f"The backup holds an unsafe file name: {name!r}")
    path = PurePosixPath(rel)
    allowed = (
        path.parts[0] in dirs
        if (len(path.parts) > 1 or info.is_dir())
        else rel in files
    )
    if not allowed:
        raise BackupInvalid(f"The backup holds a file Horde never writes: {name!r}")
    return path


def _check_names(
    infos: Iterable[zipfile.ZipInfo], files: frozenset[str], dirs: frozenset[str]
) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """Every member checked; the files (not directory entries) with their paths."""
    return [
        (info, path)
        for info in infos
        for path in [_member_path(info, files, dirs)]
        if not info.is_dir()
    ]


def _human(size: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1000:
            return f"{size:.0f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"


def _check_space(folder: Path, needed: int) -> None:
    free = shutil.disk_usage(folder).free
    if needed * _SPACE_MARGIN > free:
        raise BackupInvalid(
            f"Not enough free space in the data folder: the restore needs about "
            f"{_human(needed * _SPACE_MARGIN)} and {_human(free)} is free"
        )


def _copy_out(src: IO[bytes], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    # Owner-only, like the secret key and settings Horde writes itself.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as dest:
        shutil.copyfileobj(src, dest, 1 << 20)


def _extract(
    zf: zipfile.ZipFile,
    members: list[tuple[zipfile.ZipInfo, PurePosixPath]],
    staged: Path,
) -> None:
    for info, rel in members:
        try:
            with zf.open(info) as src:
                _copy_out(src, staged / rel)
        except _ZIP_ERRORS as exc:
            raise BackupInvalid(f"The backup is damaged ({info.filename})") from exc


def _data_members(
    members: list[tuple[zipfile.ZipInfo, PurePosixPath]],
) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    return [
        (info, rel)
        for info, rel in members
        if rel.parts[0] in _DATA_TOP_DIRS or rel.as_posix() in _DATA_TOP_FILES
    ]


def _stage_encrypted(
    zf: zipfile.ZipFile,
    key: tuple[EncryptionInfo, str],
    staged: Path,
    data_folder: Path,
) -> None:
    info, passphrase = key
    inner_path = staged / _INNER_ZIP
    try:
        try:
            with zf.open(ENCRYPTED_MEMBER) as src, inner_path.open("wb") as dest:
                decrypt_to(src, dest, passphrase, info)
        except _ZIP_ERRORS as exc:
            raise BackupInvalid("The backup's encrypted data is damaged") from exc
        with _open_zip(inner_path) as inner:
            members = _check_names(inner.infolist(), _DATA_TOP_FILES, _DATA_TOP_DIRS)
            if not any(rel.as_posix() == DB_MEMBER for _, rel in members):
                raise BackupInvalid("The backup has no database")
            _check_space(data_folder, sum(i.file_size for i, _ in members))
            _extract(inner, members, staged)
    finally:
        inner_path.unlink(missing_ok=True)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def _count(conn: sqlite3.Connection, table: str) -> int:
    if not _table_exists(conn, table):
        return 0
    row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608 - fixed table names only
    return int(row[0])


def _check_database(db: Path, downloads: Path) -> dict[str, int]:
    """Check the staged database and count what it holds."""
    uri = db.resolve().as_uri() + "?mode=ro&immutable=1"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise BackupInvalid("The backup's database cannot be opened") from exc
    try:
        if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise BackupInvalid("The backup's database is damaged")
        if _table_exists(conn, "alembic_version"):
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if row is not None and not known_revision(str(row[0])):
                raise BackupTooNew(str(row[0]))
        unrecoverable = 0
        for source_url, file_path in conn.execute(
            "SELECT source_url, file_path FROM videos"
        ):
            rel = safe_media_path(file_path) if isinstance(file_path, str) else None
            if rel is None or not is_within(downloads / rel, downloads):
                raise BackupInvalid(
                    "The backup's library lists a file outside the downloads folder: "
                    f"{file_path!r}"
                )
            if redownload_url(source_url, rel) is None:
                unrecoverable += 1
        return {
            "videos": _count(conn, "videos"),
            "users": _count(conn, "users"),
            "playlists": _count(conn, "playlists"),
            "unrecoverable": unrecoverable,
        }
    except sqlite3.DatabaseError as exc:
        raise BackupInvalid(
            "The backup's database is damaged or is not a Horde database"
        ) from exc
    finally:
        conn.close()


def _count_media(names: set[str], manifest: Manifest, archive: Path) -> tuple[int, int]:
    mirror = archive.parent / MIRROR_DIR
    found = 0
    for entry in manifest.media:
        if manifest.media_in_archive:
            present = MEDIA_PREFIX + entry.file_path in names
        else:
            path = mirror / entry.file_path
            present = is_within(path, mirror) and path.is_file()
        found += present
    return found, len(manifest.media) - found


def _remove_tree(path: Path) -> None:
    def log(_func: Any, failed: str, _exc: BaseException) -> None:
        logger.warning("could not remove %s", failed, exc_info=True)

    shutil.rmtree(path, onexc=log)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError, ValueError:
        logger.warning("ignoring an unreadable %s", path, exc_info=True)
        return None
    return data if isinstance(data, dict) else None


def _read_prepared(paths: Paths) -> Prepared | None:
    raw = _read_json(restore_dir(paths) / PREPARED_FILE)
    if raw is None:
        return None
    try:
        return Prepared.from_dict(raw)
    except KeyError, TypeError, ValueError:
        logger.warning("ignoring a damaged %s", PREPARED_FILE, exc_info=True)
        return None


def _pending_staged(paths: Paths) -> Path | None:
    """The staged folder a started restore will apply at the next start."""
    raw = _read_json(restore_dir(paths) / PENDING_FILE)
    prepared = raw.get("prepared") if raw else None
    staged = prepared.get("staged_dir") if isinstance(prepared, dict) else None
    return Path(staged) if isinstance(staged, str) else None


def load_prepared(paths: Paths, prepared_id: str) -> Prepared | None:
    prepared = _read_prepared(paths)
    if (
        prepared is None
        or prepared.id != prepared_id
        or not prepared.staged_dir.is_dir()
    ):
        return None
    return prepared


def discard_prepared(paths: Paths, *, keep_archive: Path | None = None) -> None:
    """Forget the prepared restore: its staged files, and its upload unless it is
    ``keep_archive`` (about to be prepared again)."""
    prepared = _read_prepared(paths)
    root = restore_dir(paths)
    if prepared is not None:
        if prepared.staged_dir.is_dir() and is_within(prepared.staged_dir, root):
            _remove_tree(prepared.staged_dir)
        if prepared.delete_archive_after and prepared.archive != keep_archive:
            prepared.archive.unlink(missing_ok=True)
    (root / PREPARED_FILE).unlink(missing_ok=True)


def _sweep_staged(paths: Paths) -> None:
    """Remove staged folders nothing refers to (a prepare cut short by a crash)."""
    keep = _pending_staged(paths)
    for staged in restore_dir(paths).glob(_STAGED_PREFIX + "*"):
        if staged.is_dir() and staged != keep:
            logger.info("removing an unused restore folder %s", staged)
            _remove_tree(staged)


def archives_in_use(paths: Paths) -> set[Path]:
    """The backups a started restore, or the copy of its files, still reads
    (resolved): neither an upload sweep nor a backup prune may delete them."""
    root = restore_dir(paths)
    used: set[Path] = set()
    pending = _read_json(root / PENDING_FILE)
    started = pending.get("prepared") if pending else None
    if isinstance(started, dict) and isinstance(started.get("archive"), str):
        used.add(Path(started["archive"]))
    media = _read_json(root / PENDING_MEDIA_FILE)
    if media and isinstance(media.get("archive"), str):
        used.add(Path(media["archive"]))
    return {path.resolve() for path in used}


def sweep_unused(paths: Paths) -> None:
    """At startup: give up a checked restore that was not started (it is chosen
    again), then remove staged data and uploaded backups nothing will read (an
    upload cut off by a crash, or one whose restore was given up). No upload or
    prepare is in flight yet."""
    discard_prepared(paths)
    _sweep_staged(paths)
    folder = upload_dir(paths)
    if not folder.is_dir() or folder.is_symlink():
        return
    keep = archives_in_use(paths)
    for path in folder.iterdir():
        if not path.is_symlink() and path.resolve() in keep:
            continue
        logger.info("removing an unused backup upload %s", path)
        if path.is_dir() and not path.is_symlink():
            _remove_tree(path)
        else:
            path.unlink(missing_ok=True)


def prepare(
    archive: Path, passphrase: str | None, *, paths: Paths, delete_archive_after: bool
) -> Prepared:
    """Check ``archive`` and stage its data part; replaces any earlier prepared restore.

    Raises ``BackupInvalid``, ``WrongPassphrase`` or ``BackupTooNew``.
    """
    discard_prepared(paths, keep_archive=archive)
    _sweep_staged(paths)
    root = restore_dir(paths)
    root.mkdir(parents=True, exist_ok=True)
    with _open_zip(archive) as zf:
        members = _check_names(zf.infolist(), _OUTER_TOP_FILES, _OUTER_TOP_DIRS)
        manifest = _read_manifest(zf)
        names = {rel.as_posix() for _, rel in members}
        needed = ENCRYPTED_MEMBER if manifest.encryption is not None else DB_MEMBER
        if needed not in names:
            raise BackupInvalid(
                "The backup has no encrypted data"
                if manifest.encryption is not None
                else "The backup has no database"
            )
        key: tuple[EncryptionInfo, str] | None = None
        if manifest.encryption is not None:
            if not passphrase:
                raise WrongPassphrase("This backup needs its passphrase")
            key = (EncryptionInfo.from_dict(manifest.encryption), passphrase)
            to_stage = [(i, r) for i, r in members if r.as_posix() == ENCRYPTED_MEMBER]
        else:
            to_stage = _data_members(members)
        _check_space(paths.data, sum(i.file_size for i, _ in to_stage))
        prepared_id = secrets.token_hex(8)
        staged = root / f"{_STAGED_PREFIX}{prepared_id}"
        staged.mkdir()
        try:
            if key is not None:
                _stage_encrypted(zf, key, staged, paths.data)
            else:
                _extract(zf, to_stage, staged)
            counts = _check_database(staged / DB_MEMBER, paths.downloads)
        except BaseException:
            _remove_tree(staged)
            raise
    found, missing = _count_media(names, manifest, archive)
    prepared = Prepared(
        id=prepared_id,
        archive=archive,
        manifest=manifest,
        counts=counts,
        media_found=found,
        media_missing=missing,
        staged_dir=staged,
        delete_archive_after=delete_archive_after,
    )
    _write_json(root / PREPARED_FILE, prepared.to_dict())
    logger.info(
        "restore prepared from %s: %d videos, %d users, %d of %d video files found",
        archive.name,
        counts["videos"],
        counts["users"],
        found,
        found + missing,
    )
    return prepared


# --- Applying it at the next start -------------------------------------------

PREVIOUS_DIR = "previous"
LAST_RESTORE_FILE = "last-restore.json"
PENDING_MEDIA_FILE = "pending-media.json"
KEEP_PREVIOUS = timedelta(days=7)
#: Why a model test queued or running in the backup never ran.
STOPPED_BY_RESTORE = "Stopped by a restore"
#: What a restore replaces in DATA_DIR. The database's side files go too, so a
#: stale write-ahead log is never replayed onto the restored database.
_SWAP_NAMES = (
    DB_MEMBER,
    f"{DB_MEMBER}-wal",
    f"{DB_MEMBER}-shm",
    "app_settings.json",
    "app_settings.json.bak",
    "secret_key",
    *DATA_DIRS,
)


@dataclass
class LastRestore:
    at: datetime
    backup_created_at: datetime
    horde_version: str
    counts: dict[str, int]
    #: Videos left "not on disk" once the data was in place.
    missing: int
    #: Files the media worker is to copy back from the archive or its mirror.
    media_pending: int
    error: str | None
    #: The admin has seen the Restore finished dialog.
    answered: bool

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["at"] = self.at.isoformat()
        raw["backup_created_at"] = self.backup_created_at.isoformat()
        return raw

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> LastRestore:
        return cls(
            at=datetime.fromisoformat(raw["at"]),
            backup_created_at=datetime.fromisoformat(raw["backup_created_at"]),
            horde_version=str(raw["horde_version"]),
            counts={str(k): int(v) for k, v in raw["counts"].items()},
            missing=int(raw["missing"]),
            media_pending=int(raw["media_pending"]),
            error=None if raw["error"] is None else str(raw["error"]),
            answered=bool(raw["answered"]),
        )


def start(paths: Paths, prepared: Prepared, *, requested_by: str) -> None:
    """Record ``prepared`` to be applied at the next start."""
    root = restore_dir(paths)
    _write_json(
        root / PENDING_FILE,
        {
            "prepared": prepared.to_dict(),
            "phase": "staged",
            "requested_by": requested_by,
            "requested_at": datetime.now(UTC).isoformat(),
        },
    )
    (root / PREPARED_FILE).unlink(missing_ok=True)
    logger.info("restore of %s requested by %s", prepared.archive.name, requested_by)


def request_restart() -> None:
    """Stop the way SIGTERM does; Docker and the desktop app start Horde again.

    Raised in the process rather than sent with ``os.kill``, which on Windows
    ends the process at once: uvicorn handles SIGTERM there too, so the lifespan
    shutdown runs on every platform.
    """
    signal.raise_signal(signal.SIGTERM)


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _move(src: Path, dest: Path) -> None:
    os.replace(src, dest)


def _unswap(paths: Paths, staged: Path, previous: Path, aside: list[str]) -> None:
    """Put an interrupted swap back as it was before it began.

    Every original listed in ``aside`` was moved out before any staged item was
    moved in, so: an original in ``previous`` means what is live under that name
    came from the backup, and a live name that had no original came from the
    backup too, unless it is an empty folder: ``paths.ensure()`` makes those at
    every start, before this runs. Raises if a move fails.
    """
    for name in _SWAP_NAMES:
        live = paths.data / name
        original_aside = name in aside and _exists(previous / name)
        if name in aside and not original_aside:
            continue  # never moved; nothing from the backup was placed yet
        if _is_empty_dir(live):
            live.rmdir()
        elif _exists(live):
            _move(live, staged / name)
        if original_aside:
            _move(previous / name, live)


def _is_empty_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and not any(path.iterdir())


def _write_last(paths: Paths, report: LastRestore) -> None:
    _write_json(restore_dir(paths) / LAST_RESTORE_FILE, report.to_dict())


def _abandon(paths: Paths, prepared: Prepared | None, error: str) -> None:
    """Give up on the pending restore, keeping the data that is live, and say why."""
    root = restore_dir(paths)
    now = datetime.now(UTC)
    if prepared is not None:
        if prepared.staged_dir.is_dir() and is_within(prepared.staged_dir, root):
            _remove_tree(prepared.staged_dir)
        if prepared.delete_archive_after:
            prepared.archive.unlink(missing_ok=True)
    _write_last(
        paths,
        LastRestore(
            at=now,
            backup_created_at=prepared.manifest.created_at if prepared else now,
            horde_version=prepared.manifest.horde_version if prepared else "",
            counts=prepared.counts if prepared else {},
            missing=0,
            media_pending=0,
            error=error,
            answered=False,
        ),
    )
    (root / PENDING_FILE).unlink(missing_ok=True)


def apply_pending(paths: Paths) -> bool:
    """Before ``init_db``: move the live data aside into ``restore/previous/`` and
    the staged backup into place. A failure puts everything back and records the
    error; a crash part way is undone and redone at the next start, and an undo
    cut short (``undo_swapped``) is finished. True when this start put a
    restore's data in place: only then may ``undo_swapped`` take it back."""
    root = restore_dir(paths)
    pending_file = root / PENDING_FILE
    pending = _read_json(pending_file)
    if pending is not None and pending.get("phase") == "undoing":
        logger.warning("putting back the data a failed restore replaced")
        _finish_undo(paths, pending)
        return False
    if pending is None or pending.get("phase") not in ("staged", "swapping"):
        return False
    try:
        prepared = Prepared.from_dict(pending["prepared"])
    except (KeyError, TypeError, ValueError) as exc:
        logger.exception(
            "the pending restore is damaged; starting with the current data"
        )
        _abandon(paths, None, f"The staged restore is damaged: {exc}")
        return False
    staged, previous = prepared.staged_dir, root / PREVIOUS_DIR
    if not staged.is_dir() or not is_within(staged, root):
        _abandon(paths, prepared, "The staged restore files are gone")
        return False
    try:
        if pending["phase"] == "swapping":
            logger.warning(
                "a restore was cut short while swapping files; undoing it first"
            )
            _unswap(paths, staged, previous, list(pending.get("aside") or []))
        if _exists(previous):
            _remove_tree(previous)
        previous.mkdir(parents=True)
        aside = [name for name in _SWAP_NAMES if _exists(paths.data / name)]
        pending.update(phase="swapping", aside=aside)
        _write_json(pending_file, pending)
        for name in aside:
            _move(paths.data / name, previous / name)
        for name in _SWAP_NAMES:
            if _exists(staged / name):
                _move(staged / name, paths.data / name)
    except OSError as exc:
        logger.exception("the restore could not swap the data files; putting them back")
        if pending.get("phase") == "swapping":
            _unswap(paths, staged, previous, pending["aside"])
        _abandon(
            paths, prepared, f"The restore could not replace the data files: {exc}"
        )
        return False
    pending["phase"] = "swapped"
    _write_json(pending_file, pending)
    _remove_tree(staged)
    # Sprites are named by video id, which now means other videos; they regenerate.
    if paths.sprites.is_dir():
        _remove_tree(paths.sprites)
    paths.ensure()
    logger.info(
        "restore applied: the data of the backup made %s is in place",
        prepared.manifest.created_at,
    )
    return True


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        _remove_tree(path)
    else:
        path.unlink(missing_ok=True)


def undo_swapped(paths: Paths, error: str) -> bool:
    """When ``init_db`` fails on restored data that this start put in place
    (``apply_pending`` returned True): drop it, put the previous data back and
    record ``error``. False, changing nothing, when no swapped restore is pending
    or the data it replaced is not all in ``previous/``."""
    root = restore_dir(paths)
    pending = _read_json(root / PENDING_FILE)
    if pending is None or pending.get("phase") != "swapped":
        return False
    previous = root / PREVIOUS_DIR
    if not all(_exists(previous / name) for name in pending.get("aside") or []):
        logger.error(
            "the restored data could not be opened (%s), and the data it replaced "
            "is not all in %s: leaving both as they are",
            error,
            previous,
        )
        return False
    logger.error(
        "the restored data could not be opened (%s); putting the previous data back",
        error,
    )
    # Recorded before anything is removed: a crash part way is finished at the
    # next start (apply_pending) instead of starting on a mix of the two.
    pending.update(phase="undoing", error=error)
    _write_json(root / PENDING_FILE, pending)
    _finish_undo(paths, pending)
    return True


def _finish_undo(paths: Paths, pending: dict[str, Any]) -> None:
    """Put back the data a restore replaced, from ``previous/``. Safe to repeat:
    an original still aside replaces what is live, one already moved back is left
    alone, and a name that had no original is removed."""
    previous = restore_dir(paths) / PREVIOUS_DIR
    aside = list(pending.get("aside") or [])
    for name in _SWAP_NAMES:
        live = paths.data / name
        if name in aside:
            if not _exists(previous / name):
                continue  # moved back before a crash
            if _exists(live):
                _remove_path(live)
            _move(previous / name, live)
        elif _exists(live):
            _remove_path(live)
    try:
        prepared: Prepared | None = Prepared.from_dict(pending["prepared"])
    except KeyError, TypeError, ValueError:
        logger.warning("the pending restore is damaged", exc_info=True)
        prepared = None
    _abandon(paths, prepared, str(pending.get("error") or "The restore was undone"))
    paths.ensure()


def _flavour(value: str) -> type[PurePath]:
    return PureWindowsPath if "\\" in value else PurePosixPath


def _parts_under(value: str, old_data: str) -> tuple[str, ...] | None:
    """``value``'s parts below the backed-up install's ``DATA_DIR`` (possibly
    another system's path), or None when it is not under it."""
    flavour = _flavour(value)
    try:
        rel = flavour(value).relative_to(flavour(old_data)).parts
    except ValueError:
        return None
    return None if ".." in rel else rel


def _fit_backup_folder(paths: Paths, old_data: str) -> None:
    """A scheduled-backup folder inside the old ``DATA_DIR`` (the default one
    is) moves with it; one elsewhere is kept, and a run says if it is missing."""
    stored = app_settings.load().get(SETTINGS_KEY)
    if not isinstance(stored, dict) or not isinstance(stored.get("dir"), str):
        return
    rel = _parts_under(stored["dir"], old_data)
    if rel is None:
        return
    moved = str(paths.data.joinpath(*rel))
    if moved != stored["dir"]:
        app_settings.save({SETTINGS_KEY: {**stored, "dir": moved}})


def _rebase(value: str | None, old_data: str, paths: Paths) -> str | None:
    """A ``DATA_DIR`` file path stored by the backed-up install, as a path in this
    one: under the old ``DATA_DIR`` it keeps its place, else (another system's
    path, a moved folder) it is looked for in ``thumbnails/`` by name. None when
    the file is not here."""
    if not value:
        return None
    rel = _parts_under(value, old_data)
    candidates = [paths.data.joinpath(*rel)] if rel else []
    candidates.append(paths.thumbnails / _flavour(value)(value).name)
    for candidate in candidates:
        if is_within(candidate, paths.data) and candidate.is_file():
            return str(candidate)
    return None


def _fix_up(session: Session, paths: Paths, old_data: str) -> int:
    """Make the restored rows fit this install; returns how many videos are not on disk."""
    missing = 0
    for video in session.exec(select(Video)).all():
        video.thumbnail_path = _rebase(video.thumbnail_path, old_data, paths)
        video.sprite_path = None
        if not (paths.downloads / video.file_path).is_file():
            video.status = VideoStatus.missing
            missing += 1
        elif video.status == VideoStatus.missing:
            video.status = VideoStatus.ready
        session.add(video)
    for playlist in session.exec(select(Playlist)).all():
        playlist.cover_path = _rebase(playlist.cover_path, old_data, paths)
        session.add(playlist)
    # Everyone signs in again (with the password they had).
    session.execute(delete(UserSession))
    # Revoking either deletes its row, so a restored one may have been revoked
    # since: the administrator makes new ones. Used invites stay as history.
    session.execute(delete(MonitoringToken))
    session.execute(delete(UserInvite).where(col(UserInvite.used_at).is_(None)))
    # Nothing downloads before the admin says so; finished history stays.
    session.execute(
        delete(DownloadJob).where(
            col(DownloadJob.status).in_((JobStatus.queued, JobStatus.downloading))
        )
    )
    # Nor does a model test, which would spend money on the restored API keys.
    session.execute(
        update(ModelTestRun)
        .where(
            col(ModelTestRun.status).in_(
                (ModelTestStatus.queued, ModelTestStatus.running)
            )
        )
        .values(
            status=ModelTestStatus.cancelled,
            error=STOPPED_BY_RESTORE,
            finished_at=utcnow(),
        )
    )
    trash = paths.downloads / TRASH_DIR_NAME
    for entry in session.exec(select(TrashEntry)).all():
        if not (trash / entry.folder).is_dir():
            session.delete(entry)
    return missing


def finish_pending(engine: Engine, paths: Paths) -> None:
    """After ``init_db``: fit the restored rows to this install, hand the video
    files to the media worker and record the result. Retried at the next start
    if it fails; a no-op once done."""
    root = restore_dir(paths)
    pending = _read_json(root / PENDING_FILE)
    if pending is None or pending.get("phase") != "swapped":
        return
    try:
        prepared = Prepared.from_dict(pending["prepared"])
        with Session(engine) as session:
            missing = _fix_up(session, paths, prepared.manifest.data_dir)
            session.commit()
        _fit_backup_folder(paths, prepared.manifest.data_dir)
    except Exception:
        logger.exception(
            "finishing the restore failed; it runs again at the next start"
        )
        return
    manifest = prepared.manifest
    if manifest.media:
        _write_json(
            root / PENDING_MEDIA_FILE,
            {
                "archive": str(prepared.archive),
                "media_in_archive": manifest.media_in_archive,
                "entries": [asdict(entry) for entry in manifest.media],
                "delete_archive_after": prepared.delete_archive_after,
            },
        )
    else:
        # An earlier restore's files still to copy belong to data that is gone.
        (root / PENDING_MEDIA_FILE).unlink(missing_ok=True)
        if prepared.delete_archive_after:
            prepared.archive.unlink(missing_ok=True)
    _write_last(
        paths,
        LastRestore(
            at=datetime.now(UTC),
            backup_created_at=manifest.created_at,
            horde_version=manifest.horde_version,
            counts=prepared.counts,
            missing=missing,
            media_pending=len(manifest.media),
            error=None,
            answered=False,
        ),
    )
    (root / PENDING_FILE).unlink(missing_ok=True)
    logger.info(
        "restore finished: %d videos, %d not on disk, %d files to copy back",
        prepared.counts.get("videos", 0),
        missing,
        len(manifest.media),
    )


def last_restore(paths: Paths) -> LastRestore | None:
    raw = _read_json(restore_dir(paths) / LAST_RESTORE_FILE)
    if raw is None:
        return None
    try:
        return LastRestore.from_dict(raw)
    except KeyError, TypeError, ValueError:
        logger.warning("ignoring a damaged %s", LAST_RESTORE_FILE, exc_info=True)
        return None


def mark_answered(paths: Paths) -> None:
    report = last_restore(paths)
    if report is not None and not report.answered:
        report.answered = True
        _write_last(paths, report)


def mark_media_copied(paths: Paths) -> None:
    """The restored video files are copied back: none are pending any more."""
    report = last_restore(paths)
    if report is not None and report.media_pending:
        report.media_pending = 0
        _write_last(paths, report)


def prune_previous(paths: Paths, now: datetime) -> bool:
    """Delete the data a restore replaced, once it is ``KEEP_PREVIOUS`` old.

    Never while a restore is pending: its report is not written yet, so the one
    on disk dates an earlier restore, not the data in ``previous/``."""
    if (restore_dir(paths) / PENDING_FILE).exists():
        return False
    previous = restore_dir(paths) / PREVIOUS_DIR
    report = last_restore(paths)
    if report is None or not previous.is_dir() or now - report.at <= KEEP_PREVIOUS:
        return False
    _remove_tree(previous)
    logger.info("removed the data replaced by the restore of %s", report.at)
    return True
