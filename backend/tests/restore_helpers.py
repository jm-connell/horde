"""Shared steps of the restore tests: back up install A (the ``init_db``
fixture), then restore it into install B (the ``install_b`` fixture) the way a
restart would: ``prepare``, ``start``, ``apply_pending``, ``init_db``,
``finish_pending``."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app import context
from app.database import init_db as migrate
from app.services.backup.archive import MediaMode, write_archive
from app.services.backup.restore import apply_pending, finish_pending, prepare, start


@contextmanager
def active(ctx: context.AppContext) -> Iterator[None]:
    previous = context.activate(ctx)
    try:
        yield
    finally:
        context.deactivate(previous)


def backup_of_a(
    init_db: dict[str, Any],
    tmp_path: Path,
    mode: MediaMode = "none",
    *,
    archive: Path | None = None,
    media_in_archive: bool = True,
) -> Path:
    archive = archive or tmp_path / "a-backup.zip"
    with archive.open("wb") as out:
        write_archive(
            out,
            engine=init_db["engine"],
            paths=init_db["ctx"].paths,
            mode=mode,
            media_in_archive=media_in_archive,
        )
    return archive


def stage(
    archive: Path, b: context.AppContext, *, delete_archive_after: bool = False
) -> None:
    with active(b):
        prepared = prepare(
            archive, None, paths=b.paths, delete_archive_after=delete_archive_after
        )
        start(b.paths, prepared, requested_by="alice")


def restart(b: context.AppContext) -> None:
    """What the next start does with a staged restore (``lifespan`` makes the
    data folders before it applies one)."""
    with active(b):
        # A start is a new process: nothing holds the database open while the
        # restore swaps it (Windows refuses to move an open file).
        b.engine.dispose()
        b.paths.ensure()
        apply_pending(b.paths)
        b.engine.dispose()
        migrate(b.engine)
        finish_pending(b.engine, b.paths)
