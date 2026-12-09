"""The monitoring token: made by an administrator, read-only, three routes only."""

from __future__ import annotations

import logging

import pytest
from sqlmodel import Session, select

from app.models import MonitoringToken
from app.services.auth import monitoring_token

TOKEN_URL = "/api/system/monitoring-token"
ALLOWED = ("/api/metrics", "/api/health", "/api/stats/summary")


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def token(client) -> str:
    resp = client.post(TOKEN_URL)
    assert resp.status_code == 201, resp.text
    return resp.json()["token"]


def test_admin_creates_rotates_and_revokes_the_token(client, anon_client):
    assert client.get(TOKEN_URL).json() == {
        "configured": False,
        "hint": None,
        "created_at": None,
        "last_used_at": None,
    }

    created = client.post(TOKEN_URL)
    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    first = created.json()["token"]
    assert first.startswith("hrd_mon_") and len(first) > 40
    assert created.json()["hint"] == first[:12]

    status = client.get(TOKEN_URL).json()
    assert status["configured"] is True
    assert status["hint"] == first[:12]
    assert status["created_at"] and status["last_used_at"] is None
    assert "token" not in status

    again = client.post(TOKEN_URL)
    assert again.status_code == 409
    assert again.json()["code"] == "monitoring_token_exists"

    rotated = client.post(f"{TOKEN_URL}/rotate")
    assert rotated.status_code == 200
    second = rotated.json()["token"]
    assert second != first
    assert (
        anon_client.get("/api/stats/summary", headers=_bearer(first)).status_code == 401
    )
    assert (
        anon_client.get("/api/stats/summary", headers=_bearer(second)).status_code
        == 200
    )

    assert client.delete(TOKEN_URL).status_code == 204
    assert client.get(TOKEN_URL).json()["configured"] is False
    refused = anon_client.get("/api/stats/summary", headers=_bearer(second))
    assert refused.status_code == 401
    assert refused.json()["code"] == "invalid_token"

    missing = client.post(f"{TOKEN_URL}/rotate")
    assert missing.status_code == 404
    assert missing.json()["code"] == "monitoring_token_missing"


def test_only_the_hash_is_stored(client, token, init_db):
    with Session(init_db["engine"]) as s:
        rows = s.exec(select(MonitoringToken)).all()
    assert len(rows) == 1
    assert rows[0].token_hash == monitoring_token.hash_token(token)
    assert token not in (rows[0].token_hash, rows[0].hint)


def test_token_management_is_admin_only(member_client, anon_client):
    for c, status in ((member_client, 403), (anon_client, 401)):
        assert c.get(TOKEN_URL).status_code == status
        assert c.post(TOKEN_URL).status_code == status
        assert c.post(f"{TOKEN_URL}/rotate").status_code == status
        assert c.delete(TOKEN_URL).status_code == status


def test_token_reads_the_three_monitoring_routes(token, anon_client):
    metrics = anon_client.get("/api/metrics", headers=_bearer(token))
    assert metrics.status_code == 200
    assert "horde_library_videos" in metrics.text

    health = anon_client.get("/api/health", headers=_bearer(token))
    assert health.status_code == 200
    # The full snapshot, not the three-field anonymous answer.
    assert "library_video_count" in health.json()
    assert "downloads" in health.json()

    summary = anon_client.get("/api/stats/summary", headers=_bearer(token))
    assert summary.status_code == 200
    assert summary.json()["library"]["video_count"] == 0

    # The scheme name is case-insensitive, as RFC 9110 says.
    lower = anon_client.get(
        "/api/stats/summary", headers={"Authorization": f"bearer {token}"}
    )
    assert lower.status_code == 200


def test_token_health_hides_what_members_do_not_see(token, anon_client, monkeypatch):
    failure = {
        "kind": "bot_check",
        "message": "Sign in to confirm you are not a bot (cookies at /data/x)",
        "at": "2026-12-09T10:00:00+00:00",
        "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
        "title": "Private title",
        "channel": "Private channel",
    }
    monkeypatch.setattr(
        "app.services.ytdlp_common.get_last_extract_failure", lambda: failure
    )
    body = anon_client.get("/api/health", headers=_bearer(token)).json()
    seen = body["youtube"]["last_extract_failure"]
    assert seen["kind"] == "bot_check"
    assert seen["title"] is None and seen["channel"] is None and seen["url"] is None
    assert "Private" not in str(body)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/videos"),
        ("GET", "/api/settings"),
        ("GET", "/api/thumbnails/1"),
        ("GET", "/api/videos/1/stream"),
        ("GET", "/api/system/stats"),
        ("GET", TOKEN_URL),
        ("GET", "/api/downloads/queue/status"),
        ("GET", "/api/metrics/"),
        ("POST", "/api/stats/summary"),
        ("POST", "/api/metrics"),
        ("POST", "/api/health"),
        ("POST", TOKEN_URL),
        ("DELETE", TOKEN_URL),
    ],
)
def test_token_is_refused_everywhere_else(token, anon_client, method, path):
    with_token = anon_client.request(method, path, headers=_bearer(token))
    without = anon_client.request(method, path)
    assert with_token.status_code == 401
    assert with_token.json() == without.json()
    assert with_token.json()["code"] == "auth_required"


def test_token_is_never_read_from_the_query_string(token, anon_client):
    for name in ("token", "access_token", "bearer", "mt"):
        resp = anon_client.get(f"/api/stats/summary?{name}={token}")
        assert resp.status_code == 401
        assert resp.json()["code"] == "auth_required"
        metrics = anon_client.get(f"/api/metrics?{name}={token}")
        assert metrics.status_code == 401
        # /api/health stays the anonymous three-field answer.
        health = anon_client.get(f"/api/health?{name}={token}").json()
        assert set(health) == {"status", "setup_required", "auth_required"}


@pytest.mark.parametrize("path", ALLOWED)
def test_wrong_and_revoked_tokens_are_refused(client, token, anon_client, path):
    wrong = anon_client.get(path, headers=_bearer("hrd_mon_" + "x" * 43))
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "invalid_token"

    client.delete(TOKEN_URL)
    revoked = anon_client.get(path, headers=_bearer(token))
    assert revoked.status_code == 401
    assert revoked.json()["code"] == "invalid_token"


def test_a_token_before_any_is_made_is_refused(anon_client, admin_user):
    resp = anon_client.get("/api/metrics", headers=_bearer("hrd_mon_guess"))
    assert resp.status_code == 401
    assert resp.json()["code"] == "invalid_token"


def test_wrong_tokens_are_throttled_and_logged_without_the_token(
    token, anon_client, caplog
):
    guess = "hrd_mon_" + "g" * 43
    caplog.set_level(logging.WARNING, logger="app.auth")
    codes = [
        anon_client.get("/api/stats/summary", headers=_bearer(guess)).status_code
        for _ in range(6)
    ]
    assert codes == [401] * 5 + [429]
    throttled = anon_client.get("/api/stats/summary", headers=_bearer(guess))
    assert throttled.json()["code"] == "rate_limited"
    assert int(throttled.headers["retry-after"]) > 0

    refusals = [r for r in caplog.records if "monitoring token" in r.getMessage()]
    assert len(refusals) == 7
    assert guess not in caplog.text and token not in caplog.text
    assert "/api/stats/summary" in refusals[0].getMessage()


def test_a_stale_token_on_the_same_address_never_locks_out_the_right_one(
    token, anon_client
):
    """Prometheus with an old token and Homepage with the new one, same Docker host."""
    stale = "hrd_mon_" + "s" * 43
    for _ in range(12):
        anon_client.get("/api/metrics", headers=_bearer(stale))
    assert anon_client.get("/api/metrics", headers=_bearer(stale)).status_code == 429
    assert (
        anon_client.get("/api/stats/summary", headers=_bearer(token)).status_code == 200
    )


@pytest.mark.parametrize("value", ["Bearer eyJhbGciOiJIUzI1NiJ9.e30.x", "Bearer x"])
def test_other_bearer_tokens_count_as_no_credentials(anon_client, admin_user, value):
    """An auth proxy passing its own bearer token on keeps the public health answer."""
    health = anon_client.get("/api/health", headers={"Authorization": value})
    assert health.status_code == 200
    assert set(health.json()) == {"status", "setup_required", "auth_required"}
    summary = anon_client.get("/api/stats/summary", headers={"Authorization": value})
    assert summary.json()["code"] == "auth_required"


def test_failed_tokens_do_not_touch_the_sign_in_budget(anon_client, app, admin_user):
    for _ in range(6):
        anon_client.get("/api/metrics", headers=_bearer("hrd_mon_nope"))
    login = anon_client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-password"}
    )
    assert login.status_code == 200


def test_last_use_is_recorded(client, token, anon_client):
    assert client.get(TOKEN_URL).json()["last_used_at"] is None
    anon_client.get("/api/stats/summary", headers=_bearer(token))
    assert client.get(TOKEN_URL).json()["last_used_at"] is not None


def test_disallowed_host_is_rejected_even_with_the_token(token, anon_client):
    for path in ALLOWED:
        resp = anon_client.get(path, headers={**_bearer(token), "Host": "evil.example"})
        assert resp.status_code == 400, path


def test_token_is_not_a_user(token, anon_client):
    """No cookie is set and nothing that needs a user opens up."""
    resp = anon_client.get("/api/stats/summary", headers=_bearer(token))
    assert "set-cookie" not in resp.headers
    me = anon_client.get("/api/auth/state", headers=_bearer(token)).json()
    assert me["user"] is None


def test_bearer_parsing():
    assert monitoring_token.bearer_token("Bearer hrd_mon_abc") == "hrd_mon_abc"
    assert monitoring_token.bearer_token("  bearer   hrd_mon_abc ") == "hrd_mon_abc"
    assert monitoring_token.bearer_token("Bearer abc") is None
    assert monitoring_token.bearer_token("Basic hrd_mon_abc") is None
    assert monitoring_token.bearer_token("Bearer") is None
    assert monitoring_token.bearer_token("Bearer ") is None
    assert monitoring_token.bearer_token(None) is None
