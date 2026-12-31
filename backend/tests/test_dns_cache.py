"""The names asked for in the background are looked up once in a while, not for every
request (#275)."""

import socket

import pytest

from app.services import dns_cache


@pytest.fixture
def asked(monkeypatch) -> list[str]:
    seen: list[str] = []

    def lookup(host, port, *_args, **_kwargs):
        seen.append(host)
        if host == "gone.youtube.com":
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return seen


def test_youtube_is_looked_up_once_in_five_minutes(asked, monkeypatch):
    now = 1000.0
    monkeypatch.setattr(dns_cache.time, "monotonic", lambda: now)
    before = socket.getaddrinfo
    remove = dns_cache.install()
    try:
        first = socket.getaddrinfo("www.youtube.com", 443, 0, socket.SOCK_STREAM)
        for _ in range(20):
            again = socket.getaddrinfo("www.youtube.com", 443, 0, socket.SOCK_STREAM)
            assert again == first
        assert asked == ["www.youtube.com"]
        now += dns_cache.TTL_SEC
        socket.getaddrinfo("www.youtube.com", 443, 0, socket.SOCK_STREAM)
        assert asked == ["www.youtube.com"] * 2

        del asked[:]
        for _ in range(3):
            socket.getaddrinfo("manifest.googlevideo.com", 443)
            socket.getaddrinfo("sponsor.ajay.app", 443)
        assert asked == ["manifest.googlevideo.com", "sponsor.ajay.app"]

        # Other names, and failures, are asked about every time.
        del asked[:]
        for host in ("rr1.googlevideo.com", "notyoutube.com", "gone.youtube.com"):
            for _ in range(2):
                try:
                    socket.getaddrinfo(host, 443)
                except socket.gaierror:
                    assert host == "gone.youtube.com"
        assert len(asked) == 6
    finally:
        remove()
    assert socket.getaddrinfo is before
