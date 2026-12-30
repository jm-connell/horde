"""Titles and descriptions that changed at the source after somebody wrote their own.

The watch page then offers to take the new one over, until it is answered. Only
the ids of those videos are kept, in the app settings: losing them costs one
offer, and that a title differs from the source's is no question by itself.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from ..models import Video, require_id
from . import app_settings

logger = logging.getLogger(__name__)

KEY = "source_changes"
Field = Literal["title", "description"]


def _ids(settings: dict[str, Any], field: Field) -> list[int]:
    kept = settings.get(KEY)
    ids = kept.get(field) if isinstance(kept, dict) else None
    return [i for i in ids if isinstance(i, int)] if isinstance(ids, list) else []


def _mark(video_id: int, field: Field, changed: bool) -> None:
    def updates(settings: dict[str, Any]) -> dict[str, Any]:
        kept = {f: _ids(settings, f) for f in ("title", "description")}
        kept[field] = [i for i in kept[field] if i != video_id]
        if changed:
            kept[field].append(video_id)
        return {KEY: kept}

    try:
        if is_open(video_id, field) != changed:
            app_settings.edit(updates)
    except app_settings.SettingsError, OSError:
        logger.warning("could not note a change of a video's %s", field, exc_info=True)


def is_open(video_id: int, field: Field) -> bool:
    """Whether the source's title or description changed and nobody has answered."""
    return video_id in _ids(app_settings.load(), field)


def answered(video_id: int, field: Field) -> None:
    _mark(video_id, field, False)


def read_title(video: Video, title: str) -> None:
    """Remember what the source calls the video now. The caller commits."""
    before, video.source_title = video.source_title, title
    if before and before != title and video.title_is_custom:
        _mark(require_id(video), "title", True)


def read_description(video: Video, description: str | None) -> None:
    before, video.source_description = video.source_description, description
    if (
        before is not None
        and before != (description or "")
        and video.description_is_custom
    ):
        _mark(require_id(video), "description", True)
