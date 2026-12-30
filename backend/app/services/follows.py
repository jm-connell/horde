"""Followed channels: one list per user, read by the live list. The UI calls
following a channel *subscribing* (the Subscriptions page).

A user follows a channel by hand, or when a library download they queued
finishes, as the administrator's ``new_channel_subscribe`` setting says
(``new_channel_mode``): by asking on the download's card (the default), always, or
never. With always, an administrator's list is also seeded from the library at
startup (``seed_administrators``), because every download before follows existed was
theirs. Unfollowing keeps a
row with ``followed = False`` so the next download does not follow it again.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from sqlmodel import Session, col, select

from ..context import get_engine
from ..models import ChannelFollow, DownloadRequester, User, Video, require_id, utcnow
from . import app_settings, library
from .auth.accounts import effective_permissions
from .channel_catalog.runtime import _channel_identity_keys, is_youtube_channel_url

logger = logging.getLogger(__name__)

SOURCE_MANUAL = "manual"
SOURCE_DOWNLOAD = "download"
SOURCE_LIBRARY = "library"
SOURCE_ASK = "ask"

NewChannelMode = Literal["always", "ask", "never"]
NEW_CHANNEL_MODES: tuple[NewChannelMode, ...] = ("always", "ask", "never")


_TAB_SUFFIXES = frozenset(
    {"videos", "streams", "shorts", "live", "playlists", "featured", "about", "search"}
)


@lru_cache(maxsize=8192)
def normalize_channel_url(channel_url: str) -> str:
    """The stored form of a channel URL. ``frontend/src/utils/followUrl.ts`` mirrors it.

    https, lowercase host without ``www.`` / ``m.`` or a port, no query, no
    trailing slash or tab suffix (``/live``, ``/videos``, ... in any case), and a
    lowercase ``@handle``. ``""`` for input that is not a URL.
    """
    text = (channel_url or "").strip()
    if not text:
        return ""
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.IGNORECASE):
        text = f"https://{text}"
    try:
        parsed = urlsplit(text)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return ""
    host = re.sub(r"^(www|m)\.", "", host)
    if not host:
        return ""
    parts = [p for p in parsed.path.split("/") if p]
    while len(parts) > 1 and parts[-1].lower() in _TAB_SUFFIXES:
        parts.pop()
    path = "/".join(p.lower() if p.startswith("@") else p for p in parts)
    return f"https://{host}" + (f"/{path}" if path else "")


def channel_keys(channels: Iterable[tuple[str, str | None]]) -> dict[str, str]:
    """A key for each channel ``(url, name)``: URLs with equal keys are one channel.

    YouTube gives a channel two addresses, ``/@handle`` and ``/channel/UC…``, and
    nothing stored says which belong together. They count as one channel when they
    are the only handle and the only id that go by a name; when a second handle or
    id has that name too, it could be either's, so all of them stay separate. The
    match is a guess all the same: never delete a row because of it. Another
    site's channel is only ever its own URL.
    """
    identities: dict[str, str] = {}
    by_name: dict[str, set[str]] = {}
    for url, name in channels:
        identities[url] = url
        if not is_youtube_channel_url(url):
            continue
        identity = identities[url] = next(
            (k for k in _channel_identity_keys(url) if not k.startswith("url:")), url
        )
        if name and name.strip():
            by_name.setdefault(name.strip().casefold(), set()).add(identity)
    same: dict[str, str] = {}
    for found in by_name.values():
        handles = [k for k in found if k.startswith("handle:")]
        ids = [k for k in found if k.startswith("id:")]
        if len(handles) == len(ids) == 1:
            same[handles[0]] = ids[0]
    return {url: same.get(identity, identity) for url, identity in identities.items()}


@dataclass(frozen=True)
class FollowedChannel:
    channel_url: str
    channel_name: str | None
    source: str
    created_at: datetime
    #: Its live streams are left out of the Live list and the feeds.
    hide_live: bool = False


def _row(session: Session, user_id: int, channel_url: str) -> ChannelFollow | None:
    return session.exec(
        select(ChannelFollow).where(
            ChannelFollow.user_id == user_id,
            ChannelFollow.channel_url == channel_url,
        )
    ).first()


def _user_rows(session: Session, user_id: int) -> list[ChannelFollow]:
    return list(
        session.exec(
            select(ChannelFollow)
            .where(ChannelFollow.user_id == user_id)
            .order_by(col(ChannelFollow.id))
        ).all()
    )


def _channel_rows(
    session: Session, user_id: int, channel_url: str, channel_name: str | None
) -> list[ChannelFollow]:
    """The user's rows for one channel, by either of its URLs."""
    rows = _user_rows(session, user_id)
    keys = channel_keys(
        [(r.channel_url, r.channel_name) for r in rows] + [(channel_url, channel_name)]
    )
    return [r for r in rows if keys[r.channel_url] == keys[channel_url]]


def _followed_channels(session: Session, user_id: int) -> list[list[ChannelFollow]]:
    """The user's followed rows, one list per channel."""
    rows = _user_rows(session, user_id)
    keys = channel_keys((r.channel_url, r.channel_name) for r in rows)
    channels: dict[str, list[ChannelFollow]] = {}
    for row in rows:
        if row.followed:
            channels.setdefault(keys[row.channel_url], []).append(row)
    return list(channels.values())


def _read(rows: list[ChannelFollow]) -> FollowedChannel:
    """One channel's rows as one follow, under its ``/channel/UC…`` URL when it has
    one, as the library and YouTube search name channels."""
    shown = next((r for r in rows if "/channel/" in r.channel_url), rows[0])
    return FollowedChannel(
        channel_url=shown.channel_url,
        channel_name=shown.channel_name,
        source=shown.source,
        created_at=min(r.created_at for r in rows),
        hide_live=any(r.hide_live for r in rows),
    )


def list_follows(session: Session, user_id: int) -> list[FollowedChannel]:
    out = [_read(rows) for rows in _followed_channels(session, user_id)]
    out.sort(key=lambda f: (f.channel_name or f.channel_url).casefold())
    return out


def followed_urls(session: Session, user_id: int) -> set[str]:
    """Every URL the user follows, both of a channel followed by both."""
    return {r.channel_url for r in _user_rows(session, user_id) if r.followed}


def declined_urls(session: Session, user_id: int) -> list[str]:
    """Channels the user said no to, or unfollowed: not to be offered again."""
    return [r.channel_url for r in _user_rows(session, user_id) if not r.followed]


def left_channels(session: Session, user_id: int) -> tuple[set[str], set[str]]:
    """(addresses, lowercase names) of the channels the user unsubscribed from or
    said no to, without any they follow by its other address."""
    rows = _user_rows(session, user_id)
    keys = channel_keys((r.channel_url, r.channel_name) for r in rows)
    followed = {keys[r.channel_url] for r in rows if r.followed}
    left = [r for r in rows if keys[r.channel_url] not in followed]
    # Another channel they do follow may have the name of one they left.
    names = {(r.channel_name or "").strip().lower() for r in left} - {
        (r.channel_name or "").strip().lower() for r in rows if r.followed
    }
    return {r.channel_url for r in left}, names - {""}


def live_urls(session: Session, user_id: int) -> set[str]:
    """Followed channels whose live streams the user wants to see."""
    return {
        r.channel_url
        for rows in _followed_channels(session, user_id)
        if not any(r.hide_live for r in rows)
        for r in rows
    }


def set_hide_live(
    session: Session, user_id: int, channel_url: str, hide: bool
) -> FollowedChannel | None:
    """Show or hide a followed channel's live streams (None: not followed)."""
    url = normalize_channel_url(channel_url)
    name = channel_name_hint(session, url)
    rows = [r for r in _channel_rows(session, user_id, url, name) if r.followed]
    if not rows:
        return None
    for row in rows:
        row.hide_live = hide
        row.updated_at = utcnow()
        session.add(row)
    session.commit()
    return _read(rows)


def all_followed_urls(session: Session) -> dict[str, str | None]:
    """Every channel at least one user follows: url -> a display name."""
    rows = session.exec(
        select(ChannelFollow.channel_url, ChannelFollow.channel_name).where(
            ChannelFollow.followed == True  # noqa: E712 - SQL column comparison, not a Python truth test
        )
    ).all()
    out: dict[str, str | None] = {}
    for url, name in rows:
        if name or url not in out:
            out[url] = name
    return out


def follow(
    session: Session,
    user_id: int,
    channel_url: str,
    channel_name: str | None = None,
    *,
    source: str = SOURCE_MANUAL,
) -> FollowedChannel:
    """Follow (or re-follow) a channel. A manual follow overrides an unfollow."""
    url = normalize_channel_url(channel_url)
    if not url or not is_youtube_channel_url(url):
        raise ValueError("Only YouTube channels can be followed")
    name = (channel_name or "").strip() or None
    row = _row(session, user_id, url)
    now = utcnow()
    if row is None:
        row = ChannelFollow(
            user_id=user_id,
            channel_url=url,
            channel_name=name,
            followed=True,
            source=source,
            created_at=now,
            updated_at=now,
        )
    else:
        if not row.followed:
            row.hide_live = False  # A fresh follow starts with its live streams on.
        row.followed = True
        if name:
            row.channel_name = name
        row.updated_at = now
    session.add(row)
    session.commit()
    session.refresh(row)
    return FollowedChannel(
        channel_url=row.channel_url,
        channel_name=row.channel_name,
        source=row.source,
        created_at=row.created_at,
        hide_live=row.hide_live,
    )


def unfollow(session: Session, user_id: int, channel_url: str) -> bool:
    """Unfollow, by either of the channel's URLs; True when it was followed.
    Leaves a tombstone row for each URL it was followed by."""
    url = normalize_channel_url(channel_url)
    rows = _channel_rows(session, user_id, url, channel_name_hint(session, url))
    was = any(r.followed for r in rows)
    for row in rows or [ChannelFollow(user_id=user_id, channel_url=url)]:
        row.followed = False
        row.updated_at = utcnow()
        session.add(row)
    session.commit()
    return was


def _auto_follow(
    session: Session,
    user_id: int,
    channel_url: str,
    channel_name: str | None,
    source: str,
) -> bool:
    """Follow unless the user has a row for it already (followed or not)."""
    url = normalize_channel_url(channel_url)
    if not url or not is_youtube_channel_url(url):
        return False
    if is_known(session, user_id, url, channel_name):
        return False
    now = utcnow()
    session.add(
        ChannelFollow(
            user_id=user_id,
            channel_url=url,
            channel_name=(channel_name or "").strip() or None,
            followed=True,
            source=source,
            created_at=now,
            updated_at=now,
        )
    )
    return True


def seed_from_library(session: Session, user_id: int) -> int:
    """First visit of an administrator: follow every library channel once.

    Runs only while the user has no follow rows at all, so unfollowing everything
    (which leaves tombstones) does not bring the list back.
    """
    has_any = session.exec(
        select(ChannelFollow.id).where(ChannelFollow.user_id == user_id).limit(1)
    ).first()
    if has_any is not None:
        return 0
    added = 0
    for stat in library.channel_stats(session):
        if stat.channel_url and _auto_follow(
            session, user_id, stat.channel_url, stat.channel, SOURCE_LIBRARY
        ):
            added += 1
    if added:
        session.commit()
    return added


def seed_administrators() -> int:
    """At startup: seed every administrator who has no follow rows yet, when the
    administrator chose that downloads subscribe whoever queued them."""
    if new_channel_setting()[0] != "always":
        return 0
    with Session(get_engine()) as session:
        admin_ids = session.exec(
            select(User.id).where(
                User.is_admin == True,  # noqa: E712 - SQL column comparison, not a Python truth test
                User.disabled == False,  # noqa: E712 - SQL column comparison, not a Python truth test
            )
        ).all()
        return sum(seed_from_library(session, uid) for uid in admin_ids if uid)


def follow_from_ask(
    session: Session, user_id: int, channel_url: str, channel_name: str | None
) -> bool:
    """Turning Ask on for a channel subscribes whoever did it, so the channel
    they are asking is one they can find again (Subscriptions, Recommended)
    without a download from it. A channel they unsubscribed from stays so, but
    is marked as one somebody asks about (``still_asked_about``).
    True when it subscribed them."""
    url = normalize_channel_url(channel_url)
    known = _channel_rows(session, user_id, url, channel_name)
    for row in known:
        row.source = SOURCE_ASK
        session.add(row)
    added = _auto_follow(session, user_id, channel_url, channel_name, SOURCE_ASK)
    session.commit()
    return added


def _rows_of(
    session: Session, channel_url: str, channel_name: str | None
) -> list[ChannelFollow]:
    """Everybody's rows for one channel, by either of its URLs."""
    url = normalize_channel_url(channel_url)
    rows = session.exec(select(ChannelFollow)).all()
    keys = channel_keys(
        [(r.channel_url, r.channel_name) for r in rows] + [(url, channel_name)]
    )
    return [r for r in rows if keys[r.channel_url] == keys[url]]


def still_asked_about(
    session: Session, channel_url: str, channel_name: str | None
) -> bool:
    """Whether anybody subscribes to the channel, or turned Ask on for it by hand
    rather than by subscribing."""
    return any(
        r.followed or r.source == SOURCE_ASK
        for r in _rows_of(session, channel_url, channel_name)
    )


def forget_asked_by_hand(
    session: Session, channel_url: str, channel_name: str | None
) -> None:
    """Ask is turned off for the channel: on again, by subscribing, it is not
    somebody's own choice any more. The caller commits."""
    for row in _rows_of(session, channel_url, channel_name):
        if row.source == SOURCE_ASK:
            row.source = SOURCE_MANUAL
            session.add(row)


def record_requester(session: Session, job_id: int, user_id: int) -> None:
    """Remember who queued a job. The caller commits."""
    session.add(DownloadRequester(job_id=job_id, user_id=user_id))


def new_channel_setting() -> tuple[NewChannelMode, bool]:
    """The administrator's choice for downloads from a channel the requester does
    not subscribe to, and whether members' downloads count."""
    data = app_settings.load()
    mode = data.get("new_channel_subscribe")
    return (
        mode if mode in NEW_CHANNEL_MODES else "ask",
        bool(data.get("new_channel_subscribe_members", True)),
    )


def new_channel_mode(is_admin: bool, permissions: frozenset[str]) -> NewChannelMode:
    """What a finished download from a new channel does for this account."""
    mode, members = new_channel_setting()
    if "manage_subscriptions" not in permissions or (not is_admin and not members):
        return "never"
    return mode


def may_index_on_subscribe(is_admin: bool, permissions: frozenset[str]) -> bool:
    """Whether subscribing may turn Ask indexing on for a channel: anyone who
    manages Ask, and members too while the administrator includes their new
    channels."""
    if "manage_ask" in permissions:
        return True
    return new_channel_mode(is_admin, permissions) != "never"


def known_urls(session: Session, user_id: int) -> set[str]:
    """Channels the user follows or has unfollowed (both are not new to them)."""
    return set(
        session.exec(
            select(ChannelFollow.channel_url).where(ChannelFollow.user_id == user_id)
        ).all()
    )


def is_known(
    session: Session, user_id: int, channel_url: str, channel_name: str | None
) -> bool:
    """Whether the user follows or has unfollowed the channel, by either URL."""
    return bool(_channel_rows(session, user_id, channel_url, channel_name))


def follow_from_download(job_id: int, video_id: int | None) -> None:
    """A finished library download follows its channel for whoever queued it,
    when ``new_channel_mode`` says ``always`` for them (``ask`` leaves it to the
    download's card).

    Best effort and never raises: the job is already committed as completed.
    """
    if video_id is None:
        return
    try:
        with Session(get_engine()) as session:
            requester = session.get(DownloadRequester, job_id)
            video = session.get(Video, video_id)
            if requester is None or video is None or not video.channel_url:
                return
            user = session.get(User, requester.user_id)
            if user is None or (
                new_channel_mode(user.is_admin, effective_permissions(user)) != "always"
            ):
                return
            if _auto_follow(
                session,
                requester.user_id,
                video.channel_url,
                video.channel,
                SOURCE_DOWNLOAD,
            ):
                session.commit()
                if may_index_on_subscribe(user.is_admin, effective_permissions(user)):
                    _index_new_subscription(session, user, video.channel_url)
    except Exception:
        logger.warning(
            "could not follow the channel of job %s (video %s)",
            job_id,
            video_id,
            exc_info=True,
        )


def _index_new_subscription(session: Session, user: User, channel_url: str) -> None:
    """Turn Ask on for a channel a download just subscribed someone to, as a
    subscribe by hand would. Reads YouTube, so it is skipped in the browser
    suite; never raises."""
    from ..context import current
    from .knowledge import channels as kb_channels
    from .knowledge import search as kb_search

    if current().e2e or not kb_search.fts_available(session):
        return
    try:
        kb_channels.index_on_subscribe(session, channel_url, user_id=require_id(user))
    except Exception:
        logger.warning(
            "could not turn Ask on for %s after subscribing", channel_url, exc_info=True
        )


def channel_name_hint(session: Session, channel_url: str) -> str | None:
    """A library channel name for a URL, when the library has one."""
    url = normalize_channel_url(channel_url)
    for name, raw in session.exec(
        select(Video.channel, Video.channel_url)
        .where(col(Video.channel_url).is_not(None))
        .where(col(Video.channel).is_not(None))
        .distinct()
    ).all():
        if raw and normalize_channel_url(raw) == url:
            return name
    return None
