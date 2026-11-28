"""HORDE_TRUSTED_PROXIES: forwarded headers and the user header only from known proxies."""

from __future__ import annotations

import ipaddress
import logging

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.security import install_security
from app.services.auth import accounts
from app.services.auth.limiter import FREE_ATTEMPTS
from app.services.auth.runtime import AuthConfig, ConfigError

CSRF = {"X-Horde-Request": "1"}
PROXY = ("10.0.0.2", 40000)
STRANGER = ("192.0.2.5", 40000)
PROXY_NETS = (ipaddress.ip_network("10.0.0.0/8"),)


def _header_auth_app(cfg: AuthConfig):
    from fastapi import FastAPI

    from app.api import videos

    proxied = FastAPI()
    proxied.include_router(videos.router)
    install_security(proxied, auth_config=cfg)
    return proxied


def _header_cfg(proxies=PROXY_NETS) -> AuthConfig:
    return AuthConfig(
        disabled=True,
        trust_proxy=True,
        trusted_user_header="x-user",
        trusted_proxies=proxies,
    )


@pytest.fixture
def kid(init_db, admin_user):
    with Session(init_db["engine"]) as s:
        accounts.create_user(s, "kid", "password-two")


@pytest.mark.parametrize("peer", [PROXY, ("::ffff:10.0.0.2", 40000)])
def test_the_user_header_is_honoured_from_a_listed_proxy(init_db, kid, peer):
    with TestClient(_header_auth_app(_header_cfg()), client=peer) as c:
        assert c.get("/api/videos", headers={"X-User": "kid"}).status_code == 200


def test_the_user_header_from_any_other_peer_is_not_that_user(init_db, kid):
    with TestClient(_header_auth_app(_header_cfg()), client=STRANGER) as c:
        # Not the named account, and never the administrator fallback either.
        assert c.get("/api/videos", headers={"X-User": "admin"}).status_code == 401
        assert c.get("/api/videos", headers={"X-User": "kid"}).status_code == 401
        assert c.get("/api/videos").status_code == 401


def test_without_a_list_the_user_header_is_honoured_from_anyone(init_db, kid):
    with TestClient(_header_auth_app(_header_cfg(())), client=STRANGER) as c:
        assert c.get("/api/videos", headers={"X-User": "kid"}).status_code == 200


def _login_statuses(app, peer, forwarded: list[str]) -> list[int]:
    with TestClient(app, headers=CSRF, client=peer) as c:
        return [
            c.post(
                "/api/auth/login",
                json={"username": "admin", "password": "wrong-password"},
                headers={"X-Forwarded-For": address},
            ).status_code
            for address in forwarded
        ]


def _attempts_then_a_new_address() -> list[str]:
    return ["203.0.113.1"] * FREE_ATTEMPTS + ["203.0.113.2"]


def test_forwarded_for_from_a_stranger_does_not_move_the_throttle(app, admin_user):
    app.state.auth.config = AuthConfig(trust_proxy=True, trusted_proxies=PROXY_NETS)
    statuses = _login_statuses(app, STRANGER, _attempts_then_a_new_address())
    # The throttle keys on the peer, so a fresh X-Forwarded-For buys nothing.
    assert statuses == [401] * FREE_ATTEMPTS + [429]


def test_forwarded_for_from_a_listed_proxy_names_the_client(app, admin_user):
    app.state.auth.config = AuthConfig(trust_proxy=True, trusted_proxies=PROXY_NETS)
    statuses = _login_statuses(app, PROXY, _attempts_then_a_new_address())
    assert statuses == [401] * (FREE_ATTEMPTS + 1)


def _address_and_https(app, peer: tuple[str, int], cfg: AuthConfig):
    from starlette.requests import Request

    runtime = app.state.auth
    runtime.config = cfg
    request = Request(
        {
            "type": "http",
            "scheme": "http",
            "path": "/",
            "headers": [
                (b"x-forwarded-for", b"198.51.100.4"),
                (b"x-forwarded-proto", b"https"),
            ],
            "client": peer,
        }
    )
    return runtime.client_address(request), runtime.is_https(request)


def test_forwarded_headers_follow_the_list(app):
    listed = AuthConfig(trust_proxy=True, trusted_proxies=PROXY_NETS)
    assert _address_and_https(app, PROXY, listed) == ("198.51.100.4", True)
    assert _address_and_https(app, STRANGER, listed) == ("192.0.2.5", False)
    # No list: as before, every peer is the proxy.
    unlisted = AuthConfig(trust_proxy=True)
    assert _address_and_https(app, STRANGER, unlisted) == ("198.51.100.4", True)


def test_ipv6_ranges_match_ipv6_peers(app):
    cfg = AuthConfig(
        trust_proxy=True, trusted_proxies=(ipaddress.ip_network("fd00::/8"),)
    )
    assert _address_and_https(app, ("fd00::5", 1), cfg)[0] == "198.51.100.4"
    assert _address_and_https(app, ("2001:db8::5", 1), cfg)[0] == "2001:db8::5"


def test_the_list_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("HORDE_TRUST_PROXY", "1")
    monkeypatch.setenv("HORDE_TRUSTED_PROXIES", "10.0.0.0/8, 172.18.0.3  fd00::/8")
    assert AuthConfig.from_env().trusted_proxies == (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.18.0.3/32"),
        ipaddress.ip_network("fd00::/8"),
    )


@pytest.mark.parametrize("bad", ["10.0.0.0/33", "proxy.lan", "10.0.0.300"])
def test_an_invalid_entry_refuses_to_start(monkeypatch, bad):
    monkeypatch.setenv("HORDE_TRUST_PROXY", "1")
    monkeypatch.setenv("HORDE_TRUSTED_PROXIES", f"10.0.0.2,{bad}")
    with pytest.raises(ConfigError, match="HORDE_TRUSTED_PROXIES") as raised:
        AuthConfig.from_env()
    assert repr(bad) in str(raised.value)


def test_header_auth_without_a_list_warns_once(monkeypatch, caplog):
    monkeypatch.setenv("HORDE_AUTH_DISABLED", "1")
    monkeypatch.setenv("HORDE_TRUST_PROXY", "1")
    monkeypatch.setenv("HORDE_TRUSTED_USER_HEADER", "X-Remote-User")
    monkeypatch.delenv("HORDE_TRUSTED_PROXIES", raising=False)
    with caplog.at_level(logging.INFO, logger="app.services.auth.runtime"):
        AuthConfig.from_env()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "any client that can reach this port" in warnings[0].getMessage()
    assert "HORDE_TRUSTED_PROXIES" in warnings[0].getMessage()
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any("from any client" in m for m in infos)


def test_header_auth_with_a_list_logs_no_warning(monkeypatch, caplog):
    monkeypatch.setenv("HORDE_AUTH_DISABLED", "1")
    monkeypatch.setenv("HORDE_TRUST_PROXY", "1")
    monkeypatch.setenv("HORDE_TRUSTED_USER_HEADER", "X-Remote-User")
    monkeypatch.setenv("HORDE_TRUSTED_PROXIES", "172.18.0.0/16")
    with caplog.at_level(logging.INFO, logger="app.services.auth.runtime"):
        AuthConfig.from_env()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    messages = [r.getMessage() for r in caplog.records]
    assert any("the addresses in HORDE_TRUSTED_PROXIES" in m for m in messages)
    # Setting values stay out of the log (code scanning reads them as secrets).
    assert not any("172.18.0.0/16" in m or "X-Remote-User" in m for m in messages)
