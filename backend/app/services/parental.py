"""Parental controls: a member who may watch only some channels.

An administrator gives a member a list of allowed channels (``users.allowed_channels``,
NULL for no restriction; an administrator is never restricted). For a restricted
member everything outside the list is gone, not just hidden:

* lists (library, channels, Recommended, live, related videos, playlists'
  entries, channel pages) leave out other channels' videos;
* a library video of another channel answers 404 on every ``/api/videos/{id}``
  route and its thumbnail; a stream (a YouTube id) only plays, shows comments,
  AI results and related videos when it belongs to an allowed channel: a library
  or indexed-catalog video of one, or one whose metadata was read and named an
  allowed channel (remembered on the context, ``VerifiedStreams``);
* YouTube search answers 403, and the permissions that reach outside the list
  (downloads, imports, subscriptions, AI and Ask indexing, editing, deleting)
  are withheld whatever was granted (``KEPT_PERMISSIONS`` stay); Ask's keyword
  search and channel list show only the allowed channels.

A channel matches by its normalized URL or, for videos without one, its name
(case-insensitive): the library's channels are known by name.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from sqlalchemy import and_, or_
from sqlmodel import Session, col, func, select

from ..models import ChannelCatalog, ChannelCatalogVideo, Video
from . import app_settings

logger = logging.getLogger(__name__)

#: What a restricted member keeps of their granted permissions. Not ``use_ai``:
#: Ask answers from every indexed channel's captions.
KEPT_PERMISSIONS = frozenset({"offline_download"})
#: Most channels one member may be given.
MAX_CHANNELS = 500
#: Streams checked against their metadata, remembered per (user, YouTube id).
VERIFIED_LIMIT = 4096
VERIFIED_TTL_SEC = 6 * 3600
#: In ``app_settings.json``: user id -> the list as it was when its limits were
#: lifted. Not in ``users.allowed_channels``, where any list means limits, to an
#: older Horde too (which leaves this key alone).
LAST_LISTS = "parental_last_channels"


def normalize_channel_url(url: str) -> str | None:
    # Imported here: follows imports the accounts module, which imports this.
    from .follows import normalize_channel_url as normalize

    return normalize(url) or None


class Restricted(Exception):
    """The member may not see this: answered as not found or forbidden."""


@dataclass(frozen=True)
class AllowedChannel:
    url: str | None
    name: str | None


@dataclass(frozen=True)
class AllowList:
    channels: tuple[AllowedChannel, ...]

    # Kept: a list of videos asks for them once a video.
    @cached_property
    def urls(self) -> frozenset[str]:
        return frozenset(
            u for c in self.channels if c.url and (u := normalize_channel_url(c.url))
        )

    @cached_property
    def raw_urls(self) -> frozenset[str]:
        """The URLs as stored, normalized and as YouTube writes them, for SQL
        (which cannot normalize)."""
        return (
            frozenset(c.url for c in self.channels if c.url)
            | self.urls
            | {u.replace("//youtube.com/", "//www.youtube.com/") for u in self.urls}
        )

    @cached_property
    def names(self) -> frozenset[str]:
        """Every allowed channel's name (matched for videos without a URL)."""
        return frozenset(
            c.name.strip().lower() for c in self.channels if c.name and c.name.strip()
        )

    @cached_property
    def names_without_url(self) -> frozenset[str]:
        """Names of allowed channels known only by name (any video matches)."""
        return frozenset(
            c.name.strip().lower()
            for c in self.channels
            if c.name and c.name.strip() and not c.url
        )

    def allows(self, url: str | None, name: str | None) -> bool:
        """Whether YouTube data of the channel ``url`` / ``name`` (a stream, a
        catalog, a feed entry, a channel a request names) may be shown.

        A URL decides when there is one: anyone can name a YouTube channel like
        an allowed one. The name counts only without a URL.
        """
        normalized = normalize_channel_url(url) if url else None
        if normalized:
            return normalized in self.urls
        key = (name or "").strip().lower()
        return bool(key) and key in self.names

    def allows_library(self, url: str | None, name: str | None) -> bool:
        """``allows`` for a library video, which was downloaded, so its channel
        is what it says: a channel allowed by name only also covers its videos
        that have a URL. ``video_clause`` is the same rule in SQL."""
        if self.allows(url, name):
            return True
        key = (name or "").strip().lower()
        return bool(key) and key in self.names_without_url


def parse(raw: str | None) -> AllowList | None:
    """The stored list, or None (unrestricted). Unreadable data restricts to
    nothing: a broken list must not open everything."""
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("unreadable allowed_channels; allowing no channel")
        return AllowList(())
    if not isinstance(data, list):
        return AllowList(())
    out: list[AllowedChannel] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        name = item.get("name")
        url = str(url).strip() if url else None
        name = str(name).strip() if name else None
        if url or name:
            out.append(AllowedChannel(url=url, name=name))
    return AllowList(tuple(out))


def dump(channels: list[AllowedChannel] | None) -> str | None:
    if channels is None:
        return None
    return json.dumps([{"url": c.url, "name": c.name} for c in channels[:MAX_CHANNELS]])


def _edit_last_lists(change: Callable[[dict[str, str]], object]) -> None:
    def updates(current: dict[str, Any]) -> dict[str, Any]:
        lists = dict(current.get(LAST_LISTS) or {})
        change(lists)
        return {LAST_LISTS: lists}

    try:
        app_settings.edit(updates)
    except app_settings.SettingsError, OSError:
        # Only a convenience: the limits themselves are in the database.
        logger.warning("could not update the last allowed channels", exc_info=True)


def remember_last_list(user_id: int, raw: str) -> None:
    """Keep a list (as stored) that is being lifted, to offer it again."""
    _edit_last_lists(lambda lists: lists.update({str(user_id): raw}))


def forget_last_list(user_id: int) -> None:
    """The account is gone."""
    if str(user_id) in (app_settings.load().get(LAST_LISTS) or {}):
        _edit_last_lists(lambda lists: lists.pop(str(user_id), None))


def last_list(user_id: int) -> AllowList | None:
    """The channels chosen when the member's limits were last lifted."""
    return parse((app_settings.load().get(LAST_LISTS) or {}).get(str(user_id)))


def video_clause(allowed: AllowList) -> Any:
    """SQL: the videos of allowed channels (an empty list matches none)."""
    names = sorted(allowed.names)
    bare = sorted(allowed.names_without_url)
    urls = sorted(allowed.raw_urls)
    clauses = []
    if names:
        # By name only for a video without a channel URL (``allows_library``).
        clauses.append(
            and_(
                col(Video.channel_url).is_(None),
                func.lower(col(Video.channel)).in_(names),
            )
        )
    if bare:
        clauses.append(func.lower(col(Video.channel)).in_(bare))
    if urls:
        clauses.append(col(Video.channel_url).in_(urls))
    handles = sorted(u.lower() for u in urls if "/@" in u)
    if handles:
        # A handle is the same in any case, and stored as its channel writes it.
        clauses.append(func.lower(col(Video.channel_url)).in_(handles))
    if not clauses:
        return col(Video.id).is_(None)  # nothing
    return or_(*clauses)


def video_allowed(allowed: AllowList | None, video: Video) -> bool:
    return allowed is None or allowed.allows_library(video.channel_url, video.channel)


def entry_allowed(allowed: AllowList | None, entry: Any) -> bool:
    """A feed entry (``ChannelFeedEntry`` or a dict with ``channel_url`` /
    ``channel``) of an allowed channel."""
    if allowed is None:
        return True
    if isinstance(entry, dict):
        return allowed.allows(entry.get("channel_url"), entry.get("channel"))
    return allowed.allows(
        getattr(entry, "channel_url", None), getattr(entry, "channel", None)
    )


class VerifiedStreams:
    """(user, YouTube id) pairs whose metadata named an allowed channel."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: OrderedDict[tuple[int, str], float] = OrderedDict()

    def add(self, user_id: int, yt_id: str) -> None:
        with self._lock:
            self._seen[(user_id, yt_id)] = time.monotonic()
            self._seen.move_to_end((user_id, yt_id))
            while len(self._seen) > VERIFIED_LIMIT:
                self._seen.popitem(last=False)

    def forget_user(self, user_id: int) -> None:
        """The member's list changed: check their streams again."""
        with self._lock:
            for key in [k for k in self._seen if k[0] == user_id]:
                del self._seen[key]

    def has(self, user_id: int, yt_id: str) -> bool:
        with self._lock:
            at = self._seen.get((user_id, yt_id))
        return at is not None and time.monotonic() - at < VERIFIED_TTL_SEC


def verified_streams() -> VerifiedStreams:
    from ..context import current

    found: VerifiedStreams = current().caches.setdefault(
        "parental_streams", VerifiedStreams()
    )
    return found


def stream_allowed(
    session: Session, allowed: AllowList | None, user_id: int, yt_id: str | None
) -> bool:
    """Whether the stream ``yt_id`` belongs to an allowed channel, as far as
    Horde knows without asking YouTube (library, indexed catalogs, or a
    metadata read that named one)."""
    if allowed is None:
        return True
    if not yt_id:
        return False
    if verified_streams().has(user_id, yt_id):
        return True
    video = session.exec(select(Video).where(Video.youtube_id == yt_id)).first()
    if video is not None and video_allowed(allowed, video):
        return True
    for catalog in session.exec(
        select(ChannelCatalog)
        .join(
            ChannelCatalogVideo,
            col(ChannelCatalogVideo.catalog_id) == col(ChannelCatalog.id),
        )
        .where(ChannelCatalogVideo.yt_id == yt_id)
    ).all():
        if allowed.allows(catalog.channel_url, catalog.channel_name):
            return True
    return False


def check_stream_meta(
    allowed: AllowList | None, user_id: int, yt_id: str | None, meta: dict[str, Any]
) -> None:
    """After reading a stream's metadata: remember it when its channel is
    allowed, else raise ``Restricted``."""
    if allowed is None:
        return
    # YouTube names the channel by both its addresses; either may be the one chosen.
    urls = meta.get("channel_urls") or [meta.get("channel_url")]
    if any(allowed.allows(url, meta.get("channel")) for url in urls):
        if yt_id:
            verified_streams().add(user_id, yt_id)
        return
    raise Restricted(yt_id or "")
