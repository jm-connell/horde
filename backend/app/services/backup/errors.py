"""Errors a backup file can raise when it is read (shown to the user as they are)."""

from __future__ import annotations


class BackupInvalid(ValueError):
    """The file is not a Horde backup, or it is damaged."""


class WrongPassphrase(ValueError):
    """The passphrase does not open this backup."""
