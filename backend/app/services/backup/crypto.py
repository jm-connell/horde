"""Encrypt a backup's data part with a passphrase.

The key comes from ``hashlib.scrypt`` over the passphrase and a random salt.
The data is cut into records of ``chunk_size`` plaintext bytes, each sealed with
AES-256-GCM::

    record i = AESGCM(key).encrypt(nonce_i, plaintext_i, aad_i)  # + 16-byte tag
    nonce_i  = nonce_prefix (4 bytes) || i (8 bytes, big-endian)
    aad_i    = b"horde-backup-v1" || i (8 bytes, big-endian) || final (1 byte)

Every record but the last holds exactly ``chunk_size`` bytes; the last one is
flagged final and holds fewer (none, for an exact multiple). A reordered,
truncated, extended or altered stream therefore fails to decrypt instead of
restoring in part. Nothing here is secret: the parameters go in the manifest.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import unicodedata
from dataclasses import asdict, dataclass
from typing import IO, Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import BackupInvalid, WrongPassphrase

__all__ = [
    "EncryptingWriter",
    "EncryptionInfo",
    "WrongPassphrase",
    "decrypt_to",
    "derive_key",
    "new_info",
]

_AAD_PREFIX = b"horde-backup-v1"
_TAG = 16
_MAXMEM = 64 * 1024 * 1024
# A backup file comes from outside: bound what its manifest can make us allocate.
_MAX_N = 2**20
_MAX_R = 32
_MAX_P = 16
_MIN_CHUNK = 1 << 10
_MAX_CHUNK = 16 << 20


@dataclass(kw_only=True)
class EncryptionInfo:
    kdf: str = "scrypt"
    n: int = 2**15
    r: int = 8
    p: int = 1
    #: Base64; 16 random bytes per backup, so every backup has its own key.
    salt: str
    cipher: str = "aes-256-gcm"
    chunk_size: int = 1 << 20
    #: Base64, 4 random bytes.
    nonce_prefix: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> EncryptionInfo:
        try:
            info = cls(
                kdf=raw["kdf"],
                n=raw["n"],
                r=raw["r"],
                p=raw["p"],
                salt=raw["salt"],
                cipher=raw["cipher"],
                chunk_size=raw["chunk_size"],
                nonce_prefix=raw["nonce_prefix"],
            )
            ints = (info.n, info.r, info.p, info.chunk_size)
            if not all(type(v) is int for v in ints):
                raise ValueError("not a number")
            if info.kdf != "scrypt" or info.cipher != "aes-256-gcm":
                raise ValueError("unknown kdf or cipher")
            if not (2 <= info.n <= _MAX_N and info.n & (info.n - 1) == 0):
                raise ValueError("bad scrypt n")
            if not (1 <= info.r <= _MAX_R and 1 <= info.p <= _MAX_P):
                raise ValueError("bad scrypt r or p")
            # OpenSSL's scrypt refuses (hashlib raises) n >= 2**(16r), and
            # anything that would allocate more than maxmem.
            if info.n >= 1 << (16 * info.r):
                raise ValueError("scrypt n too large for r")
            if 128 * info.r * (info.n + info.p + 2) > _MAXMEM:
                raise ValueError("scrypt would need too much memory")
            if not _MIN_CHUNK <= info.chunk_size <= _MAX_CHUNK:
                raise ValueError("bad chunk size")
            if len(_b64(info.salt)) < 16 or len(_b64(info.nonce_prefix)) != 4:
                raise ValueError("bad salt or nonce prefix")
        except (KeyError, TypeError, ValueError) as exc:
            raise BackupInvalid("The backup's encryption settings are damaged") from exc
        return info


def _b64(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("not base64") from exc


def new_info() -> EncryptionInfo:
    return EncryptionInfo(
        salt=base64.b64encode(os.urandom(16)).decode(),
        nonce_prefix=base64.b64encode(os.urandom(4)).decode(),
    )


def derive_key(passphrase: str, info: EncryptionInfo) -> bytes:
    # The same passphrase typed on another system may arrive in another
    # Unicode normal form (macOS input is often decomposed).
    secret = unicodedata.normalize("NFC", passphrase).encode()
    return hashlib.scrypt(
        secret,
        salt=_b64(info.salt),
        n=info.n,
        r=info.r,
        p=info.p,
        maxmem=_MAXMEM,
        dklen=32,
    )


def _nonce(prefix: bytes, index: int) -> bytes:
    return prefix + index.to_bytes(8, "big")


def _aad(index: int, final: bool) -> bytes:
    return _AAD_PREFIX + index.to_bytes(8, "big") + (b"\x01" if final else b"\x00")


class EncryptingWriter:
    """A write-only stream that seals what it is given into records on ``out``.

    ``close()`` writes the final record; it does not close ``out``."""

    def __init__(self, out: IO[bytes], key: bytes, info: EncryptionInfo) -> None:
        self._out = out
        self._aead = AESGCM(key)
        self._prefix = _b64(info.nonce_prefix)
        self._chunk = info.chunk_size
        self._buffer = bytearray()
        self._index = 0
        self._closed = False

    def _seal(self, plaintext: bytes, final: bool) -> None:
        index = self._index
        sealed = self._aead.encrypt(
            _nonce(self._prefix, index), plaintext, _aad(index, final)
        )
        self._out.write(sealed)
        self._index += 1

    def write(self, data: bytes) -> int:
        if self._closed:
            raise ValueError("write to a closed EncryptingWriter")
        self._buffer += data
        while len(self._buffer) >= self._chunk:
            self._seal(bytes(self._buffer[: self._chunk]), final=False)
            del self._buffer[: self._chunk]
        return len(data)

    def flush(self) -> None:
        """Records have a fixed size: what is buffered waits for more or for close()."""

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._seal(bytes(self._buffer), final=True)
        self._buffer = bytearray()


def _read_full(src: IO[bytes], size: int) -> bytes:
    parts = []
    while size > 0:
        part = src.read(size)
        if not part:
            break
        parts.append(part)
        size -= len(part)
    return b"".join(parts)


def decrypt_to(
    src: IO[bytes], dest: IO[bytes], passphrase: str, info: EncryptionInfo
) -> None:
    """Decrypt ``src`` into ``dest``, writing each record only once it verified.

    Raises ``WrongPassphrase`` when the first record does not open, and
    ``BackupInvalid`` for any later failure; ``dest`` then holds a prefix the
    caller must throw away.
    """
    aead = AESGCM(derive_key(passphrase, info))
    prefix = _b64(info.nonce_prefix)
    record_size = info.chunk_size + _TAG
    index = 0
    while True:
        record = _read_full(src, record_size)
        final = len(record) < record_size
        if final and len(record) < _TAG:
            raise BackupInvalid("The backup's encrypted data is cut short")
        try:
            plaintext = aead.decrypt(_nonce(prefix, index), record, _aad(index, final))
        except InvalidTag as exc:
            if index == 0:
                raise WrongPassphrase("Wrong passphrase") from exc
            raise BackupInvalid("The backup's encrypted data is damaged") from exc
        dest.write(plaintext)
        index += 1
        # A short read is the end of ``src``: bytes after a final record would
        # have filled it, made it a full record and failed its tag.
        if final:
            return
