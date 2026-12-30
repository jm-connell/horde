"""Shared yt-dlp option helpers."""

import errno
import heapq
import logging
import os
import re
import socket
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from ..config import (
    HORDE_RUNTIME,
    YTDLP_COOKIE_FILE,
    YTDLP_COOKIES_FROM_BROWSER,
    YTDLP_JS_RUNTIME,
    YTDLP_POT_BASE_URL,
)
from ..context import current
from .ytdlp_ranges import read_more_from_youtube

logger = logging.getLogger(__name__)

_MEMBERS_ONLY_TITLE = re.compile(r"(?i)\[?\s*members?\s*-?\s*only\s*\]?")
_MEMBERS_ONLY_AVAILABILITY = frozenset(
    {"subscriber_only", "premium_only", "needs_auth"}
)
# yt-dlp error / log lines for locked membership videos (incl. tiered levels).
_MEMBERS_ONLY_MESSAGE = re.compile(
    r"(?i)("
    r"members?-?\s*only\s+content"
    r"|available to this channel'?s members"
    r"|join this channel to get access to members?-?\s*only"
    r"|members on level"
    r")"
)

_BOT_MESSAGE = re.compile(
    r"(?i)("
    r"sign in to confirm you.?re not a bot"
    r"|confirm you.?re not a bot"
    r"|not a bot"
    r"|bot.?check"
    r"|please sign in"
    r")"
)
_POT_MESSAGE = re.compile(
    r"(?i)("
    r"po[\s_-]?token"
    r"|gvs po token"
    r"|bgutil"
    r"|pot provider"
    r"|javascript challenge"
    r"|n challenge"
    r"|sabr streaming"
    r")"
)
_COOKIES_MESSAGE = re.compile(
    r"(?i)("
    r"login required"
    r"|sign in to youtube"
    r"|cookies?\s*(are\s*)?(missing|required|expired|invalid)"
    r"|age[\s-]?restricted"
    r"|confirm your age"
    r"|private video"
    r"|this video is private"
    r"|http error 401"
    r"|unauthorized"
    r")"
)
_RATE_LIMIT_MESSAGE = re.compile(
    r"(?i)("
    r"http error 429"
    r"|too many requests"
    r"|rate[\s-]?limit"
    r"|temporarily blocked"
    r"|try again later"
    r")"
)
# The video itself is gone or blocked where Horde is.
_VIDEO_GONE_MESSAGE = re.compile(
    r"(?i)("
    r"video unavailable"
    r"|has been removed"
    r"|this video is not available"
    r"|copyright"
    r"|account associated with this video has been terminated"
    r"|geo[\s-]?blocked"
    r"|not available in your country"
    r")"
)
# Nothing to play: also how YouTube withholding formats from a blocked client looks.
_NOTHING_TO_PLAY_MESSAGE = re.compile(
    r"(?i)(no video formats found|requested format is not available)"
)
# A web page, or no link at all.
_NOT_A_VIDEO_MESSAGE = re.compile(r"(?i)(unsupported url|is not a valid url)")
# A video that is not out yet: a premiere or a scheduled live stream.
_NOT_STARTED_MESSAGE = re.compile(
    r"(?i)("
    r"\bpremieres? (?:in|on)\b"
    r"|\bpremiere will begin\b"
    r"|\blive (?:event|stream) will begin\b"
    r")"
)
# The server could not reach the site at all: DNS, proxy, firewall, no internet.
_NETWORK_MESSAGE = re.compile(
    r"(?i)("
    r"tunnel connection failed"
    r"|proxyerror"
    r"|name or service not known"
    r"|temporary failure in name resolution"
    r"|nodename nor servname"
    r"|failed to resolve"
    r"|getaddrinfo failed"
    r"|connection refused"
    r"|connection reset by peer"
    r"|network is unreachable"
    r"|no route to host"
    r"|read operation timed out"
    r"|connection timed out"
    r"|connect timeout"
    r")"
)
#: yt-dlp's errors for a lookup that ended with no format to play or download.
_NO_FORMATS_MESSAGE = re.compile(
    r"(?i)(no video formats found|requested format is not available)"
)
# yt-dlp's "report this upstream" footer; meaningless to someone using Horde.
_REPORT_BOILERPLATE = re.compile(
    r"(?i);?\s*please report this issue on https://github\.com/yt-dlp/yt-dlp/issues\S*"
    r"(?:\s*,?\s*filling out the appropriate issue template\.)?"
    r"(?:\s*Confirm you are on the latest version using\s+yt-dlp -U)?"
)
_DISK_FULL_MESSAGE = re.compile(
    r"(?i)("
    r"no space left on device"
    r"|\[errno 28\]"
    r"|disk quota exceeded"
    r"|not enough space on the disk"
    r")"
)
_POSTPROCESS_MESSAGE = re.compile(
    r"(?i)("
    r"unable to rename file"
    r"|unable to download video subtitles"
    r"|postprocessing:"
    r"|ffmpeg"
    r"|error merging"
    r"|error opening output file"
    r")"
)

# Stable failure kinds for DownloadJob.error_kind + health.
ERROR_KIND_MEMBERS = "members"
ERROR_KIND_BOT = "bot"
ERROR_KIND_POT = "pot"
ERROR_KIND_COOKIES = "cookies"
ERROR_KIND_RATE_LIMIT = "rate_limit"
ERROR_KIND_UNAVAILABLE = "unavailable"
ERROR_KIND_POSTPROCESS = "postprocess"
ERROR_KIND_DISK_FULL = "disk_full"
ERROR_KIND_NETWORK = "network"
ERROR_KIND_CANCELLED = "cancelled"
ERROR_KIND_UNKNOWN = "unknown"

# Per-video catalog skips — do not abort the rest of the channel index.
SKIPPABLE_CATALOG_KINDS = frozenset(
    {ERROR_KIND_COOKIES, ERROR_KIND_MEMBERS, ERROR_KIND_UNAVAILABLE}
)
# Only these gates justify attaching cookies — never bot checks or listing traffic.
COOKIE_RETRY_KINDS = frozenset({ERROR_KIND_COOKIES, ERROR_KIND_MEMBERS})
_AGE_RESTRICTED_AVAILABILITY = frozenset({"age_restricted", "restricted"})
_CATALOG_SKIP_LABELS = {
    ERROR_KIND_COOKIES: "Age-restricted / private",
    ERROR_KIND_MEMBERS: "Members-only",
    ERROR_KIND_UNAVAILABLE: "Unavailable",
}

_last_extract_failure: dict[str, Any] | None = None
_last_extract_failure_lock = threading.Lock()


class MembersOnlyError(Exception):
    """Raised when a video is YouTube members-only and should be skipped."""


class FfmpegMissingError(Exception):
    """Raised when a download left separate streams because ffmpeg is not installed."""


class CatalogSkipError(Exception):
    """Per-video catalog skip (age-restricted, members-only, unavailable)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def is_members_only_message(text: str | None) -> bool:
    """True when a yt-dlp log/error string indicates members-only content."""
    if not text or not isinstance(text, str):
        return False
    return bool(_MEMBERS_ONLY_MESSAGE.search(text))


def is_members_only_error(exc: BaseException) -> bool:
    """True when an exception came from a members-only extract/download failure."""
    return is_members_only_message(str(exc))


def is_members_only_entry(entry: dict[str, Any] | None) -> bool:
    """True when a yt-dlp / catalog entry looks like members-only content."""
    if not entry or not isinstance(entry, dict):
        return False
    availability = entry.get("availability")
    if isinstance(availability, str) and availability.strip().lower() in (
        _MEMBERS_ONLY_AVAILABILITY
    ):
        return True
    title = entry.get("title")
    return bool(isinstance(title, str) and _MEMBERS_ONLY_TITLE.search(title))


def is_age_restricted_entry(entry: dict[str, Any] | None) -> bool:
    """True when a yt-dlp entry is age-gated (not members-only)."""
    if not entry or not isinstance(entry, dict):
        return False
    availability = entry.get("availability")
    if isinstance(availability, str) and availability.strip().lower() in (
        _AGE_RESTRICTED_AVAILABILITY
    ):
        return True
    age_limit = entry.get("age_limit")
    try:
        if age_limit is not None and int(age_limit) >= 18:
            return True
    except TypeError, ValueError:
        pass
    return False


def is_skippable_catalog_kind(kind: str | None) -> bool:
    return kind in SKIPPABLE_CATALOG_KINDS


def catalog_skip_message(
    kind: str,
    *,
    url: str | None = None,
    title: str | None = None,
    channel: str | None = None,
) -> str:
    """Short channel-page toast when a gated video is skipped mid-index."""
    label = _CATALOG_SKIP_LABELS.get(kind, "Skipped")
    target = describe_extract_target(url, title=title, channel=channel)
    if target:
        return f"{label}: skipped {target} and continued listing"
    return f"{label}: skipped a video and continued listing"


def _strip_ansi_local(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def _clip_label(text: str, limit: int = 80) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def describe_extract_target(
    url: str | None = None,
    *,
    title: str | None = None,
    channel: str | None = None,
) -> str | None:
    """Short label for the video/channel an extract was aimed at."""
    title_s = _clip_label(title) if title else ""
    channel_s = _clip_label(channel, 60) if channel else ""
    if title_s and channel_s:
        return f'"{title_s}" · {channel_s}'
    if title_s:
        return f'"{title_s}"'

    raw = str(url or "").strip()
    if not raw:
        return channel_s or None

    lower = raw.lower()
    if lower.startswith("ytsearch"):
        query = raw.split(":", 1)[1].strip() if ":" in raw else ""
        return f'YouTube search "{_clip_label(query)}"' if query else "YouTube search"

    from urllib.parse import parse_qs, unquote, urlparse

    from .url_clean import youtube_video_id

    parsed_url = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlparse(parsed_url)
    except ValueError:
        return channel_s or _clip_label(raw, 96)

    vid = youtube_video_id(parsed_url)
    path_parts = [p for p in (parsed.path or "").split("/") if p]
    url_params = parse_qs(parsed.query)

    handle = None
    channel_id = None
    userish = None
    tab = None
    if path_parts:
        if path_parts[0].startswith("@"):
            handle = path_parts[0]
            tab = path_parts[1] if len(path_parts) > 1 else None
        elif path_parts[0] == "channel" and len(path_parts) > 1:
            channel_id = path_parts[1]
            tab = path_parts[2] if len(path_parts) > 2 else None
        elif path_parts[0] in ("c", "user") and len(path_parts) > 1:
            userish = path_parts[1]
            tab = path_parts[2] if len(path_parts) > 2 else None

    search_q = url_params.get("query", [None])[0] if tab == "search" else None
    if search_q:
        loc = (
            handle
            or userish
            or channel_s
            or (f"channel {_clip_label(channel_id, 24)}" if channel_id else "channel")
        )
        return f'{loc} search "{_clip_label(unquote(str(search_q)))}"'

    if vid:
        if channel_s:
            return f"{channel_s} · video {vid}"
        return f"youtube.com/watch?v={vid}"

    playlist = url_params.get("list", [None])[0]
    if playlist and (not vid or (path_parts and path_parts[0] == "playlist")):
        return f"playlist {_clip_label(str(playlist), 40)}"

    if handle:
        return handle
    if userish:
        return userish
    if channel_id:
        return channel_s or f"channel {_clip_label(channel_id, 24)}"
    if channel_s:
        return channel_s

    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (parsed.path or "").rstrip("/")
    if host:
        return _clip_label(f"{host}{path}", 96)
    return _clip_label(raw, 96)


def _with_extract_target(
    message: str,
    *,
    url: str | None = None,
    title: str | None = None,
    channel: str | None = None,
) -> str:
    target = describe_extract_target(url, title=title, channel=channel)
    if not target:
        return message
    suffix = f" On: {target}"
    if message.endswith(suffix):
        return message
    return f"{message}{suffix}"


#: Socket-level failures (a plain ``OSError`` such as a full disk is not one).
_NETWORK_OS_ERRORS = (ConnectionError, TimeoutError, socket.gaierror, socket.herror)


def is_network_error(exc: BaseException) -> bool:
    """True when ``exc`` comes from the network being down or unreachable.

    yt-dlp wraps the transport failure twice (``ExtractorError`` keeps it in
    ``cause`` / ``exc_info``, ``DownloadError`` in ``exc_info``), so the chain is
    followed through those as well as ``__cause__`` / ``__context__``. An HTTP
    error answer (403, 404, 429) is not a network failure.
    """
    import httpx
    from yt_dlp.networking.exceptions import TransportError

    seen: set[int] = set()
    pending: list[BaseException | None] = [exc]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(
            current, (TransportError, httpx.TransportError, *_NETWORK_OS_ERRORS)
        ):
            return True
        info = getattr(current, "exc_info", None)
        pending.extend(
            [
                info[1] if isinstance(info, tuple) and len(info) > 1 else None,
                getattr(current, "cause", None)
                if isinstance(getattr(current, "cause", None), BaseException)
                else None,
                current.__cause__,
                current.__context__,
            ]
        )
    return False


def is_disk_full_message(text: str | None) -> bool:
    """True when a yt-dlp / ffmpeg log or error line says the disk is full."""
    return bool(text and _DISK_FULL_MESSAGE.search(text))


def is_disk_full_error(exc_or_message: Any) -> bool:
    """True for an out-of-space failure: ENOSPC, or yt-dlp / ffmpeg saying so."""
    if isinstance(exc_or_message, BaseException):
        seen: set[int] = set()
        current: BaseException | None = exc_or_message
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            if isinstance(current, OSError) and current.errno in (
                errno.ENOSPC,
                errno.EDQUOT,
            ):
                return True
            current = current.__cause__ or current.__context__
    return is_disk_full_message(str(exc_or_message or ""))


def classify_ytdlp_error(
    exc_or_message: Any,
    *,
    url: str | None = None,
    title: str | None = None,
    channel: str | None = None,
) -> tuple[str, str]:
    """Map a yt-dlp exception/message to (error_kind, user_facing_message)."""

    def _finish(kind: str, message: str) -> tuple[str, str]:
        return kind, _with_extract_target(
            message, url=url, title=title, channel=channel
        )

    if isinstance(exc_or_message, MembersOnlyError):
        return _finish(
            ERROR_KIND_MEMBERS,
            "Members-only video — skipped. Member videos can't be downloaded "
            "anonymously.",
        )

    if isinstance(exc_or_message, FfmpegMissingError):
        return _finish(
            ERROR_KIND_POSTPROCESS,
            "ffmpeg is not installed on the server, so the video and audio "
            "streams can't be merged. Install ffmpeg and retry.",
        )

    raw = _strip_ansi_local(str(exc_or_message or "")).strip()
    if not raw:
        return _finish(ERROR_KIND_UNKNOWN, "Download failed")

    if is_members_only_message(raw) or isinstance(exc_or_message, MembersOnlyError):
        return _finish(
            ERROR_KIND_MEMBERS,
            "Members-only video — skipped. Member videos can't be downloaded "
            "anonymously.",
        )

    if is_disk_full_error(exc_or_message):
        return _finish(
            ERROR_KIND_DISK_FULL,
            "The disk is full, so the download was stopped. Free up space (or raise "
            "the library limit in Settings → System) and retry.",
        )

    raw = _REPORT_BOILERPLATE.sub("", raw).strip()

    if HORDE_RUNTIME == "desktop" and (
        _BOT_MESSAGE.search(raw) or _POT_MESSAGE.search(raw)
    ):
        # No Docker, Compose or environment variables on a desktop install.
        kind = ERROR_KIND_BOT if _BOT_MESSAGE.search(raw) else ERROR_KIND_POT
        return _finish(
            kind,
            "YouTube asked for a sign-in check. Try again later. "
            "Horde does not send cookies for bot checks.",
        )

    if _BOT_MESSAGE.search(raw):
        if refused := _refused("bot check", raw):
            msg = refused
        elif pot_provider_configured():
            msg = (
                "YouTube bot check — check that the PO token provider is healthy. "
                "Horde does not send cookies for bot checks."
            )
        else:
            msg = (
                "YouTube bot check — configure a PO token provider "
                "(Settings → System / Compose bgutil-pot). "
                "Horde does not send cookies for bot checks."
            )
        return _finish(ERROR_KIND_BOT, msg)

    if _POT_MESSAGE.search(raw):
        if refused := _refused("PO token check", raw):
            msg = refused
        elif pot_provider_configured():
            msg = (
                "PO token / player challenge failed — check that bgutil-pot is "
                "reachable from the Horde container."
            )
        else:
            msg = (
                "PO token required — set YTDLP_POT_BASE_URL / run the bgutil-pot "
                "sidecar (see YouTube access docs)."
            )
        return _finish(ERROR_KIND_POT, msg)

    if _COOKIES_MESSAGE.search(raw):
        if cookie_configured():
            msg = (
                "This looks like an age-restricted, members-only, or private "
                "video — those can't be downloaded anonymously. Cookies are "
                "configured but still don't have access. Refresh them, or use "
                "an account that can watch this video."
            )
        else:
            msg = (
                "This looks like an age-restricted, members-only, or private "
                "video — those can't be downloaded anonymously. Horde's PO "
                "tokens only cover public videos. To get this one you'd need "
                "cookies from a signed-in account that can watch it "
                "(YTDLP_COOKIE_FILE or YTDLP_COOKIES_FROM_BROWSER)."
            )
        return _finish(ERROR_KIND_COOKIES, msg)

    if re.search(r"http error 403|403:\s*forbidden", raw, re.I):
        from .ytdlp_extract import is_youtube_url

        if url and not is_youtube_url(url):
            return _finish(
                ERROR_KIND_UNKNOWN,
                "The site refused the request (HTTP 403). It may turn away "
                "downloads, or show this video only to people signed in.",
            )
        if HORDE_RUNTIME == "desktop":
            return _finish(
                ERROR_KIND_POT,
                "YouTube rejected the media URL (HTTP 403). Usually a stale "
                "player client — update yt-dlp and try again later.",
            )
        return _finish(
            ERROR_KIND_POT,
            _refused("HTTP 403", raw)
            or "YouTube rejected the media URL (HTTP 403). Usually a stale "
            "player client or missing PO token — update yt-dlp and check "
            "the POT sidecar.",
        )

    if _RATE_LIMIT_MESSAGE.search(raw):
        return _finish(
            ERROR_KIND_RATE_LIMIT,
            "The site is refusing this server for now (too many requests). "
            "Wait a while, then try again.",
        )

    if _NOT_A_VIDEO_MESSAGE.search(raw):
        return _finish(
            ERROR_KIND_UNAVAILABLE, "There is no video Horde can download at this link."
        )

    if _VIDEO_GONE_MESSAGE.search(raw) or _NOTHING_TO_PLAY_MESSAGE.search(raw):
        return _finish(ERROR_KIND_UNAVAILABLE, raw)

    # After the YouTube-specific kinds: a bot check or a dead PO token provider
    # often arrives wrapped in a connection error, and those kinds are retried.
    if _NETWORK_MESSAGE.search(raw):
        return _finish(
            ERROR_KIND_NETWORK,
            "Horde could not reach the site from the server. Check the server's "
            "internet connection, DNS and any proxy or VPN, then retry.",
        )

    if _POSTPROCESS_MESSAGE.search(raw):
        return _finish(
            ERROR_KIND_POSTPROCESS,
            f"Download post-processing failed (merge/subtitles/ffmpeg). Details: {raw}",
        )

    return _finish(ERROR_KIND_UNKNOWN, raw)


def _refused(what: str, raw: str) -> str | None:
    """What to say when YouTube turns this server away, by whether the PO token
    provider answers. None when that is not known, or there is no provider."""
    if not pot_provider_configured():
        return None
    up = current().pot_provider_up
    if "error reaching" in raw.lower():
        up = False  # yt-dlp just asked it
    if up is None:
        return None
    if up:
        return (
            f"YouTube is refusing this server for now ({what}). "
            "Wait a while, then try again."
        )
    return (
        f"YouTube refused this server ({what}), and the PO token provider is not "
        "answering. Check that bgutil-pot is running (Settings → System), then "
        "try again."
    )


def _about_the_video(kind: str, message: str) -> bool:
    """The failure is the video's own state (not out yet, removed, members-only),
    not a sign of whether Horde can reach YouTube."""
    if kind == ERROR_KIND_MEMBERS:
        return True
    if kind == ERROR_KIND_UNAVAILABLE and _VIDEO_GONE_MESSAGE.search(message):
        return True
    return bool(_NOT_STARTED_MESSAGE.search(message))


def record_extract_failure(
    kind: str,
    message: str,
    *,
    url: str | None = None,
    title: str | None = None,
    channel: str | None = None,
) -> None:
    """Remember the most recent extract/download classification for /api/health.

    A video's own state (not out yet, removed, members-only) is logged but not
    kept: Settings > System > Status shows the last failure that says something
    about Horde reaching YouTube. Each one is logged with the thread that hit
    it, which names the background task (``feed-enrich``, ``live-poller``...).
    """
    global _last_extract_failure
    task = threading.current_thread().name
    if _about_the_video(kind, message):
        logger.debug("YouTube lookup in %s: %s (%s)", task, message, kind)
        return
    logger.info("YouTube lookup failed in %s (%s): %s", task, kind, message)
    target = describe_extract_target(url, title=title, channel=channel)
    payload: dict[str, Any] = {
        "kind": kind,
        "message": message,
        "at": datetime.now(UTC).isoformat(),
    }
    if target:
        payload["target"] = target
    if url:
        payload["url"] = str(url).strip()[:500]
    # What the caller knew; /api/health prefers what the library knows by then.
    if title:
        payload["title"] = str(title).strip()[:300]
    if channel:
        payload["channel"] = str(channel).strip()[:200]
    with _last_extract_failure_lock:
        _last_extract_failure = payload


def get_last_extract_failure() -> dict[str, Any] | None:
    with _last_extract_failure_lock:
        if _last_extract_failure is None:
            return None
        return dict(_last_extract_failure)


def http_detail_for_error(
    exc_or_message: Any,
    *,
    prefix: str,
    url: str | None = None,
    title: str | None = None,
    channel: str | None = None,
) -> dict[str, str]:
    """Structured FastAPI HTTPException detail for classified yt-dlp failures."""
    kind, message = classify_ytdlp_error(
        exc_or_message, url=url, title=title, channel=channel
    )
    record_extract_failure(kind, message, url=url, title=title, channel=channel)
    return {
        "message": f"{prefix}: {message}",
        "error_kind": kind,
    }


class QuietYtdlpLogger:
    """yt-dlp logger that swallows members-only errors (and stays quiet otherwise)."""

    def __init__(self) -> None:
        self.members_only = False
        self.last_members_only_msg: str | None = None
        #: The last other error, which yt-dlp only logs under ``ignoreerrors``.
        self.last_error: str | None = None

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        if is_members_only_message(msg):
            self.members_only = True
            self.last_members_only_msg = msg
            return
        # Leave non-members errors to yt-dlp's raised exceptions; avoid stderr spam.
        self.last_error = msg


def youtube_extractor_args() -> dict[str, Any]:
    # Do not force android_vr. YouTube now 403s those GVS URLs after ~60s of
    # Range requests (Shaka 1001 / empty downloads). yt-dlp 2026.8.19+ defaults
    # to visionos, which still serves https adaptive URLs without a PO token.
    args: dict[str, Any] = {
        "youtube": {"player_client": ["default", "-android_vr"]},
        # Channel/search tabs omit upload_date; this turns "3 years ago" into a timestamp.
        "youtubetab": {"approximate_date": ["true"]},
    }
    if YTDLP_POT_BASE_URL:
        args["youtubepot-bgutilhttp"] = {"base_url": [YTDLP_POT_BASE_URL]}
    return args


def js_runtimes_option(spec: str) -> dict[str, dict[str, str]] | None:
    """yt-dlp's ``js_runtimes`` for a ``RUNTIME[:PATH]`` setting; None when unset."""
    name, _, path = spec.strip().partition(":")
    if not name:
        return None
    return {name.lower(): {"path": path} if path else {}}


#: What YouTube tells the JS-less clients about a video only its JS clients may
#: play (made-for-kids videos, as of 2026-11), as yt-dlp words it. Deleted and
#: private videos, and geo blocks ("…not available from your location"), say
#: other things.
_JS_CLIENT_ONLY_MESSAGE = re.compile(
    r"\[youtube\][^\n]*: This video is not available\.?\s*$"
)


def needs_js_client(message: str) -> bool:
    """True for YouTube's answer to a video only its JS clients may play."""
    return _JS_CLIENT_ONLY_MESSAGE.search(message) is not None


_MEDIA_REFUSED_MESSAGE = re.compile(
    r"unable to download video data: HTTP Error 403", re.I
)


def is_media_refused(message: str) -> bool:
    """True when the site opened the video but answered 403 for its media.

    YouTube does this to a share of its lookups (one in four, 2026-12): every
    address of such a lookup stops a few megabytes in, and a new lookup of the
    same video usually gets good ones.
    """
    return _MEDIA_REFUSED_MESSAGE.search(message) is not None


def js_client_available() -> bool:
    """``YTDLP_JS_RUNTIME`` is set, so ``with_js_client`` can run."""
    return js_runtimes_option(YTDLP_JS_RUNTIME) is not None


def should_retry_with_js(opts: dict[str, Any], exc: BaseException) -> bool:
    """True when a JS-less extraction hit a video only YouTube's JS clients open
    and ``YTDLP_JS_RUNTIME`` can run one.

    The player client tells a retry apart: yt-dlp writes its own default
    ``js_runtimes`` into every options dict it is given.
    """
    youtube = (opts.get("extractor_args") or {}).get("youtube") or {}
    return (
        youtube.get("player_client") != ["tv_samsung"]
        and js_client_available()
        and needs_js_client(str(exc))
    )


def with_js_client(opts: dict[str, Any]) -> dict[str, Any]:
    """``opts`` for YouTube's ``tv_samsung`` client, run in ``YTDLP_JS_RUNTIME``.

    Its media URLs answer 403 for a few seconds after extraction (yt-dlp's
    ``available_at``); yt-dlp's downloader waits, and so must anything else
    that fetches them.
    """
    runtimes = js_runtimes_option(YTDLP_JS_RUNTIME) or {}
    args = dict(opts.get("extractor_args") or {})
    args["youtube"] = {**(args.get("youtube") or {}), "player_client": ["tv_samsung"]}
    return {**opts, "js_runtimes": runtimes, "extractor_args": args}


_AUTH_CACHE_SUFFIX = ":auth"

_extract_tls = threading.local()
_cookie_required_lock = threading.Lock()
_cookie_required_until: dict[str, float] = {}


def apply_cookie_opts(opts: dict[str, Any]) -> dict[str, Any]:
    """Attach cookie auth when configured. Call only after a per-video gate."""
    merged = dict(opts)
    if YTDLP_COOKIE_FILE is not None and YTDLP_COOKIE_FILE.is_file():
        merged["cookiefile"] = str(YTDLP_COOKIE_FILE)
    elif YTDLP_COOKIES_FROM_BROWSER:
        parts = YTDLP_COOKIES_FROM_BROWSER.split(":", 1)
        merged["cookiesfrombrowser"] = (
            (parts[0], parts[1]) if len(parts) == 2 else (parts[0],)
        )
    return merged


def cookie_configured() -> bool:
    if YTDLP_COOKIE_FILE is not None and YTDLP_COOKIE_FILE.is_file():
        return True
    return bool(YTDLP_COOKIES_FROM_BROWSER)


def pot_provider_configured() -> bool:
    return bool(YTDLP_POT_BASE_URL)


def opts_have_cookies(opts: dict[str, Any]) -> bool:
    return bool(opts.get("cookiefile") or opts.get("cookiesfrombrowser"))


def error_kind_for_cookie_retry(exc: BaseException) -> str | None:
    kind, _ = classify_ytdlp_error(exc)
    if kind in COOKIE_RETRY_KINDS:
        return kind
    return None


def should_retry_with_cookies(
    opts: dict[str, Any],
    exc: BaseException | None = None,
    *,
    logger_members_only: bool = False,
) -> bool:
    """True when this per-video action should be retried once with cookies."""
    if not cookie_configured() or opts_have_cookies(opts):
        return False
    if logger_members_only:
        return True
    if exc is None:
        return False
    return error_kind_for_cookie_retry(exc) is not None


#: What yt-dlp appends to a live stream's title: the time it was extracted.
_LIVE_TITLE_STAMP = re.compile(r" \d{4}-\d{2}-\d{2} \d{2}:\d{2}")


def plain_title(info: dict[str, Any]) -> Any:
    """``info``'s title without the date and time yt-dlp stamps on live streams.

    yt-dlp appends the current ``YYYY-MM-DD HH:MM`` to the title of a live stream
    it does not take from the start, and keeps the title as published in
    ``fulltitle``. Anything else is returned as it is.
    """
    title = info.get("title")
    full = info.get("fulltitle")
    if (
        isinstance(title, str)
        and isinstance(full, str)
        and full
        and title.startswith(full)
        and _LIVE_TITLE_STAMP.fullmatch(title[len(full) :])
    ):
        return full
    return title


def extract_has_media(info: dict[str, Any] | None) -> bool:
    """True when yt-dlp returned downloadable media (not a gated stub)."""
    if not info or not isinstance(info, dict):
        return False
    formats = info.get("formats") or []
    if isinstance(formats, list):
        for fmt in formats:
            if not isinstance(fmt, dict):
                continue
            if fmt.get("url") or fmt.get("fragments") or fmt.get("fragment_base_url"):
                return True
    if info.get("url") and info.get("ext") and info.get("_type") != "playlist":
        return True
    requested = info.get("requested_formats") or info.get("requested_downloads") or []
    if isinstance(requested, list):
        for fmt in requested:
            if isinstance(fmt, dict) and (fmt.get("url") or fmt.get("fragments")):
                return True
    return False


def _info_blocked_without_auth(info: dict[str, Any], opts: dict[str, Any]) -> bool:
    """Successful extract that is still a gated stub — worth one cookie retry."""
    # Channel/search listings stay anonymous. Single-video preview uses
    # extract_flat in_playlist but should still cookie-retry a gated stub.
    if opts.get("extract_flat") and (
        info.get("_type") == "playlist" or info.get("entries")
    ):
        return False
    if not (is_members_only_entry(info) or is_age_restricted_entry(info)):
        return False
    if extract_has_media(info):
        return False
    desc = info.get("description")
    return not (isinstance(desc, str) and desc.strip())


def extract_used_cookies() -> bool:
    """Whether the latest extract_info_gated call on this thread attached cookies."""
    return bool(getattr(_extract_tls, "used_cookies", False))


def remember_cookie_required(url: str) -> None:
    key = str(url or "").strip()
    if not key:
        return
    now = time.time()
    with _cookie_required_lock:
        _cookie_required_until[key] = now + _INFO_CACHE_TTL_SEC
        stale = [u for u, exp in _cookie_required_until.items() if exp <= now]
        for old in stale:
            _cookie_required_until.pop(old, None)


def url_cookie_required(url: str) -> bool:
    key = str(url or "").strip()
    if not key:
        return False
    now = time.time()
    with _cookie_required_lock:
        exp = _cookie_required_until.get(key)
        if exp is None:
            return False
        if exp <= now:
            _cookie_required_until.pop(key, None)
            return False
        return True


def _auth_cache_key(key: str) -> str:
    if key.endswith(_AUTH_CACHE_SUFFIX):
        return key
    return f"{key}{_AUTH_CACHE_SUFFIX}"


def _info_ttl(key: str, info: dict[str, Any]) -> float:
    """How long an extract's answer is reused.

    A finished video's stays good for as long as its media addresses do
    (hours), so the one cached under its URL is kept
    ``_INFO_CACHE_VIDEO_TTL_SEC``: a feed card's badge lookup or a hover
    warm-up then still serves the click that comes minutes later. Lists,
    searches and anything live or about to be change sooner, and the entries
    one worker keeps for itself (``catalog-desc:``, ``meta-sync:``) are not
    read again by a click.
    """
    if (
        key.startswith(("http://", "https://"))
        and info.get("_type") in (None, "video")
        and info.get("is_live") is not True
        and info.get("live_status") in (None, "not_live", "was_live")
        and extract_has_media(info)
    ):
        return _INFO_CACHE_VIDEO_TTL_SEC
    return _INFO_CACHE_TTL_SEC


def _cache_put(key: str, info: dict[str, Any]) -> None:
    global _last_extract_at
    with _extract_gate_lock:
        _last_extract_at = time.time()
        # Stored last, so the dict's order is the order entries were written in.
        _info_cache.pop(key, None)
        _info_cache[key] = (_last_extract_at + _info_ttl(key, info), info)
        if len(_info_cache) > _INFO_CACHE_MAX:
            # Entries live for different times: drop what has expired, then the
            # longest-held. (Soonest to expire would be the entry just stored,
            # whenever it is a short-lived one among long-lived ones.)
            for drop_key in [
                k
                for k, (expires, _) in _info_cache.items()
                if expires <= _last_extract_at
            ]:
                del _info_cache[drop_key]
            while len(_info_cache) > _INFO_CACHE_MAX:
                del _info_cache[next(iter(_info_cache))]


def _cache_get(key: str) -> dict[str, Any] | None:
    cached = _info_cache.get(key)
    if cached and cached[0] > time.time():
        return dict(cached[1])
    return None


def cached_info(key: str) -> dict[str, Any] | None:
    """The answer an extract cached under ``key``, if it is still fresh."""
    return _cache_get(key)


_plugins_loaded = False
_plugins_lock = threading.Lock()

# Serialize metadata extracts the same way downloads stay at low concurrency —
# bursty feed-card / preview extracts trip YouTube bot checks quickly.
# Interactive preview jumps ahead of background job-metadata fills.
EXTRACT_PRIORITY_INTERACTIVE = 0
EXTRACT_PRIORITY_DOWNLOAD = 1
EXTRACT_PRIORITY_BACKGROUND = 2

_extract_gate_lock = threading.Lock()
_extract_held = False
_extract_waiter_seq = 0
_extract_waiters: list[tuple[int, int, threading.Event]] = []
#: Who holds the gate now: (url, priority, monotonic start). A waiter that waits
#: long names it, so a stalled preview shows what it is stuck behind.
_extract_holder: tuple[str, int, float] | None = None
_last_extract_at = 0.0
_EXTRACT_MIN_INTERVAL_SEC = 1.25
#: The lane for videos somebody is opening (``EXTRACT_PRIORITY_INTERACTIVE``
#: extracts): one at a time, spaced from each other, but not queued behind the
#: lookups nobody is waiting on. A feed's badge lookup or a hover warm-up that
#: happened to be running used to add its remaining time, plus the pause after
#: it, to every such start. A person opens one video at a time, so this adds at
#: most one request to what YouTube sees at once.
_interactive_lane = threading.BoundedSemaphore(1)
_last_interactive_at = 0.0
#: The cache key of the extract that holds the gate (None for no extract, or
#: another kind of request): an interactive extract of the same key waits for it.
_gate_extract_key: str | None = None
_info_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_INFO_CACHE_TTL_SEC = 180.0
_INFO_CACHE_VIDEO_TTL_SEC = 20 * 60.0
_INFO_CACHE_MAX = 48


class ExtractQueueTimeout(RuntimeError):
    """The extract gate stayed busy longer than ``EXTRACT_QUEUE_TIMEOUT_SEC``."""


#: How long a caller may wait its turn for the global extract gate. A stuck extract
#: would otherwise hold every later caller (and its thread) forever.
EXTRACT_QUEUE_TIMEOUT_SEC = float(
    os.environ.get("HORDE_EXTRACT_QUEUE_TIMEOUT_SEC", "180")
)
#: Background work (catalog indexing, metadata fills) always queues behind
#: interactive requests, so it may wait longer before giving up.
#: Empty counts as unset: docker-compose passes the key through even when the
#: operator's .env leaves it out.
EXTRACT_QUEUE_TIMEOUT_BACKGROUND_SEC = float(
    os.environ.get("HORDE_EXTRACT_QUEUE_TIMEOUT_BACKGROUND_SEC", "").strip()
    or 3 * EXTRACT_QUEUE_TIMEOUT_SEC
)


def _acquire_extract_gate(
    priority: int, timeout: float | None = None, *, url: str = ""
) -> None:
    """One extract at a time; lower ``priority`` values run first.

    Waits at most ``timeout`` seconds and then raises ``ExtractQueueTimeout`` without
    holding the gate. The default is ``EXTRACT_QUEUE_TIMEOUT_SEC``, or the longer
    ``EXTRACT_QUEUE_TIMEOUT_BACKGROUND_SEC`` for background priority. A non-background
    caller still waiting after ``SLOW_EXTRACT_WAIT_SEC`` logs who holds the gate.
    """
    global _extract_held, _extract_holder, _extract_waiter_seq
    if timeout is not None:
        limit = timeout
    elif priority >= EXTRACT_PRIORITY_BACKGROUND:
        limit = EXTRACT_QUEUE_TIMEOUT_BACKGROUND_SEC
    else:
        limit = EXTRACT_QUEUE_TIMEOUT_SEC
    with _extract_gate_lock:
        if not _extract_held and not _extract_waiters:
            _extract_held = True
            _extract_holder = (url, priority, time.monotonic())
            return
        waiter = threading.Event()
        heapq.heappush(_extract_waiters, (int(priority), _extract_waiter_seq, waiter))
        _extract_waiter_seq += 1
    if _wait_for_gate(waiter, priority, limit, url):
        with _extract_gate_lock:
            _extract_holder = (url, priority, time.monotonic())
        return
    with _extract_gate_lock:
        if waiter.is_set():
            # The gate was handed to us just as the wait expired.
            _extract_holder = (url, priority, time.monotonic())
            return
        _extract_waiters[:] = [w for w in _extract_waiters if w[2] is not waiter]
        heapq.heapify(_extract_waiters)
    raise ExtractQueueTimeout(
        f"Gave up waiting {limit:.0f}s for other YouTube requests to finish"
    )


def _wait_for_gate(
    waiter: threading.Event, priority: int, limit: float, url: str
) -> bool:
    """Wait up to ``limit`` for the gate; True once it is handed to ``waiter``.

    Background callers wait behind everything by design, so only the others report
    what holds the gate when the wait passes ``SLOW_EXTRACT_WAIT_SEC``.
    """
    if priority >= EXTRACT_PRIORITY_BACKGROUND or limit <= SLOW_EXTRACT_WAIT_SEC:
        return waiter.wait(limit)
    if waiter.wait(SLOW_EXTRACT_WAIT_SEC):
        return True
    with _extract_gate_lock:
        holder = _extract_holder
    if holder is not None:
        held_url, held_priority, held_since = holder
        logger.warning(
            "YouTube queue busy: %s request waited %.0fs so far, the queue is held "
            "by a %s request running %.0fs: %s (waiting: %s)",
            _PRIORITY_NAMES.get(priority, str(priority)),
            SLOW_EXTRACT_WAIT_SEC,
            _PRIORITY_NAMES.get(held_priority, str(held_priority)),
            time.monotonic() - held_since,
            held_url or "unknown",
            url or "unknown",
        )
    return waiter.wait(limit - SLOW_EXTRACT_WAIT_SEC)


def _takes_interactive_lane(priority: int, key: str) -> bool:
    """Whether an extract runs in the interactive lane instead of the gate.

    Not when the gate's holder is already making the same extract (a hover
    warm-up of the video being opened): waiting for that answer is quicker
    than asking YouTube twice.
    """
    if priority != EXTRACT_PRIORITY_INTERACTIVE:
        return False
    with _extract_gate_lock:
        return _gate_extract_key != key


def _release_extract_gate() -> None:
    global _extract_held, _extract_holder
    with _extract_gate_lock:
        _extract_holder = None
        if _extract_waiters:
            _prio, _seq, waiter = heapq.heappop(_extract_waiters)
            waiter.set()
            return
        _extract_held = False


#: A gated request that waited or ran this long is logged, so a slow stream preview
#: can be traced to whatever held the gate.
SLOW_EXTRACT_WAIT_SEC = 10.0
SLOW_EXTRACT_RUN_SEC = 15.0
_PRIORITY_NAMES = {
    EXTRACT_PRIORITY_INTERACTIVE: "interactive",
    EXTRACT_PRIORITY_DOWNLOAD: "download",
    EXTRACT_PRIORITY_BACKGROUND: "background",
}


def _log_if_slow(
    url: str, priority: int, queued_at: float, started_at: float | None
) -> None:
    """Log a gated request that waited for, or held, the gate a long time.

    ``started_at`` is None when the request never ran (a cache hit after waiting).
    Background requests wait behind everything else by design, so they log at debug.
    """
    now = time.monotonic()
    waited = (started_at if started_at is not None else now) - queued_at
    ran = now - started_at if started_at is not None else 0.0
    if waited < SLOW_EXTRACT_WAIT_SEC and ran < SLOW_EXTRACT_RUN_SEC:
        if priority == EXTRACT_PRIORITY_INTERACTIVE and started_at is not None:
            # Somebody waited for this one: what a slow start is read from.
            logger.info(
                "YouTube request (interactive): waited %.2fs, ran %.2fs: %s",
                waited,
                ran,
                url,
            )
        return
    level = (
        logging.DEBUG if priority == EXTRACT_PRIORITY_BACKGROUND else logging.WARNING
    )
    logger.log(
        level,
        "Slow YouTube request (%s): waited %.1fs for the queue, ran %.1fs: %s",
        _PRIORITY_NAMES.get(priority, str(priority)),
        waited,
        ran,
        url,
    )


def call_gated[T](
    fn: Callable[[], T], *, url: str, priority: int = EXTRACT_PRIORITY_BACKGROUND
) -> T:
    """Run ``fn``, a YouTube request that is not an ``extract_info``, under the gate.

    It waits its turn and keeps the same spacing as every extract, and a failure is
    classified and remembered for /api/health like an extract's.
    """
    global _last_extract_at
    ensure_plugins_loaded()
    queued_at = time.monotonic()
    started_at: float | None = None
    _acquire_extract_gate(priority, url=url)
    try:
        with _extract_gate_lock:
            wait = _EXTRACT_MIN_INTERVAL_SEC - (time.time() - _last_extract_at)
        if wait > 0:
            time.sleep(wait)
        started_at = time.monotonic()
        try:
            return fn()
        except Exception as exc:
            kind, message = classify_ytdlp_error(exc, url=url)
            record_extract_failure(kind, message, url=url)
            raise
        finally:
            with _extract_gate_lock:
                _last_extract_at = time.time()
    finally:
        _release_extract_gate()
        _log_if_slow(url, priority, queued_at, started_at)


def ensure_plugins_loaded() -> None:
    """Load yt-dlp plugins once before concurrent download workers start."""
    global _plugins_loaded
    if _plugins_loaded:
        return
    with _plugins_lock:
        if _plugins_loaded:
            return
        import yt_dlp

        with yt_dlp.YoutubeDL({"quiet": True}):
            pass
        _plugins_loaded = True


#: yt-dlp waits for the JavaScript runtime (``YTDLP_JS_RUNTIME``) with no time
#: limit. Solving a challenge takes it under a second; one still running after
#: this long is stuck.
JS_RUNTIME_LIMIT_SEC = 20.0
JS_RUNTIME_CHECK_SEC = 5.0


def stop_stuck_js_runtimes(older_than: float) -> int:
    """Kill the JavaScript runtime processes this process started more than
    ``older_than`` seconds ago; returns how many.

    yt-dlp then reports the challenge as unsolved and the extract fails, which
    lets go of the extract gate. A hung runtime would hold it for good.
    """
    name, _, path = YTDLP_JS_RUNTIME.strip().partition(":")
    if not name:
        return 0
    import psutil

    wanted = os.path.realpath(path) if path else ""
    now = time.time()
    killed = 0
    try:
        children = psutil.Process().children(recursive=True)
    except psutil.Error:
        logger.warning("could not list child processes", exc_info=True)
        return 0
    for child in children:
        try:
            if wanted:
                ours = os.path.realpath(child.exe()) == wanted
            else:
                ours = child.name().lower().startswith(name.lower())
            if ours and now - child.create_time() >= older_than:
                child.kill()
                killed += 1
        except psutil.Error:
            # Gone already, or not ours to look at.
            logger.debug("could not inspect a child process", exc_info=True)
    if killed:
        logger.warning(
            "Stopped %d JavaScript runtime process(es) that ran over %.0f s",
            killed,
            older_than,
        )
    return killed


def _watch_js_runtime(done: threading.Event) -> None:
    while not done.wait(JS_RUNTIME_CHECK_SEC):
        stop_stuck_js_runtimes(JS_RUNTIME_LIMIT_SEC)


def _ytdlp_extract(url: str, opts: dict[str, Any]) -> dict[str, Any]:
    import yt_dlp

    done = threading.Event()
    watcher: threading.Thread | None = None
    if YTDLP_JS_RUNTIME.strip():
        watcher = threading.Thread(
            target=_watch_js_runtime, args=(done,), name="js-runtime-watch", daemon=True
        )
        watcher.start()
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            read_more_from_youtube(ydl)
            info = ydl.extract_info(url, download=False)
    finally:
        done.set()
        if watcher is not None:
            watcher.join()
    if not isinstance(info, dict):
        return {}
    if "title" in info:
        info["title"] = plain_title(info)
    return info


def extract_info_gated(
    url: str,
    opts: dict[str, Any],
    *,
    cache_key: str | None = None,
    force: bool = False,
    title: str | None = None,
    channel: str | None = None,
    cookie_retry: bool = True,
    priority: int = EXTRACT_PRIORITY_DOWNLOAD,
    spaced: bool = True,
    full_opts: dict[str, Any] | None = None,
    needs_full: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """Run yt-dlp extract_info with global spacing + short result cache.

    Feed cards, download previews, and stream previews all share this gate so
    scrolling a channel feed cannot open dozens of parallel YouTube sessions.

    When force=True, skip the cache read and invalidate any existing entry so
    CDN URL refresh actually fetches fresh format URLs.

    Cookies are not attached by default. When cookie_retry=True (single-video
    extracts) and YouTube blocks with an age-restricted or members-only gate,
    the same extract is retried once with cookies if they are configured.
    Channel listings and search pass cookie_retry=False.

    spaced=False starts without waiting out the pause after the last extract.
    It is for the second lookup of a video that is being opened (a live
    broadcast's 1440p/2160p formats): two lookups of one video are not the
    burst the pause guards against. It still waits its turn, and the extract
    after it keeps its distance.

    An interactive-priority extract runs in its own lane (see
    ``_interactive_lane``): it waits for other interactive extracts only.

    ``full_opts`` with ``needs_full`` makes ``opts`` a lighter first lookup:
    when ``needs_full(info)`` says its answer is not enough, the video is read
    again with ``full_opts`` before anything is cached or the gate let go, so
    no other caller ever sees the lighter answer for such a video.
    """
    _extract_tls.used_cookies = opts_have_cookies(opts)
    key = cache_key or url
    auth_key = _auth_cache_key(key)
    prefer_cookies = (
        cookie_retry
        and cookie_configured()
        and not opts_have_cookies(opts)
        and url_cookie_required(url)
    )

    if force:
        _info_cache.pop(key, None)
        _info_cache.pop(auth_key, None)
    else:
        if prefer_cookies:
            cached = _cache_get(auth_key)
            if cached is not None:
                _extract_tls.used_cookies = True
                return cached
        else:
            cached = _cache_get(key)
            if cached is not None:
                return cached

    ensure_plugins_loaded()

    def _record_failure(exc: BaseException) -> None:
        kind, message = classify_ytdlp_error(exc, url=url, title=title, channel=channel)
        record_extract_failure(kind, message, url=url, title=title, channel=channel)

    def _fuller(
        info: dict[str, Any], dress: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> dict[str, Any]:
        """``info``, or the full lookup's answer when the light one falls short.

        ``dress`` adds what the light lookup needed to be answered at all
        (cookies, the JS client).
        """
        if full_opts is None or needs_full is None:
            return info
        # A gated stub is for the cookie retry below, not for a second look.
        if _info_blocked_without_auth(info, opts) or not needs_full(info):
            return info
        return _ytdlp_extract(url, dress(full_opts))

    def _look_up(
        dress: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any]:
        """One lookup with ``opts``, made again in full when that falls short.

        yt-dlp raises when a lookup ends with no format at all, which is what
        the light one gets for a live broadcast (its formats are all in the
        HLS manifest), so that error asks for the full lookup too.
        """
        try:
            info = _ytdlp_extract(url, dress(opts))
        except Exception as exc:
            if full_opts is None or not _NO_FORMATS_MESSAGE.search(str(exc)):
                raise
            return _ytdlp_extract(url, dress(full_opts))
        return _fuller(info, dress)

    def _extract_with_cookies(*, known: bool = False) -> dict[str, Any]:
        cookie_opts = apply_cookie_opts(opts)
        if not opts_have_cookies(cookie_opts):
            raise RuntimeError("cookies configured but could not be attached")
        if known:
            logger.info("Using cookies for previously gated video: %s", url)
        else:
            logger.info("Retrying extract with cookies after age/members gate: %s", url)
        info = _look_up(apply_cookie_opts)
        _extract_tls.used_cookies = True
        remember_cookie_required(url)
        _cache_put(auth_key, info)
        return dict(info)

    global _last_interactive_at, _gate_extract_key
    queued_at = time.monotonic()
    started_at: float | None = None
    interactive = _takes_interactive_lane(priority, key)
    if interactive:
        if not _interactive_lane.acquire(timeout=EXTRACT_QUEUE_TIMEOUT_SEC):
            raise ExtractQueueTimeout(
                f"Gave up waiting {EXTRACT_QUEUE_TIMEOUT_SEC:.0f}s for other "
                "YouTube requests to finish"
            )
    else:
        _acquire_extract_gate(priority, url=url)
        with _extract_gate_lock:
            _gate_extract_key = key
    try:
        if not force:
            if prefer_cookies:
                cached = _cache_get(auth_key)
                if cached is not None:
                    _extract_tls.used_cookies = True
                    return cached
            else:
                cached = _cache_get(key)
                if cached is not None:
                    return cached

        with _extract_gate_lock:
            last = _last_interactive_at if interactive else _last_extract_at
        wait = _EXTRACT_MIN_INTERVAL_SEC - (time.time() - last)
        if spaced and wait > 0:
            time.sleep(wait)
        started_at = time.monotonic()

        if prefer_cookies:
            try:
                return _extract_with_cookies(known=True)
            except Exception as exc:
                _record_failure(exc)
                raise

        try:
            info = _look_up(dict)
        except Exception as exc:
            if cookie_retry and should_retry_with_cookies(opts, exc):
                try:
                    return _extract_with_cookies()
                except Exception as retry_exc:
                    _record_failure(retry_exc)
                    raise retry_exc from exc
            if not should_retry_with_js(opts, exc):
                _record_failure(exc)
                raise
            logger.info("Retrying extract with YouTube's JS client: %s", url)
            try:
                info = _look_up(with_js_client)
            except Exception as retry_exc:
                # Report YouTube's answer, not the retry's: callers (the channel
                # catalog's skip list) recognise an unavailable video by it.
                logger.warning("JS client retry failed for %s", url, exc_info=retry_exc)
                _record_failure(exc)
                raise exc from retry_exc

        if (
            cookie_retry
            and _info_blocked_without_auth(info, opts)
            and should_retry_with_cookies(opts, None, logger_members_only=True)
        ):
            try:
                return _extract_with_cookies()
            except Exception as retry_exc:
                _record_failure(retry_exc)
                raise

        _extract_tls.used_cookies = opts_have_cookies(opts)
        _cache_put(key, info)
        return dict(info)
    finally:
        if interactive:
            if started_at is not None:
                with _extract_gate_lock:
                    _last_interactive_at = time.time()
            _interactive_lane.release()
        else:
            with _extract_gate_lock:
                _gate_extract_key = None
            _release_extract_gate()
        _log_if_slow(url, priority, queued_at, started_at)
