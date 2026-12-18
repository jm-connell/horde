"""Writing a backup archive (``services/backup/archive.py``)."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import threading
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from app.services.backup.archive import (
    Manifest,
    MediaEntry,
    archive_name,
    estimate,
    remove_stale_snapshots,
    stream_archive,
    write_archive,
    write_media_member,
)
from app.services.backup.crypto import EncryptionInfo, decrypt_to

_SUBS = '[{"lang":"en","path":"A/2024/T [abcdefghijk].en.vtt","auto":false}]'


def _backup(init_db, mode: str) -> zipfile.ZipFile:
    out = io.BytesIO()
    write_archive(
        out,
        engine=init_db["engine"],
        paths=init_db["ctx"].paths,
        mode=mode,
    )
    return zipfile.ZipFile(io.BytesIO(out.getvalue()))


def _media_names(zf: zipfile.ZipFile) -> list[str]:
    return sorted(n for n in zf.namelist() if n.startswith("media/"))


def _two_videos(add_video):
    youtube = add_video(write_file=True)
    imported = add_video(file_path="imports/a.mp4", write_file=True)
    return youtube, imported


def test_data_only_backup_holds_the_database_settings_key_and_uploads(
    init_db, add_video, tmp_path
):
    add_video()
    data = init_db["data"]
    (data / "app_settings.json").write_text("{}")
    (data / "secret_key").write_bytes(b"k" * 32)
    (data / "thumbnails").mkdir(exist_ok=True)
    (data / "thumbnails" / "1.jpg").write_bytes(b"jpeg")

    zf = _backup(init_db, "none")

    names = zf.namelist()
    for expected in (
        "horde.db",
        "app_settings.json",
        "secret_key",
        "thumbnails/1.jpg",
        "manifest.json",
    ):
        assert expected in names
    assert names[-1] == "manifest.json"
    assert not _media_names(zf)
    assert Manifest.from_json(zf.read("manifest.json")).counts["videos"] == 1
    db_copy = tmp_path / "copy.db"
    db_copy.write_bytes(zf.read("horde.db"))
    with sqlite3.connect(db_copy) as conn:
        assert conn.execute("SELECT COUNT(*) FROM videos").fetchone() == (1,)


def _settings_in(raw: bytes, passphrase: str | None) -> dict:
    zf = zipfile.ZipFile(io.BytesIO(raw))
    if passphrase is None:
        return json.loads(zf.read("app_settings.json"))
    manifest = Manifest.from_json(zf.read("manifest.json"))
    assert manifest.encryption is not None
    inner = io.BytesIO()
    with zf.open("data.enc") as src:
        decrypt_to(
            src, inner, passphrase, EncryptionInfo.from_dict(manifest.encryption)
        )
    return json.loads(zipfile.ZipFile(inner).read("app_settings.json"))


@pytest.mark.parametrize(
    ("passphrase", "kept"), [(None, False), ("other", False), ("nas-pass", True)]
)
def test_the_scheduled_passphrase_goes_only_into_a_backup_sealed_with_it(
    init_db, passphrase, kept
):
    """Whoever can read a backup must not learn the scheduled backups'
    passphrase from it. One sealed with that passphrase keeps it (it tells its
    reader nothing new), so restoring a scheduled backup keeps encrypting."""
    settings = {
        "openrouter_api_key": "sk-or-1",
        "backup": {"dir": "/nas", "passphrase": "nas-pass"},
    }
    (init_db["data"] / "app_settings.json").write_text(json.dumps(settings))
    out = io.BytesIO()
    write_archive(
        out,
        engine=init_db["engine"],
        paths=init_db["ctx"].paths,
        mode="none",
        passphrase=passphrase,
    )

    archived = _settings_in(out.getvalue(), passphrase)

    assert archived["openrouter_api_key"] == "sk-or-1"
    assert archived["backup"]["dir"] == "/nas"
    assert ("passphrase" in archived["backup"]) is kept


def test_unrecoverable_mode_includes_only_videos_without_a_source(init_db, add_video):
    _two_videos(add_video)

    zf = _backup(init_db, "unrecoverable")

    assert _media_names(zf) == ["media/imports/a.mp4"]
    manifest = Manifest.from_json(zf.read("manifest.json"))
    assert manifest.media == [MediaEntry("imports/a.mp4", 256)]
    assert manifest.counts["unrecoverable"] == 1
    assert manifest.mode == "unrecoverable"


def test_all_mode_includes_every_file_and_its_subtitles(init_db, add_video):
    video = add_video(
        file_path="A/2024/T [abcdefghijk].mp4", subtitles=_SUBS, write_file=True
    )
    (init_db["downloads"] / "A/2024/T [abcdefghijk].en.vtt").write_text("WEBVTT\n")

    zf = _backup(init_db, "all")

    assert _media_names(zf) == [
        "media/A/2024/T [abcdefghijk].en.vtt",
        f"media/{video.file_path}",
    ]
    assert zf.getinfo(f"media/{video.file_path}").compress_type == zipfile.ZIP_STORED
    assert zf.getinfo("horde.db").compress_type == zipfile.ZIP_DEFLATED


def test_a_file_that_vanished_is_skipped_and_not_listed(init_db, add_video):
    add_video()  # a ready row whose file is not on disk

    zf = _backup(init_db, "all")

    assert not _media_names(zf)
    assert Manifest.from_json(zf.read("manifest.json")).media == []


def test_a_library_path_that_escapes_the_downloads_folder_is_never_read(
    init_db, add_video
):
    outside = init_db["data"].parent / "outside.mp4"
    outside.write_bytes(b"secret")
    add_video(file_path="../outside.mp4")

    zf = _backup(init_db, "all")

    assert not _media_names(zf)


def test_estimate_reports_each_mode(init_db, add_video):
    _two_videos(add_video)

    sizes = estimate(init_db["engine"], init_db["ctx"].paths)

    assert sizes["none"].videos == 0
    assert sizes["unrecoverable"].videos == 1
    assert sizes["all"].videos == 2
    assert sizes["all"].bytes > sizes["unrecoverable"].bytes > sizes["none"].bytes > 0


def test_streaming_writes_a_valid_zip_to_an_unseekable_sink(init_db, add_video):
    _two_videos(add_video)

    body = b"".join(
        stream_archive(engine=init_db["engine"], paths=init_db["ctx"].paths, mode="all")
    )

    zf = zipfile.ZipFile(io.BytesIO(body))
    assert zf.testzip() is None
    assert len(_media_names(zf)) == 2


def _leftover_snapshots(data: Path) -> list[Path]:
    return list(data.glob("*.backup-snapshot*"))


def test_cancelling_a_stream_removes_its_temp_snapshot(init_db, add_video):
    add_video(file_path="imports/big.mp4", write_file=True, file_bytes=b"x" * (9 << 20))
    stream = stream_archive(
        engine=init_db["engine"], paths=init_db["ctx"].paths, mode="all"
    )

    assert next(stream)
    stream.close()

    assert _leftover_snapshots(init_db["data"]) == []
    assert not [t for t in threading.enumerate() if t.name == "backup-stream"]


def test_a_stale_snapshot_from_a_crash_is_removed(init_db):
    stale = init_db["data"] / ".backup-snapshot-abc123.db"
    stale.write_bytes(b"x")
    (init_db["data"] / ".backup-snapshot-abc123.db-wal").write_bytes(b"x")

    remove_stale_snapshots(init_db["data"])

    assert _leftover_snapshots(init_db["data"]) == []


class _SparseSink:
    """An unseekable sink that turns runs of zeros into holes in ``f``."""

    _ZEROS = bytes(1 << 20)

    def __init__(self, f):
        self.f = f

    def write(self, data) -> int:
        n = len(data)
        if n <= len(self._ZEROS) and data == self._ZEROS[:n]:
            self.f.seek(n, os.SEEK_CUR)
        else:
            self.f.write(data)
        return n

    def flush(self) -> None:
        self.f.flush()


def _sparse_files_supported(folder: Path) -> bool:
    probe = folder / "probe"
    with probe.open("wb") as f:
        f.truncate(64 << 20)
    # Windows reports no block count: take its files as not sparse.
    blocks = getattr(probe.stat(), "st_blocks", None)
    sparse = blocks is not None and blocks * 512 < (64 << 20)
    probe.unlink()
    return sparse


@pytest.mark.slow
def test_zip64_member_over_4_gib(tmp_path):
    if not _sparse_files_supported(tmp_path):
        pytest.skip("needs a filesystem with sparse files")
    size = int(4.1 * (1 << 30))
    source = tmp_path / "big.bin"
    with source.open("wb") as f:
        f.truncate(size)
    target = tmp_path / "out.zip"

    with target.open("wb") as f, zipfile.ZipFile(_SparseSink(f), "w") as zf:
        written = write_media_member(zf, source, "media/big.bin", threading.Event())

    assert written == size
    assert zipfile.ZipFile(target).getinfo("media/big.bin").file_size == size


def test_archive_name_per_mode():
    when = datetime(2026, 12, 6, 4, 0, 1)
    assert archive_name("none", when) == "horde-backup-20261206-040001.zip"
    assert (
        archive_name("unrecoverable", when) == "horde-backup-20261206-040001-videos.zip"
    )
    assert archive_name("all", when) == "horde-backup-20261206-040001-all-videos.zip"


def test_a_manifest_that_is_not_a_horde_manifest_is_invalid():
    from app.services.backup.errors import BackupInvalid

    for raw in (b"not json", b"[]", b'{"format": 1}'):
        with pytest.raises(BackupInvalid):
            Manifest.from_json(raw)
