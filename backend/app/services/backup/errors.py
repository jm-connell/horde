"""Errors a backup file can raise when it is read (shown to the user as they are)."""

from __future__ import annotations


class BackupInvalid(ValueError):
    """The file is not a Horde backup, or it is damaged."""


class WrongPassphrase(ValueError):
    """The passphrase does not open this backup."""


class BackupTooNew(ValueError):
    """The backup's database comes from a newer Horde than this one."""

    def __init__(self, revision: str) -> None:
        super().__init__(
            "This backup was made by a newer version of Horde (database revision "
            f"{revision}). Update Horde, then restore it."
        )
        self.revision = revision
