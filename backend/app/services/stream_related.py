"""Related videos for a streamed (not downloaded) video, downloaded or not.

A library video's related list (``library.related_videos``) only holds library
videos; its page goes on with this one after them. A stream's mixes library
videos with ones that are not downloaded
(listed channels' uploads, videos found on YouTube), each marked with whether
it is in the library. It has three parts (``discovery/related_mix.py``): the
stream's channel, the same topic on other channels, and the viewer's other
interests.

A live stream first lists the channel's other broadcasts that are live now, so
a tournament's A and B streams sit side by side (``live_now_on_channel``).
Otherwise the channel's next part of the same series leads (``next_part``).

What a stream is about is read from its title as well as from its whole text
(``_vectors``): a description is mostly the channel's own links and thanks,
which say more about the channel than about the video.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from itertools import batched, chain
from typing import Any

from sqlmodel import Session, col, select

from ..context import get_engine
from ..models import ChannelCatalogVideo, Video, as_utc, require_id
from ..schemas import ChannelFeedEntry
from . import app_settings, library, next_part, parental, ytdlp_extract
from .ai.provider import get_embed_provider
from .channel_catalog import query as catalog_query
from .channel_catalog.skips import unplayable
from .discovery import related_mix, topics
from .discovery.candidates import Candidate, stream_entry
from .discovery.other_interests import Viewer

logger = logging.getLogger(__name__)

# Live broadcasts sit at the top of a channel's streams tab; a few rows is enough.
_LIVE_SCAN = 10
_DESCRIPTION_CHARS = 1000
#: Videos of a part read at a time.
_READ_AT_ONCE = 24
#: How long a list waits for the stream's texts to be embedded.
_EMBED_WAIT_SEC = 3.0


def _library_entry(video: Video) -> ChannelFeedEntry:
    published = as_utc(video.published_at)
    return ChannelFeedEntry(
        id=video.youtube_id,
        url=video.source_url or "",
        title=video.title,
        duration=video.duration_sec,
        view_count=video.view_count,
        published_at=published.isoformat() if published else None,
        channel=video.channel,
        in_library=True,
        video_id=require_id(video),
        library_height_px=video.height_px,
    )


class _LibraryIds:
    """``yt_id -> (video id, height)`` for library videos, each looked up once."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._known: dict[str, tuple[int, int | None] | None] = {}

    def read(self, yt_ids: Iterable[str]) -> None:
        """Look these up together."""
        new = [yt_id for yt_id in yt_ids if yt_id not in self._known]
        if not new:
            return
        self._known |= dict.fromkeys(new)
        # The oldest copy of a video last: it is the one that counts.
        for video in self._session.exec(
            select(Video)
            .where(col(Video.youtube_id).in_(new))
            .order_by(col(Video.id).desc())
        ):
            self._known[str(video.youtube_id)] = (
                None if video.needs_review else (require_id(video), video.height_px)
            )

    def get(self, yt_id: str) -> tuple[int, int | None] | None:
        self.read([yt_id])
        return self._known[yt_id]


def _catalog_entry(
    video: ChannelCatalogVideo,
    channel_name: str | None,
    lib_map: _LibraryIds,
) -> ChannelFeedEntry:
    lib = lib_map.get(video.yt_id)
    return ChannelFeedEntry(
        id=video.yt_id,
        url=video.url,
        title=video.title,
        duration=video.duration,
        thumbnail_url=video.thumbnail_url,
        view_count=video.view_count,
        published_at=video.published_at,
        channel=channel_name,
        in_library=lib is not None,
        video_id=lib[0] if lib else None,
        library_height_px=lib[1] if lib else None,
    )


class _Collector:
    """Ordered, de-duplicated entries (by YouTube id, else library id)."""

    def __init__(self, limit: int, exclude_yt_id: str) -> None:
        self.limit = limit
        self.items: list[ChannelFeedEntry] = []
        self._seen: set[str] = {f"yt:{exclude_yt_id}"}

    @property
    def full(self) -> bool:
        return len(self.items) >= self.limit

    def add(self, entry: ChannelFeedEntry) -> bool:
        """Whether ``entry`` was taken (not a duplicate, and there was room)."""
        if self.full:
            return False
        keys = set()
        if entry.id:
            keys.add(f"yt:{entry.id}")
        if entry.video_id is not None:
            keys.add(f"lib:{entry.video_id}")
        if not keys or keys & self._seen:
            return False
        self._seen |= keys
        self.items.append(entry)
        return True


def live_now_on_channel(channel_url: str) -> list[ChannelFeedEntry]:
    """The broadcasts live now on a channel, read from its streams tab (yt-dlp)."""
    try:
        feed = ytdlp_extract.fetch_channel_feed(
            channel_url, limit=_LIVE_SCAN, tab="streams"
        )
    except Exception:
        logger.warning("stream related: streams tab unreadable", exc_info=True)
        return []
    return [
        ChannelFeedEntry.model_validate(entry)
        for entry in feed.get("entries") or []
        if entry.get("live_status") == "is_live"
    ]


def related_for_stream(
    youtube_id: str,
    meta: dict[str, Any],
    viewer: Viewer,
    *,
    limit: int = 24,
    offset: int = 0,
    may_embed: bool = True,
    live_now: list[ChannelFeedEntry] | None = None,
) -> list[ChannelFeedEntry]:
    """Up to ``limit`` related videos for the stream ``youtube_id``, for ``viewer``,
    after the first ``offset`` (none past ``related_mix.MOST_PLACES``). Every
    page is a slice of one sequence, laid out from its start each time.

    ``meta`` is the stream's preview metadata (title, channel, channel_url,
    description). ``may_embed``: the viewer may use AI, so its texts may be
    embedded. ``live_now`` (the channel's live broadcasts, for a live stream)
    goes first.
    """
    channel = str(meta.get("channel") or "").strip()
    channel_url = str(meta.get("channel_url") or "").strip()
    places = min(offset + limit, related_mix.MOST_PLACES)
    out = _Collector(places, youtube_id)
    try:
        vectors = _vectors(viewer, youtube_id, meta, may_embed=may_embed)
    except Exception:
        logger.warning("stream related: nothing to tell its topic by", exc_info=True)
        vectors = []
    with Session(get_engine()) as session:
        sources = _Sources(session, viewer.allowed)
        for entry in live_now or []:
            if parental.entry_allowed(viewer.allowed, entry):
                out.add(entry)
        following = next_part.find_stream_next_part(session, youtube_id)
        if following is not None:
            entry = following.to_entry()
            if parental.entry_allowed(viewer.allowed, entry):
                out.add(entry)
        uploads = sources.uploads(channel, channel_url, youtube_id, places)
        try:
            mix = related_mix.RelatedMix(
                session,
                viewer,
                key=youtube_id,
                channel=channel,
                channel_url=channel_url,
                vectors=vectors,
            )
            own, topic, others = mix.own(), mix.topic(), mix.others()
        except Exception:
            logger.warning("stream related: only the channel's videos", exc_info=True)
            for entry in uploads:
                out.add(entry)
            return out.items[offset:]
        related_mix.arrange(
            chain(sources.entries(own), uploads),
            sources.entries(topic),
            sources.entries(others),
            out.add,
            mix.shares,
            places=places,
            placed=len(out.items),
            loose=sources.entries(mix.loose()),
        )
    return out.items[offset:]


def downloaded_meta(youtube_id: str) -> dict[str, Any] | None:
    """What ``related_for_stream`` asks of a video, when it is downloaded:
    known here, with no need to ask YouTube. None as well when its channel is
    not (its details have yet to be read)."""
    with Session(get_engine()) as session:
        video = library.find_video_by_youtube_id(session, youtube_id)
        if video is None or video.needs_review or not video.channel:
            return None
        return {
            "title": video.title,
            "channel": video.channel,
            "channel_url": video.channel_url,
            "description": video.description,
        }


def _vectors(
    viewer: Viewer, youtube_id: str, meta: dict[str, Any], *, may_embed: bool
) -> list[related_mix.Vector]:
    """What says what the stream is about: the vector of its whole text (stored
    when it is in a channel's video list or was found on YouTube, else embedded
    now) and its title's (embedded now)."""
    if get_embed_provider() is None or app_settings.ai_settings().get("paused"):
        return []
    # Closed before the AI server is asked: that may take a while.
    with Session(get_engine()) as session:
        stored = viewer.runtime.vectors.vectors(session, [youtube_id]).get(youtube_id)
    found: list[related_mix.Vector] = [stored] if stored is not None else []
    title = str(meta.get("title") or "").strip()
    if not may_embed or not title:
        return found
    texts = [title]
    description = str(meta.get("description") or "").strip()
    if stored is None and description:
        channel = str(meta.get("channel") or "").strip()
        texts.insert(0, f"{title}\n{channel}\n{description[:_DESCRIPTION_CHARS]}")
    embedded = topics.vectors_within(viewer.runtime, texts, _EMBED_WAIT_SEC)
    return found + [v for v in embedded if v is not None]


class _Sources:
    """Videos as list entries, read when they are reached, without the ones a
    restricted member may not see.

    A downloaded video is judged as the library judges it
    (``parental.video_allowed``, which its entry, without a channel URL, cannot
    be), any other by its channel's URL or name.
    """

    def __init__(self, session: Session, allowed: parental.AllowList | None) -> None:
        self._session = session
        self._allowed = allowed
        self._library = _LibraryIds(session)

    def _downloaded(self, video: Video | None) -> ChannelFeedEntry | None:
        if (
            video is None
            or video.needs_review
            or not parental.video_allowed(self._allowed, video)
        ):
            return None
        return _library_entry(video)

    def entries(self, cands: Iterable[Candidate]) -> Iterator[ChannelFeedEntry]:
        """``cands``, as they are now: the ranking they come from is kept for a
        while, and one may have been downloaded, deleted or found to be
        unplayable since. Read a few at a time, not one by one."""
        for some in batched(cands, _READ_AT_ONCE, strict=False):
            ids = [c.video_id for c in some if c.video_id is not None]
            videos = {
                v.id: v
                for v in self._session.exec(select(Video).where(col(Video.id).in_(ids)))
            }
            found = [c.yt_id for c in some if c.video_id is None and c.yt_id]
            self._library.read(found)
            gone = unplayable(self._session, found)
            for c in some:
                if c.video_id is not None:
                    downloaded = self._downloaded(videos.get(c.video_id))
                    if downloaded is not None:
                        yield downloaded
                    continue
                entry = stream_entry(c)
                if c.yt_id in gone or not parental.entry_allowed(self._allowed, entry):
                    continue
                lib = self._library.get(c.yt_id) if c.yt_id else None
                if lib is not None:
                    entry.in_library = True
                    entry.video_id, entry.library_height_px = lib
                yield entry

    def uploads(
        self, channel: str, channel_url: str, youtube_id: str, limit: int
    ) -> Iterator[ChannelFeedEntry]:
        """The channel's videos, newest first: downloaded, then its video list."""
        if channel:
            for video in self._session.exec(
                select(Video)
                .where(
                    col(Video.channel) == channel,
                    Video.needs_review == False,  # noqa: E712 - SQL column comparison, not a Python truth test
                )
                .order_by(col(Video.published_at).desc(), col(Video.id).desc())
                .limit(limit)
            ).all():
                found = self._downloaded(video)
                if found is not None:
                    yield found
        if channel_url:
            rows, name = catalog_query.visible_channel_videos(
                self._session, channel_url, limit=limit, exclude_yt_ids={youtube_id}
            )
            for row in rows:
                entry = _catalog_entry(row, name or channel or None, self._library)
                if parental.entry_allowed(self._allowed, entry):
                    yield entry
