"""Every event a notification target can subscribe to.

This registry is the one place an event is declared: its name, the label and
description the Settings screen shows (it reads them from ``GET /api/notifications``),
whether a new target subscribes to it by default, and whether a burst of it is
folded into one summary. To add an event, add an ``EventSpec`` here, emit it with
``notifications.emit("<name>", {...})`` and teach ``render.py`` its wording.
"""

from __future__ import annotations

from dataclasses import dataclass

DOWNLOAD_FAILED = "download_failed"
DOWNLOAD_COMPLETED = "download_completed"
QUEUE_HELD = "queue_held"
UPDATE_AVAILABLE = "update_available"
UPDATE_FAILED = "update_failed"
CHANNEL_LIVE = "channel_live"
LOGIN_FAILURES = "login_failures"
NEW_DEVICE_SIGN_IN = "new_device_sign_in"
BACKUP_FAILED = "backup_failed"

#: ``download_completed``: only count jobs Horde queued by itself (channel
#: auto-download, subscribed playlists), not ones somebody watched happen.
ONLY_AUTOMATIC = "only_automatic"


@dataclass(frozen=True)
class EventOption:
    """A yes/no choice a target makes about one event."""

    key: str
    label: str
    description: str
    default: bool


@dataclass(frozen=True)
class EventSpec:
    name: str
    label: str
    #: Subscribed to by a newly added target.
    default: bool
    #: Only what the label does not say.
    description: str = ""
    #: A burst becomes one summary per target per minute instead of one message each.
    coalesce: bool = False
    options: tuple[EventOption, ...] = ()


EVENTS: tuple[EventSpec, ...] = (
    EventSpec(
        DOWNLOAD_FAILED,
        "Download failed",
        default=True,
        coalesce=True,
    ),
    EventSpec(
        DOWNLOAD_COMPLETED,
        "Download finished",
        default=False,
        coalesce=True,
        options=(
            EventOption(
                ONLY_AUTOMATIC,
                "Only automatic downloads",
                "Not the ones you queued yourself.",
                default=True,
            ),
        ),
    ),
    EventSpec(
        QUEUE_HELD,
        "Downloads paused for disk space",
        default=True,
    ),
    EventSpec(
        UPDATE_AVAILABLE,
        "Update available",
        default=False,
    ),
    EventSpec(
        UPDATE_FAILED,
        "Update failed",
        default=True,
    ),
    EventSpec(
        BACKUP_FAILED,
        "Backup failed",
        default=True,
    ),
    EventSpec(
        CHANNEL_LIVE,
        "Subscribed channel went live",
        default=False,
        coalesce=True,
    ),
    EventSpec(
        LOGIN_FAILURES,
        "Failed sign-ins",
        description="Many for one account within an hour.",
        default=True,
    ),
    EventSpec(
        NEW_DEVICE_SIGN_IN,
        "Sign-in from a new device",
        description="For every account on the server.",
        default=False,
    ),
)

_BY_NAME = {spec.name: spec for spec in EVENTS}

EVENT_NAMES: frozenset[str] = frozenset(_BY_NAME)
OPTION_KEYS: frozenset[str] = frozenset(o.key for s in EVENTS for o in s.options)


def get(name: str) -> EventSpec | None:
    return _BY_NAME.get(name)


def default_events() -> list[str]:
    return [spec.name for spec in EVENTS if spec.default]


def default_options() -> dict[str, bool]:
    return {o.key: o.default for spec in EVENTS for o in spec.options}
