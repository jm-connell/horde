"""Write a backup archive: a zip of the database snapshot, settings, uploads and,
in the video modes, the library's files.

Members: ``horde.db`` (a ``VACUUM INTO`` snapshot), ``app_settings.json``,
``secret_key``, ``avatars/``, ``fonts/``, ``backgrounds/``, ``thumbnails/`` and
``model-tests/`` (its reports are named by run id, so they go with the database),
deflated; ``media/<file_path>`` for each included video and its subtitle
sidecars, stored; and ``manifest.json``, written last so it lists only what was
actually included.

The zip is written front to back, so it can go straight to a browser download
(``stream_archive``) with no second copy on disk. The only temporary file is the
snapshot, ``DATA_DIR/.backup-snapshot-<token>.db``, removed when the run ends.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import secrets
import sqlite3
import threading
import time
import zipfile
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Protocol, get_args

from sqlalchemy import create_engine, func
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool
from sqlmodel import Session, col, select

from ...context import Paths, get_paths
from ...database import sqlite_connection
from ...migrations.runner import stored_revision
from ...models import Playlist, User, Video, VideoStatus
from .. import updates
from ..fsutil import is_within
from ..library import parse_subtitles
from ..paths import effective_source_url
from . import crypto
from .errors import BackupInvalid
from .state import SETTINGS_KEY

logger = logging.getLogger(__name__)

MediaMode = Literal["none", "unrecoverable", "all"]
MEDIA_MODES: tuple[MediaMode, ...] = get_args(MediaMode)
FORMAT_VERSION = 1

MANIFEST_NAME = "manifest.json"
DB_MEMBER = "horde.db"
#: With a passphrase: every data member, as an encrypted inner zip.
ENCRYPTED_MEMBER = "data.enc"
MEDIA_PREFIX = "media/"
SETTINGS_FILE = "app_settings.json"
DATA_FILES = (SETTINGS_FILE, "secret_key")
DATA_DIRS = ("avatars", "fonts", "backgrounds", "thumbnails", "model-tests")
SNAPSHOT_PREFIX = ".backup-snapshot-"

_BLOCK = 1 << 20
_NAME_SUFFIX: dict[MediaMode, str] = {
    "none": "",
    "unrecoverable": "-videos",
    "all": "-all-videos",
}
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


class BackupCancelled(Exception):
    """The run was stopped (download cancelled, Horde shutting down)."""


class Writable(Protocol):
    """What ``zipfile`` needs to write an archive: a file, or a stream with no seek."""

    def write(self, b: bytes, /) -> int: ...
    def flush(self) -> None: ...
    def close(self) -> None: ...


@dataclass
class MediaEntry:
    #: Relative to ``DOWNLOADS_DIR``, POSIX form; a video or a subtitle sidecar.
    file_path: str
    size: int


@dataclass
class Manifest:
    format: int
    horde_version: str
    schema_revision: str | None
    created_at: datetime
    mode: MediaMode
    data_dir: str
    #: ``videos``, ``users``, ``playlists`` and ``unrecoverable``.
    counts: dict[str, int]
    media: list[MediaEntry] = field(default_factory=list)
    #: False for a scheduled backup, whose files are in the mirror beside it.
    media_in_archive: bool = True
    #: KDF and cipher parameters when the data part is encrypted (nothing secret).
    encryption: dict[str, Any] | None = None

    def to_json(self) -> bytes:
        raw = asdict(self)
        raw["created_at"] = self.created_at.isoformat()
        return json.dumps(raw, indent=2).encode()

    @classmethod
    def from_json(cls, raw: bytes) -> Manifest:
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise BackupInvalid("The backup's manifest is not valid JSON") from exc
        if not isinstance(data, dict):
            raise BackupInvalid("The backup's manifest is not a Horde manifest")
        fmt = data.get("format")
        if isinstance(fmt, int) and fmt > FORMAT_VERSION:
            raise BackupInvalid(
                "This backup was made by a newer version of Horde. Update Horde first."
            )
        try:
            manifest = cls(
                format=_typed(data["format"], int),
                horde_version=_typed(data["horde_version"], str),
                schema_revision=_typed(data["schema_revision"], str, optional=True),
                created_at=_aware(
                    datetime.fromisoformat(_typed(data["created_at"], str))
                ),
                mode=_mode(data["mode"]),
                data_dir=_typed(data["data_dir"], str),
                counts={
                    _typed(k, str): _typed(v, int)
                    for k, v in _typed(data["counts"], dict).items()
                },
                media=[_media_entry(m) for m in _typed(data["media"], list)],
                media_in_archive=_typed(data["media_in_archive"], bool),
                encryption=_typed(data.get("encryption"), dict, optional=True),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise BackupInvalid(
                "The backup's manifest is not a Horde manifest"
            ) from exc
        return manifest


def _typed(value: Any, kind: type, *, optional: bool = False) -> Any:
    if value is None and optional:
        return None
    # bool is an int subclass: a count or size of ``true`` is not a number.
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise TypeError(f"expected {kind.__name__}")
    return value


def _aware(when: datetime) -> datetime:
    """Horde writes UTC; read a time without a zone as UTC so backups sort."""
    return when if when.tzinfo is not None else when.replace(tzinfo=UTC)


def _mode(value: Any) -> MediaMode:
    if value not in MEDIA_MODES:
        raise ValueError(f"unknown mode {value!r}")
    mode: MediaMode = value
    return mode


def _media_entry(raw: Any) -> MediaEntry:
    entry = _typed(raw, dict)
    rel = safe_media_path(_typed(entry["file_path"], str))
    if rel is None:
        raise ValueError("unsafe media path")
    return MediaEntry(rel, _typed(entry["size"], int))


def safe_media_path(file_path: str) -> str | None:
    """``file_path`` as a clean relative POSIX path, or None if it could escape."""
    path = PurePosixPath(file_path)
    if not file_path or path.is_absolute() or ".." in path.parts or "\\" in file_path:
        return None
    return path.as_posix()


@dataclass
class ModeEstimate:
    bytes: int
    videos: int


def archive_name(mode: MediaMode, when: datetime) -> str:
    return f"horde-backup-{when:%Y%m%d-%H%M%S}{_NAME_SUFFIX[mode]}.zip"


def _wanted(video: Video, mode: MediaMode) -> bool:
    if mode == "none" or video.status == VideoStatus.missing:
        return False
    return mode == "all" or effective_source_url(video) is None


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def _files_under(root: Path) -> Iterator[Path]:
    """Regular files under ``root``, sorted, never through a symlink."""
    if not root.is_dir() or root.is_symlink():
        return
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not (Path(folder) / d).is_symlink())
        for name in sorted(files):
            path = Path(folder) / name
            if not path.is_symlink():
                yield path


def _data_bytes(paths: Paths) -> int:
    total = _file_size(paths.db_path)
    total += sum(_file_size(paths.data / name) for name in DATA_FILES)
    for folder in DATA_DIRS:
        total += sum(_file_size(p) for p in _files_under(paths.data / folder))
    return total


def estimate(engine: Engine, paths: Paths) -> dict[MediaMode, ModeEstimate]:
    """Rough size of a backup in each mode (the database stands in for its snapshot)."""
    base = _data_bytes(paths)
    result = {mode: ModeEstimate(bytes=base, videos=0) for mode in MEDIA_MODES}
    with Session(engine) as session:
        videos = session.exec(
            select(Video).where(col(Video.status) != VideoStatus.missing)
        ).all()
    for video in videos:
        size = video.file_size
        if size is None:
            size = _file_size(paths.downloads / video.file_path)
        for mode in ("unrecoverable", "all"):
            if _wanted(video, mode):
                result[mode].bytes += size
                result[mode].videos += 1
    return result


def select_media(
    session: Session, mode: MediaMode, *, downloads: Path | None = None
) -> list[MediaEntry]:
    """The files a backup in ``mode`` includes: each wanted video that is on disk,
    then its subtitle sidecars. Sizes are read from disk."""
    root = downloads if downloads is not None else get_paths().downloads
    entries: list[MediaEntry] = []
    seen: set[str] = set()
    if mode == "none":
        return entries
    for video in session.exec(select(Video).order_by(col(Video.id))).all():
        if not _wanted(video, mode):
            continue
        rels = [video.file_path]
        rels += [t["path"] for t in parse_subtitles(video.subtitles) if t.get("path")]
        files = [_on_disk(root, rel) for rel in rels]
        if files[0] is None:
            continue
        for found in files:
            if found is not None and found.file_path not in seen:
                seen.add(found.file_path)
                entries.append(found)
    return entries


def _on_disk(root: Path, file_path: Any) -> MediaEntry | None:
    rel = safe_media_path(file_path) if isinstance(file_path, str) else None
    if rel is None:
        logger.warning(
            "backup: skipping a library path outside DOWNLOADS_DIR: %r", file_path
        )
        return None
    path = root / rel
    if not is_within(path, root):
        logger.warning("backup: skipping a library path outside DOWNLOADS_DIR: %r", rel)
        return None
    try:
        if not path.is_file():
            return None
        return MediaEntry(rel, path.stat().st_size)
    except OSError:
        logger.warning("backup: cannot read %s", path, exc_info=True)
        return None


def _zip_time(mtime: float) -> tuple[int, int, int, int, int, int]:
    t = time.localtime(mtime)
    return max(
        (t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec), _ZIP_EPOCH
    )


def _write_member(
    zf: zipfile.ZipFile,
    src: Path,
    arcname: str,
    cancel: threading.Event,
    *,
    stored: bool,
) -> int | None:
    """Copy ``src`` into ``zf`` as ``arcname``; None when it can no longer be read."""
    try:
        source = src.open("rb")
    except OSError:
        logger.warning(
            "backup: %s vanished or cannot be read; skipped", src, exc_info=True
        )
        return None
    with source:
        st = os.fstat(source.fileno())
        info = zipfile.ZipInfo(arcname, date_time=_zip_time(st.st_mtime))
        info.external_attr = (st.st_mode & 0xFFFF) << 16
        info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
        # Only used to decide on ZIP64 for members not forced to it.
        info.file_size = st.st_size
        written = 0
        with zf.open(info, "w", force_zip64=stored) as dest:
            while block := source.read(_BLOCK):
                if cancel.is_set():
                    raise BackupCancelled
                dest.write(block)
                written += len(block)
    return written


def write_media_member(
    zf: zipfile.ZipFile, src: Path, arcname: str, cancel: threading.Event
) -> int | None:
    """A media member: stored (video is already compressed) and always ZIP64, so a
    file that grows past 4 GiB while it is copied still fits."""
    return _write_member(zf, src, arcname, cancel, stored=True)


def _archived_settings(path: Path, passphrase: str | None) -> bytes | None:
    """``app_settings.json`` as a backup holds it: without the scheduled backups'
    passphrase, unless this backup is sealed with that same passphrase (its
    reader knows it already, and a restore of it keeps encrypting). None when
    the file can't be read or parsed: it would be copied with the passphrase."""
    try:
        raw = path.read_bytes()
        settings = json.loads(raw)
    except OSError, ValueError:
        logger.warning("backup: cannot read %s; skipped", path, exc_info=True)
        return None
    block = settings.get(SETTINGS_KEY) if isinstance(settings, dict) else None
    if not isinstance(block, dict) or block.get("passphrase") in (None, "", passphrase):
        return raw
    settings[SETTINGS_KEY] = {k: v for k, v in block.items() if k != "passphrase"}
    return json.dumps(settings, indent=2).encode()


def _write_data_members(
    zf: zipfile.ZipFile,
    paths: Paths,
    snapshot: Path,
    cancel: threading.Event,
    passphrase: str | None,
) -> None:
    if _write_member(zf, snapshot, DB_MEMBER, cancel, stored=False) is None:
        raise OSError(f"cannot read the database snapshot {snapshot}")
    for name in DATA_FILES:
        path = paths.data / name
        if not path.is_file() or path.is_symlink():
            continue
        if name != SETTINGS_FILE:
            _write_member(zf, path, name, cancel, stored=False)
        elif (settings := _archived_settings(path, passphrase)) is not None:
            info = zipfile.ZipInfo(name, date_time=_zip_time(path.stat().st_mtime))
            zf.writestr(info, settings, zipfile.ZIP_DEFLATED)
    for folder in DATA_DIRS:
        root = paths.data / folder
        for path in _files_under(root):
            arcname = f"{folder}/{path.relative_to(root).as_posix()}"
            _write_member(zf, path, arcname, cancel, stored=False)


def _write_encrypted_data(
    zf: zipfile.ZipFile,
    paths: Paths,
    snapshot: Path,
    cancel: threading.Event,
    passphrase: str,
) -> dict[str, Any]:
    """The data members as an inner zip, sealed into ``data.enc``; returns the
    parameters the manifest records."""
    info = crypto.new_info()
    key = crypto.derive_key(passphrase, info)
    with zf.open(ENCRYPTED_MEMBER, "w", force_zip64=True) as raw:
        sealed = crypto.EncryptingWriter(raw, key, info)
        with zipfile.ZipFile(sealed, "w", strict_timestamps=False) as inner:
            _write_data_members(inner, paths, snapshot, cancel, passphrase)
        sealed.close()
    return info.to_dict()


def _remove_snapshot_files(snapshot: Path) -> None:
    for path in snapshot.parent.glob(snapshot.name + "*"):
        path.unlink(missing_ok=True)


def remove_stale_snapshots(data_dir: Path) -> None:
    """Delete snapshots a crash or kill left behind (startup only: no run is active)."""
    for path in data_dir.glob(SNAPSHOT_PREFIX + "*"):
        logger.info("removing a backup snapshot left by an interrupted run: %s", path)
        path.unlink(missing_ok=True)


@contextmanager
def _snapshot(engine: Engine, data_dir: Path) -> Iterator[Path]:
    target = data_dir / f"{SNAPSHOT_PREFIX}{secrets.token_hex(8)}.db"
    try:
        raw = engine.raw_connection()
        try:
            # A consistent copy while Horde keeps running; the target must not exist.
            sqlite_connection(raw).execute("VACUUM INTO ?", (str(target),))
        finally:
            raw.close()
        yield target
    finally:
        _remove_snapshot_files(target)


@contextmanager
def _snapshot_session(snapshot: Path) -> Iterator[Session]:
    uri = snapshot.resolve().as_uri() + "?immutable=1"
    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False),
        poolclass=NullPool,
    )
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def _count(session: Session, model: type) -> int:
    return session.exec(select(func.count()).select_from(model)).one()


def _counts(session: Session) -> dict[str, int]:
    videos = session.exec(select(Video)).all()
    return {
        "videos": len(videos),
        "users": _count(session, User),
        "playlists": _count(session, Playlist),
        "unrecoverable": sum(1 for v in videos if effective_source_url(v) is None),
    }


def write_archive(
    out: Writable,
    *,
    engine: Engine,
    paths: Paths,
    mode: MediaMode,
    passphrase: str | None = None,
    media_in_archive: bool = True,
    cancel: threading.Event | None = None,
) -> Manifest:
    """Write a whole backup to ``out`` (which need not be seekable).

    With ``media_in_archive=False`` the chosen files are listed in the manifest
    but not copied (a scheduled backup keeps them in its mirror). Raises
    ``BackupCancelled`` when ``cancel`` is set; ``out`` then holds a partial zip.
    """
    if mode not in MEDIA_MODES:
        raise ValueError(f"unknown backup mode {mode!r}")
    stop = cancel if cancel is not None else threading.Event()
    created_at = datetime.now(UTC)
    with _snapshot(engine, paths.data) as snapshot:
        with _snapshot_session(snapshot) as session:
            chosen = select_media(session, mode, downloads=paths.downloads)
            counts = _counts(session)
        with zipfile.ZipFile(out, "w", strict_timestamps=False) as zf:
            if passphrase:
                encryption = _write_encrypted_data(
                    zf, paths, snapshot, stop, passphrase
                )
            else:
                encryption = None
                _write_data_members(zf, paths, snapshot, stop, None)
            media = (
                _write_media(zf, paths, chosen, stop) if media_in_archive else chosen
            )
            if stop.is_set():
                raise BackupCancelled
            manifest = Manifest(
                format=FORMAT_VERSION,
                horde_version=updates._baked_version() or "dev",
                schema_revision=stored_revision(engine),
                created_at=created_at,
                mode=mode,
                data_dir=str(paths.data),
                counts=counts,
                media=media,
                media_in_archive=media_in_archive,
                encryption=encryption,
            )
            zf.writestr(MANIFEST_NAME, manifest.to_json(), zipfile.ZIP_DEFLATED)
    logger.info(
        "backup written (%s): %d videos, %d media files",
        mode,
        counts["videos"],
        len(media),
    )
    return manifest


def _write_media(
    zf: zipfile.ZipFile,
    paths: Paths,
    chosen: Iterable[MediaEntry],
    cancel: threading.Event,
) -> list[MediaEntry]:
    included = []
    for entry in chosen:
        src = paths.downloads / entry.file_path
        written = write_media_member(zf, src, MEDIA_PREFIX + entry.file_path, cancel)
        if written is not None:
            included.append(MediaEntry(entry.file_path, written))
    return included


class _QueueWriter:
    """A write-only file that hands ~1 MiB chunks to a bounded queue. Once the
    reader has gone (``cancel`` set) writes are dropped, so the writer thread
    never blocks on a full queue; the member loop then stops the run."""

    _CHUNK = 1 << 20

    def __init__(self, chunks: queue.Queue[bytes], cancel: threading.Event) -> None:
        self._chunks = chunks
        self._cancel = cancel
        self._buffer = bytearray()

    def write(self, data: bytes) -> int:
        self._buffer += data
        if len(self._buffer) >= self._CHUNK:
            self.flush()
        return len(data)

    def flush(self) -> None:
        if not self._buffer:
            return
        chunk, self._buffer = bytes(self._buffer), bytearray()
        while not self._cancel.is_set():
            try:
                self._chunks.put(chunk, timeout=0.25)
                return
            except queue.Full:
                continue

    def close(self) -> None:
        """The reader owns the end of the stream; nothing to release here."""


def stream_archive(
    *,
    engine: Engine,
    paths: Paths,
    mode: MediaMode,
    passphrase: str | None = None,
    media_in_archive: bool = True,
    cancel: threading.Event | None = None,
) -> Generator[bytes]:
    """The archive as chunks, written by a worker thread.

    Closing the generator early (a cancelled download) stops the thread, which
    removes the snapshot, before ``close()`` returns. A run that fails or is
    cancelled from outside raises instead of ending quietly, so the receiver
    never takes a cut-off zip for a whole one.
    """
    stop = cancel if cancel is not None else threading.Event()
    chunks: queue.Queue[bytes] = queue.Queue(maxsize=8)
    sink = _QueueWriter(chunks, stop)
    failure: list[BaseException] = []
    finished = threading.Event()

    def run() -> None:
        try:
            write_archive(
                sink,
                engine=engine,
                paths=paths,
                mode=mode,
                passphrase=passphrase,
                media_in_archive=media_in_archive,
                cancel=stop,
            )
            sink.flush()
            finished.set()
        except BackupCancelled:
            logger.info("backup stream cancelled")
        except Exception as exc:
            logger.exception("backup stream failed")
            failure.append(exc)

    thread = threading.Thread(target=run, name="backup-stream", daemon=True)
    thread.start()
    try:
        while True:
            try:
                yield chunks.get(timeout=0.25)
            except queue.Empty:
                if not thread.is_alive() and chunks.empty():
                    break
        if failure:
            raise failure[0]
        if not finished.is_set():
            raise BackupCancelled
    finally:
        stop.set()
        thread.join()
