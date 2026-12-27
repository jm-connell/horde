"""One list of the channels someone keeps up with: followed, auto-downloaded or
cleaned up by a rule, with what each of those is set to."""

from __future__ import annotations

from sqlmodel import Session, select

from ..models import ChannelAutodownload, ChannelCatalog, ChannelRetention
from ..schemas import ChannelRetentionSummary, SubscriptionRead
from . import follows, library


def list_for(session: Session, user_id: int) -> list[SubscriptionRead]:
    """The user's followed channels plus every channel with automatic downloads or
    a cleanup rule (those are server-wide), sorted by name.

    One channel is one row: follows, automatic downloads, cleanup rules and
    channel lists that name it by different URL forms (``/@handle`` or
    ``/channel/UC…``) are merged through :func:`follows.same_channel`.
    """
    rows: list[SubscriptionRead] = []

    stats = library.channel_stats(session)
    stats_by_name = {s.channel: s for s in stats}
    # Two library channels whose names differ only in case are not one channel:
    # only a unique case-insensitive name is a safe fallback.
    case_count: dict[str, int] = {}
    for stat in stats:
        case_count[stat.channel.casefold()] = (
            case_count.get(stat.channel.casefold(), 0) + 1
        )
    stats_by_cf = {
        stat.channel.casefold(): stat
        for stat in stats
        if case_count[stat.channel.casefold()] == 1
    }
    url_by_name = {s.channel: s.channel_url for s in stats if s.channel_url}
    names_by_url = {
        follows.normalize_channel_url(url): name for name, url in url_by_name.items()
    }

    def library_name(url: str, name: str | None) -> str | None:
        """The library's name for a channel: its URL first, then its stored name."""
        found = names_by_url.get(follows.normalize_channel_url(url))
        if found:
            return found
        if name:
            stat = stats_by_cf.get(name.casefold())
            if stat is not None:
                return stat.channel
        return None

    def named(url: str, name: str | None) -> str | None:
        clean = (name or "").strip() or None
        return library_name(url, clean) or clean

    def row(url: str, name: str | None) -> SubscriptionRead:
        key = follows.normalize_channel_url(url)
        clean = named(url, name)
        for found in rows:
            found_name = named(found.channel_url, found.channel_name)
            if found.channel_url == key or follows.same_channel(
                found.channel_url, found_name, key, clean
            ):
                if clean and not found.channel_name:
                    found.channel_name = clean
                return found
        found = SubscriptionRead(channel_url=key, channel_name=clean)
        rows.append(found)
        return found

    for item in follows.list_follows(session, user_id):
        row(item.channel_url, item.channel_name).following = True

    for policy in session.exec(
        select(ChannelAutodownload).where(ChannelAutodownload.enabled == True)  # noqa: E712 - SQL column comparison, not a Python truth test
    ).all():
        sub = row(policy.channel_url, policy.channel_name)
        sub.autodownload = True
        sub.quality_preset = policy.quality_preset

    for rule in session.exec(
        select(ChannelRetention).where(ChannelRetention.enabled == True)  # noqa: E712 - SQL column comparison, not a Python truth test
    ).all():
        url = url_by_name.get(rule.channel)
        if not url:
            continue  # a rule for a channel without a YouTube link; listed on its page
        row(url, rule.channel).retention = ChannelRetentionSummary(
            keep_latest=rule.keep_latest,
            max_age_days=rule.max_age_days,
            remove_watched_after_days=rule.remove_watched_after_days,
        )

    for catalog in session.exec(select(ChannelCatalog)).all():
        listed = next(
            (
                sub
                for sub in rows
                if sub.channel_url == follows.normalize_channel_url(catalog.channel_url)
                or follows.same_channel(
                    sub.channel_url,
                    named(sub.channel_url, sub.channel_name),
                    catalog.channel_url,
                    catalog.channel_name,
                )
            ),
            None,
        )
        if listed is None:
            continue
        if catalog.finished_at is not None and (
            listed.checked_at is None or catalog.finished_at > listed.checked_at
        ):
            listed.checked_at = catalog.finished_at
        if not listed.channel_name and catalog.channel_name:
            listed.channel_name = catalog.channel_name

    for sub in rows:
        # The library's name for the channel wins: it is what the sidebar shows.
        sub.channel_name = named(sub.channel_url, sub.channel_name) or sub.channel_name
        found_stat = stats_by_name.get(sub.channel_name or "")
        if found_stat is not None:
            sub.video_count = found_stat.count
            sub.subscriber_count = found_stat.subscriber_count
    return sorted(rows, key=lambda s: (s.channel_name or s.channel_url).casefold())
