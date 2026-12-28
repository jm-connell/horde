"""Normalize incoming URLs before handing them to yt-dlp.

The goal is to drop YouTube tracking parameters (and similar cruft from other
sites) so the stored ``source_url`` is canonical and we don't pass referral or
session identifiers along with the download request.
"""

import re
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

# Query params that are pure tracking / referral noise on any platform.
_TRACKING_PARAMS = {
    "si",
    "feature",
    "pp",
    "ab_channel",
    "gclid",
    "fbclid",
    "spm",
    "from",
}

_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}


def _youtube_video_id(parsed) -> str | None:
    host = parsed.netloc.lower()
    path = parsed.path
    if host == "youtu.be":
        return path.lstrip("/").split("/")[0] or None
    if path == "/watch":
        values = parse_qs(parsed.query).get("v")
        return values[0] if values else None
    for prefix in ("/shorts/", "/embed/", "/live/", "/v/"):
        if path.startswith(prefix):
            return path[len(prefix) :].split("/")[0] or None
    return None


def youtube_video_id(url: str) -> str | None:
    """Extract a YouTube video id from a watch/shorts/embed/youtu.be URL."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.netloc.lower() not in _YOUTUBE_HOSTS:
        return None
    return _youtube_video_id(parsed)


def youtube_thumbnail_url(yt_id: str) -> str:
    """Stable hqdefault thumbnail; no yt-dlp extract required."""
    return f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg"


# First path segments that are YouTube's own pages, not an old custom channel
# name (``youtube.com/SomeChannel``). Mirrored in frontend/src/clipboard.ts.
_YOUTUBE_PAGE_RE = re.compile(
    r"about|account|attribution_link|browse|c|channel|clip|e|embed|explore|feeds?|"
    r"gaming|hashtag|index|live|logout|movies|oembed|oops|playlist|post|premium|"
    r"redirect|results|search|shared|shorts|signin|source|storefront|t|trending|"
    r"upload|user|v|w|watch|watch_popup",
    re.I,
)
_CHANNEL_TAB_RE = re.compile(
    r"about|community|courses|featured|playlists|podcasts|posts|releases|search|"
    r"shorts|store|streams|videos"
)


def _is_channel_page(host: str, path: str) -> bool:
    """True for a YouTube channel page: handle, channel id, or legacy name.

    A tab (``/videos``, ``/shorts``, ...) is still the channel. ``/live`` is not:
    it opens the one video being broadcast.
    """
    segments = [segment for segment in unquote(path).split("/") if segment]
    if not segments:
        return False
    first, rest = segments[0], segments[1:]
    if first.startswith("@"):
        return len(first) > 1 and rest[:1] != ["live"]
    if first in {"channel", "c", "user"}:
        return bool(rest) and rest[1:2] != ["live"]
    if host == "music.youtube.com" or _YOUTUBE_PAGE_RE.fullmatch(first):
        return False
    return not rest or _CHANNEL_TAB_RE.fullmatch(rest[0]) is not None


def is_playlist_only_url(url: str) -> bool:
    """True for a YouTube collection page with no watch video id.

    Playlist pages, channel pages, and any YouTube URL carrying only a
    ``list`` parameter. ``watch?v=…&list=`` is a single video (list is
    stripped on enqueue). A collection in a bulk paste or a single enqueue
    must not become one queue job: the runner would enumerate the whole
    collection and stall on its first gated entry (#277). Collections go
    through the playlist import instead, which enqueues one job per entry.
    """
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.netloc.lower() not in _YOUTUBE_HOSTS:
        return False
    if _youtube_video_id(parsed):
        return False
    path = parsed.path.rstrip("/")
    if path == "/playlist" or path.startswith("/playlist/"):
        return True
    if _is_channel_page(parsed.netloc.lower(), path):
        return True
    return "list" in parse_qs(parsed.query)


def clean_url(url: str, keep_playlist: bool = False) -> str:
    """Return a canonical URL with tracking parameters removed.

    ``keep_playlist`` preserves the ``list`` parameter for YouTube so a full
    playlist can be downloaded; otherwise it is stripped.
    """
    url = url.strip()
    if not url:
        return url

    try:
        parsed = urlparse(url)
    except ValueError:
        return url

    if not parsed.scheme or not parsed.netloc:
        return url

    host = parsed.netloc.lower()

    if host in _YOUTUBE_HOSTS:
        video_id = _youtube_video_id(parsed)
        query = parse_qs(parsed.query)
        playlist = query.get("list", [None])[0]
        if video_id:
            new_query = {"v": video_id}
            if keep_playlist and playlist:
                new_query["list"] = playlist
            return urlunparse(
                ("https", "www.youtube.com", "/watch", "", urlencode(new_query), "")
            )
        if keep_playlist and playlist:
            return urlunparse(
                (
                    "https",
                    "www.youtube.com",
                    "/playlist",
                    "",
                    urlencode({"list": playlist}),
                    "",
                )
            )

    # Generic cleanup: drop known tracking params, keep everything else.
    query = parse_qs(parsed.query)
    cleaned = {
        k: v
        for k, v in query.items()
        if k not in _TRACKING_PARAMS and not k.startswith("utm_")
    }
    encoded_query = urlencode(cleaned, doseq=True)
    return urlunparse(parsed._replace(query=encoded_query))


def is_playlist_url(url: str) -> bool:
    """True if the URL points at a YouTube playlist (contains a ``list`` param)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.netloc.lower() not in _YOUTUBE_HOSTS:
        return False
    return "list" in parse_qs(parsed.query)
