"""The backup and restore API (``app/api/backup.py``)."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import time
import zipfile
from collections import namedtuple
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from sqlmodel import Session

from app import main
from app.models import User, UserSession, VideoStatus, utcnow
from app.services.backup.archive import write_archive
from app.services.backup.restore import (
    LAST_RESTORE_FILE,
    PENDING_FILE,
    RESTORE_DIR,
    LastRestore,
)
from app.services.backup.schedule import load_settings
from app.services.backup.state import DownloadToken, MediaRestoreProgress
from tests.conftest import ADMIN_PASSWORD, CSRF

FIRST_RUN = "/api/backup/first-run/"


def _backup(init_db, dest: Path, **kwargs) -> Path:
    kwargs.setdefault("mode", "none")
    with dest.open("wb") as out:
        write_archive(
            out, engine=init_db["engine"], paths=init_db["ctx"].paths, **kwargs
        )
    return dest


def _upload(client, archive: Path, passphrase: str | None = None, *, first_run=False):
    path = f"{FIRST_RUN}upload" if first_run else "/api/backup/restore/upload"
    data = {"passphrase": passphrase} if passphrase is not None else {}
    with archive.open("rb") as fh:
        return client.post(
            path, files={"file": (archive.name, fh, "application/zip")}, data=data
        )


@pytest.fixture
def stale(init_db, client):
    """The admin client, whose session proved the password an hour ago."""
    with Session(init_db["engine"]) as s:
        s.execute(update(UserSession).values(reauth_at=utcnow() - timedelta(hours=1)))
        s.commit()
    return client


@pytest.fixture
def restarts(monkeypatch) -> list[int]:
    """Calls to ``request_restart`` (which would stop the test process)."""
    calls: list[int] = []
    monkeypatch.setattr("app.api.backup.request_restart", lambda: calls.append(1))
    return calls


def _backup_routes(app) -> list[tuple[str, str]]:
    found = []
    for route in iter_route_contexts(app.routes):
        if isinstance(route.original_route, APIRoute) and route.path.startswith(
            "/api/backup/"
        ):
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                found.append((method, route.path))
    return found


def test_member_gets_403_on_every_backup_route(app, member_client):
    routes = [r for r in _backup_routes(app) if not r[1].startswith(FIRST_RUN)]
    assert len(routes) == 15
    for method, path in routes:
        resp = member_client.request(method, re.sub(r"\{[^}]+\}", "x", path))
        assert resp.status_code == 403, f"{method} {path}"
        assert resp.json()["code"] == "admin_required", f"{method} {path}"


def test_estimate_gives_each_mode(client, add_video):
    add_video(file_size=1000)  # from YouTube: it can be downloaded again
    add_video(file_path="imports/a.mp4", file_size=500)  # an import: it cannot

    body = client.get("/api/backup/estimate").json()

    assert set(body) == {"none", "unrecoverable", "all"}
    assert [body[mode]["videos"] for mode in ("none", "unrecoverable", "all")] == [
        0,
        1,
        2,
    ]
    assert body["unrecoverable"]["bytes"] == body["none"]["bytes"] + 500
    assert body["all"]["bytes"] == body["none"]["bytes"] + 1500
    assert body["none"]["bytes"] > 0


def test_download_token_then_download_streams_a_zip(client, add_video):
    add_video()

    resp = client.post("/api/backup/download-token", json={"media": "none"})

    assert resp.status_code == 200, resp.text
    url = resp.json()["url"]
    assert url.startswith("/api/backup/download/")
    got = client.get(url)
    assert got.status_code == 200
    assert got.headers["content-type"] == "application/zip"
    named = re.search(
        r'filename="(horde-backup-\d{8}-\d{6}\.zip)"',
        got.headers["content-disposition"],
    )
    assert named is not None and got.headers["content-disposition"].startswith(
        "attachment"
    )
    with zipfile.ZipFile(io.BytesIO(got.content)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["mode"] == "none"
    assert manifest["counts"]["videos"] == 1

    again = client.get(url)
    assert again.status_code == 404
    assert again.json()["code"] == "download_token_invalid"


def test_an_encrypted_download_needs_its_passphrase_to_restore(client, tmp_path):
    resp = client.post(
        "/api/backup/download-token",
        json={"media": "none", "passphrase": "open sesame"},
    )
    body = client.get(resp.json()["url"]).content
    archive = tmp_path / "enc.zip"
    archive.write_bytes(body)

    with zipfile.ZipFile(archive) as zf:
        assert "horde.db" not in zf.namelist()
    assert _upload(client, archive, "open sesame").status_code == 200


def test_an_expired_download_token_is_refused(client, init_db):
    url = client.post("/api/backup/download-token", json={"media": "none"}).json()[
        "url"
    ]
    token = url.rsplit("/", 1)[1]
    tokens = init_db["ctx"].backup.download_tokens
    tokens[token] = DownloadToken(
        created=time.monotonic() - 61, media="none", passphrase=None
    )

    resp = client.get(url)

    assert resp.status_code == 404
    assert resp.json()["code"] == "download_token_invalid"
    assert token not in tokens


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/backup/download-token", {"media": "none"}),
        ("PUT", "/api/backup/settings", None),
        ("POST", "/api/backup/restore/start", {"id": "abc"}),
    ],
)
def test_download_token_needs_recent_auth(stale, tmp_path, method, path, body):
    if body is None:
        body = _settings_body(tmp_path / "bk")

    resp = stale.request(method, path, json=body)

    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "reauth_required"


def _settings_body(folder: Path, **changes) -> dict:
    body = {
        "enabled": True,
        "dir": str(folder),
        "frequency": "weekly",
        "hour": 3,
        "keep": 5,
        "media": "unrecoverable",
        "passphrase": None,
    }
    body.update(changes)
    return body


def test_settings_round_trip(client, tmp_path, init_db):
    defaults = client.get("/api/backup/settings").json()
    assert defaults["dir"] == str(init_db["data"] / "backups")
    assert defaults["dir_inside_data"] is True
    assert defaults["passphrase_set"] is False

    folder = tmp_path / "elsewhere"
    resp = client.put("/api/backup/settings", json=_settings_body(folder))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == {
        "enabled": True,
        "dir": str(folder),
        "frequency": "weekly",
        "hour": 3,
        "keep": 5,
        "media": "unrecoverable",
        "passphrase_set": False,
        "dir_inside_data": False,
    }
    assert client.get("/api/backup/settings").json() == body


def test_a_folder_horde_cannot_use_is_refused(client, init_db):
    relative = client.put("/api/backup/settings", json=_settings_body(Path("rel")))
    inside = client.put(
        "/api/backup/settings", json=_settings_body(init_db["downloads"] / "bk")
    )

    for resp in (relative, inside):
        assert resp.status_code == 400, resp.text
        assert resp.json()["code"] == "backup_dir_invalid"
    assert "library" in inside.json()["detail"]


def test_passphrase_never_comes_back(client, tmp_path, init_db):
    secret = "correct horse battery staple"
    folder = tmp_path / "bk"

    put = client.put(
        "/api/backup/settings", json=_settings_body(folder, passphrase=secret)
    )
    got = client.get("/api/backup/settings")
    general = client.get("/api/settings")

    assert put.status_code == 200, put.text
    assert got.json()["passphrase_set"] is True
    for resp in (put, got, general):
        assert secret not in resp.text
    assert load_settings(init_db["ctx"].paths).passphrase == secret
    kept = client.put("/api/backup/settings", json=_settings_body(folder))
    assert kept.json()["passphrase_set"] is True
    cleared = client.put(
        "/api/backup/settings", json=_settings_body(folder, passphrase="")
    )
    assert cleared.json()["passphrase_set"] is False


def _wait_for_the_run(init_db) -> None:
    """Let the Back up now worker finish (``stop()`` would cancel it)."""
    workers = [w for w in init_db["ctx"].workers.workers if w.name == "backup-now"]
    assert len(workers) == 1
    deadline = time.monotonic() + 30
    while workers[0].is_alive and time.monotonic() < deadline:
        time.sleep(0.05)
    assert workers[0].stop(timeout=1)


def test_run_while_running_is_409(client, init_db, tmp_path):
    client.put("/api/backup/settings", json=_settings_body(tmp_path / "bk"))
    state = init_db["ctx"].backup
    with state.lock:
        busy = client.post("/api/backup/run")
    assert busy.status_code == 409
    assert busy.json()["code"] == "backup_running"

    started = client.post("/api/backup/run")

    assert started.status_code == 202, started.text
    assert started.json()["running"] == "manual"
    _wait_for_the_run(init_db)
    status = client.get("/api/backup/status").json()
    assert status["running"] is None
    assert status["last"]["ok"] is True
    assert Path(status["last"]["path"]).parent == tmp_path / "bk"
    assert status["media_restore"] is None


def test_status_reports_a_running_backup_and_the_media_copy(client, init_db):
    state = init_db["ctx"].backup
    state.running = "scheduled"
    state.media_progress = MediaRestoreProgress(
        total=4, done=1, failed=0, current="Alpha/a.mp4"
    )

    body = client.get("/api/backup/status").json()

    assert body["running"] == "scheduled"
    assert body["media_restore"] == {
        "total": 4,
        "done": 1,
        "failed": 0,
        "current": "Alpha/a.mp4",
        "error": None,
        "running": False,
    }
    assert body["last"] is None


def test_restore_flow_through_the_api(
    client, init_db, add_video, session, tmp_path, restarts, monkeypatch
):
    add_video(title="Kept")
    archive = _backup(init_db, tmp_path / "b.zip")
    add_video(title="Made after the backup")

    resp = _upload(client, archive)

    assert resp.status_code == 200, resp.text
    prepared = resp.json()
    assert prepared["counts"]["videos"] == 1
    assert prepared["mode"] == "none"
    assert prepared["size"] == archive.stat().st_size
    staging = init_db["downloads"] / ".horde-staging" / "restore"
    assert [p.suffix for p in staging.iterdir()] == [".zip"]

    started = client.post("/api/backup/restore/start", json={"id": prepared["id"]})

    assert started.status_code == 202, started.text
    assert restarts == [1]
    pending = init_db["data"] / RESTORE_DIR / PENDING_FILE
    assert pending.is_file()
    assert json.loads(pending.read_text())["requested_by"] == "admin"

    # The restart: a new process, so nothing holds horde.db open.
    monkeypatch.setattr("app.services.ytdlp_common.ensure_plugins_loaded", lambda: None)
    session.close()
    init_db["engine"].dispose()
    with TestClient(main.app):
        pass

    # Everyone signs in again, with the password from the backup.
    assert client.get("/api/backup/restore/last").status_code == 401
    login = client.post(
        "/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}
    )
    assert login.status_code == 200, login.text
    titles = [v["title"] for v in client.get("/api/videos").json()["items"]]
    assert titles == ["Kept"]
    last = client.get("/api/backup/restore/last").json()
    assert last["error"] is None
    assert last["counts"]["videos"] == 1
    assert last["answered"] is False
    assert not pending.exists()
    assert list(staging.iterdir()) == []  # the upload is no longer needed


def test_start_with_an_unknown_id_is_404(client, restarts):
    resp = client.post("/api/backup/restore/start", json={"id": "nope"})

    assert resp.status_code == 404
    assert resp.json()["code"] == "restore_not_prepared"
    assert restarts == []


def test_scan_and_prepare_from_a_folder(client, init_db, tmp_path):
    folder = tmp_path / "share"
    folder.mkdir()
    archive = _backup(init_db, folder / "horde-backup-20260101-000000.zip")
    (folder / "notes.zip").write_bytes(b"not a zip")

    found = client.post("/api/backup/restore/scan", json={"folder": str(folder)})

    assert found.status_code == 200, found.text
    assert [f["path"] for f in found.json()] == [str(archive)]
    assert found.json()[0]["encrypted"] is False
    prepared = client.post(
        "/api/backup/restore/prepare", json={"path": str(archive), "passphrase": None}
    )
    assert prepared.status_code == 200, prepared.text
    assert archive.is_file()  # read in place, never moved or deleted
    missing = client.post(
        "/api/backup/restore/prepare", json={"path": str(folder / "gone.zip")}
    )
    assert missing.status_code == 400
    assert missing.json()["code"] == "backup_invalid"


def _from_a_newer_horde(archive: Path, tmp_path: Path) -> Path:
    """A copy of ``archive`` whose database is at a revision this Horde lacks."""
    db = tmp_path / "future.db"
    with zipfile.ZipFile(archive) as zf:
        db.write_bytes(zf.read("horde.db"))
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE alembic_version SET version_num = '9999_future'")
    conn.close()
    future = tmp_path / "future.zip"
    with zipfile.ZipFile(archive) as old, zipfile.ZipFile(future, "w") as new:
        for info in old.infolist():
            data = db.read_bytes() if info.filename == "horde.db" else old.read(info)
            new.writestr(info, data)
    return future


def test_wrong_passphrase_and_too_new_map_to_their_codes(client, init_db, tmp_path):
    locked = _backup(init_db, tmp_path / "locked.zip", passphrase="right one")
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"hello")

    wrong = _upload(client, locked, "wrong one")
    none_given = _upload(client, locked)
    invalid = _upload(client, junk)

    assert wrong.status_code == 400
    assert wrong.json()["code"] == "backup_wrong_passphrase"
    assert "right one" not in wrong.text and "wrong one" not in wrong.text
    assert none_given.json()["code"] == "backup_wrong_passphrase"
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "backup_invalid"

    future = _upload(
        client, _from_a_newer_horde(_backup(init_db, tmp_path / "b.zip"), tmp_path)
    )
    assert future.status_code == 409
    assert future.json()["code"] == "backup_too_new"
    assert future.json()["extra"]["revision"] == "9999_future"
    staging = init_db["downloads"] / ".horde-staging" / "restore"
    assert list(staging.iterdir()) == []  # failed uploads are not kept
    assert not list((init_db["data"] / RESTORE_DIR).glob("staged-*"))


def test_an_upload_the_disk_has_no_room_for_is_refused(
    client, init_db, tmp_path, monkeypatch
):
    archive = _backup(init_db, tmp_path / "b.zip")
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        "app.services.uploads.shutil.disk_usage", lambda _p: usage(10, 10, 0)
    )

    resp = _upload(client, archive)

    assert resp.status_code == 507, resp.text
    assert resp.json()["code"] == "not_enough_space"
    staging = init_db["downloads"] / ".horde-staging" / "restore"
    assert not staging.exists() or list(staging.iterdir()) == []


def test_an_upload_over_the_limit_is_refused(client, init_db, tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.uploads.max_video_upload_bytes", lambda: 100)
    archive = _backup(init_db, tmp_path / "b.zip")

    resp = _upload(client, archive)

    assert resp.status_code == 413, resp.text
    staging = init_db["downloads"] / ".horde-staging" / "restore"
    assert not staging.exists() or list(staging.iterdir()) == []


def test_first_run_routes_work_only_without_accounts(
    anon_client, admin_user, init_db, tmp_path, restarts
):
    folder = tmp_path / "share"
    folder.mkdir()
    archive = _backup(init_db, folder / "horde-backup-20260101-000000.zip")
    bodies = {
        "scan": {"folder": str(folder)},
        "prepare": {"path": str(archive)},
        "start": {"id": "x"},
    }
    for name, body in bodies.items():
        resp = anon_client.post(FIRST_RUN + name, json=body)
        assert resp.status_code == 403, name
        assert resp.json()["code"] == "restore_not_allowed"
    refused = _upload(anon_client, archive, first_run=True)
    assert refused.json()["code"] == "restore_not_allowed"

    with Session(init_db["engine"]) as s:
        s.execute(delete(UserSession))
        s.execute(delete(User))
        s.commit()

    empty = tmp_path / "empty"
    empty.mkdir()
    assert (
        anon_client.post(FIRST_RUN + "scan", json={"folder": str(empty)}).json() == []
    )
    prepared = anon_client.post(FIRST_RUN + "prepare", json=bodies["prepare"])
    assert prepared.status_code == 200, prepared.text
    started = anon_client.post(FIRST_RUN + "start", json={"id": prepared.json()["id"]})
    assert started.status_code == 202, started.text
    assert restarts == [1]
    pending = json.loads((init_db["data"] / RESTORE_DIR / PENDING_FILE).read_text())
    assert pending["requested_by"] == "first run"
    uploaded = _upload(anon_client, archive, first_run=True)
    assert uploaded.status_code == 200, uploaded.text


def test_first_run_upload_is_refused_before_its_body_is_read(
    anon_client, admin_user, app
):
    """Once an account exists, an anonymous upload must not reach the multipart
    parser, which would spool up to the upload limit to disk first."""
    consumed = 0

    async def counting(scope, receive, send):
        async def counted():
            nonlocal consumed
            message = await receive()
            consumed += len(message.get("body", b""))
            return message

        await app(scope, counted, send)

    resp = TestClient(counting, headers=CSRF).post(
        FIRST_RUN + "upload",
        files={"file": ("b.zip", b"x" * (1 << 20), "application/zip")},
    )

    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "restore_not_allowed"
    assert consumed == 0


def test_the_admin_routes_are_not_open_on_first_run(anon_client, init_db):
    """With no account yet, only the four first-run routes answer."""
    resp = anon_client.post("/api/backup/restore/scan", json={"folder": "/"})

    assert resp.status_code == 401


def _write_last(init_db, **changes) -> None:
    report = LastRestore(
        at=datetime(2026, 12, 1, tzinfo=UTC),
        backup_created_at=datetime(2026, 11, 30, tzinfo=UTC),
        horde_version="1.2.3",
        counts={"videos": 3, "users": 2, "playlists": 1, "unrecoverable": 1},
        missing=2,
        media_pending=0,
        error=None,
        answered=False,
    )
    for key, value in changes.items():
        setattr(report, key, value)
    folder = init_db["data"] / RESTORE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / LAST_RESTORE_FILE).write_text(json.dumps(report.to_dict()))


def test_last_restore_and_dismiss(client, init_db):
    assert client.get("/api/backup/restore/last").json() is None
    _write_last(init_db)

    body = client.get("/api/backup/restore/last").json()

    assert body["answered"] is False
    assert body["missing"] == 2
    assert body["counts"]["users"] == 2
    assert body["horde_version"] == "1.2.3"
    dismissed = client.post("/api/backup/restore/dismiss")
    assert dismissed.status_code == 200, dismissed.text
    assert client.get("/api/backup/restore/last").json()["answered"] is True


def test_report_and_queue_routes(client, add_video, monkeypatch):
    queued: list[int] = []
    monkeypatch.setattr("app.services.backup.report.enqueue_download", queued.append)
    add_video(status=VideoStatus.missing, title="Gone A", file_size=3_000)
    add_video(status=VideoStatus.missing, title="Gone B", file_size=4_000)
    add_video(
        status=VideoStatus.missing, title="Home", file_path="imports/home movie.mp4"
    )
    add_video(title="On disk")

    first = client.get("/api/backup/restore/report", params={"limit": 2})

    assert first.status_code == 200, first.text
    body = first.json()
    assert [i["title"] for i in body["items"]] == ["Home", "Gone A"]
    assert [i["reason"] for i in body["items"]] == ["unrecoverable", "not_queued"]
    assert body["counts"] == {
        "unrecoverable": 1,
        "not_queued": 2,
        "downloading": 0,
        "failed": 0,
    }
    assert body["sizes"]["not_queued"] == 7_000
    rest = client.get(
        "/api/backup/restore/report",
        params={"limit": 2, "cursor": body["next_cursor"]},
    ).json()
    assert [i["title"] for i in rest["items"]] == ["Gone B"]
    assert rest["next_cursor"] is None
    only = client.get(
        "/api/backup/restore/report", params={"reason": "unrecoverable"}
    ).json()
    assert [i["title"] for i in only["items"]] == ["Home"]
    bad = client.get("/api/backup/restore/report", params={"cursor": "nonsense"})
    assert bad.status_code == 400

    resp = client.post("/api/backup/restore/queue", json={"only_failed": False})

    assert resp.json() == {"queued": 2}
    assert len(queued) == 2
    counts = client.get("/api/backup/restore/report").json()["counts"]
    assert counts["downloading"] == 2
    retry = client.post("/api/backup/restore/queue", json={"only_failed": True})
    assert retry.json() == {"queued": 0}


def test_queue_waits_for_the_files_being_copied_back(client, init_db, add_video):
    """A video whose file is on its way from the backup must not be fetched
    from YouTube as well."""
    add_video(status=VideoStatus.missing, title="On its way")
    init_db["ctx"].backup.media_progress = MediaRestoreProgress(
        total=1, done=0, failed=0, current=None, running=True
    )

    resp = client.post("/api/backup/restore/queue", json={"only_failed": False})

    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "restore_copy_running"
    counts = client.get("/api/backup/restore/report").json()["counts"]
    assert counts["not_queued"] == 1
    assert client.get("/api/backup/status").json()["media_restore"]["running"] is True
