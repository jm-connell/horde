"""One list of the channels someone keeps up with: followed, auto-downloaded or
cleaned up by a rule, with what each of those is set to."""

from __future__ import annotations

from sqlmodel import Session, select

from ..models import ChannelAutodownload, ChannelCatalog, ChannelRetention
from ..schemas import ChannelRetentionSummary, SubscriptionRead
from . import channel_avatar, follows, library
from .knowledge import channels as kb_channels
from .parental import AllowList


def list_for(
    session: Session, user_id: int, allowed: AllowList | None = None
) -> list[SubscriptionRead]:
    """The user's followed channels plus every channel with automatic downloads or
    a cleanup rule (those are server-wide), sorted by name.

    A channel known by both its URLs is one row (``follows.channel_keys``).
    ``allowed`` (parental controls) is applied first: it goes by URL."""
    normalize = follows.normalize_channel_url

    def ok(url: str, name: str | None) -> bool:
        return allowed is None or allowed.allows(url, name)

    followed = [
        f
        for f in follows.list_follows(session, user_id)
        if ok(f.channel_url, f.channel_name)
    ]
    policies = [
        p
        for p in session.exec(
            select(ChannelAutodownload).where(ChannelAutodownload.enabled == True)  # noqa: E712 - SQL column comparison, not a Python truth test
        ).all()
        if ok(p.channel_url, p.channel_name)
    ]
    catalogs = session.exec(select(ChannelCatalog)).all()
    stats = library.channel_stats(session)
    ask = kb_channels.statuses(session)
    keys = follows.channel_keys(
        [(f.channel_url, f.channel_name) for f in followed]
        + [(normalize(p.channel_url), p.channel_name) for p in policies]
        + [(normalize(c.channel_url), c.channel_name) for c in catalogs]
        + [(normalize(s.channel_url), s.channel) for s in stats if s.channel_url]
        + [(url, name) for url, name, _status in ask]
    )
    rows: dict[str, SubscriptionRead] = {}

    def row(url: str, name: str | None) -> SubscriptionRead:
        key = keys[normalize(url)]
        found = rows.get(key)
        if found is None:
            found = rows[key] = SubscriptionRead(
                channel_url=normalize(url), channel_name=name
            )
        elif name and not found.channel_name:
            found.channel_name = name
        return found

    for item in followed:
        row(item.channel_url, item.channel_name).following = True

    for policy in policies:
        policy_url = normalize(policy.channel_url)
        sub = row(policy_url, policy.channel_name)
        if sub.autodownload:
            # A second entry, for the channel's other URL: its own row, or
            # nothing on the page could turn it off.
            sub = rows[policy_url] = SubscriptionRead(
                channel_url=policy_url, channel_name=policy.channel_name
            )
        # Settings find the entry by its URL, so the row goes by that one.
        sub.channel_url = policy_url
        sub.autodownload = True
        sub.quality_preset = policy.quality_preset

    count_by_name = {s.channel: s.count for s in stats}
    subs_by_name = {s.channel: s.subscriber_count for s in stats}
    url_by_name = {s.channel: s.channel_url for s in stats if s.channel_url}

    for rule in session.exec(
        select(ChannelRetention).where(ChannelRetention.enabled == True)  # noqa: E712 - SQL column comparison, not a Python truth test
    ).all():
        url = url_by_name.get(rule.channel)
        if not url or not ok(url, rule.channel):
            continue  # a rule for a channel without a YouTube link; listed on its page
        row(url, rule.channel).retention = ChannelRetentionSummary(
            keep_latest=rule.keep_latest,
            max_age_days=rule.max_age_days,
            remove_watched_after_days=rule.remove_watched_after_days,
        )

    for catalog in catalogs:
        listed = rows.get(keys[normalize(catalog.channel_url)])
        if listed is None:
            continue
        listed.checked_at = catalog.finished_at
        if not listed.channel_name:
            listed.channel_name = catalog.channel_name

    for url, _name, status in ask:
        asked = rows.get(keys[url])
        if asked is not None:
            asked.ask_status = status

    faces = channel_avatar.cache()
    names_by_key = {keys[normalize(url)]: name for name, url in url_by_name.items()}
    for key, sub in rows.items():
        # The library's name for the channel wins: it is what the sidebar shows.
        sub.channel_name = names_by_key.get(key) or sub.channel_name
        sub.video_count = count_by_name.get(sub.channel_name or "", 0)
        sub.subscriber_count = subs_by_name.get(sub.channel_name or "")
        known, face = faces.get(sub.channel_url)
        if known and face.avatar:
            sub.avatar_url = face.avatar
            sub.subscriber_count = face.subscribers or sub.subscriber_count
    return sorted(
        rows.values(), key=lambda s: (s.channel_name or s.channel_url).casefold()
    )
