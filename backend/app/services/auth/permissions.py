"""What a member may do. Administrators may do everything.

The names are stable API: they are stored in ``users.permissions`` (a JSON list),
returned by ``/api/auth/state`` and used by the SPA to hide controls. Only add to
the table; never rename.

Not grantable, admin only: user management, server-wide settings, AI provider
configuration and worker control, factory reset, library-wide compatibility
conversion, background and font management, and forcing an update check.
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Permission:
    name: str
    label: str
    description: str
    default: bool


# Descriptions are a few words; docs/ops/authentication.md has all of it.
PERMISSION_TABLE: tuple[Permission, ...] = (
    Permission(
        "delete_videos",
        "Delete videos",
        "Their files too.",
        False,
    ),
    Permission(
        "download",
        "Download and import",
        "Adds videos to the library.",
        True,
    ),
    Permission(
        "offline_download",
        "Save for offline",
        "On their own phone or computer.",
        True,
    ),
    Permission(
        "edit_metadata",
        "Edit details",
        "Titles, notes, tags and thumbnails.",
        True,
    ),
    Permission(
        "manage_playlists",
        "Manage playlists",
        "Shared ones. Everyone has their own.",
        True,
    ),
    Permission(
        "use_ai",
        "Use AI",
        "Can cost money.",
        True,
    ),
    Permission(
        "manage_subscriptions",
        "Manage subscriptions",
        "Their own channels.",
        True,
    ),
    Permission(
        "manage_ask",
        "Manage channel indexing",
        "For Ask. Takes hours and disk space.",
        False,
    ),
)

ALL_PERMISSIONS: frozenset[str] = frozenset(p.name for p in PERMISSION_TABLE)
DEFAULT_PERMISSIONS: frozenset[str] = frozenset(
    p.name for p in PERMISSION_TABLE if p.default
)


class UnknownPermission(ValueError):
    pass


def validate(names: list[str] | set[str] | frozenset[str]) -> frozenset[str]:
    unknown = sorted(set(names) - ALL_PERMISSIONS)
    if unknown:
        raise UnknownPermission(f"Unknown permission: {', '.join(unknown)}")
    return frozenset(names)


def dump(names: frozenset[str] | set[str]) -> str:
    return json.dumps(sorted(names))


def parse(raw: str | None) -> frozenset[str]:
    """Granted names from the stored JSON; unknown or corrupt entries are ignored."""
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return frozenset()
    if not isinstance(value, list):
        return frozenset()
    return frozenset(str(v) for v in value) & ALL_PERMISSIONS
