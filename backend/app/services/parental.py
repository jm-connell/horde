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

Per member the administrator also chooses whether strangers' text (YouTube
comments, live chat and its replay) and links to YouTube are hidden
(``Options``). The server withholds the text; the links are left out by the
interface, since playing a stream needs its address.

A channel matches by its normalized URL or, for videos without one, its name
(case-insensitive): the library's channels are known by name.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from functools import cached_property
from typing import Any

from sqlalchemy import and_, or_, update
from sqlmodel import Session, col, func, select

from ..database import rowcount
from ..models import ChannelCatalog, ChannelCatalogVideo, User, Video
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
#: In ``app_settings.json``: user id -> ``Options``. Not in the database, which an
#: older Horde must still open, nor in ``users.allowed_channels``, where it reads
#: anything but a list as "allow nothing".
OPTIONS = "parental_options"


def normalize_channel_url(url: str) -> str | None:
    # Imported here: follows imports the accounts module, which imports this.
    from .follows import normalize_channel_url as normalize

    return normalize(url) or None


def name_key(name: str | None) -> str:
    """How a channel's name is compared; ``""`` matches nothing."""
    return (name or "").strip().lower()


class Restricted(Exception):
    """The member may not see this: answered as not found or forbidden."""


@dataclass(frozen=True)
class AllowedChannel:
    url: str | None
    name: str | None
    #: The channel's other YouTube address (``learn_addresses``).
    also: str | None = None

    @property
    def addresses(self) -> frozenset[str]:
        """Its addresses, normalized."""
        return frozenset(
            u
            for url in (self.url, self.also)
            if url and (u := normalize_channel_url(url))
        )


@dataclass(frozen=True)
class AllowList:
    channels: tuple[AllowedChannel, ...]

    # Kept: a list of videos asks for them once a video.
    @cached_property
    def urls(self) -> frozenset[str]:
        return frozenset(u for c in self.channels for u in c.addresses)

    @cached_property
    def names(self) -> frozenset[str]:
        """Every allowed channel's name (matched for videos without a URL)."""
        return frozenset(k for c in self.channels if (k := name_key(c.name)))

    @cached_property
    def names_without_url(self) -> frozenset[str]:
        """Names of allowed channels known only by name (any video matches)."""
        return frozenset(
            k for c in self.channels if not c.url and (k := name_key(c.name))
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
        return name_key(name) in self.names

    def allows_library(self, url: str | None, name: str | None) -> bool:
        """``allows`` for a library video, which was downloaded, so its channel
        is what it says: a channel allowed by name only also covers its videos
        that have a URL. ``video_clause`` is the same rule in SQL."""
        return self.allows(url, name) or name_key(name) in self.names_without_url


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
        url, name, also = (
            str(value).strip() if (value := item.get(key)) else None
            for key in ("url", "name", "also")
        )
        if url or name:
            out.append(AllowedChannel(url=url, name=name, also=also))
    return AllowList(tuple(out))


def dump(channels: list[AllowedChannel] | None) -> str | None:
    if channels is None:
        return None
    return json.dumps(
        [
            # An older Horde reads only the first two.
            {"url": c.url, "name": c.name, **({"also": c.also} if c.also else {})}
            for c in channels[:MAX_CHANNELS]
        ]
    )


def learn_addresses(session: Session, *urls: str | None) -> bool:
    """YouTube named the channel of a video by both its addresses, ``@handle`` and
    ``/channel/UC…``: keep the other one beside the one an administrator chose.

    A subscription found by search has one, a downloaded video the other, and
    nothing else says they are the same channel. Returns whether a list changed;
    the caller commits.
    """
    found = {u for url in urls if url and (u := normalize_channel_url(url))}
    handles = [u for u in found if u.startswith("https://youtube.com/@")]
    ids = [u for u in found if u.startswith("https://youtube.com/channel/")]
    if len(handles) != 1 or len(ids) != 1:
        return False
    other = {handles[0]: ids[0], ids[0]: handles[0]}

    def now(channel: AllowedChannel) -> AllowedChannel:
        own = normalize_channel_url(channel.url or "")
        if own in other:
            return replace(channel, also=other[own])
        # A handle can go to another channel.
        return replace(channel, also=None) if channel.also in handles else channel

    changed = False
    for user_id, raw in session.exec(
        select(col(User.id), col(User.allowed_channels)).where(
            col(User.allowed_channels).is_not(None)
        )
    ).all():
        allowed = parse(raw)
        if allowed is None:
            continue
        channels = [now(c) for c in allowed.channels]
        if channels == list(allowed.channels):
            continue
        # Only over the list just read: an administrator may be changing it.
        result = session.execute(
            update(User)
            .where(col(User.id) == user_id, col(User.allowed_channels) == raw)
            .values(allowed_channels=dump(channels))
        )
        changed = changed or rowcount(result) > 0
    return changed


def _last_lists(settings: dict[str, Any]) -> dict[str, str]:
    """The kept lists; the file can be edited by hand, and anything else is none."""
    lists = settings.get(LAST_LISTS)
    if not isinstance(lists, dict):
        return {}
    return {user: raw for user, raw in lists.items() if isinstance(raw, str)}


def remember_last_list(user_id: int, raw: str) -> None:
    """Keep a list (as stored) that is being lifted, to offer it again."""
    try:
        app_settings.edit(
            lambda current: {
                LAST_LISTS: {**_last_lists(current), str(user_id): raw},
            }
        )
    except app_settings.SettingsError, OSError:
        # Only a convenience: the limits themselves are in the database.
        logger.warning("could not update the last allowed channels", exc_info=True)


def forget_account(user_id: int) -> None:
    """The account is gone, and with it what the settings file kept for it."""
    key = str(user_id)

    def without(current: dict[str, Any]) -> dict[str, Any]:
        return {
            name: {user: v for user, v in kept.items() if user != key}
            for name in (LAST_LISTS, OPTIONS)
            if isinstance(kept := current.get(name), dict) and key in kept
        }

    try:
        if without(app_settings.load()):
            app_settings.edit(without)
    except app_settings.SettingsError, OSError:
        logger.warning("could not forget a deleted account's limits", exc_info=True)


def last_list(user_id: int) -> AllowList | None:
    """The channels chosen when the member's limits were last lifted."""
    return parse(_last_lists(app_settings.load()).get(str(user_id)))


@dataclass(frozen=True)
class Options:
    """What else is hidden from a limited member; None: never chosen (shown)."""

    hide_comments: bool | None = None
    hide_youtube_links: bool | None = None


#: For a choice that is there but cannot be read: like ``parse``, a damaged file
#: must not show what was hidden.
HIDE_ALL = Options(hide_comments=True, hide_youtube_links=True)


def _options_in(settings: dict[str, Any], user_id: int) -> Options:
    kept = settings.get(OPTIONS, {})
    if not isinstance(kept, dict):
        return HIDE_ALL
    if str(user_id) not in kept:
        return Options()
    entry = kept[str(user_id)]
    if not isinstance(entry, dict):
        return HIDE_ALL

    def choice(name: str) -> bool | None:
        value = entry.get(name, "missing")
        return value if value is None or isinstance(value, bool) else True

    return Options(choice("hide_comments"), choice("hide_youtube_links"))


def options(user_id: int) -> Options:
    """What the administrator chose to hide from this member, in force or not."""
    try:
        settings = app_settings.load()
        if app_settings.is_degraded():
            return HIDE_ALL  # stand-in defaults, which know of no choice
    except app_settings.SettingsError:
        logger.warning("settings unreadable; hiding what may be hidden", exc_info=True)
        return HIDE_ALL
    return _options_in(settings, user_id)


def options_to_keep(session: Session) -> dict[str, Any]:
    """Every account's choice, as settings: a factory reset keeps the accounts
    and their limits, so it must not show what was hidden."""
    ids = session.exec(select(col(User.id))).all()
    return {
        OPTIONS: {str(user_id): asdict(options(user_id)) for user_id in ids if user_id}
    }


def saving_lock() -> threading.Lock:
    """Held while limits and options are saved: they are kept in two places."""
    from ..context import current

    lock: threading.Lock = current().caches.setdefault(
        "parental_saving", threading.Lock()
    )
    return lock


@contextmanager
def saving_options(
    user_id: int, *, hide_comments: bool | None, hide_youtube_links: bool | None
) -> Iterator[None]:
    """Store the choices given (None leaves one as it is), then run the block,
    which commits the limits. One save at a time, and the choices go back to what
    they were when the block fails. Unlike the last list this is a safety setting:
    a failed write raises ``SettingsError`` / ``OSError``."""
    with saving_lock():
        kept = app_settings.load().get(OPTIONS)
        try:
            _save_options(
                user_id,
                hide_comments=hide_comments,
                hide_youtube_links=hide_youtube_links,
            )
            yield
        except BaseException:
            try:
                if app_settings.load().get(OPTIONS) != kept:
                    app_settings.edit(lambda _: {OPTIONS: kept or {}})
                    app_settings.copy_to_backup(OPTIONS)
            except app_settings.SettingsError, OSError:
                logger.exception("could not take back what is hidden from a member")
            raise


def _save_options(
    user_id: int, *, hide_comments: bool | None, hide_youtube_links: bool | None
) -> None:
    given = {
        name: value
        for name, value in (
            ("hide_comments", hide_comments),
            ("hide_youtube_links", hide_youtube_links),
        )
        if value is not None
    }

    def updates(current: dict[str, Any]) -> dict[str, Any]:
        kept = current.get(OPTIONS)
        others = kept if isinstance(kept, dict) else {}
        merged = {**asdict(_options_in(current, user_id)), **given}
        return {OPTIONS: {**others, str(user_id): merged}}

    if not given:
        return
    # A file that cannot be written does not stop a save that changes nothing in
    # it; one that cannot be read is no proof of that.
    now = asdict(_options_in(app_settings.load(), user_id))
    if app_settings.is_degraded() or given.items() - now.items():
        app_settings.edit(updates)
        app_settings.copy_to_backup(OPTIONS)


def video_clause(allowed: AllowList) -> Any:
    """SQL: the videos of allowed channels (an empty list matches none). The rule
    of ``allows_library``, with its own functions (``database.py``)."""
    url = func.channel_key(col(Video.channel_url))
    name = func.name_key(col(Video.channel))
    clauses = [
        url.in_(sorted(allowed.urls)),
        and_(url == "", name.in_(sorted(allowed.names))),
    ]
    if allowed.names_without_url:  # seldom, and asked of every video
        clauses.append(name.in_(sorted(allowed.names_without_url)))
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
