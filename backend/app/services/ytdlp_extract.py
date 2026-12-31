"""yt-dlp metadata extract helpers (preview cards, channel feed, search).

Download queue / playlist-import orchestration lives in services/downloads.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from .url_clean import is_playlist_only_url
from .ytdlp_common import (
    ERROR_KIND_BOT,
    ERROR_KIND_NETWORK,
    ERROR_KIND_POT,
    ERROR_KIND_RATE_LIMIT,
    EXTRACT_PRIORITY_BACKGROUND,
    EXTRACT_PRIORITY_INTERACTIVE,
    MembersOnlyError,
    QuietYtdlpLogger,
    call_gated,
    classify_ytdlp_error,
    cookie_configured,
    extract_has_media,
    extract_info_gated,
    is_members_only_entry,
    is_members_only_error,
    record_extract_failure,
    youtube_extractor_args,
)
from .ytdlp_formats import (
    PRESET_MAX_HEIGHT,
    _available_presets,
    compat_copy_cap,
    compat_format_spec,
    default_download_video_codec,
    format_chain,
    format_sort_for,
    is_audio_preset,
    pin_original_audio,
)

logger = logging.getLogger(__name__)


def _as_info(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _purge_members_only_yt_id(yt_id: str) -> None:
    try:
        from .channel_catalog.skips import purge_members_only_by_yt_id

        purge_members_only_by_yt_id(yt_id)
    except Exception:
        logger.debug("members-only catalog purge failed", exc_info=True)


def _purge_members_only_url(url: str) -> None:
    from .url_clean import youtube_video_id

    yt_id = youtube_video_id(url)
    if yt_id:
        _purge_members_only_yt_id(yt_id)


def _duration_seconds(info: dict[str, Any]) -> float | None:
    raw = info.get("duration")
    if raw is None:
        return None
    try:
        duration = float(raw)
    except TypeError, ValueError:
        return None
    return duration if duration > 0 else None


def _bitrate_bytes(fmt: dict[str, Any], duration: float | None) -> int | None:
    tbr = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr")
    dur = duration if duration is not None else fmt.get("duration")
    if tbr is None or dur is None:
        return None
    try:
        n = int(float(tbr) * 1000 / 8 * float(dur))
    except TypeError, ValueError:
        return None
    return n if n > 0 else None


def _format_byte_size(fmt: dict[str, Any], duration: float | None = None) -> int | None:
    exact = fmt.get("filesize")
    if exact:
        try:
            n = int(exact)
        except TypeError, ValueError:
            n = 0
        if n > 0:
            return n
    approx = fmt.get("filesize_approx")
    approx_n: int | None = None
    if approx:
        try:
            parsed = int(approx)
        except TypeError, ValueError:
            parsed = 0
        if parsed > 0:
            approx_n = parsed
    from_tbr = _bitrate_bytes(fmt, duration)
    # Merged DASH dicts often keep only the audio filesize_approx when the
    # video leg has no Content-Length; prefer bitrate when it is far larger.
    if approx_n and from_tbr and approx_n < from_tbr * 0.25:
        is_video = fmt.get("vcodec") not in (None, "none")
        if is_video or fmt.get("requested_formats"):
            return from_tbr
    return approx_n or from_tbr


def _format_parts_bytes(fmt: dict[str, Any], duration: float | None) -> int | None:
    parts = fmt.get("requested_formats")
    if not isinstance(parts, list) or not parts:
        return _format_byte_size(fmt, duration)
    total = 0
    saw_video = False
    video_missing = False
    for part in parts:
        if not isinstance(part, dict):
            continue
        is_video = part.get("vcodec") not in (None, "none")
        if is_video:
            saw_video = True
        size = _format_byte_size(part, duration)
        if size is None:
            if is_video:
                video_missing = True
                continue
            return None
        total += size
    if saw_video and video_missing:
        return None
    return total if total else None


def _format_selector_context(formats: list[Any]) -> dict[str, Any]:
    return {
        "formats": formats,
        "has_merged_format": any(
            "none" not in (f.get("vcodec"), f.get("acodec"))
            for f in formats
            if isinstance(f, dict)
        ),
        "incomplete_formats": (
            all(f.get("vcodec") == "none" for f in formats if isinstance(f, dict))
            or all(f.get("acodec") == "none" for f in formats if isinstance(f, dict))
        ),
    }


def _estimate_preset_bytes(
    ydl: Any, info: dict[str, Any], format_spec: str
) -> int | None:
    formats = info.get("formats") or []
    if not formats:
        return None
    duration = _duration_seconds(info)
    try:
        selector = ydl.build_format_selector(format_spec)
        selected = list(selector(_format_selector_context(formats)))
    except Exception:
        logger.debug("yt-dlp format selection failed", exc_info=True)
        return None
    if not selected:
        return None
    total = 0
    for fmt in selected:
        if not isinstance(fmt, dict):
            continue
        size = _format_parts_bytes(fmt, duration)
        if size is None:
            return None
        total += size
    return total if total else None


def _estimate_preset_sizes(info: dict[str, Any], presets: list[str]) -> dict[str, int]:
    import yt_dlp

    sizes: dict[str, int] = {}
    formats = info.get("formats") or []
    if not formats:
        return sizes
    codec = default_download_video_codec()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "format_sort": format_sort_for("best", codec),
    }
    work = {**info, "formats": list(formats)}
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            ydl.sort_formats(work)
        except Exception:
            logger.debug(
                "yt-dlp could not sort formats for size estimates",
                exc_info=True,
            )
        for preset in presets:
            size: int | None = None
            for format_spec in format_chain(preset, codec):
                try:
                    # The track a download pins: a dub may be smaller or larger.
                    pinned = pin_original_audio(format_spec, preset, info)
                    size = _estimate_preset_bytes(ydl, work, pinned)
                except Exception:
                    logger.debug(
                        "size estimate failed for format %s", format_spec, exc_info=True
                    )
                    size = None
                if size:
                    break
            if size and codec == "sidecar" and not is_audio_preset(preset):
                try:
                    extra = _estimate_preset_bytes(
                        ydl, work, compat_format_spec(PRESET_MAX_HEIGHT.get(preset))
                    )
                except Exception:
                    logger.debug(
                        "extra size estimate failed for preset %s",
                        preset,
                        exc_info=True,
                    )
                    extra = None
                # Full-res copies of >1080p tiers are encoded here at roughly
                # the AV1 size × 2 (H.264 needs ~2× the bits at 1440p/4K).
                cap_h = PRESET_MAX_HEIGHT.get(preset)
                if compat_copy_cap() > 1080 and (cap_h is None or cap_h > 1080):
                    extra = size * 2
                if extra:
                    size += extra
            if size:
                sizes[preset] = size
    return sizes


def estimate_download_bytes(info: dict[str, Any], preset: str) -> int | None:
    """Expected size of downloading ``info`` at ``preset``, when the formats say."""
    try:
        return _estimate_preset_sizes(info, [preset]).get(preset)
    except Exception:
        logger.debug("download size estimate failed", exc_info=True)
        return None


def _playlist_videos(info: dict[str, Any]) -> list[dict[str, Any]]:
    """The videos of a flat playlist listing, without Shorts.

    A bare channel link lists one nested playlist per tab (Videos, Live, Shorts),
    so those are opened up. An entry that is itself a playlist or channel link
    (a channel's Playlists tab) is left out: it is not one video (#277).
    """
    videos: list[dict[str, Any]] = []
    for entry in info.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("entries") is not None:
            videos.extend(_playlist_videos(entry))
        elif not is_youtube_short_entry(entry) and not is_playlist_only_url(
            str(entry.get("url") or entry.get("webpage_url") or "")
        ):
            videos.append(entry)
    return videos


def extract_preview(
    url: str, *, priority: int = EXTRACT_PRIORITY_INTERACTIVE
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "logger": QuietYtdlpLogger(),
        "extractor_args": youtube_extractor_args(),
    }
    collection = is_playlist_only_url(url)
    if collection:
        # Only its name for now: the videos can take minutes (PlaylistListings).
        opts["playlist_items"] = "0"
    try:
        info = _as_info(
            extract_info_gated(
                url,
                opts,
                cache_key=url,
                priority=priority,
            )
        )
    except Exception as exc:
        if is_members_only_error(exc):
            _purge_members_only_url(url)
            raise MembersOnlyError("Members-only video — skipped") from exc
        raise
    if is_members_only_entry(info) and not extract_has_media(info):
        yt_id = info.get("id")
        if yt_id:
            _purge_members_only_yt_id(str(yt_id))
        else:
            _purge_members_only_url(url)
        raise MembersOnlyError("Members-only video — skipped")

    if info.get("_type") == "playlist" or info.get("entries") is not None:
        return {
            "is_playlist": True,
            "title": info.get("title"),
            "channel": info.get("uploader") or info.get("channel"),
            "channel_url": info.get("uploader_url") or info.get("channel_url"),
            "thumbnail_url": _best_thumbnail_url(info),
            "entry_count": None if collection else len(_playlist_videos(info)),
            "available_presets": [],
            "preset_sizes": {},
        }

    available = _available_presets(info)
    view_count = info.get("view_count")
    if view_count is not None:
        try:
            view_count = int(view_count)
        except TypeError, ValueError:
            view_count = None
    from .feed_meta_cache import published_meta_from_entry

    meta = published_meta_from_entry(info)
    return {
        "is_playlist": False,
        "id": info.get("id"),
        "title": info.get("title"),
        "channel": info.get("uploader") or info.get("channel"),
        "channel_url": info.get("uploader_url") or info.get("channel_url"),
        "thumbnail_url": _best_thumbnail_url(info),
        "entry_count": None,
        "view_count": view_count,
        "published_at": meta.iso,
        "published_label": meta.label,
        "available_presets": available,
        "preset_sizes": _estimate_preset_sizes(info, available),
        "duration": info.get("duration"),
        "live_status": entry_live_status(info),
        "url": info.get("webpage_url") or info.get("url") or url,
    }


class _EndableLogger(QuietYtdlpLogger):
    """Ends a listing between two pages (yt-dlp reports each one) if not wanted."""

    def __init__(self, wanted: Callable[[], bool]) -> None:
        super().__init__()
        self._wanted = wanted

    def debug(self, msg: str) -> None:
        from yt_dlp.utils import DownloadCancelled

        if not self._wanted():
            raise DownloadCancelled("Nobody waits for this list any more")
        super().debug(msg)


def extract_playlist_entries(
    url: str, *, wanted: Callable[[], bool] = lambda: True
) -> dict[str, Any]:
    """Fast flat extraction of playlist metadata and entry list."""
    import yt_dlp

    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "logger": _EndableLogger(wanted),
        "extractor_args": youtube_extractor_args(),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = _as_info(ydl.extract_info(url, download=False))

    from .feed_meta_cache import published_meta_from_entry

    # A channel's list does not repeat its name on every video.
    owner = info.get("uploader") or info.get("channel")
    of_channel = is_playlist_only_url(url) and "list" not in parse_qs(
        urlparse(url).query
    )
    entries: list[dict[str, Any]] = []
    for entry in _playlist_videos(info):
        if is_members_only_entry(entry) and not cookie_configured():
            continue
        entry_url = entry.get("url") or entry.get("webpage_url")
        vid = entry.get("id")
        if entry_url and not str(entry_url).startswith("http"):
            entry_url = None
        if not entry_url and vid:
            entry_url = f"https://www.youtube.com/watch?v={vid}"
        if not entry_url:
            continue
        view_count = entry.get("view_count")
        if view_count is not None:
            try:
                view_count = int(view_count)
            except TypeError, ValueError:
                view_count = None
        entries.append(
            {
                "id": vid,
                "url": entry_url,
                "title": entry.get("title"),
                "channel": entry.get("uploader")
                or entry.get("channel")
                or (owner if of_channel else None),
                "duration": entry.get("duration"),
                "thumbnail_url": _entry_thumbnail_url(entry, vid),
                "view_count": view_count,
                "published_at": published_meta_from_entry(entry).iso,
            }
        )

    return {
        "title": info.get("title") or "Imported playlist",
        "channel": info.get("uploader") or info.get("channel"),
        "entries": entries,
    }


_FEED_CACHE_TTL_SEC = 300
_feed_cache: dict[tuple[str, int, int, int], tuple[float, dict[str, Any]]] = {}
_feed_cache_lock = threading.Lock()


_YOUTUBE_ID_RE = re.compile(r"^[\w-]{11}$")
_YTIMG_ID_RE = re.compile(r"ytimg\.com/vi(?:_webp)?/([\w-]{11})/", re.I)
_LIST_THUMB_TARGET_W = 320
_WIDESCREEN = 16 / 9


def _abs_thumb_url(url: str) -> str:
    s = url.strip()
    if s.startswith("//"):
        return f"https:{s}"
    return s


def _youtube_thumb_id(
    info: dict[str, Any], vid: str | None = None, extra_url: str | None = None
) -> str | None:
    for candidate in (vid, info.get("id"), extra_url, info.get("thumbnail")):
        if not isinstance(candidate, str) or not candidate:
            continue
        raw = candidate.strip()
        if _YOUTUBE_ID_RE.match(raw):
            return raw
        found = _YTIMG_ID_RE.search(raw)
        if found:
            return found.group(1)
    return None


def _iter_sized_thumbs(info: dict[str, Any]):
    thumbs = info.get("thumbnails")
    if not isinstance(thumbs, list):
        return
    for item in thumbs:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not url:
            continue
        ident = str(item.get("id") or "").lower()
        url_s = str(url)
        if "storyboard" in ident or "storyboard" in url_s.lower():
            continue
        w = item.get("width") or 0
        h = item.get("height") or 0
        try:
            width = int(w)
            height = int(h)
        except TypeError, ValueError:
            width, height = 0, 0
        yield width, height, url_s


def _best_thumbnail_url(info: dict[str, Any], vid: str | None = None) -> str | None:
    """Pick the highest-res thumbnail from yt-dlp info, or a YouTube CDN URL."""
    best_url: str | None = None
    best_area = -1
    for width, height, url_s in _iter_sized_thumbs(info):
        area = width * height
        if area >= best_area:
            best_area = area
            best_url = url_s.strip()
    if best_url:
        return _abs_thumb_url(best_url)
    thumb = info.get("thumbnail")
    if thumb:
        s = str(thumb).strip()
        if s.startswith(("//", "http")):
            return _abs_thumb_url(s)
    video_id = _youtube_thumb_id(info, vid)
    if video_id:
        # hqdefault is reliably available; maxresdefault 404s for some videos.
        return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return None


def list_thumbnail_url(info: dict[str, Any], vid: str | None = None) -> str | None:
    """Pick a ~320px-wide 16:9 thumb for list tiles, or YouTube mqdefault."""
    widescreen: list[tuple[int, str]] = []
    any_sized: list[tuple[int, str]] = []
    for width, height, url_s in _iter_sized_thumbs(info):
        dist = abs(width - _LIST_THUMB_TARGET_W) if width else 10_000
        any_sized.append((dist, url_s))
        if width > 0 and height > 0 and abs((width / height) - _WIDESCREEN) <= 0.12:
            widescreen.append((dist, url_s))
    if widescreen:
        widescreen.sort(key=lambda t: t[0])
        return _abs_thumb_url(widescreen[0][1])
    yt_id = _youtube_thumb_id(info, vid)
    if yt_id:
        return f"https://i.ytimg.com/vi/{yt_id}/mqdefault.jpg"
    if any_sized:
        any_sized.sort(key=lambda t: t[0])
        return _abs_thumb_url(any_sized[0][1])
    return _best_thumbnail_url(info, vid)


def _entry_thumbnail_url(entry: dict[str, Any], vid: str | None) -> str | None:
    """Resolve a thumbnail URL from flat extract data or YouTube video id."""
    return _best_thumbnail_url(entry, vid)


_YT_VIDEO_ID_RE = re.compile(r"^[\w-]{11}$")
_SHORTS_TITLE_RE = re.compile(r"#\s*shorts\b", re.I)
# YouTube Shorts launched in 2021; older sub-minute videos are regular uploads.
_SHORTS_ERA_TS = 1609459200  # 2021-01-01 UTC


def is_youtube_playlist_entry(entry: dict[str, Any]) -> bool:
    """True for playlist/tab lockups mixed into channel search results."""
    url = str(entry.get("url") or entry.get("webpage_url") or "").lower()
    if "list=" in url or "/playlist" in url:
        return True
    ie = str(entry.get("ie_key") or "")
    if ie in ("YoutubeTab", "YoutubePlaylist"):
        return True
    vid = entry.get("id")
    return isinstance(vid, str) and not _YT_VIDEO_ID_RE.fullmatch(vid)


def is_youtube_short_url(url: str) -> bool:
    """True when the URL path is a YouTube Shorts link."""
    return "/shorts/" in str(url or "").lower()


def _short_era_timestamp(entry: dict[str, Any]) -> float | None:
    ts = entry.get("timestamp") or entry.get("release_timestamp")
    try:
        if ts is not None:
            return float(ts)
    except TypeError, ValueError:
        pass
    published = entry.get("published_at")
    if not isinstance(published, str) or len(published) < 10:
        return None
    try:
        raw = published.replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp()
    except ValueError:
        return None


def is_youtube_short_entry(entry: dict[str, Any]) -> bool:
    """True for Shorts (watch or /shorts/ URLs) in search, catalog, and downloads.

    A link to another site never is one, however short the video. Flat entries
    may carry a bare video id instead of a link; those come from YouTube.
    """
    url = str(entry.get("url") or entry.get("webpage_url") or "")
    if "://" in url and not is_youtube_url(url):
        return False
    if is_youtube_short_url(url):
        return True
    title = str(entry.get("title") or "")
    if _SHORTS_TITLE_RE.search(title):
        return True
    duration = entry.get("duration")
    try:
        dur = float(duration) if duration is not None else None
    except TypeError, ValueError:
        dur = None
    if dur is None or dur <= 0 or dur > 60:
        return False
    ts_n = _short_era_timestamp(entry)
    return ts_n is None or ts_n >= _SHORTS_ERA_TS


def is_library_short(video: Any) -> bool:
    """True for a downloaded Short, which stays out of Recommended and channel pages.

    ``video`` is a ``Video`` or a row with its columns. ``youtube_id`` can come from
    the file name, where another site's id may look like one (Instagram's do), so
    the source link counts too. A clip cut in Horde has neither.
    """
    if not video.youtube_id:
        return False
    published = video.published_at
    return is_youtube_short_entry(
        {
            "url": video.source_url,
            "title": video.title,
            "duration": video.duration_sec,
            "published_at": published.isoformat() if published else None,
        }
    )


def entry_live_status(entry: dict[str, Any]) -> str | None:
    """Normalize yt-dlp live_status / is_live / was_live flags."""
    raw = entry.get("live_status")
    if isinstance(raw, str) and raw.strip():
        return raw.strip().lower()
    if entry.get("is_live") is True:
        return "is_live"
    if entry.get("was_live") is True:
        return "was_live"
    return None


def _count_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except TypeError, ValueError:
        return None


def _map_flat_video_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a flat yt-dlp playlist entry into catalog/feed fields."""
    if not isinstance(entry, dict):
        return None
    if is_youtube_playlist_entry(entry):
        return None
    if is_members_only_entry(entry) and not cookie_configured():
        return None
    if is_youtube_short_entry(entry):
        return None
    entry_url = entry.get("url") or entry.get("webpage_url")
    vid = entry.get("id")
    if entry_url and not str(entry_url).startswith("http"):
        entry_url = None
    if not entry_url and vid:
        entry_url = f"https://www.youtube.com/watch?v={vid}"
    if not entry_url:
        return None
    if is_youtube_short_url(str(entry_url)):
        return None
    view_count = entry.get("view_count")
    if view_count is not None:
        try:
            view_count = int(view_count)
        except TypeError, ValueError:
            view_count = None
    from .feed_meta_cache import published_meta_from_entry

    meta = published_meta_from_entry(entry)
    channel = entry.get("uploader") or entry.get("channel")
    channel_url = entry.get("uploader_url") or entry.get("channel_url")
    if channel_url:
        channel_url = str(channel_url).split("/videos")[0].rstrip("/")
        if not str(channel_url).startswith("http"):
            channel_url = None
    return {
        "id": vid,
        "url": entry_url,
        "title": entry.get("title"),
        "duration": entry.get("duration"),
        "thumbnail_url": _entry_thumbnail_url(entry, vid),
        "view_count": view_count,
        "published_at": meta.iso,
        "published_label": meta.label,
        "availability": entry.get("availability"),
        "channel": str(channel) if channel else None,
        "channel_url": str(channel_url) if channel_url else None,
        "live_status": entry_live_status(entry),
        # "1,234 watching" on a broadcast live now.
        "concurrent_view_count": _count_or_none(entry.get("concurrent_view_count")),
    }


def _playlist_count(info: dict[str, Any]) -> int | None:
    raw = info.get("playlist_count") or info.get("n_entries")
    if raw is None:
        return None
    try:
        n = int(raw)
    except TypeError, ValueError:
        return None
    return n if n > 0 else None


def _channel_videos_url(channel_url: str, tab: str = "videos") -> str:
    url = channel_url.strip().rstrip("/")
    if url.endswith(f"/{tab}"):
        return url
    for suffix in (
        "/videos",
        "/shorts",
        "/streams",
        "/playlists",
        "/featured",
        "/about",
        "/search",
    ):
        if url.endswith(suffix):
            return url[: -len(suffix)] + f"/{tab}"
    return f"{url}/{tab}"


def is_youtube_url(url: str) -> bool:
    from urllib.parse import urlparse

    raw = (url or "").strip()
    if not raw:
        return False
    try:
        host = urlparse(raw if "://" in raw else f"https://{raw}").hostname or ""
    except ValueError:
        return False
    return host in ("youtube.com", "youtu.be") or host.endswith(".youtube.com")


def channel_search_url(channel_url: str, query: str) -> str:
    """YouTube in-channel search tab: /@handle/search?query=…"""
    import urllib.parse

    base = _channel_videos_url(channel_url)
    if base.endswith("/videos"):
        base = base[: -len("/videos")]
    q = urllib.parse.quote((query or "").strip())
    return f"{base}/search?query={q}"


def fetch_channel_feed(
    channel_url: str, offset: int = 0, limit: int = 30, *, tab: str = "videos"
) -> dict[str, Any]:
    """Fetch a page of a YouTube channel tab (``videos`` or ``streams``)."""
    import yt_dlp

    offset = max(0, offset)
    limit = max(1, min(limit, 100))
    feed_url = _channel_videos_url(channel_url, tab)
    cache_key = (feed_url, offset, limit, 3)
    now = time.time()
    with _feed_cache_lock:
        cached = _feed_cache.get(cache_key)
        if cached and now - cached[0] < _FEED_CACHE_TTL_SEC:
            return cached[1]

    ytdlp_logger = QuietYtdlpLogger()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "ignoreerrors": True,
        "playliststart": offset + 1,
        "playlistend": offset + limit,
        "logger": ytdlp_logger,
        "extractor_args": youtube_extractor_args(),
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = _as_info(ydl.extract_info(feed_url, download=False))
    except Exception as exc:
        kind, message = classify_ytdlp_error(exc, url=channel_url)
        record_extract_failure(kind, message, url=channel_url)
        raise

    raw_entries = list(info.get("entries") or [])
    if not raw_entries:
        _raise_if_refused(ytdlp_logger, channel_url)
    entries: list[dict[str, Any]] = []
    for entry in raw_entries:
        mapped = _map_flat_video_entry(entry)
        if mapped is None:
            continue
        entries.append(mapped)

    fetched = len(raw_entries)
    result = {
        "channel": info.get("uploader") or info.get("channel"),
        "channel_url": info.get("uploader_url")
        or info.get("channel_url")
        or channel_url,
        "entries": entries,
        "has_more": fetched == limit,
        "fetched": fetched,
        "playlist_count": _playlist_count(info),
    }
    with _feed_cache_lock:
        _feed_cache[cache_key] = (now, result)
    return result


def _raise_if_refused(ytdlp_logger: QuietYtdlpLogger, channel_url: str) -> None:
    """``ignoreerrors`` logs a refused read instead of raising it. A rate limit, bot
    check or lost connection reaches the caller rather than passing for an empty tab;
    anything else (a channel without a Live tab) stays one."""
    if not ytdlp_logger.last_error:
        return
    kind, message = classify_ytdlp_error(ytdlp_logger.last_error, url=channel_url)
    if kind in (
        ERROR_KIND_RATE_LIMIT,
        ERROR_KIND_BOT,
        ERROR_KIND_POT,
        ERROR_KIND_NETWORK,
    ):
        record_extract_failure(kind, message, url=channel_url)
        raise RuntimeError(ytdlp_logger.last_error)


@contextmanager
def open_channel_listing(
    channel_url: str, *, tab: str = "videos"
) -> Iterator[dict[str, Any]]:
    """One lazy listing of a channel tab, read front to back.

    ``fetch_channel_feed`` with an offset makes yt-dlp walk every earlier page
    again (YouTube only pages forward), so paging a 1000-video channel that way
    costs about ten times the requests. This reads each page once.

    Yields ``{channel, channel_url, playlist_count, entries}``. ``entries`` gives
    one item per listed video: its feed fields, or None for one the feed skips
    (shorts, playlists, members-only). Reading it may raise when a page fails.
    """
    import yt_dlp

    ytdlp_logger = QuietYtdlpLogger()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "ignoreerrors": True,
        "logger": ytdlp_logger,
        "extractor_args": youtube_extractor_args(),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            info = _as_info(
                ydl.extract_info(
                    _channel_videos_url(channel_url, tab), download=False, process=False
                )
            )
            if info.get("_type") in ("url", "url_transparent") and info.get("url"):
                info = _as_info(
                    ydl.extract_info(str(info["url"]), download=False, process=False)
                )
        except Exception as exc:
            kind, message = classify_ytdlp_error(exc, url=channel_url)
            record_extract_failure(kind, message, url=channel_url)
            raise
        if not info:
            _raise_if_refused(ytdlp_logger, channel_url)
        yield {
            "channel": info.get("uploader") or info.get("channel"),
            "channel_url": info.get("uploader_url")
            or info.get("channel_url")
            or channel_url,
            "playlist_count": _playlist_count(info),
            "entries": (
                _map_flat_video_entry(entry) for entry in info.get("entries") or []
            ),
        }


def estimate_playlist_sizes(
    urls: list[str], max_entries: int = 100
) -> dict[str, dict[str, int]]:
    """Best-effort per-URL preset size estimates (may be partial)."""
    sizes: dict[str, dict[str, int]] = {}
    for url in urls[:max_entries]:
        try:
            preview = extract_preview(url)
            if preview.get("preset_sizes"):
                sizes[url] = preview["preset_sizes"]
        except Exception:
            logger.debug("preset size estimate failed for %s", url, exc_info=True)
            continue
    return sizes


def search_youtube_channel_videos(
    channel_url: str, query: str, *, limit: int = 20
) -> list[dict[str, Any]]:
    """Flat extract of a channel's YouTube search tab (titles, thumbs, dates)."""
    q = (query or "").strip()
    if len(q) < 2 or not is_youtube_url(channel_url):
        return []
    limit = max(1, min(int(limit or 20), 40))
    search_url = channel_search_url(channel_url, q)
    # Over-fetch: channel search interleaves Shorts and playlists with videos.
    fetch_n = min(80, max(limit * 4, 40))
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "playlistend": fetch_n,
        "logger": QuietYtdlpLogger(),
        "extractor_args": youtube_extractor_args(),
    }
    try:
        info = _as_info(
            extract_info_gated(
                search_url,
                opts,
                cache_key=f"channel-search:v2:{search_url}:{fetch_n}",
                cookie_retry=False,
                priority=EXTRACT_PRIORITY_BACKGROUND,
            )
        )
    except Exception:
        logger.debug("channel youtube search failed for %s", search_url, exc_info=True)
        return []

    channel_name = info.get("uploader") or info.get("channel")
    playlist_channel_url = info.get("uploader_url") or info.get("channel_url")
    if playlist_channel_url:
        playlist_channel_url = str(playlist_channel_url).split("/videos")[0].rstrip("/")
    entries: list[dict[str, Any]] = []
    for raw in info.get("entries") or []:
        if not isinstance(raw, dict) or is_youtube_short_entry(raw):
            continue
        mapped = _map_flat_video_entry(raw)
        if mapped is None:
            continue
        mapped["channel"] = mapped.get("channel") or channel_name
        if not mapped.get("channel_url") and playlist_channel_url:
            mapped["channel_url"] = playlist_channel_url
        mapped["match_reason"] = {"source": "youtube", "snippet": None}
        entries.append(mapped)
        if len(entries) >= limit:
            break
    return entries


_YT_SEARCH_FETCH_MAX = 200
_YT_SEARCH_FETCH_STEPS = (80, 160, 200)
_YT_SEARCH_PAGE_MAX = 40


def youtube_search_fetch_n(*, offset: int = 0, limit: int = 20) -> int:
    """ytsearch size so ``offset + limit`` can be sliced from one extract."""
    end = max(0, int(offset or 0)) + max(1, min(int(limit or 20), _YT_SEARCH_PAGE_MAX))
    for n in _YT_SEARCH_FETCH_STEPS:
        if end <= n:
            return n
    return _YT_SEARCH_FETCH_MAX


def youtube_video_search_url(query: str, *, fetch_n: int = 40) -> str:
    """yt-dlp site-wide video search (spaces are significant; do not URL-encode)."""
    q = (query or "").strip()
    n = max(1, min(int(fetch_n or 40), _YT_SEARCH_FETCH_MAX))
    return f"ytsearch{n}:{q}"


def search_youtube_videos(
    query: str, *, limit: int = 20, offset: int = 0
) -> dict[str, Any]:
    """Flat extract of YouTube's site-wide video search (one page)."""
    q = (query or "").strip()
    if len(q) < 2:
        return {"entries": [], "has_more": False}
    limit = max(1, min(int(limit or 20), _YT_SEARCH_PAGE_MAX))
    offset = max(0, min(int(offset or 0), _YT_SEARCH_FETCH_MAX))
    fetch_n = youtube_search_fetch_n(offset=offset, limit=limit)
    search_url = youtube_video_search_url(q, fetch_n=fetch_n)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "playlistend": fetch_n,
        "logger": QuietYtdlpLogger(),
        "extractor_args": youtube_extractor_args(),
    }
    try:
        info = _as_info(
            extract_info_gated(
                search_url,
                opts,
                cache_key=f"yt-video-search:v2:{q}:{fetch_n}",
                cookie_retry=False,
                priority=EXTRACT_PRIORITY_BACKGROUND,
            )
        )
    except Exception:
        logger.warning("youtube video search failed for %s", search_url, exc_info=True)
        return {"entries": [], "has_more": False}

    mapped: list[dict[str, Any]] = []
    raw_n = 0
    for raw in info.get("entries") or []:
        if not isinstance(raw, dict):
            continue
        raw_n += 1
        if is_youtube_short_entry(raw):
            continue
        item = _map_flat_video_entry(raw)
        if item is None:
            continue
        item["match_reason"] = {"source": "youtube", "snippet": None}
        mapped.append(item)

    page = mapped[offset : offset + limit]
    has_more = len(mapped) > offset + limit
    if (
        not has_more
        and len(page) == limit
        and fetch_n < _YT_SEARCH_FETCH_MAX
        and raw_n >= fetch_n
    ):
        has_more = True
    return {"entries": page, "has_more": has_more}


#: YouTube's "upload date: this year" search filter, encoded the way the
#: results URL carries it (yt-dlp passes ``sp`` through as the search params).
_SEARCH_THIS_YEAR = "EgIIBQ%253D%253D"


def _discovery_entry(raw: dict[str, Any]) -> dict[str, Any] | None:
    mapped = _map_flat_video_entry(raw)
    if mapped is None or not mapped.get("id"):
        return None
    if mapped.get("live_status") in ("is_live", "is_upcoming"):
        return None
    description = raw.get("description")
    mapped["description"] = str(description)[:1000] if description else None
    if not mapped.get("channel_url") and raw.get("channel_url"):
        mapped["channel_url"] = str(raw["channel_url"])
    return mapped


def search_youtube_for_discovery(
    query: str, *, this_year: bool, limit: int = 20
) -> list[dict[str, Any]]:
    """One page of YouTube's video search for Recommended (no Shorts, no live).

    Raises on failure: the gatherer backs off on a bot check or rate limit, so
    errors must reach it. ``limit`` stays within the first results page, so this
    is a single request.
    """
    import urllib.parse

    q = (query or "").strip()
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
    if this_year:
        url += "&sp=" + _SEARCH_THIS_YEAR
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "playlistend": limit,
        "logger": QuietYtdlpLogger(),
        "extractor_args": youtube_extractor_args(),
    }
    info = _as_info(
        extract_info_gated(
            url,
            opts,
            cache_key=f"discovery-search:v1:{url}:{limit}",
            cookie_retry=False,
            priority=EXTRACT_PRIORITY_BACKGROUND,
        )
    )
    out: list[dict[str, Any]] = []
    for raw in info.get("entries") or []:
        if isinstance(raw, dict) and (entry := _discovery_entry(raw)):
            out.append(entry)
    return out


def _avatar_channel(lockup: dict[str, Any]) -> dict[str, str]:
    """The channel of an up next card, where YouTube has it since December 2026:
    its name is plain text under the title, and only the avatar links to it.
    yt-dlp reads a name with a link, so it finds neither. Empty without the
    link: then nothing says that the text is a channel's name."""
    from yt_dlp.utils import traverse_obj

    card = traverse_obj(lockup, ("metadata", "lockupMetadataViewModel", {dict}))
    name = traverse_obj(
        card,
        ("metadata", "contentMetadataViewModel", "metadataRows", 0)
        + ("metadataParts", 0, "text", "content", {str}),
    )
    link = traverse_obj(
        card,
        ("image", "decoratedAvatarViewModel", "rendererContext", "commandContext")
        + ("onTap", "innertubeCommand", "browseEndpoint", {dict}),
    )
    if not name or not link:
        return {}
    path = str(link.get("canonicalBaseUrl") or f"/channel/{link.get('browseId')}")
    if not path.startswith(("/@", "/channel/UC", "/c/", "/user/")):
        return {}
    return {"channel": name, "channel_url": f"https://www.youtube.com{path}"}


def parse_up_next(ie: Any, response: dict[str, Any]) -> list[dict[str, Any]]:
    """The videos in a ``/youtubei/v1/next`` response's up next column.

    ``ie`` is a yt-dlp ``YoutubeTabIE``: its renderer parsers read both the
    current ``lockupViewModel`` cards and the older ``compactVideoRenderer`` ones,
    and follow YouTube's changes with each yt-dlp release.
    """
    results = (
        ((response.get("contents") or {}).get("twoColumnWatchNextResults") or {})
        .get("secondaryResults", {})
        .get("secondaryResults", {})
        .get("results")
    ) or []
    items: list[Any] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        section = item.get("itemSectionRenderer")
        if isinstance(section, dict):
            items.extend(section.get("contents") or [])
        else:
            items.append(item)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        raw: dict[str, Any] | None = None
        try:
            if isinstance(item.get("lockupViewModel"), dict):
                raw = ie._extract_lockup_view_model(item["lockupViewModel"])
                if raw and not raw.get("channel"):
                    raw = {**raw, **_avatar_channel(item["lockupViewModel"])}
            elif isinstance(item.get("compactVideoRenderer"), dict):
                raw = ie._extract_video(item["compactVideoRenderer"])
        except Exception:
            logger.debug("skipped an up next card yt-dlp could not read", exc_info=True)
            continue
        if not raw or str(raw.get("ie_key") or "") != "Youtube":
            continue
        entry = _discovery_entry(raw)
        if entry is None or entry["id"] in seen:
            continue
        seen.add(entry["id"])
        out.append(entry)
    return out


def youtube_up_next(yt_id: str) -> list[dict[str, Any]]:
    """The up next list YouTube shows beside a video (one ``next`` request).

    yt-dlp does not extract it, so this calls YouTube's ``next`` endpoint through
    yt-dlp's own client (headers, context and retries) under the extract gate.
    Raises on failure, like ``search_youtube_for_discovery``.
    """
    import yt_dlp
    from yt_dlp.extractor.youtube import YoutubeTabIE

    url = f"https://www.youtube.com/watch?v={yt_id}"

    def fetch() -> list[dict[str, Any]]:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "logger": QuietYtdlpLogger(),
            "extractor_args": youtube_extractor_args(),
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            ie = ydl.get_info_extractor(YoutubeTabIE.ie_key())
            ie.initialize()
            response = ie._extract_response(
                item_id=yt_id,
                query={"videoId": yt_id},
                ep="next",
                check_get_keys="contents",
            )
            return parse_up_next(ie, response if isinstance(response, dict) else {})

    return call_gated(fetch, url=url)


def search_youtube_channels(query: str, *, limit: int = 8) -> list[dict[str, Any]]:
    """Search YouTube for channels matching query (yt-dlp flat extract)."""
    import urllib.parse

    import yt_dlp

    q = (query or "").strip()
    if not q:
        return []
    limit = max(1, min(limit, 20))
    # sp=EgIQAg%253D%253D filters YouTube results to Channels.
    search_url = (
        "https://www.youtube.com/results?search_query="
        + urllib.parse.quote(q)
        + "&sp=EgIQAg%253D%253D"
    )
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "playlistend": limit,
        "extractor_args": youtube_extractor_args(),
    }
    results: list[dict[str, Any]] = []
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = _as_info(ydl.extract_info(search_url, download=False))
    except Exception:
        logger.warning("YouTube search failed", exc_info=True)
        return []

    for entry in info.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        url = entry.get("url") or entry.get("webpage_url") or entry.get("channel_url")
        if not url:
            channel_id = entry.get("channel_id") or entry.get("id")
            if channel_id and str(channel_id).startswith("UC"):
                url = f"https://www.youtube.com/channel/{channel_id}"
        if not url or not str(url).startswith("http"):
            continue
        name = (
            entry.get("channel")
            or entry.get("uploader")
            or entry.get("title")
            or entry.get("id")
        )
        if not name:
            continue
        results.append(
            {
                "name": str(name),
                "url": str(url).split("/videos")[0].rstrip("/"),
                "thumbnail_url": entry.get("thumbnail")
                or (entry.get("thumbnails") or [{}])[-1].get("url"),
                "subscriber_count": entry.get("channel_follower_count")
                or entry.get("subscriber_count"),
            }
        )
        if len(results) >= limit:
            break
    return results
