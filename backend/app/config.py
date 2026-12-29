import logging
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)


def _optional_env_path(name: str) -> Path | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


# How often the fallback poller walks the downloads tree (seconds).
SCAN_INTERVAL_SEC: int = int(os.environ.get("SCAN_INTERVAL_SEC", "60"))

# Boot-time sweep: temp/partial download artifacts older than this many hours
# (and not owned by an active job) are deleted. 0 disables the sweep.
TEMP_SWEEP_MAX_AGE_HOURS: float = float(os.environ.get("HORDE_TEMP_SWEEP_HOURS", "6"))

# AI results for a streamed video are kept this long after it was last opened,
# then deleted unless it was downloaded (which moves them onto the video).
STREAM_AI_RETENTION_DAYS: int = max(
    1, int(os.environ.get("HORDE_STREAM_AI_RETENTION_DAYS", "30"))
)


# Ask asks SponsorBlock (sponsor.ajay.app) for each indexed video's ad segments,
# sending only its public YouTube id, so answers leave sponsor reads out. "0" off.
ASK_SPONSORBLOCK: bool = os.environ.get(
    "HORDE_ASK_SPONSORBLOCK", "1"
).strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)


# A video the user deletes waits in the trash this many days before it is erased
# for good. 0 turns the trash off: a delete is immediate, as it used to be.
def _non_negative_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if value >= 0 else default


TRASH_DAYS_DEFAULT = 7
TRASH_DAYS: int = _non_negative_int("HORDE_TRASH_DAYS", TRASH_DAYS_DEFAULT)

# Video extensions the scanner treats as importable media.
# .m4v and .mov are MP4-family containers that browsers play when the streams are
# H.264/HEVC + AAC, which is what phones and cameras write.
VIDEO_EXTENSIONS: set[str] = {".mp4", ".mkv", ".webm", ".m4v", ".mov"}
# What yt-dlp writes for an audio-only format ("Audio" presets, podcasts). Not
# importable by the scanner: a library download of one is stored as .mp4.
AUDIO_EXTENSIONS: set[str] = {".m4a", ".mp3", ".opus", ".ogg", ".aac", ".flac", ".wav"}

# Host/port for uvicorn (entrypoint reads these too).
HOST: str = os.environ.get("HOST", "0.0.0.0")  # noqa: S104 - container server; bind-all is the documented default
PORT: int = int(os.environ.get("PORT", "8080"))

# "desktop" when the desktop app started the server (it sets HORDE_RUNTIME), else
# "server". Reported in /api/health and turns on the desktop status file.
HORDE_RUNTIME: str = (
    "desktop"
    if os.environ.get("HORDE_RUNTIME", "").strip().lower() == "desktop"
    else "server"
)

# Max simultaneous download workers (FIFO queue).
MAX_DOWNLOAD_CONCURRENCY: int = int(os.environ.get("MAX_DOWNLOAD_CONCURRENCY", "2"))


def _non_negative_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        return default
    return value if value >= 0 else default


# Downloads hold while the downloads volume has less than this much free space (GB),
# whatever the library size limit says. 0 turns the check off.
MIN_FREE_GB: float = _non_negative_float("HORDE_MIN_FREE_GB", 2.0)


def _valid_public_url(raw: str) -> str | None:
    """``raw`` as an ASCII http(s) URL with a host (an IDN host is punycoded), else None."""
    try:
        parts = urlsplit(raw)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if not raw.isascii():
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
        netloc = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
        if port is not None:
            netloc += f":{port}"
        raw = parts._replace(netloc=netloc).geturl()
        if not raw.isascii():
            return None
    return raw


#: What the first part of ``HORDE_BASE_PATH`` cannot be: Horde's own paths, so an
#: address with the prefix is never mistaken for one without it.
RESERVED_BASE_PATHS = frozenset(
    [
        "account",
        "api",
        "assets",
        "docs",
        "download",
        "history",
        "import",
        "join",
        "login",
        "logs",
        "offline",
        "openapi.json",
        "playlists",
        "preview",
        "redoc",
        "review",
        "settings",
        "setup",
        "subscriptions",
        "watch",
        "wiki",
    ]
)


def _base_path() -> str:
    """``HORDE_BASE_PATH`` as ``/path`` without a trailing slash; empty for the root."""
    raw = os.environ.get("HORDE_BASE_PATH", "").strip().strip("/")
    if not raw:
        return ""
    if (
        not all(
            re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", p) for p in raw.split("/")
        )
        or raw.split("/")[0].lower() in RESERVED_BASE_PATHS
    ):
        logger.warning(
            "Ignoring HORDE_BASE_PATH %r: it must be a path such as /horde, of "
            "letters, digits, dots, dashes and underscores, and not begin with a "
            "path Horde uses itself (such as /api or /watch)",
            raw,
        )
        return ""
    return f"/{raw}"


# The path of a shared address that a reverse proxy gives Horde (base_path.py).
BASE_PATH: str = _base_path()


def _public_url() -> str:
    """``HORDE_PUBLIC_URL`` without a trailing slash; empty unless it is a usable http(s) URL."""
    raw = os.environ.get("HORDE_PUBLIC_URL", "").strip().rstrip("/")
    if not raw:
        return ""
    valid = _valid_public_url(raw)
    if valid is None:
        logger.warning(
            "Ignoring HORDE_PUBLIC_URL %r: it must be an http(s):// URL with a host "
            "(and no user name or password)",
            raw,
        )
        return ""
    return valid


# The address people open Horde at. Notifications use it to link back to Horde;
# without it they carry no link.
PUBLIC_URL: str = _public_url()


# Max simultaneous ffmpeg postprocess workers (remux / transcode / loudnorm).
# Empty = 2 when a GPU encoder is available, otherwise 1.
def _optional_positive_int(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        return max(1, int(raw))
    except ValueError:
        return None


MAX_FFMPEG_CONCURRENCY: int | None = _optional_positive_int("MAX_FFMPEG_CONCURRENCY")

# Max request-handling threads inside yt-dlp work at once (running or waiting for
# the extract gate). Keeps the shared 40-thread pool free for everything else.
YTDLP_REQUEST_THREADS: int = max(
    1, int(os.environ.get("HORDE_YTDLP_REQUEST_THREADS", "8"))
)

# Max simultaneous ffmpeg sprite-sheet workers (CPU-heavy full-video decode).
SPRITE_CONCURRENCY: int = max(1, int(os.environ.get("SPRITE_CONCURRENCY", "1")))

# Live streams of followed channels. Each followed channel's /live page is checked
# every LIVE_POLL_SEC (0 turns the checks off), LIVE_POLL_SPACING_SEC apart.
LIVE_POLL_SEC: int = max(0, int(os.environ.get("HORDE_LIVE_POLL_SEC", "300")))
LIVE_POLL_SPACING_SEC: float = max(
    0.0, float(os.environ.get("HORDE_LIVE_POLL_SPACING_SEC", "2"))
)
# How far back the player can scrub in a live stream (when YouTube keeps it):
# a day covers a whole broadcast of any event.
LIVE_DVR_WINDOW_SEC: float = 3600 * max(
    0.0, float(os.environ.get("HORDE_LIVE_DVR_HOURS", "24"))
)

# YouTube bot checks — bgutil POT sidecar (default in Docker) or cookie fallback.
# See https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide
YTDLP_POT_BASE_URL: str = os.environ.get("YTDLP_POT_BASE_URL", "").strip()
YTDLP_COOKIE_FILE: Path | None = _optional_env_path("YTDLP_COOKIE_FILE")
YTDLP_COOKIES_FROM_BROWSER: str = os.environ.get(
    "YTDLP_COOKIES_FROM_BROWSER", ""
).strip()
# A JavaScript runtime for yt-dlp, in its --js-runtimes syntax (``deno`` or
# ``deno:/path/to/deno``). Only the lookup of a live stream's 1440p and 2160p
# formats and the retry of made-for-kids videos use it; every other extraction
# stays JS-less. Set in the Docker image.
YTDLP_JS_RUNTIME: str = os.environ.get("YTDLP_JS_RUNTIME", "").strip()

# Legacy Ollama URL: the AI provider URL is a setting now (Settings → AI). Used
# when that is empty, and to convert settings from before connection_version 2.
OLLAMA_BASE_URL: str = os.environ.get("OLLAMA_BASE_URL", "").strip()

# Optional OpenRouter API key: overrides the saved key while the provider URL is
# OpenRouter, and is never sent to another host.
OPENROUTER_API_KEY: str = os.environ.get("OPENROUTER_API_KEY", "").strip()

# Update checks — baked at Docker build time; falls back to local git in dev.
HORDE_GITHUB_REPO: str = (
    os.environ.get("HORDE_GITHUB_REPO", "jm-connell/horde").strip()
    or "jm-connell/horde"
)


def resolve_git_sha() -> str:
    """Deployed commit SHA: env → local git → unknown."""
    env = os.environ.get("HORDE_GIT_SHA", "").strip()
    if env and env.lower() != "unknown":
        return env
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        sha = (result.stdout or "").strip()
        if result.returncode == 0 and sha:
            return sha
    except Exception:
        logger.debug(
            "git rev-parse failed; version is unknown",
            exc_info=True,
        )
    return "unknown"


#: A release version (``1.5.1``, ``v1.5.1``, or ``1.5.1-3-gabc1234`` from
#: ``git describe`` past a tag). ``0.0.0`` is the desktop app's dev build.
_RELEASE_RE = re.compile(r"^v?(?!0\.0\.0(?:\D|$))\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def _describe_tags() -> str | None:
    """``git describe`` of the checkout, when Horde runs from one."""
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--match", "v[0-9]*"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except Exception:
        logger.debug("git describe failed; no release version", exc_info=True)
        return None
    described = (result.stdout or "").strip()
    return described if result.returncode == 0 and described else None


def resolve_release() -> str | None:
    """The release this install runs, as ``v1.5.1`` (``v1.5.1-3-gabc1234`` for a
    commit past it): ``HORDE_VERSION`` (baked into release images, set by
    ``update.sh``), else ``git describe``. None for a build with no release."""
    for raw in (os.environ.get("HORDE_VERSION", "").strip(), _describe_tags()):
        if raw and _RELEASE_RE.match(raw):
            return f"v{raw.removeprefix('v')}"
    return None


def short_git_sha(sha: str | None = None) -> str:
    value = (sha if sha is not None else resolve_git_sha()).strip()
    if not value or value.lower() == "unknown":
        return "unknown"
    return value[:7]
