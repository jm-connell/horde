"""What the backup feature keeps in memory while Horde runs (``ctx.backup``)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .archive import MediaMode

#: What started a backup run.
RunReason = Literal["scheduled", "manual"]
#: The scheduled-backup block in ``app_settings.json``.
SETTINGS_KEY = "backup"


@dataclass
class MediaRestoreProgress:
    """The copy of a restored backup's video files back into the library."""

    total: int
    done: int
    failed: int
    #: The file being copied now.
    current: str | None
    #: Why the copy stopped before the end (it runs again at the next start).
    error: str | None = None
    #: The copy job is on (from when it is created until it ends): its videos
    #: count as "not queued" meanwhile, and must not be queued to download.
    running: bool = False


@dataclass(frozen=True)
class BackupRunResult:
    at: datetime
    ok: bool
    path: str | None
    size: int | None
    error: str | None


@dataclass(frozen=True)
class DownloadToken:
    """A browser download the admin asked for: single use, short lived."""

    created: float
    media: MediaMode
    passphrase: str | None = field(repr=False)


@dataclass
class BackupState:
    #: Held while a backup run writes to the backup folder.
    lock: threading.Lock = field(default_factory=threading.Lock)
    #: Held while a restore is prepared or started (one prepared restore at a time).
    restore_lock: threading.Lock = field(default_factory=threading.Lock)
    #: What a backup run is doing now ("scheduled", "manual"), or None.
    running: RunReason | None = None
    last: BackupRunResult | None = None
    media_progress: MediaRestoreProgress | None = None
    download_tokens: dict[str, DownloadToken] = field(default_factory=dict)
