"""Remembers for a few minutes where the servers asked in the background are.

yt-dlp opens new connections for every video it asks about, and each looks the
same names up again, so reading captions and channel lists in the background sent
a DNS server dozens of lookups a minute, for days (#275). Neither Python nor most
containers keep an answer. YouTube's own answers are good for about five minutes.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from typing import Any

TTL_SEC = 300.0

# Asked once or more for every video read in the background, besides youtube.com and
# the names under it: YouTube's stream lists and SponsorBlock.
_ALSO = frozenset({"manifest.googlevideo.com", "sponsor.ajay.app"})


def _is_kept(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    name = host.rstrip(".").lower()
    return name == "youtube.com" or name.endswith(".youtube.com") or name in _ALSO


class DnsCache:
    """``socket.getaddrinfo`` with those few names remembered. Failures are
    not: the next request asks again."""

    def __init__(self, real: Callable[..., Any]) -> None:
        self.real = real
        self._lock = threading.Lock()
        self._kept: dict[Any, tuple[Any, float]] = {}

    def __call__(self, host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        if not _is_kept(host):
            return self.real(host, port, *args, **kwargs)
        key = (host, port, args, tuple(sorted(kwargs.items())))
        with self._lock:
            kept = self._kept.get(key)
        if kept is not None and time.monotonic() - kept[1] < TTL_SEC:
            return list(kept[0])
        found = self.real(host, port, *args, **kwargs)
        with self._lock:
            self._kept[key] = (found, time.monotonic())
        return list(found)


def install() -> Callable[[], None]:
    """Use it for the whole process. Returns what takes it away again."""
    real = socket.getaddrinfo
    socket.getaddrinfo = DnsCache(real)

    def remove() -> None:
        socket.getaddrinfo = real

    return remove
