"""Whether a file in the import queue is one Horde already has, by its content.

``duplicate_groups`` compares what is known about library videos (YouTube id, title,
length); a file waiting for review has little of that yet, but the same video
uploaded twice is the same bytes.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from sqlmodel import Session, col, or_, select

from ..context import get_paths
from ..models import Video

logger = logging.getLogger(__name__)

_SAMPLES = 5
_SAMPLE_BYTES = 256 * 1024


def _digest(path: Path) -> bytes | None:
    """Files are many GB on slow disks: the size and parts from start to end."""
    try:
        size = path.stat().st_size
        digest = hashlib.sha256(str(size).encode())
        last = max(size - _SAMPLE_BYTES, 0)
        with path.open("rb") as file:
            for i in range(_SAMPLES):
                file.seek(last * i // (_SAMPLES - 1))
                digest.update(file.read(_SAMPLE_BYTES))
    except OSError:
        logger.debug("could not read %s to compare it", path, exc_info=True)
        return None
    return digest.digest()


def find_same_file(session: Session, video: Video) -> Video | None:
    """The video with the same content as ``video``: one in the library, or else
    the one that has waited for review longest, if longer than ``video``."""
    if not video.file_size:
        return None
    others = session.exec(
        select(Video)
        .where(
            Video.file_size == video.file_size,
            Video.id != video.id,
            or_(col(Video.needs_review).is_(False), col(Video.id) < video.id),
        )
        .order_by(col(Video.needs_review), col(Video.id))
    ).all()
    if not others:
        return None
    root = get_paths().downloads
    own = _digest(root / video.file_path)
    if own is None:
        return None
    return next((v for v in others if _digest(root / v.file_path) == own), None)
