"""Scheduled backups to a folder (Settings → System → Backup).

These replace the nightly database copy. A run writes a whole backup archive
(``services/backup/archive.py``) to ``horde-backup-….zip.part`` in the chosen
folder, renames it, and keeps the newest ``keep``. In a video mode the archive
lists its files and they are kept in the ``media/`` mirror beside it
(``mirror.py``). Old ``horde-nightly-*.db`` files are left alone, and the migration
runner's ``horde-pre-*.db`` copies are its own.

The settings live in ``app_settings.json`` under ``backup``. Until an admin saves
them, ``HORDE_BACKUP_ENABLED`` / ``HORDE_BACKUP_HOUR`` / ``HORDE_BACKUP_KEEP`` and
``DATA_DIR/backups`` give the defaults, so an install that never opens the page
keeps backing up its data daily. The general settings API never returns this
block: it holds the backup passphrase.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import IO, Any, Literal, cast

from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

from ...context import AppContext, Paths
from ...models import Video, VideoStatus
from .. import activity, app_settings
from ..fsutil import is_within
from ..library import parse_subtitles
from ..notifications.events import BACKUP_FAILED
from ..workers import BackgroundWorker
from .archive import (
    MEDIA_MODES,
    BackupCancelled,
    MediaMode,
    archive_name,
    safe_media_path,
    write_archive,
)
from .media_restore import files_still_needed
from .mirror import (
    ARCHIVE_GLOB,
    FOREIGN_MIRROR,
    PART_SUFFIX,
    foreign_mirror,
    list_archives,
    prune,
    sync_mirror,
)
from .restore import MIRROR_DIR, archives_in_use, prune_previous
from .state import SETTINGS_KEY, BackupRunResult, RunReason

logger = logging.getLogger(__name__)

__all__ = [
    "BackupBusy",
    "BackupDirError",
    "BackupSettings",
    "backup_due",
    "create_worker",
    "last_success",
    "load_settings",
    "newest_archive",
    "run_backup",
    "save_settings",
    "start_manual",
]

Frequency = Literal["daily", "weekly"]
FREQUENCIES: tuple[Frequency, ...] = ("daily", "weekly")
WORKER_NAME = "nightly-backup"
MANUAL_WORKER_NAME = "backup-now"
DEFAULT_HOUR = 4
#: The default backup folder, in DATA_DIR: the only place there backups may go.
BACKUPS_DIR_NAME = "backups"
DEFAULT_KEEP = 7
MAX_KEEP = 3650
WEEK_DAYS = 7
CHECK_INTERVAL_SEC = 60.0
#: Let startup settle (migrations, first scan) before the first check.
STARTUP_DELAY_SEC = 120.0
#: After a failed run (disk full, share gone) wait before trying again.
RETRY_AFTER_FAILURE_SEC = 3600.0

_NAME_TIME = re.compile(r"^horde-backup-(\d{8}-\d{6})")


class BackupDirError(ValueError):
    """The backup folder can't be used; the message says why."""


class BackupBusy(RuntimeError):
    """A backup is already running."""


@dataclass(frozen=True)
class BackupSettings:
    enabled: bool
    #: The folder backups are written to (absolute).
    dir: str
    #: "weekly" means 7 days after the last successful backup.
    frequency: Frequency
    #: Local hour (0-23) after which a due backup runs.
    hour: int
    keep: int
    media: MediaMode
    #: Empty: backups are not encrypted.
    passphrase: str = field(repr=False)


def _env_flag(name: str, *, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    logger.warning("ignoring %s=%r: use 1 or 0", name, raw)
    return default


def _env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("ignoring %s=%r: not a whole number", name, raw)
        return default
    return min(max(value, minimum), maximum)


def _defaults(paths: Paths) -> BackupSettings:
    return BackupSettings(
        enabled=_env_flag("HORDE_BACKUP_ENABLED", default=True),
        dir=str(paths.data / BACKUPS_DIR_NAME),
        frequency="daily",
        hour=_env_int("HORDE_BACKUP_HOUR", DEFAULT_HOUR, minimum=0, maximum=23),
        keep=_env_int("HORDE_BACKUP_KEEP", DEFAULT_KEEP, minimum=1, maximum=MAX_KEEP),
        media="none",
        passphrase="",
    )


def _int_in(value: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return min(max(int(value), lo), hi)
    except TypeError, ValueError:
        return default


def _merged(raw: dict[str, Any], defaults: BackupSettings) -> BackupSettings:
    folder = raw.get("dir")
    frequency = raw.get("frequency")
    media = raw.get("media")
    passphrase = raw.get("passphrase")
    return BackupSettings(
        enabled=bool(raw.get("enabled", defaults.enabled)),
        dir=folder.strip()
        if isinstance(folder, str) and folder.strip()
        else defaults.dir,
        frequency=cast(Frequency, frequency)
        if frequency in FREQUENCIES
        else defaults.frequency,
        hour=_int_in(raw.get("hour"), defaults.hour, 0, 23),
        keep=_int_in(raw.get("keep"), defaults.keep, 1, MAX_KEEP),
        media=cast(MediaMode, media) if media in MEDIA_MODES else defaults.media,
        passphrase=passphrase if isinstance(passphrase, str) else "",
    )


def load_settings(paths: Paths) -> BackupSettings:
    stored = app_settings.load().get(SETTINGS_KEY)
    return _merged(stored if isinstance(stored, dict) else {}, _defaults(paths))


def check_dir(paths: Paths, folder: str, *, create: bool = True) -> Path:
    """``folder`` resolved, once Horde has written a file there; else
    ``BackupDirError`` with the reason. ``create=False``: a missing folder is
    refused, not made (a share that isn't mounted, another machine's path)."""
    path = Path(folder)
    if not path.is_absolute():
        raise BackupDirError("Use a full path to the folder, starting with /.")
    resolved = path.resolve()
    downloads = paths.downloads.resolve()
    if is_within(resolved, downloads):
        raise BackupDirError(
            "Choose a folder outside the library folder: Horde would import the "
            "backup's copies of your videos as new videos."
        )
    data = paths.data.resolve()
    if is_within(resolved, data) and not is_within(resolved, data / BACKUPS_DIR_NAME):
        raise BackupDirError(
            "Choose a folder outside the data folder, or its backups folder: "
            "anywhere else in it, a backup would hold the earlier ones, or a "
            "restore would move them aside with the data."
        )
    # Horde deletes mirror files no backup lists: never where its own files live.
    mirror_root = (resolved / MIRROR_DIR).resolve()
    if is_within(downloads, mirror_root):
        raise BackupDirError(
            "Choose another folder: its media folder holds the library folder, and "
            "Horde deletes files there that no backup needs."
        )
    if is_within(paths.data.resolve(), mirror_root):
        raise BackupDirError(
            "Choose another folder: its media folder holds Horde's data folder, "
            "and Horde deletes files there that no backup needs."
        )
    if foreign_mirror(mirror_root):
        raise BackupDirError(FOREIGN_MIRROR)
    if not create and not resolved.is_dir():
        raise BackupDirError(
            f"Horde can't find {folder}. Connect the disk or share it is on, or "
            "choose another folder."
        )
    try:
        resolved.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=resolved, prefix=".horde-write-test-"):
            pass
    except OSError as exc:
        raise BackupDirError(
            f"Horde can't write to {folder}: {exc.strerror or exc}."
        ) from exc
    return resolved


def save_settings(paths: Paths, update: BackupSettings) -> BackupSettings:
    """Store ``update`` (values out of range are clamped). The folder must be
    writable: ``BackupDirError`` otherwise, and nothing is saved."""
    settings = _merged(asdict(update), _defaults(paths))
    check_dir(paths, settings.dir)
    app_settings.save({SETTINGS_KEY: asdict(settings)})
    return settings


def _archive_time(path: Path) -> datetime:
    found = _NAME_TIME.match(path.name)
    if found is not None:
        try:
            return datetime.strptime(found.group(1), "%Y%m%d-%H%M%S").astimezone()
        except ValueError:
            logger.debug("unexpected backup name %s", path.name, exc_info=True)
    return datetime.fromtimestamp(path.stat().st_mtime).astimezone()


def newest_archive(paths: Paths) -> Path | None:
    """The newest backup in the configured folder."""
    folder = Path(load_settings(paths).dir)
    if not folder.is_dir():
        return None
    archives = list_archives(folder)
    return archives[-1] if archives else None


def last_success(settings: BackupSettings) -> datetime | None:
    """When the newest backup in the folder was started (from its name)."""
    folder = Path(settings.dir)
    if not folder.is_dir():
        return None
    archives = list_archives(folder)
    return _archive_time(archives[-1]) if archives else None


def backup_due(
    settings: BackupSettings, last_ok: datetime | None, now: datetime
) -> bool:
    """True once ``settings.hour`` has passed on a day a backup is due."""
    if not settings.enabled or now.hour < settings.hour:
        return False
    if last_ok is None:
        return True
    days = (now.date() - last_ok.astimezone(now.tzinfo).date()).days
    return days >= (WEEK_DAYS if settings.frequency == "weekly" else 1)


def _describe(exc: BaseException) -> str:
    if isinstance(exc, OSError) and exc.strerror:
        return f"{exc.strerror} ({exc.filename})" if exc.filename else exc.strerror
    return str(exc) or type(exc).__name__


def _not_on_disk(engine: Engine) -> set[str]:
    """The files of the videos shown "not on disk", with their subtitle sidecars:
    no new backup lists them, and the mirror may hold the only copy."""
    with Session(engine) as session:
        videos = session.exec(
            select(Video).where(col(Video.status) == VideoStatus.missing)
        ).all()
    return {
        rel
        for video in videos
        for raw in [
            video.file_path,
            *(t.get("path") for t in parse_subtitles(video.subtitles)),
        ]
        if isinstance(raw, str)
        for rel in [safe_media_path(raw)]
        if rel is not None
    }


def _owner_only(out: IO[bytes]) -> None:
    """Before anything is written: a backup holds password hashes and keys, so
    only Horde's user may read it, where the folder allows (a share may not)."""
    try:
        os.fchmod(out.fileno(), 0o600)
    except OSError:
        logger.debug("could not make %s owner-only", out.name, exc_info=True)


def _write_backup(
    ctx: AppContext, settings: BackupSettings, when: datetime, stop: threading.Event
) -> Path:
    # Checked on every run, not only when saved: a restore brings the setting
    # from another machine, whose folder may be inside this library or missing.
    folder = check_dir(
        ctx.paths, settings.dir, create=settings.dir == _defaults(ctx.paths).dir
    )
    # A crash mid-run leaves a .part behind (possibly from an earlier day).
    for stale in folder.glob(ARCHIVE_GLOB + PART_SUFFIX):
        stale.unlink(missing_ok=True)
    name = archive_name(settings.media, when)
    target = folder / name
    part = folder / (name + PART_SUFFIX)
    try:
        with part.open("wb") as out:
            _owner_only(out)
            manifest = write_archive(
                out,
                engine=ctx.engine,
                paths=ctx.paths,
                mode=settings.media,
                passphrase=settings.passphrase or None,
                media_in_archive=False,
                cancel=stop,
            )
        # The files the manifest lists, from the same snapshot: copied before the
        # archive gets its final name, so a kept archive never lists a file the
        # mirror lacks.
        if manifest.media:
            sync_mirror(folder, manifest.media, ctx.paths.downloads, stop)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    try:
        # Never what a restore is still copying files back from, nor the only
        # copy of a video that is not on disk.
        prune(
            folder,
            settings.keep,
            in_use=archives_in_use(ctx.paths),
            needed=files_still_needed(ctx.paths, folder) | _not_on_disk(ctx.engine),
        )
    except OSError, SQLAlchemyError:
        logger.exception("could not remove old backups from %s", folder)
    return target


def _claim(ctx: AppContext, reason: RunReason) -> None:
    state = ctx.backup
    if not state.lock.acquire(blocking=False):
        raise BackupBusy
    state.running = reason


def _release(ctx: AppContext) -> None:
    ctx.backup.running = None
    ctx.backup.lock.release()


def _run_claimed(
    ctx: AppContext, reason: RunReason, when: datetime, stop: threading.Event
) -> BackupRunResult:
    task = activity.start(
        "backup",
        "Backing up",
        reason="Scheduled backup" if reason == "scheduled" else "Back up now",
    )
    folder: str | None = None
    try:
        settings = load_settings(ctx.paths)
        folder = settings.dir
        target = _write_backup(ctx, settings, when, stop)
    except BackupCancelled:
        result = BackupRunResult(
            at=when,
            ok=False,
            path=None,
            size=None,
            error="The backup was stopped before it finished.",
        )
        task.finish("cancelled")
    except Exception as exc:
        logger.exception("backup to %s failed", folder)
        error = _describe(exc)
        result = BackupRunResult(at=when, ok=False, path=None, size=None, error=error)
        ctx.notifier.emit(
            BACKUP_FAILED, {"error": error, "dir": folder, "reason": reason}
        )
        task.finish("failed", error=error)
    else:
        size = target.stat().st_size
        result = BackupRunResult(
            at=when, ok=True, path=str(target), size=size, error=None
        )
        logger.info("backup written to %s (%d bytes)", target, size)
        task.finish("completed", detail=target.name)
    ctx.backup.last = result
    return result


def run_backup(
    ctx: AppContext,
    *,
    reason: RunReason,
    now: datetime | None = None,
    stop: threading.Event | None = None,
) -> BackupRunResult:
    """Write one backup with the saved settings. ``BackupBusy`` when one runs."""
    _claim(ctx, reason)
    try:
        return _run_claimed(
            ctx,
            reason,
            now or datetime.now().astimezone(),
            stop if stop is not None else ctx.shutdown_event,
        )
    finally:
        _release(ctx)


def start_manual(ctx: AppContext) -> BackgroundWorker:
    """**Back up now**: claim the backup at once (``BackupBusy`` when one runs,
    so a second press is refused rather than queued), then write it on a worker
    that shutdown stops and joins."""
    _claim(ctx, "manual")

    def run(worker: BackgroundWorker) -> None:
        try:
            _run_claimed(ctx, "manual", datetime.now().astimezone(), worker.stop_event)
        finally:
            _release(ctx)

    worker = BackgroundWorker(MANUAL_WORKER_NAME, run)
    try:
        ctx.workers.start(worker)
    except BaseException:
        _release(ctx)
        raise
    return worker


def create_worker(
    ctx: AppContext,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    startup_delay: float = STARTUP_DELAY_SEC,
    interval: float = CHECK_INTERVAL_SEC,
    retry_after: float = RETRY_AFTER_FAILURE_SEC,
) -> BackgroundWorker:
    """Runs a backup when one is due, and once a day removes the data a restore
    replaced (``prune_previous``). Always registered: the schedule can be turned
    on from Settings while Horde runs."""

    def loop(worker: BackgroundWorker) -> None:
        if worker.sleep(startup_delay):
            return
        pruned_on: date | None = None
        while True:
            now = clock()
            pause = interval
            if pruned_on != now.date():
                pruned_on = now.date()
                try:
                    prune_previous(ctx.paths, now)
                except Exception:
                    logger.exception("removing the data a restore replaced failed")
            try:
                settings = load_settings(ctx.paths)
                due = backup_due(settings, last_success(settings), now)
            except Exception:
                logger.exception("could not check whether a backup is due")
                due = False
            if due:
                try:
                    result = run_backup(
                        ctx, reason="scheduled", now=now, stop=worker.stop_event
                    )
                except BackupBusy:
                    logger.info("a backup is already running; checking again later")
                else:
                    if not result.ok:
                        pause = retry_after
            if worker.sleep(pause):
                return

    return BackgroundWorker(WORKER_NAME, loop)
