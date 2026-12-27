"""Followed channels: one list per user, read by the live list. The UI calls
following a channel *subscribing* (the Subscriptions page).

A user follows a channel by hand, or when a library download they queued
finishes, as the administrator's ``new_channel_subscribe`` setting says
(``new_channel_mode``): always, by asking on the download's card, or never. An administrator's list is also seeded from the library at startup
(``seed_administrators``), because every download before follows existed was
theirs. Unfollowing keeps a
row with ``followed = False`` so the next download does not follow it again.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from sqlmodel import Session, col, select

from ..context import get_engine
from ..models import (
    ChannelAutodownload,
    ChannelCatalog,
    ChannelFollow,
    DownloadRequester,
    User,
    Video,
    require_id,
    utcnow,
)
from . import app_settings, library
from .auth.accounts import effective_permissions
from .channel_catalog.runtime import is_youtube_channel_url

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


def channel_identity_keys(channel_url: str) -> frozenset[str]:
    """Comparable keys for a channel URL: its normalized URL, its ``@handle`` and
    its channel id (``/channel/UC…``). A handle URL and a channel-id URL share no
    key: :func:`same_channel` matches those as aliases by channel name."""
    norm = normalize_channel_url(channel_url)
    if not norm:
        return frozenset()
    keys = {f"url:{norm}"}
    parts = [p for p in urlsplit(norm).path.split("/") if p]
    if not parts:
        return frozenset(keys)
    head = parts[0].lower()
    if head.startswith("@"):
        keys.add(f"handle:{head}")
    elif head == "channel" and len(parts) >= 2:
        keys.add(f"id:{parts[1]}")
    elif head in ("c", "user") and len(parts) >= 2:
        keys.add(f"{head}:{parts[1].lower()}")
    return frozenset(keys)


def _identity_conflict(a: frozenset[str], b: frozenset[str]) -> bool:
    """True when both sides name a concrete handle (or channel id) and they differ."""
    a_handles = {k for k in a if k.startswith("handle:")}
    b_handles = {k for k in b if k.startswith("handle:")}
    if a_handles and b_handles and a_handles != b_handles:
        return True
    a_ids = {k for k in a if k.startswith("id:")}
    b_ids = {k for k in b if k.startswith("id:")}
    return bool(a_ids and b_ids and a_ids != b_ids)


def _compatible_url_shapes(a: frozenset[str], b: frozenset[str]) -> bool:
    """True when one URL is /@handle and the other is /channel/UC… (aliases)."""
    a_handle = any(k.startswith("handle:") for k in a)
    b_handle = any(k.startswith("handle:") for k in b)
    a_id = any(k.startswith("id:") for k in a)
    b_id = any(k.startswith("id:") for k in b)
    return (a_handle and b_id) or (a_id and b_handle)


def same_channel(
    a_url: str, a_name: str | None, b_url: str, b_name: str | None
) -> bool:
    """True when two channel URLs address the same YouTube channel.

    A channel is stored either as its ``/@handle`` URL or its ``/channel/UC…``
    URL. Shared identity keys match it outright; a handle URL and a channel-id
    URL match when both carry the same stored channel name, the rule the
    channel catalog uses to merge alias rows.
    """
    a_keys = channel_identity_keys(a_url)
    b_keys = channel_identity_keys(b_url)
    if not a_keys or not b_keys:
        return False
    if a_keys & b_keys:
        return True
    if _identity_conflict(a_keys, b_keys):
        return False
    a_cf = (a_name or "").strip().casefold()
    b_cf = (b_name or "").strip().casefold()
    if not a_cf or a_cf != b_cf:
        return False
    return _compatible_url_shapes(a_keys, b_keys)


@dataclass(frozen=True)
class FollowedChannel:
    channel_url: str
    channel_name: str | None
    source: str
    created_at: datetime
    #: Its live streams are left out of the Live list and the feeds.
    hide_live: bool = False


def _keys_conflict(a_url: str, b_url: str) -> bool:
    """True when the two URLs name concrete handles (or channel ids) that differ."""
    return _identity_conflict(
        channel_identity_keys(a_url), channel_identity_keys(b_url)
    )


def _alias_rows(
    session: Session, user_id: int, channel_url: str, channel_name: str | None = None
) -> list[ChannelFollow]:
    """Every row of this user for the same channel as ``channel_url``, in any
    URL form (``/@handle`` or ``/channel/UC…``), followed rows and an exact URL
    match first. A row that has a stored name brings in its other URL form too;
    a row whose handle or id contradicts one already matched stays out."""
    url = normalize_channel_url(channel_url)
    rows = sorted(
        session.exec(
            select(ChannelFollow).where(ChannelFollow.user_id == user_id)
        ).all(),
        key=lambda r: (not r.followed, r.channel_url != url, r.id or 0),
    )
    matched: list[ChannelFollow] = []
    for row in rows:
        if row.channel_url == url or (
            same_channel(row.channel_url, row.channel_name, url, channel_name)
            and not any(_keys_conflict(row.channel_url, m.channel_url) for m in matched)
        ):
            matched.append(row)
    grown = True
    while grown:
        grown = False
        for row in rows:
            if row in matched:
                continue
            if any(
                same_channel(
                    row.channel_url,
                    row.channel_name,
                    known.channel_url,
                    known.channel_name,
                )
                and not _keys_conflict(row.channel_url, known.channel_url)
                for known in matched
            ) and not any(
                _keys_conflict(row.channel_url, m.channel_url) for m in matched
            ):
                matched.append(row)
                grown = True
    return matched


def _row(
    session: Session, user_id: int, channel_url: str, channel_name: str | None = None
) -> ChannelFollow | None:
    rows = _alias_rows(session, user_id, channel_url, channel_name)
    return rows[0] if rows else None


def list_follows(session: Session, user_id: int) -> list[FollowedChannel]:
    rows = session.exec(
        select(ChannelFollow)
        .where(
            ChannelFollow.user_id == user_id,
            ChannelFollow.followed == True,  # noqa: E712 - SQL column comparison, not a Python truth test
        )
        .order_by(col(ChannelFollow.id))
    ).all()
    kept: list[ChannelFollow] = []
    for row in rows:
        if any(
            same_channel(
                row.channel_url, row.channel_name, seen.channel_url, seen.channel_name
            )
            for seen in kept
        ):
            continue
        kept.append(row)
    out = [
        FollowedChannel(
            channel_url=r.channel_url,
            channel_name=r.channel_name,
            source=r.source,
            created_at=r.created_at,
            hide_live=r.hide_live,
        )
        for r in kept
    ]
    out.sort(key=lambda f: (f.channel_name or f.channel_url).casefold())
    return out


def _followed_rows(session: Session, user_id: int) -> list[ChannelFollow]:
    return list(
        session.exec(
            select(ChannelFollow).where(
                ChannelFollow.user_id == user_id,
                ChannelFollow.followed == True,  # noqa: E712 - SQL column comparison, not a Python truth test
            )
        ).all()
    )


def followed_urls(session: Session, user_id: int) -> set[str]:
    """Every stored URL of the channels the user follows (both URL forms)."""
    return {row.channel_url for row in _followed_rows(session, user_id)}


def live_urls(session: Session, user_id: int) -> set[str]:
    """Followed channels whose live streams the user wants to see: every stored
    URL form, none for a channel hidden through any of its rows."""
    rows = _followed_rows(session, user_id)
    hidden = [row for row in rows if row.hide_live]
    return {
        row.channel_url
        for row in rows
        if not any(
            same_channel(
                row.channel_url, row.channel_name, h.channel_url, h.channel_name
            )
            for h in hidden
        )
    }


def stored_name_hint(session: Session, channel_url: str) -> str | None:
    """A channel name the database already knows for this URL: from the
    library's videos, a channel list or an automatic download. Used to match a
    follow in the other URL form (``/@handle`` against ``/channel/UC…``)."""
    url = normalize_channel_url(channel_url)
    if not url:
        return None
    name = channel_name_hint(session, url)
    if name:
        return name
    catalog = session.exec(
        select(ChannelCatalog).where(ChannelCatalog.channel_url == url)
    ).first()
    if catalog is not None and catalog.channel_name:
        return catalog.channel_name
    policy = session.exec(
        select(ChannelAutodownload).where(ChannelAutodownload.channel_url == url)
    ).first()
    if policy is not None and policy.channel_name:
        return policy.channel_name
    return None


def set_hide_live(
    session: Session, user_id: int, channel_url: str, hide: bool
) -> FollowedChannel | None:
    """Show or hide a followed channel's live streams (None: not followed)."""
    rows = _alias_rows(
        session, user_id, channel_url, stored_name_hint(session, channel_url)
    )
    followed = [row for row in rows if row.followed]
    if not followed:
        return None
    row = _collapse(session, rows) if len(rows) > 1 else followed[0]
    row.hide_live = hide
    row.updated_at = utcnow()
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
    hint = stored_name_hint(session, url)
    rows = _alias_rows(session, user_id, url, name or hint)
    now = utcnow()
    if not rows:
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
        row = _collapse(session, rows) if len(rows) > 1 else rows[0]
        if not row.followed:
            row.hide_live = False  # A fresh follow starts with its live streams on.
        row.followed = True
        if name:
            row.channel_name = name
        elif hint and not row.channel_name:
            row.channel_name = hint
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
    """Unfollow; True when the channel was followed. Leaves a tombstone row.

    Counterparts of the same channel in another URL form (``/@handle`` and
    ``/channel/UC…``) are tombstoned too."""
    url = normalize_channel_url(channel_url)
    rows = _alias_rows(session, user_id, url, stored_name_hint(session, url))
    if not rows:
        row = ChannelFollow(user_id=user_id, channel_url=url, followed=False)
        session.add(row)
        session.commit()
        return False
    was = any(row.followed for row in rows)
    now = utcnow()
    row = _collapse(session, rows) if len(rows) > 1 else rows[0]
    row.followed = False
    row.updated_at = now
    session.add(row)
    session.commit()
    return was


def _keeper_rank(row: ChannelFollow) -> tuple[int, int, int]:
    keys = channel_identity_keys(row.channel_url)
    handle = any(k.startswith("handle:") for k in keys)
    return (int(row.followed), int(handle), -(row.id or 0))


def _collapse(session: Session, group: list[ChannelFollow]) -> ChannelFollow:
    """Merge a channel's alias rows into one, keeping the keeper's URL: the
    followed row before a tombstone, then the ``/@handle`` form, then the oldest.
    Returns the keeper; the other rows are deleted on commit."""
    keeper = max(group, key=_keeper_rank)
    followed_rows = [r for r in group if r.followed]
    keeper.followed = bool(followed_rows)
    keeper.hide_live = any(r.hide_live for r in followed_rows)
    if not keeper.channel_name:
        keeper.channel_name = next(
            (r.channel_name for r in group if r.channel_name), None
        )
    if followed_rows and not any(r is keeper for r in followed_rows):
        keeper.source = followed_rows[0].source
    keeper.created_at = min(r.created_at for r in group)
    keeper.updated_at = utcnow()
    session.add(keeper)
    for other in group:
        if other is not keeper:
            session.delete(other)
    return keeper


def reconcile_duplicate_follows(session: Session) -> int:
    """Merge follow rows that are the same channel into one per user: a follow
    made by ``/@handle`` and one made by ``/channel/UC…`` both stood before.
    Returns the rows removed."""
    rows = list(
        session.exec(select(ChannelFollow).order_by(col(ChannelFollow.id))).all()
    )
    if len(rows) < 2:
        return 0
    by_user: dict[int, list[ChannelFollow]] = {}
    for row in rows:
        by_user.setdefault(int(row.user_id), []).append(row)
    removed = 0
    for user_rows in by_user.values():
        groups: list[list[ChannelFollow]] = []
        for row in user_rows:
            for group in groups:
                if any(
                    same_channel(
                        row.channel_url,
                        row.channel_name,
                        other.channel_url,
                        other.channel_name,
                    )
                    for other in group
                ) and not any(
                    _keys_conflict(row.channel_url, other.channel_url)
                    for other in group
                ):
                    group.append(row)
                    break
            else:
                groups.append([row])
        for group in groups:
            if len(group) < 2:
                continue
            _collapse(session, group)
            removed += len(group) - 1
    if removed:
        session.commit()
    return removed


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
    if (
        _row(session, user_id, url, channel_name or stored_name_hint(session, url))
        is not None
    ):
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
    """At startup: seed every administrator who has no follow rows yet (not
    when the administrator chose that downloads never subscribe anyone)."""
    if new_channel_setting()[0] == "never":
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
    without a download from it. A channel they unsubscribed from stays so.
    True when it subscribed them."""
    if not _auto_follow(session, user_id, channel_url, channel_name, SOURCE_ASK):
        return False
    session.commit()
    return True


def record_requester(session: Session, job_id: int, user_id: int) -> None:
    """Remember who queued a job. The caller commits."""
    session.add(DownloadRequester(job_id=job_id, user_id=user_id))


def new_channel_setting() -> tuple[NewChannelMode, bool]:
    """The administrator's choice for downloads from a channel the requester does
    not subscribe to, and whether members' downloads count."""
    data = app_settings.load()
    mode = data.get("new_channel_subscribe")
    return (
        mode if mode in NEW_CHANNEL_MODES else "always",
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


def is_followed(session: Session, user_id: int, channel_url: str) -> bool:
    """True when the user follows the channel, in either URL form."""
    url = normalize_channel_url(channel_url)
    return any(
        row.followed
        for row in _alias_rows(session, user_id, url, stored_name_hint(session, url))
    )


def is_known(
    session: Session, user_id: int, channel_url: str, channel_name: str | None = None
) -> bool:
    """True when the user has a row for the channel (followed or unfollowed), in
    either URL form."""
    url = normalize_channel_url(channel_url)
    return bool(
        _alias_rows(
            session, user_id, url, channel_name or stored_name_hint(session, url)
        )
    )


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
