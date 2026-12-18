import re
import unicodedata
from pathlib import Path

from sqlmodel import Session, select

from ..context import get_paths
from ..models import Video
from .fsutil import MoveJournal

_YT_ID_IN_PATH = re.compile(r"\[([A-Za-z0-9_-]{11})\]")

# Hidden per-job download staging under DOWNLOADS_DIR (never scanned or served).
STAGING_DIR_NAME = ".horde-staging"
# Uploaded backups waiting to be restored, under STAGING_DIR_NAME. The restore
# owns this folder (``services/backup/restore.py``); the download reaper keeps out.
RESTORE_UPLOAD_DIR_NAME = "restore"

# Hidden folder under DOWNLOADS_DIR where deleted videos wait (``services/trash.py``).
# The scanner, the import queue and the temp sweep never look inside.
TRASH_DIR_NAME = ".horde-trash"

# yt-dlp appends ``.f<format_id>`` before the container extension of every
# per-format download that still has to be merged (``Title [id].f137.mp4``,
# ``Title [id].f251-drc.webm``, ``Title [id].fhls-1080p.mp4``).
#
# Two scopes. In the library tree (scanner, stem matching) only real yt-dlp
# format-id shapes count, so user files like ``Movie [2020].final.mp4`` or
# ``x [1080p].fps60.mp4`` are never mistaken for fragments: ``f`` + digit, or
# ``f`` + a known protocol/kind prefix. Inside a staging dir (only yt-dlp writes
# there) any token directly after the ``[id]`` bracket is a format suffix.
_STRICT_FORMAT_SUFFIX = (
    r"\.f(?:\d+(?:-[A-Za-z0-9_]+)*"
    r"|(?:hls|dash|http|https|m3u8|rtmp|sb|audio|video)[-\w]*)"
)
_AFTER_ID_BRACKET = r"(?<=\])"
_STAGING_FORMAT_SUFFIX = (
    rf"(?:\.f\d+(?:-[A-Za-z0-9_]+)*|{_AFTER_ID_BRACKET}\.f[^.\s/\\]+)"
)
FORMAT_SUFFIX_RE = re.compile(_STRICT_FORMAT_SUFFIX + r"$")
FRAGMENT_RE = re.compile(_STRICT_FORMAT_SUFFIX + r"\.[^.]+$")
STAGING_FORMAT_SUFFIX_RE = re.compile(_STAGING_FORMAT_SUFFIX + r"$")
STAGING_FRAGMENT_RE = re.compile(_STAGING_FORMAT_SUFFIX + r"\.[^.]+$")

# Everything that may follow a video's stem for the files that belong to it:
# dot-separated tokens only (``.f137.mp4.part``, ``.en.vtt``, ``.horde-h264.mp4``).
# A space or bracket after the stem means a *different* video that merely
# starts with the same text.
_STEM_SUFFIX_RE = re.compile(r"(?:\.[^.\s/\\\[\]]+)+")

# "<stem>.horde-h264.mp4" beside the original; the scanner ignores the token.
COMPAT_SIDECAR_TOKEN = ".horde-h264."  # noqa: S105 - filename marker, not a secret


def compat_sidecar_path(original: Path) -> Path:
    """Where the ≤1080p H.264 compatibility copy of ``original`` lives."""
    return original.with_name(f"{original.stem}{COMPAT_SIDECAR_TOKEN}mp4")


# Optional Jellyfin / Kodi / Plex files beside a video (``services/media_sidecars.py``):
# "<stem>.nfo" and "<stem>-thumb.jpg". The dash keeps the thumbnail out of
# ``belongs_to_stem``: it is not a dot-token suffix, and the scanner only looks at
# video extensions, so neither file is ever taken for media.
NFO_SUFFIX = ".nfo"
THUMB_SIDECAR_SUFFIX = "-thumb.jpg"
SHOW_NFO_NAME = "tvshow.nfo"


def nfo_sidecar_path(media: Path) -> Path:
    """The Kodi ``<episodedetails>`` file of ``media``."""
    return media.with_name(f"{media.stem}{NFO_SUFFIX}")


def thumb_sidecar_path(media: Path) -> Path:
    """The thumbnail media servers pick up beside ``media``."""
    return media.with_name(f"{media.stem}{THUMB_SIDECAR_SUFFIX}")


def media_server_sidecar_paths(media: Path) -> list[Path]:
    """Where the per-video media-server files of ``media`` live (they may not exist)."""
    return [nfo_sidecar_path(media), thumb_sidecar_path(media)]


def resolve_compat_path(video: Video) -> Path | None:
    """Absolute sidecar path when the row has one inside DOWNLOADS_DIR."""
    if not video.compat_path:
        return None
    root = get_paths().downloads.resolve()
    path = (root / video.compat_path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path


def video_stem(path: Path | str, *, staging: bool = False) -> str:
    """The shared stem of a download and its sidecars.

    Drops the container extension and a trailing yt-dlp format suffix only:
    ``Title [id].f137.mp4`` -> ``Title [id]``. A ``.f`` elsewhere in a title
    (``Learn.fast tricks [id]``, ``www.facebook.com [id]``) is left alone.
    ``staging=True`` accepts any format id (only yt-dlp writes there).
    """
    stem = Path(path).stem
    pattern = STAGING_FORMAT_SUFFIX_RE if staging else FORMAT_SUFFIX_RE
    return pattern.sub("", stem, count=1) or stem


def belongs_to_stem(name: str, stem: str) -> bool:
    """True when file ``name`` is ``stem`` plus only dot-separated suffix tokens.

    This is an exact match on the full stem, never a ``startswith`` prefix scan:
    ``Learn [a].mp4`` does not belong to ``Learn`` or to ``Learn [ab]``.
    """
    if not stem or not name.startswith(stem):
        return False
    rest = name[len(stem) :]
    return rest == "" or _STEM_SUFFIX_RE.fullmatch(rest) is not None


def staging_dir(job_id: int) -> Path:
    """Per-job download staging dir (same filesystem as the library)."""
    return get_paths().downloads / STAGING_DIR_NAME / str(job_id)


def is_staging_rel_path(rel_path: str) -> bool:
    posix = (rel_path or "").replace("\\", "/").lstrip("/")
    return posix == STAGING_DIR_NAME or posix.startswith(f"{STAGING_DIR_NAME}/")


def is_trash_rel_path(rel_path: str) -> bool:
    posix = (rel_path or "").replace("\\", "/").lstrip("/")
    return posix == TRASH_DIR_NAME or posix.startswith(f"{TRASH_DIR_NAME}/")


def to_rel_path(path: Path) -> str:
    """Store paths with forward slashes so DB keys are stable on Windows."""
    return path.resolve().relative_to(get_paths().downloads.resolve()).as_posix()


def find_video_by_path(session: Session, rel_path: str) -> Video | None:
    """Look up a video by relative path (handles legacy backslash rows)."""
    posix = rel_path.replace("\\", "/")
    for candidate in {posix, rel_path, posix.replace("/", "\\")}:
        row = session.exec(select(Video).where(Video.file_path == candidate)).first()
        if row is not None:
            return row
    return None


# Names Windows (and so SMB clients) refuse regardless of extension.
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{n}" for n in "123456789\u00b9\u00b2\u00b3"}
    | {f"LPT{n}" for n in "123456789\u00b9\u00b2\u00b3"}
)
_ILLEGAL_CHARS_RE = re.compile(r'[\\/:*?"<>|]')
# Name budget that leaves room for the suffixes appended later ("(2)", ".mp4").
DEFAULT_NAME_BYTES = 200


def truncate_bytes(text: str, max_bytes: int) -> str:
    """Cut ``text`` to at most ``max_bytes`` of UTF-8 without splitting a character."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", "ignore")


def safe_filename(
    name: str, *, max_bytes: int = DEFAULT_NAME_BYTES, default: str = "video"
) -> str:
    """Make ``name`` safe as one path component on Linux, SMB and Content-Disposition.

    Replaces path separators and Windows-illegal characters, drops control
    characters, leading and trailing dots/spaces (so a name is never hidden and
    never one of Horde's reserved ``.horde-*`` folders), ``.``/``..`` and Windows
    reserved device names (``CON``, ``NUL``, ``COM1``... with or without an
    extension), and truncates to ``max_bytes`` of UTF-8 on a character boundary.
    """
    cleaned = _ILLEGAL_CHARS_RE.sub("_", name or "")
    cleaned = "".join(
        ch for ch in cleaned if unicodedata.category(ch) != "Cc" and ch != "\u2028"
    )
    cleaned = cleaned.strip()

    def _finish(value: str) -> str:
        return truncate_bytes(value, max_bytes).rstrip(". ")

    cleaned = _finish(cleaned).lstrip(" .")
    if not cleaned:
        return default
    if cleaned.split(".", 1)[0].strip().upper() in _WINDOWS_RESERVED:
        cleaned = _finish(f"_{cleaned}")
    return cleaned or default


def is_manual_import(video: Video) -> bool:
    """True for scanner/upload imports (not yt-dlp downloads)."""
    if video.source_url:
        return False
    return not _YT_ID_IN_PATH.search(video.file_path or "")


def effective_source_url(video: Video) -> str | None:
    """Where the video can be downloaded again: its source URL, else the YouTube id
    in its file name. None for a file that came from nowhere Horde can fetch."""
    return redownload_url(video.source_url, video.file_path)


def redownload_url(source_url: str | None, file_path: str) -> str | None:
    """``effective_source_url`` for a row read without the model (a backup's database)."""
    if source_url and source_url.strip():
        return source_url.strip()
    match = re.search(r"\[([A-Za-z0-9_-]{11})\]", file_path)
    if match:
        return f"https://www.youtube.com/watch?v={match.group(1)}"
    return None


def manual_import_rel_path(channel: str | None, title: str, ext: str) -> str:
    """Build Channel/Title.ext or imports/Title.ext for a manual import."""
    safe_title = safe_filename(title)
    suffix = ext if ext.startswith(".") else f".{ext}"
    if channel and channel.strip():
        return f"{safe_filename(channel.strip())}/{safe_title}{suffix}"
    return f"imports/{safe_title}{suffix}"


def unique_rel_path(desired: str, *, exclude: str | None = None) -> str:
    """Return desired if free on disk; otherwise append ' (2)', ' (3)', …"""
    root = get_paths().downloads.resolve()
    posix = desired.replace("\\", "/")
    path = Path(posix)
    stem = path.stem
    suffix = path.suffix
    parent = path.parent

    candidate = posix
    n = 2
    while True:
        if exclude and candidate.replace("\\", "/") == exclude.replace("\\", "/"):
            return candidate
        abs_path = (root / candidate).resolve()
        try:
            abs_path.relative_to(root)
        except ValueError:
            raise ValueError("Path escapes downloads directory") from None
        if not abs_path.exists():
            return candidate
        candidate = (parent / f"{stem} ({n}){suffix}").as_posix()
        n += 1


def rename_video_file(session: Session, video: Video, new_rel: str) -> None:
    """Move the video's file (and H.264 and media-server sidecars) and commit the new path.

    Files move first, then the row is committed together with whatever else the
    caller changed on ``video``. If the commit fails the files are moved back, so
    the DB never points at a moved or missing file. The caller must not have
    other uncommitted work it needs to keep on failure: the session is rolled
    back.
    """
    root = get_paths().downloads.resolve()
    old_rel = video.file_path.replace("\\", "/")
    new_rel = unique_rel_path(new_rel.replace("\\", "/"), exclude=old_rel)

    if new_rel == old_rel:
        return

    old_abs = (root / old_rel).resolve()
    new_abs = (root / new_rel).resolve()
    try:
        old_abs.relative_to(root)
        new_abs.relative_to(root)
    except ValueError as exc:
        raise ValueError("Path escapes downloads directory") from exc

    if not old_abs.is_file():
        raise FileNotFoundError(f"Source file missing: {old_rel}")

    old_compat = resolve_compat_path(video)
    new_compat = compat_sidecar_path(new_abs)
    journal = MoveJournal(root)
    try:
        journal.move(old_abs, new_abs)
        if old_compat is not None and old_compat.is_file():
            journal.move(old_compat, new_compat)
            video.compat_path = new_compat.relative_to(root).as_posix()
        # The media-server files follow the media. Whatever sits at the new name
        # belongs to a video that is not there (the media name was free), so it goes.
        for old_side, new_side in zip(
            media_server_sidecar_paths(old_abs),
            media_server_sidecar_paths(new_abs),
            strict=True,
        ):
            if old_side.is_file():
                new_side.unlink(missing_ok=True)
                journal.move(old_side, new_side)
        video.file_path = new_rel
        session.add(video)
        session.commit()
    except BaseException:
        session.rollback()
        journal.rollback()
        raise
    journal.commit()
