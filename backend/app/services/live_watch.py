"""Broadcasts a user watched while they were live.

A live watch is not history: there is no position to resume, so nothing goes to
``user_stream_state`` and History does not list it. ``user_live_watch`` only
keeps when the user last watched each broadcast live, because the same video
goes on as a recording once the broadcast ends. Opened again soon after (a
reload to see whether the stream is back, a sidebar that still lists it as
live), the recording plays from the start, and it would join Continue watching
as a video left part-way although the user saw it as it happened.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, exists, func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped
from sqlmodel import Session, col

from ..models import UserLiveWatch

#: A recording played within this long of watching its broadcast live still
#: belongs to that watch. Longer than the 20 minutes a broadcast that ended can
#: stay listed as live (``services/live/directory.py``). Played later, it is a
#: finished stream the user came back to: a recording like any other.
FOLLOW_ON = timedelta(minutes=30)


def record(session: Session, user_id: int, yt_id: str, now: datetime) -> None:
    """Note that ``user_id`` is watching the broadcast ``yt_id`` live."""
    session.execute(
        sqlite_insert(UserLiveWatch)
        .values(user_id=user_id, yt_id=yt_id, watched_at=now)
        .on_conflict_do_update(
            index_elements=["user_id", "yt_id"], set_={"watched_at": now}
        )
    )
    session.commit()


def followed(
    user_id: int, yt_id: Mapped[Any], watched_at: Mapped[Any]
) -> ColumnElement[bool]:
    """SQL: a watch of ``yt_id`` at ``watched_at`` belongs to the user's live
    watch of that broadcast (``FOLLOW_ON``), so it is not one to continue."""
    return exists().where(
        col(UserLiveWatch.user_id) == user_id,
        col(UserLiveWatch.yt_id) == yt_id,
        func.julianday(watched_at)
        <= func.julianday(col(UserLiveWatch.watched_at))
        + FOLLOW_ON / timedelta(days=1),
    )
