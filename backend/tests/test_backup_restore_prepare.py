"""Reading, validating and staging a backup for restore (``services/backup/restore.py``)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import zipfile
from collections import namedtuple
from pathlib import Path

import pytest

from app.services.backup.archive import write_archive
from app.services.backup.errors import BackupInvalid, BackupTooNew, WrongPassphrase
from app.services.backup.restore import (
    RESTORE_DIR,
    discard_prepared,
    inspect,
    load_prepared,
    prepare,
    scan_folder,
)

_WORDS = "correct horse"


def _backup(init_db, dest: Path, **kwargs) -> Path:
    kwargs.setdefault("mode", "none")
    with dest.open("wb") as out:
        write_archive(
            out, engine=init_db["engine"], paths=init_db["ctx"].paths, **kwargs
        )
    return dest


def _prepare(init_db, archive: Path, passphrase: str | None = None):
    return prepare(
        archive, passphrase, paths=init_db["ctx"].paths, delete_archive_after=False
    )


def _staged_dirs(init_db) -> list[Path]:
    return list((init_db["data"] / RESTORE_DIR).glob("staged-*"))


def _rebuilt(
    src: Path,
    dest: Path,
    *,
    drop: tuple[str, ...] = (),
    replace: dict[str, bytes] | None = None,
    extra: list[tuple[zipfile.ZipInfo | str, bytes]] | None = None,
) -> Path:
    """A copy of the archive ``src`` with members dropped, replaced or added."""
    replace = replace or {}
    with zipfile.ZipFile(src) as old, zipfile.ZipFile(dest, "w") as new:
        for info in old.infolist():
            if info.filename in drop:
                continue
            new.writestr(info, replace.get(info.filename, old.read(info)))
        for name, data in extra or []:
            new.writestr(name, data)
    return dest


def _edited_db(src: Path, tmp_path: Path, sql: str) -> bytes:
    """The ``horde.db`` of the archive ``src`` after running ``sql`` on a copy."""
    copy = tmp_path / "edit.db"
    with zipfile.ZipFile(src) as zf:
        copy.write_bytes(zf.read("horde.db"))
    with sqlite3.connect(copy) as conn:
        conn.executescript(sql)
    conn.close()
    return copy.read_bytes()


def test_prepare_stages_the_data_and_counts_it(init_db, add_video, tmp_path):
    add_video()
    archive = _backup(init_db, tmp_path / "b.zip")

    prepared = _prepare(init_db, archive)

    assert (prepared.staged_dir / "horde.db").is_file()
    assert prepared.counts["videos"] == 1
    assert prepared.media_found == 0
    assert prepared.media_missing == 0
    assert load_prepared(init_db["ctx"].paths, prepared.id) == prepared
    assert load_prepared(init_db["ctx"].paths, "other") is None


def test_prepare_counts_media_found_in_a_mirror_beside_the_archive(
    init_db, add_video, tmp_path
):
    add_video(file_path="imports/a.mp4", write_file=True)
    add_video(file_path="imports/b.mp4", write_file=True)
    archive = _backup(
        init_db, tmp_path / "b.zip", mode="unrecoverable", media_in_archive=False
    )
    mirror = tmp_path / "media" / "imports"
    mirror.mkdir(parents=True)
    shutil.copy(init_db["downloads"] / "imports/a.mp4", mirror / "a.mp4")

    prepared = _prepare(init_db, archive)

    assert prepared.media_found == 1
    assert prepared.media_missing == 1


def test_prepare_counts_media_in_the_archive(init_db, add_video, tmp_path):
    add_video(file_path="imports/a.mp4", write_file=True)
    archive = _backup(init_db, tmp_path / "b.zip", mode="all")

    prepared = _prepare(init_db, archive)

    assert (prepared.media_found, prepared.media_missing) == (1, 0)


def test_encrypted_backup_needs_the_right_passphrase(init_db, tmp_path):
    archive = _backup(init_db, tmp_path / "b.zip", passphrase=_WORDS)

    with pytest.raises(WrongPassphrase):
        _prepare(init_db, archive, None)
    with pytest.raises(WrongPassphrase):
        _prepare(init_db, archive, "bad")
    assert _staged_dirs(init_db) == []

    prepared = _prepare(init_db, archive, _WORDS)

    assert (prepared.staged_dir / "horde.db").is_file()
    assert not (prepared.staged_dir / "data.zip").exists()
    assert _WORDS not in (init_db["data"] / RESTORE_DIR / "prepared.json").read_text()


def _symlink_member() -> zipfile.ZipInfo:
    info = zipfile.ZipInfo("thumbnails/link")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info


def _corrupt_db(archive: Path, tmp_path: Path) -> bytes:
    with zipfile.ZipFile(archive) as zf:
        good = zf.read("horde.db")
    return good[:100] + os.urandom(len(good) - 100)


_HOSTILE = {
    "dotdot": lambda a, t: _rebuilt(a, t / "h.zip", extra=[("../evil", b"x")]),
    "absolute": lambda a, t: _rebuilt(a, t / "h.zip", extra=[("/abs", b"x")]),
    "media-dotdot": lambda a, t: _rebuilt(
        a, t / "h.zip", extra=[("media/../../evil", b"x")]
    ),
    "unknown-top": lambda a, t: _rebuilt(a, t / "h.zip", extra=[("evil.sh", b"x")]),
    "symlink": lambda a, t: _rebuilt(a, t / "h.zip", extra=[(_symlink_member(), b"/")]),
    "no-manifest": lambda a, t: _rebuilt(a, t / "h.zip", drop=("manifest.json",)),
    "future-format": lambda a, t: _rebuilt(
        a,
        t / "h.zip",
        replace={
            "manifest.json": json.dumps(
                {**json.loads(zipfile.ZipFile(a).read("manifest.json")), "format": 99}
            ).encode()
        },
    ),
    "no-database": lambda a, t: _rebuilt(a, t / "h.zip", drop=("horde.db",)),
    "corrupt-database": lambda a, t: _rebuilt(
        a, t / "h.zip", replace={"horde.db": _corrupt_db(a, t)}
    ),
    "escaping-file-path": lambda a, t: _rebuilt(
        a,
        t / "h.zip",
        replace={
            "horde.db": _edited_db(
                a, t, "UPDATE videos SET file_path = '../../etc/passwd';"
            )
        },
    ),
    "not-a-zip": lambda a, t: (t / "h.zip").write_bytes(b"PK nope") and t / "h.zip",
}


@pytest.mark.parametrize("case", sorted(_HOSTILE))
def test_hostile_archives_are_refused_before_anything_is_written(
    init_db, add_video, tmp_path, case
):
    add_video()
    archive = _backup(init_db, tmp_path / "b.zip")
    hostile = _HOSTILE[case](archive, tmp_path)

    with pytest.raises(BackupInvalid):
        _prepare(init_db, hostile)

    assert _staged_dirs(init_db) == []
    assert not (init_db["data"].parent / "evil").exists()


def test_a_newer_schema_is_refused(init_db, tmp_path):
    archive = _backup(init_db, tmp_path / "b.zip")
    future = _rebuilt(
        archive,
        tmp_path / "future.zip",
        replace={
            "horde.db": _edited_db(
                archive,
                tmp_path,
                "UPDATE alembic_version SET version_num='9999_future';",
            )
        },
    )

    with pytest.raises(BackupTooNew) as raised:
        _prepare(init_db, future)
    assert raised.value.revision == "9999_future"
    assert _staged_dirs(init_db) == []

    pre_alembic = _rebuilt(
        archive,
        tmp_path / "old.zip",
        replace={
            "horde.db": _edited_db(archive, tmp_path, "DROP TABLE alembic_version;")
        },
    )
    assert (_prepare(init_db, pre_alembic).staged_dir / "horde.db").is_file()


def test_not_enough_space_is_refused(init_db, tmp_path, monkeypatch):
    archive = _backup(init_db, tmp_path / "b.zip")
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: usage(10, 9, 1))

    with pytest.raises(BackupInvalid, match="space"):
        _prepare(init_db, archive)
    assert _staged_dirs(init_db) == []


def test_a_new_prepare_replaces_the_earlier_one(init_db, tmp_path):
    archive = _backup(init_db, tmp_path / "b.zip")
    first = _prepare(init_db, archive)

    second = _prepare(init_db, archive)

    assert not first.staged_dir.exists()
    assert _staged_dirs(init_db) == [second.staged_dir]
    assert load_prepared(init_db["ctx"].paths, first.id) is None


def test_discarding_removes_the_staged_files_and_an_uploaded_archive(init_db, tmp_path):
    archive = _backup(init_db, tmp_path / "upload.zip")
    prepared = prepare(
        archive, None, paths=init_db["ctx"].paths, delete_archive_after=True
    )

    discard_prepared(init_db["ctx"].paths)

    assert not prepared.staged_dir.exists()
    assert not archive.exists()
    assert load_prepared(init_db["ctx"].paths, prepared.id) is None


def test_scan_folder_lists_only_valid_backups_newest_first(init_db, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    older = _backup(init_db, folder / "a.zip")
    newer = _backup(init_db, folder / "b.zip")
    with zipfile.ZipFile(folder / "notes.zip", "w") as zf:
        zf.writestr("notes.txt", "hello")
    (folder / "broken.zip").write_bytes(b"not a zip")
    before = sorted(p.name for p in folder.iterdir())

    found = scan_folder(folder)

    assert [f.path for f in found] == [newer, older]
    assert found[0].manifest.created_at > found[1].manifest.created_at
    assert found[0].size == newer.stat().st_size
    assert inspect(newer) == found[0].manifest
    assert sorted(p.name for p in folder.iterdir()) == before
