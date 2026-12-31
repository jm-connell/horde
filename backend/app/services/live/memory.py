"""When each followed channel was last checked and last live, kept over a restart.

Without it every channel would be new to the live checks after a restart, and the
ones that stream would wait for their turn among all the others. A small JSON file
in ``DATA_DIR``; losing it only costs one round of checks.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ...context import get_paths
from .directory import ChannelLiveState, LiveDirectory

logger = logging.getLogger(__name__)


def path() -> Path:
    return get_paths().data / "live_channels.json"


def load(directory: LiveDirectory) -> None:
    """Put what is remembered into ``directory`` (nothing is live in it yet)."""
    try:
        kept = json.loads(path().read_text(encoding="utf-8"))
        states = [
            ChannelLiveState(
                channel_url=str(url),
                channel_name=None,
                broadcast=None,
                checked_at=float(checked_at),
                last_live_at=None if last_live_at is None else float(last_live_at),
            )
            for url, (checked_at, last_live_at) in kept.items()
        ]
    except FileNotFoundError:
        return
    except OSError, ValueError, TypeError, AttributeError:
        logger.warning("ignoring an unreadable %s", path(), exc_info=True)
        return
    directory.seed(states)


def save(directory: LiveDirectory) -> None:
    kept = {s.channel_url: (s.checked_at, s.last_live_at) for s in directory.states()}
    try:
        path().write_text(json.dumps(kept), encoding="utf-8")
    except OSError:
        logger.warning("could not write %s", path(), exc_info=True)
