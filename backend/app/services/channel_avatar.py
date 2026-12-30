"""A YouTube channel's profile picture and subscriber count, read from its page.

The page's ``og:image`` is the avatar on YouTube's image host; the browser loads
it from there like video thumbnails. The count is as YouTube shows it, rounded to
three digits. Answers are remembered (a week when found, a few hours when not) so
a channel page does not read YouTube on every visit, nor the Subscriptions page
every channel's after a restart: a small JSON file in ``DATA_DIR`` keeps them.
"""

from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from ..context import current, get_paths
from .live.page import PAGE_HEADERS, www_url
from .url_safety import UnsafeUrlError, UrlFetchError, fetch_bytes

logger = logging.getLogger(__name__)

FOUND_TTL_SEC = 7 * 24 * 3600
MISSING_TTL_SEC = 6 * 3600
#: The header shows it at 44 px; this is enough for a 4x screen.
AVATAR_SIZE_PX = 176
_MAX_PAGE_BYTES = 6 * 1024 * 1024
_OG_IMAGE_RE = re.compile(r'<meta property="og:image" content="([^"]+)"')
_SIZE_RE = re.compile(r"=s\d+(?=-|$)")
#: Only the page's own header has it in this field; the counts of other channels on
#: the page are part of a longer ``label``.
_SUBSCRIBERS_RE = re.compile(
    r'"accessibilityLabel":"([\d.,]+)(?: (thousand|million|billion))? subscribers?\b'
)
_TIMES = {"thousand": 10**3, "million": 10**6, "billion": 10**9}
AVATAR_HOSTS = frozenset({"yt3.googleusercontent.com", "yt3.ggpht.com"})


def parse_avatar(page: str) -> str | None:
    """The avatar URL in a channel page, sized for the header, or None."""
    match = _OG_IMAGE_RE.search(page)
    if not match:
        return None
    url = html.unescape(match.group(1))
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in AVATAR_HOSTS:
        return None
    return _SIZE_RE.sub(f"=s{AVATAR_SIZE_PX}", url, count=1)


def parse_subscribers(page: str) -> int | None:
    """How many subscribe, or None when the channel hides it."""
    match = _SUBSCRIBERS_RE.search(page)
    if not match:
        return None
    try:
        number = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    return round(number * _TIMES.get(match.group(2) or "", 1))


@dataclass(frozen=True)
class ChannelFace:
    """What a channel's page shows of it."""

    avatar: str | None = None
    subscribers: int | None = None


def parse_face(page: str) -> ChannelFace:
    return ChannelFace(parse_avatar(page), parse_subscribers(page))


class FaceCache:
    """channel URL -> (its picture and subscribers, when they were read), kept in
    ``path`` over a restart. Losing the file only costs reading them again."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._entries = self._load()

    def _load(self) -> dict[str, tuple[ChannelFace, float]]:
        try:
            kept = json.loads(self._path.read_text(encoding="utf-8"))
            return {
                str(url): (
                    ChannelFace(
                        None if avatar is None else str(avatar),
                        None if subscribers is None else int(subscribers),
                    ),
                    float(at),
                )
                for url, (avatar, subscribers, at) in kept.items()
            }
        except FileNotFoundError:
            return {}
        except OSError, ValueError, TypeError, AttributeError:
            logger.warning("ignoring an unreadable %s", self._path, exc_info=True)
            return {}

    def get(self, channel_url: str) -> tuple[bool, ChannelFace]:
        """(known, face): ``known`` is False when the channel must be read, and
        ``face`` then the one from before, if there was one."""
        with self._lock:
            entry = self._entries.get(channel_url)
        if entry is None:
            return False, ChannelFace()
        face, at = entry
        ttl = FOUND_TTL_SEC if face.avatar else MISSING_TTL_SEC
        return time.time() - at < ttl, face

    def put(self, channel_url: str, face: ChannelFace) -> None:
        with self._lock:
            self._entries[channel_url] = (face, time.time())
            kept = {
                url: (face.avatar, face.subscribers, at)
                for url, (face, at) in self._entries.items()
            }
            try:
                self._path.write_text(json.dumps(kept), encoding="utf-8")
            except OSError:
                logger.warning("could not write %s", self._path, exc_info=True)


def path() -> Path:
    return get_paths().data / "channel_faces.json"


def cache() -> FaceCache:
    caches = current().caches
    if "channel_avatars" not in caches:
        caches.setdefault("channel_avatars", FaceCache(path()))
    found: FaceCache = caches["channel_avatars"]
    return found


class AvatarUnreadable(Exception):
    """The channel page could not be read (as opposed to having no avatar)."""


def read_channel_page(channel_url: str) -> str:
    """The HTML of a channel's page. Raises AvatarUnreadable when it cannot be read."""
    try:
        result = fetch_bytes(
            www_url(channel_url),
            max_bytes=_MAX_PAGE_BYTES,
            timeout=15.0,
            headers=PAGE_HEADERS,
        )
    except (UrlFetchError, UnsafeUrlError) as exc:
        raise AvatarUnreadable(channel_url) from exc
    return result.body.decode("utf-8", errors="replace")


def read_face(channel_url: str) -> ChannelFace:
    """Read the channel page for its picture and subscribers.

    Raises AvatarUnreadable when the page cannot be read.
    """
    return parse_face(read_channel_page(channel_url))
