"""What ``/api/health`` adds to the last failed YouTube request when it is read.

``ytdlp_common.record_extract_failure`` stores what the failing caller knew. Many
callers (comments, Ask captions, chat replay) pass only a URL, so the video's title
and channel are looked up here in what Horde already has, without asking YouTube.
For a failure that made Horde back off, ``retry_at`` says when the paused YouTube
work resumes.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from ..models import (
    ChannelCatalog,
    ChannelCatalogVideo,
    DiscoveryVideo,
    KbChannel,
    KbVideo,
    Video,
)
from .subtitle_retry import INTER_FETCH_SEC
from .url_clean import youtube_video_id
from .ytdlp_common import ERROR_KIND_BOT, ERROR_KIND_POT, ERROR_KIND_RATE_LIMIT

if TYPE_CHECKING:
    from ..context import AppContext

#: Failures after which the YouTube workers pause (comments, chat replay,
#: captions, channel lists, Recommended, live checks all back off on these).
PAUSING_KINDS = frozenset({ERROR_KIND_RATE_LIMIT, ERROR_KIND_BOT, ERROR_KIND_POT})


def youtube_resume_at(ctx: AppContext) -> datetime | None:
    """When the last of Horde's paused YouTube work resumes; None when none is paused.

    Each worker keeps its own back-off; this is the latest end among them.
    """
    waits = [
        ctx.comments.seconds_paused(),
        ctx.catalog_pause.seconds_paused(),
        ctx.chat_replay.seconds_paused(),
        ctx.discovery.paused_until - time.monotonic(),
        ctx.live.directory.paused_until - time.time(),
    ]
    caption_block = ctx.timedtext.seconds_blocked()
    # The caption retry worker also blocks this long between two fetches: that is
    # pacing, not a back-off.
    if caption_block > INTER_FETCH_SEC:
        waits.append(caption_block)
    longest = max(waits)
    if longest <= 0:
        return None
    return datetime.now(UTC) + timedelta(seconds=longest)


def known_video(session: Session, yt_id: str) -> tuple[str | None, str | None]:
    """(title, channel) of a YouTube video from the library or a stored listing."""
    queries = (
        select(Video.title, Video.channel).where(col(Video.youtube_id) == yt_id),
        select(KbVideo.title, KbChannel.channel_name)
        .join(KbChannel, col(KbChannel.id) == col(KbVideo.kb_channel_id))
        .where(col(KbVideo.yt_id) == yt_id),
        select(ChannelCatalogVideo.title, ChannelCatalog.channel_name)
        .join(
            ChannelCatalog,
            col(ChannelCatalog.id) == col(ChannelCatalogVideo.catalog_id),
        )
        .where(col(ChannelCatalogVideo.yt_id) == yt_id),
        select(DiscoveryVideo.title, DiscoveryVideo.channel).where(
            col(DiscoveryVideo.yt_id) == yt_id
        ),
    )
    for query in queries:
        row = session.exec(query.limit(1)).first()
        if row is not None and row[0]:
            return row[0], row[1]
    return None, None


def describe(ctx: AppContext, failure: dict[str, Any]) -> dict[str, Any]:
    """``failure`` with ``retry_at`` and the video's ``title`` and ``channel``."""
    out = dict(failure)
    resume = youtube_resume_at(ctx) if failure.get("kind") in PAUSING_KINDS else None
    out["retry_at"] = resume.isoformat() if resume else None
    yt_id = youtube_video_id(str(failure.get("url") or ""))
    if yt_id:
        with ctx.session() as session:
            title, channel = known_video(session, yt_id)
        out["title"] = title or failure.get("title")
        out["channel"] = channel or failure.get("channel")
    return out
