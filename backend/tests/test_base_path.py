"""Horde under a path of a shared address (``HORDE_BASE_PATH``)."""

from __future__ import annotations

import json

import pytest

from app import config

INDEX = """<!doctype html>
<html lang="en">
  <head>
    <link rel="manifest" href="/manifest.json" />
    <script type="module" src="/assets/index-1.js"></script>
    <a href="//elsewhere.example/x"></a>
  </head>
</html>"""
MANIFEST = {
    "id": "/",
    "start_url": "/",
    "scope": "/",
    "icons": [{"src": "/icon-192.png"}],
    "share_target": {"action": "/download"},
}


@pytest.fixture
def frontend(app, tmp_path):
    """The app with a built page, assets and a wiki."""
    from app.main import mount_frontend

    root = tmp_path / "static"
    for name, text in {
        "index.html": INDEX,
        "manifest.json": json.dumps(MANIFEST),
        "sw.js": 'const SET_BASE = "__HORDE_BASE_PATH__";',
        "assets/index-1.js": "// app",
        "wiki/index.html": "wiki",
        "wiki/guides/index.html": "guides",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    mount_frontend(app, root, root / "wiki")


@pytest.fixture
def under_horde(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/horde")


@pytest.mark.parametrize(
    ("raw", "base"),
    [
        ("", ""),
        ("/", ""),
        ("/horde", "/horde"),
        ("horde/", "/horde"),
        (" /apps/horde/ ", "/apps/horde"),
        ("/my.horde_2", "/my.horde_2"),
        # Not a path, or one that Horde's own would be mistaken for.
        ("https://host.example/horde", ""),
        ("/ho rde", ""),
        ('/"><script>', ""),
        ("/../etc", ""),
        ("/a//b", ""),
        ("/hörde", ""),
        ("/api", ""),
        ("/Watch/horde", ""),
    ],
)
def test_the_setting(monkeypatch, caplog, raw, base):
    monkeypatch.setenv("HORDE_BASE_PATH", raw)
    assert config._base_path() == base
    ignored = bool(raw.strip().strip("/")) and not base
    warned = any("HORDE_BASE_PATH" in r.getMessage() for r in caplog.records)
    assert warned == ignored


def test_every_page_of_the_app_is_reserved():
    """``/watch`` as the base path could not be told from the watch page."""
    from pathlib import Path
    from re import findall

    src = Path(__file__).resolve().parents[2] / "frontend" / "src"
    pages = findall(r'path="/([a-z]+)', (src / "App.tsx").read_text())
    pages += findall(
        r'pathname === "/([a-z]+)"', (src / "context" / "AuthContext.tsx").read_text()
    )
    assert "watch" in pages and "login" in pages
    assert set(pages) <= config.RESERVED_BASE_PATHS


@pytest.mark.usefixtures("frontend")
def test_without_it_nothing_changes(client):
    assert client.get("/").text == INDEX
    assert client.get("/manifest.json").json() == MANIFEST
    assert client.get("/horde/api/ping").status_code == 200  # the page, for any path
    assert client.get("/horde/api/ping").text == INDEX
    moved = client.get("/wiki/guides", follow_redirects=False)
    assert moved.headers["location"] == "http://testserver/wiki/guides/"
    assert client.get("/sw.js").text == 'const SET_BASE = "__HORDE_BASE_PATH__";'
    # A worker from a path that is gone finds a script to end itself with.
    assert client.get("/horde/sw.js").text == client.get("/sw.js").text


@pytest.mark.usefixtures("frontend", "under_horde")
# A proxy passes the prefix on, or takes it off.
@pytest.mark.parametrize("prefix", ["/horde", ""])
def test_the_page_and_its_files(client, prefix):
    page = client.get(f"{prefix}/watch/5")
    assert page.headers["cache-control"] == "no-cache"
    assert 'href="/horde/manifest.json"' in page.text
    assert 'src="/horde/assets/index-1.js"' in page.text
    assert 'href="//elsewhere.example/x"' in page.text
    assert '<meta name="horde-base-path" content="/horde" />' in page.text
    assert client.get(f"{prefix}/index.html").text == page.text

    manifest = client.get(f"{prefix}/manifest.json").json()
    assert manifest == {
        "id": "/horde/",
        "start_url": "/horde/",
        "scope": "/horde/",
        "icons": [{"src": "/horde/icon-192.png"}],
        "share_target": {"action": "/horde/download"},
    }
    assert client.get(f"{prefix}/assets/index-1.js").text == "// app"
    worker = client.get(f"{prefix}/sw.js")
    assert worker.text == 'const SET_BASE = "/horde";'
    assert worker.headers["cache-control"] == "no-cache"
    assert worker.headers["content-type"].startswith("text/javascript")
    assert client.get(f"{prefix}/wiki/guides/").text == "guides"
    assert client.get(f"{prefix}/api/ping").json()
    assert client.get(f"{prefix}/api/nothing").json()["code"] == "not_found"


@pytest.mark.usefixtures("frontend", "under_horde")
def test_the_address_itself_and_ones_like_it(client):
    assert 'content="/horde"' in client.get("/horde").text
    # Another app's path, not the prefix with something behind it.
    assert client.get("/hordes/api/ping").text == client.get("/horde/").text


@pytest.mark.usefixtures("frontend", "under_horde")
def test_a_redirect_keeps_the_prefix(client):
    for path in ("/horde/wiki/guides?q=1", "/wiki/guides?q=1"):
        moved = client.get(path, follow_redirects=False)
        # Without the host: a proxy may serve another one, over https.
        assert moved.headers["location"] == "/horde/wiki/guides/?q=1"


@pytest.mark.usefixtures("under_horde")
def test_sign_in_is_asked_for_under_the_prefix_too(anon_client, client):
    for path in (
        "/horde/api/videos",
        "/api/videos",
        "/horde/docs",
        "/horde//api/videos",
    ):
        assert anon_client.get(path).status_code in (401, 404), path
    assert anon_client.get("/horde/api/videos").json()["code"] == "auth_required"
    assert client.get("/horde/api/videos").status_code == 200
    refused = client.post("/horde/api/review/scan", headers={"X-Horde-Request": ""})
    assert refused.json()["code"] == "csrf_rejected"


def _cookies(response) -> dict[tuple[str, str], bool]:
    """(name, path) -> whether the cookie is set (else ended)."""
    out = {}
    for line in response.headers.get_list("set-cookie"):
        parts = [p.strip() for p in line.split(";")]
        name = parts[0].split("=", 1)[0]
        path = next(p[5:] for p in parts if p.lower().startswith("path="))
        out[name, path] = "Max-Age=0" not in parts
    return out


def test_cookies_apply_to_the_base_path_alone(anon_client, admin_user, monkeypatch):
    sign_in = {"username": admin_user.username, "password": "correct horse battery"}
    from app.services.auth import passwords

    monkeypatch.setattr(passwords, "verify_password", lambda *_a: True)
    root = _cookies(anon_client.post("/api/auth/login", json=sign_in))
    assert root["horde_session", "/"] is True
    assert {path for _name, path in root} == {"/"}

    monkeypatch.setattr(config, "BASE_PATH", "/horde")
    signed_in = _cookies(anon_client.post("/horde/api/auth/login", json=sign_in))
    assert signed_in["horde_session", "/horde"] is True
    # One from before the setting would be sent along, and win.
    assert signed_in["horde_session", "/"] is False
    signed_out = _cookies(anon_client.post("/horde/api/auth/logout"))
    assert signed_out == {
        ("horde_session", "/horde"): False,
        ("horde_session", "/"): False,
    }


@pytest.mark.usefixtures("under_horde")
def test_a_streams_media_links_have_the_prefix():
    from app.services import stream_preview

    url = stream_preview._media_base_url("a/b", "137")
    assert url == "/horde/api/preview/media?token=a%2Fb&amp;itag=137"


@pytest.mark.parametrize(
    "public", ["https://host.example/horde", "https://host.example"]
)
@pytest.mark.usefixtures("under_horde")
def test_a_notification_links_to_the_base_path(monkeypatch, public):
    from app.services.notifications import delivery

    monkeypatch.setattr(config, "PUBLIC_URL", public)
    assert delivery.absolute_link("/watch/5") == "https://host.example/horde/watch/5"


@pytest.mark.usefixtures("under_horde")
def test_the_api_docs_find_their_schema(client):
    assert "'/horde/openapi.json'" in client.get("/horde/docs").text
    schema = client.get("/horde/openapi.json").json()
    assert {"url": "/horde"} in schema["servers"]


def test_https_is_not_demanded_of_a_name_shared_with_other_apps(monkeypatch):
    from app.security import security_headers

    assert "Strict-Transport-Security" in security_headers("/", https=True)
    monkeypatch.setattr(config, "BASE_PATH", "/horde")
    assert "Strict-Transport-Security" not in security_headers("/", https=True)


def test_the_cookie_of_the_longest_path_counts(anon_client, client):
    """Browsers send it first; one left from another path comes after it."""
    fresh = client.cookies["horde_session"]
    for cookies, known in [
        (f"horde_session={fresh}; horde_session=stale", True),
        (f"other=1; horde_session={fresh}", True),
        (f"horde_session=stale; horde_session={fresh}", False),
        ("", False),
    ]:
        state = anon_client.get("/api/auth/state", headers={"Cookie": cookies})
        assert state.json()["authenticated"] is known, cookies
