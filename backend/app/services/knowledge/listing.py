"""Read an Ask channel's uploads (and, when asked, its past live streams) from YouTube.

Its own listing rather than the channel catalog's: the catalog reads only the
Videos tab, keeps at most its cap and can be switched off.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from itertools import islice
from typing import Any

from ..feed_meta_cache import parse_upload_date
from ..ytdlp_common import (
    EXTRACT_PRIORITY_BACKGROUND,
    EXTRACT_PRIORITY_INTERACTIVE,
    call_gated,
)
from ..ytdlp_extract import fetch_channel_feed, open_channel_listing

logger = logging.getLogger(__name__)

_PAGE = 100
# Upper bound per tab even when a channel has no limit set.
MAX_PER_TAB = 5000
_PAST_STREAM = frozenset({"was_live", "post_live"})


@dataclass
class Upload:
    yt_id: str
    title: str | None
    published_at: str | None
    duration: float | None
    is_stream: bool
    position: int


@dataclass
class Listing:
    channel_name: str | None = None
    channel_url: str | None = None
    uploads: list[Upload] = field(default_factory=list)


def _page(
    channel_url: str,
    offset: int,
    limit: int,
    tab: str,
    priority: int = EXTRACT_PRIORITY_BACKGROUND,
) -> dict[str, Any]:
    return call_gated(
        lambda: fetch_channel_feed(channel_url, offset=offset, limit=limit, tab=tab),
        url=channel_url,
        priority=priority,
    )


def _keep(entry: dict[str, Any], tab: str) -> bool:
    live = entry.get("live_status")
    if tab == "streams":
        return live in _PAST_STREAM
    return live not in ("is_live", "is_upcoming")


def _upload(entry: dict[str, Any], tab: str, position: int) -> Upload:
    published = None if entry.get("published_label") else entry.get("published_at")
    duration = entry.get("duration")
    return Upload(
        yt_id=str(entry["id"]),
        title=entry.get("title"),
        published_at=parse_upload_date(published),
        duration=float(duration) if isinstance(duration, int | float) else None,
        is_stream=tab == "streams",
        position=position,
    )


def list_tab(
    channel_url: str,
    tab: str,
    limit: int,
    into: Listing,
    known: Sequence[Upload] = (),
) -> None:
    """Append the tab's newest ``limit`` uploads to ``into``, read in one pass: YouTube
    only pages forward, so an offset would read every earlier page again.

    ``known``: the uploads of the last listing, in order. Once a page reaches one of
    them, the rest is taken from there. Raises on YouTube errors."""
    cap = min(limit, MAX_PER_TAB)
    places = {upload.yt_id: i for i, upload in enumerate(known)}
    uploads: list[Upload] = []

    def ask[T](fn: Callable[[], T]) -> T:
        return call_gated(fn, url=channel_url, priority=EXTRACT_PRIORITY_BACKGROUND)

    with ExitStack() as stack:
        opened = open_channel_listing(channel_url, tab=tab)
        listed = ask(lambda: stack.enter_context(opened))
        into.channel_name = into.channel_name or listed.get("channel")
        into.channel_url = into.channel_url or listed.get("channel_url")
        while len(uploads) < cap:
            page = ask(lambda: list(islice(listed["entries"], _PAGE)))
            uploads += [
                _upload(entry, tab, 0)
                for entry in page
                if entry and entry.get("id") and _keep(entry, tab)
            ]
            if uploads and uploads[-1].yt_id in places:
                seen = {upload.yt_id for upload in uploads}
                older = known[places[uploads[-1].yt_id] + 1 :]
                uploads += [upload for upload in older if upload.yt_id not in seen]
                break
            if len(page) < _PAGE:
                break
    into.uploads += [replace(u, position=i) for i, u in enumerate(uploads[:cap])]


def list_channel(
    channel_url: str,
    *,
    include_streams: bool,
    max_videos: int,
    known: Sequence[Upload] = (),
) -> Listing:
    """The channel's uploads. ``known``: those of its last listing, when that was made
    for the same choices, so only the newest are read. Raises ``ChannelNotFound`` when
    YouTube has no such channel (rather than listing it as a channel with nothing in
    it)."""
    listing = Listing()
    videos = [upload for upload in known if not upload.is_stream]
    list_tab(channel_url, "videos", max_videos, listing, videos)
    if include_streams:
        streams = [upload for upload in known if upload.is_stream]
        list_tab(channel_url, "streams", max_videos, listing, streams)
    if not listing.channel_name and not listing.uploads:
        raise ChannelNotFound(channel_url)
    return listing


class ChannelNotFound(Exception):
    """YouTube has no channel at that address. The feed fetch ignores errors,
    so its 404 shows only as a page with no channel and no uploads."""


@dataclass
class Preview:
    channel_name: str | None
    channel_url: str
    video_count: int | None
    has_streams: bool


def preview(channel_url: str) -> Preview:
    """Name, canonical URL, upload count and whether there are past live streams."""
    # Someone is waiting on the dialog: ahead of background extracts.
    first = _page(channel_url, 0, 1, "videos", EXTRACT_PRIORITY_INTERACTIVE)
    if not first.get("channel") and not first.get("entries"):
        raise ChannelNotFound(channel_url)
    try:
        streams = _page(channel_url, 0, 5, "streams", EXTRACT_PRIORITY_INTERACTIVE)
        has_streams = any(_keep(e, "streams") for e in streams.get("entries") or [])
    except Exception:
        # Channels without a Live tab make yt-dlp raise.
        logger.debug("Ask preview: no streams tab for %s", channel_url, exc_info=True)
        has_streams = False
    count = first.get("playlist_count")
    return Preview(
        channel_name=first.get("channel"),
        channel_url=str(first.get("channel_url") or channel_url),
        video_count=int(count) if isinstance(count, int) else None,
        has_streams=has_streams,
    )
