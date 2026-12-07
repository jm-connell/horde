"""The library videos a test set is written from: captioned ones, spread over
the channels, newest first."""

from __future__ import annotations

import logging
from collections import deque
from typing import Any

from sqlmodel import Session, col, select

from ...models import Video, VideoStatus, require_id
from .. import library
from ..ai import text as ai_text

logger = logging.getLogger(__name__)

#: Fewer words than this is too little to write a summary key from.
MIN_CAPTION_WORDS = 300


def _entry(video: Video) -> dict[str, Any] | None:
    """``video`` as the test writer reads it, or None when its captions are
    missing, unreadable or too short."""
    # A manual track before an automatic one, English first.
    captions = ai_text.load_subtitle_text(video)
    words = len(captions.split())
    if words < MIN_CAPTION_WORDS:
        logger.debug(
            "Model tests: video %s left out of the sample (%d caption words)",
            video.id,
            words,
        )
        return None
    return {
        "id": str(require_id(video)),
        "title": video.title or "",
        "channel": video.channel or "",
        "description": video.description or "",
        "tags": library.parse_tags(video.tags),
        "captions": captions,
        "duration_sec": float(video.duration_sec or 0.0),
        "published": video.published_at.date().isoformat()
        if video.published_at
        else "",
    }


def pick_sample(session: Session, size: int) -> list[dict[str, Any]]:
    """Up to ``size`` captioned videos, one channel at a time in turn (the
    channel with the newest video first), each channel's newest first."""
    rows = session.exec(
        select(Video)
        .where(Video.status == VideoStatus.ready, Video.subtitles != "[]")
        .order_by(col(Video.added_at).desc(), col(Video.id).desc())
    ).all()
    channels: dict[str, deque[Video]] = {}
    for video in rows:
        channels.setdefault(video.channel or "", deque()).append(video)
    picked: list[dict[str, Any]] = []
    while channels and len(picked) < size:
        for channel in list(channels):
            waiting = channels[channel]
            while waiting:
                entry = _entry(waiting.popleft())
                if entry is not None:
                    picked.append(entry)
                    break
            if not waiting:
                del channels[channel]
            if len(picked) >= size:
                break
    return picked
