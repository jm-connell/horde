"""Passphrase encryption of a backup's data part (``services/backup/crypto.py``)."""

from __future__ import annotations

import io
import json
import os
import zipfile

import pytest

from app.services.backup.archive import Manifest, write_archive
from app.services.backup.crypto import (
    EncryptingWriter,
    EncryptionInfo,
    WrongPassphrase,
    decrypt_to,
    derive_key,
    new_info,
)
from app.services.backup.errors import BackupInvalid

_CHUNK = 1 << 20
_RECORD = _CHUNK + 16
#: The passphrase the tests encrypt with.
_WORDS = "correct horse"


def _encrypt(data: bytes, passphrase: str = _WORDS) -> tuple[bytes, EncryptionInfo]:
    info = new_info()
    out = io.BytesIO()
    writer = EncryptingWriter(out, derive_key(passphrase, info), info)
    # Uneven writes, as zipfile makes them.
    for start in range(0, len(data), 300_001):
        writer.write(data[start : start + 300_001])
    writer.close()
    return out.getvalue(), info


def _decrypt(blob: bytes, info: EncryptionInfo, passphrase: str = _WORDS) -> bytes:
    dest = io.BytesIO()
    decrypt_to(io.BytesIO(blob), dest, passphrase, info)
    return dest.getvalue()


def _records(blob: bytes) -> list[bytes]:
    return [blob[i : i + _RECORD] for i in range(0, len(blob), _RECORD)]


def test_round_trip():
    data = os.urandom(_CHUNK * 3 + _CHUNK // 2)
    blob, info = _encrypt(data)

    assert len(_records(blob)) == 4
    assert _decrypt(blob, info) == data


def test_exact_multiple_of_the_chunk_size_round_trips():
    data = os.urandom(_CHUNK * 2)
    blob, info = _encrypt(data)

    # Two full records, then an empty final record (just its tag).
    assert [len(r) for r in _records(blob)] == [_RECORD, _RECORD, 16]
    assert _decrypt(blob, info) == data


def test_wrong_passphrase_raises_wrong_passphrase():
    blob, info = _encrypt(b"hello")

    with pytest.raises(WrongPassphrase):
        _decrypt(blob, info, passphrase="nope")


def test_truncated_ciphertext_is_invalid_not_partial():
    data = os.urandom(_CHUNK * 2 + 10)
    blob, info = _encrypt(data)

    without_last_record = b"".join(_records(blob)[:-1])
    dest = io.BytesIO()
    with pytest.raises(BackupInvalid):
        decrypt_to(io.BytesIO(without_last_record), dest, _WORDS, info)
    # Only records that verified were written.
    assert dest.getvalue() == data[: _CHUNK * 2]

    with pytest.raises(BackupInvalid):
        _decrypt(blob[:-1], info)


def test_reordered_or_flipped_records_are_invalid():
    blob, info = _encrypt(os.urandom(_CHUNK * 3 + 5))
    records = _records(blob)

    swapped = records[1] + records[0] + b"".join(records[2:])
    with pytest.raises(WrongPassphrase):
        _decrypt(swapped, info)

    flipped = bytearray(blob)
    flipped[2 * _RECORD + 7] ^= 0x01
    with pytest.raises(BackupInvalid):
        _decrypt(bytes(flipped), info)


def test_bytes_after_the_final_record_are_invalid():
    blob, info = _encrypt(os.urandom(_CHUNK + 5))

    with pytest.raises(BackupInvalid):
        _decrypt(blob + b"x" * 40, info)


def test_hostile_kdf_parameters_are_refused():
    info = new_info().to_dict()

    for bad in ({"n": 2**30}, {"chunk_size": 1 << 30}, {"kdf": "md5"}, {"salt": "!"}):
        with pytest.raises(BackupInvalid):
            EncryptionInfo.from_dict({**info, **bad})
    assert EncryptionInfo.from_dict(json.loads(json.dumps(info))).to_dict() == info


def test_kdf_parameters_scrypt_cannot_run_are_refused():
    """Each value in range, together past scrypt's memory limit: hashlib would
    raise a bare ValueError (a 500) instead of "damaged"."""
    info = new_info().to_dict()

    for bad in ({"n": 2**20, "r": 32}, {"n": 2**17, "r": 8}, {"n": 2**18, "r": 1}):
        with pytest.raises(BackupInvalid):
            EncryptionInfo.from_dict({**info, **bad})


def test_encrypted_archive_hides_the_data_but_not_the_manifest(init_db, add_video):
    add_video()
    (init_db["data"] / "secret_key").write_bytes(b"K" * 32)
    out = io.BytesIO()

    write_archive(
        out,
        engine=init_db["engine"],
        paths=init_db["ctx"].paths,
        mode="none",
        passphrase=_WORDS,
    )

    raw = out.getvalue()
    zf = zipfile.ZipFile(io.BytesIO(raw))
    assert set(zf.namelist()) == {"manifest.json", "data.enc"}
    manifest = Manifest.from_json(zf.read("manifest.json"))
    assert manifest.encryption is not None
    assert manifest.encryption["kdf"] == "scrypt"
    assert manifest.counts["videos"] == 1
    assert b"SQLite format 3" not in raw

    info = EncryptionInfo.from_dict(manifest.encryption)
    inner = zipfile.ZipFile(io.BytesIO(_decrypt(zf.read("data.enc"), info)))
    assert {"horde.db", "secret_key"} <= set(inner.namelist())
    assert inner.read("secret_key") == b"K" * 32


def test_encrypted_video_backup_keeps_the_files_plain(init_db, add_video):
    add_video(file_path="imports/a.mp4", write_file=True)
    out = io.BytesIO()

    write_archive(
        out,
        engine=init_db["engine"],
        paths=init_db["ctx"].paths,
        mode="unrecoverable",
        passphrase=_WORDS,
    )

    zf = zipfile.ZipFile(io.BytesIO(out.getvalue()))
    assert set(zf.namelist()) == {"manifest.json", "data.enc", "media/imports/a.mp4"}
