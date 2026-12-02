"""The server log file and the admin's Server log page API (services/server_log)."""

from __future__ import annotations

import json
import logging

import pytest

from app.logging_config import CONSOLE_ONLY
from app.services import server_log
from app.services.server_log import LogFilter, ServerLog

log = logging.getLogger("app.tests.server_log")


@pytest.fixture
def log_dir(tmp_path):
    """A server log installed on the root logger for the test, in a temp folder."""
    directory = tmp_path / "logs"
    installed = ServerLog(directory)
    installed.install()
    yield directory
    installed.uninstall()


@pytest.fixture
def app_log(init_db):
    """The server log of the active context, as ``lifespan`` installs it."""
    installed = ServerLog(init_db["ctx"].paths.logs)
    installed.install()
    yield installed.directory
    installed.uninstall()


def _lines(directory):
    return [
        json.loads(line)
        for path in reversed(server_log.files_newest_first(directory))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _messages(items):
    return [item["message"] for item in items]


def test_records_are_numbered_and_keep_debug_lines(log_dir):
    log.debug("first")
    log.warning("second")
    lines = _lines(log_dir)
    assert [line["message"] for line in lines] == ["first", "second"]
    assert lines[1]["seq"] == lines[0]["seq"] + 1
    assert lines[0]["level"] == "DEBUG"
    assert lines[0]["logger"] == "app.tests.server_log"


def test_numbering_carries_on_after_a_restart(tmp_path):
    directory = tmp_path / "logs"
    first = ServerLog(directory)
    first.install()
    log.info("before")
    first.uninstall()
    second = ServerLog(directory)
    second.install()
    log.info("after")
    second.uninstall()
    seqs = [line["seq"] for line in _lines(directory)]
    assert seqs == [1, 2]


def test_console_only_records_and_uvicorn_access_stay_out(log_dir):
    log.warning("secret %s", "XYZ", extra=CONSOLE_ONLY)
    logging.getLogger("uvicorn.access").warning("GET / 200")
    log.info("kept")
    assert [line["message"] for line in _lines(log_dir)] == ["kept"]


def test_a_traceback_is_kept(log_dir):
    try:
        raise ValueError("boom")
    except ValueError:
        log.warning("failed", exc_info=True)
    items = server_log.read(log_dir, LogFilter()).items
    assert "ValueError: boom" in items[0]["exc_info"]


def test_read_filters_by_level_text_and_request(log_dir):
    from app.logging_config import request_id_var

    log.debug("chatty detail")
    log.warning("Disk nearly FULL")
    token = request_id_var.set("req-42")
    try:
        log.info("inside the request")
    finally:
        request_id_var.reset(token)

    def read(**kw):
        return _messages(server_log.read(log_dir, LogFilter(**kw)).items)

    assert read() == ["inside the request", "Disk nearly FULL", "chatty detail"]
    assert read(min_level="INFO") == ["inside the request", "Disk nearly FULL"]
    assert read(min_level="WARNING") == ["Disk nearly FULL"]
    assert read(text="disk nearly full") == ["Disk nearly FULL"]
    assert read(text="tests.server_log") == read()  # the logger name matches too
    assert read(request_id="req-42") == ["inside the request"]
    assert read(text="req-42") == ["inside the request"]


def test_read_pages_back_and_follows_new_lines(log_dir):
    for n in range(5):
        log.info("line %d", n)
    first = server_log.read(log_dir, LogFilter(), limit=2)
    assert _messages(first.items) == ["line 4", "line 3"]
    newest = first.items[0]["seq"]
    assert first.latest == newest
    second = server_log.read(log_dir, LogFilter(), before=first.older, limit=2)
    assert _messages(second.items) == ["line 2", "line 1"]
    last = server_log.read(log_dir, LogFilter(), before=second.older, limit=2)
    assert _messages(last.items) == ["line 0"]
    assert last.older is None
    assert last.latest == newest  # the whole log's newest, not the page's

    log.info("line 5")
    log.info("line 6")
    new = server_log.read(log_dir, LogFilter(), after=newest)
    assert _messages(new.items) == ["line 6", "line 5"]
    assert new.older is None
    # More new lines than one read returns: the rest is the range below.
    capped = server_log.read(log_dir, LogFilter(), after=newest, limit=1)
    assert _messages(capped.items) == ["line 6"]
    rest = server_log.read(log_dir, LogFilter(), before=capped.older, after=newest)
    assert _messages(rest.items) == ["line 5"]


def test_latest_counts_lines_the_filter_leaves_out(log_dir):
    log.debug("quiet")
    found = server_log.read(log_dir, LogFilter(min_level="ERROR"))
    assert found.items == []
    assert found.latest == _lines(log_dir)[-1]["seq"]
    assert server_log.read(log_dir / "missing", LogFilter()).latest == 0


def test_reads_span_rotated_files_in_order(tmp_path, monkeypatch):
    monkeypatch.setattr(server_log, "MAX_BYTES", 600)
    directory = tmp_path / "logs"
    installed = ServerLog(directory)
    installed.install()
    try:
        for n in range(30):
            log.info("rotated line %02d", n)
    finally:
        installed.uninstall()
    files = server_log.files_newest_first(directory)
    assert len(files) == server_log.BACKUP_COUNT + 1
    items = server_log.read(directory, LogFilter(), limit=1000).items
    seqs = [item["seq"] for item in items]
    assert seqs == sorted(seqs, reverse=True)
    assert len(seqs) == len(set(seqs))
    assert items[0]["message"] == "rotated line 29"
    text = list(server_log.text_lines(directory))
    assert text[-1].rstrip().endswith("rotated line 29")
    assert len(text) == len(items)
    chunks = list(server_log.text_chunks(directory, size=300))
    assert 1 < len(chunks) < len(text)
    assert "".join(chunks) == "".join(text)


def test_a_rotation_that_cannot_move_the_live_file_loses_nothing(tmp_path, monkeypatch):
    """Windows: a reader holding ``horde.log`` makes the move fail. The stdlib
    order dropped an older file on every retry; nothing may move or be lost."""
    monkeypatch.setattr(server_log, "MAX_BYTES", 600)
    directory = tmp_path / "logs"
    installed = ServerLog(directory)
    installed.install()
    try:
        for n in range(12):
            log.info("before %02d", n)
        rotated = {p.name for p in server_log.files_newest_first(directory)}
        replace = server_log.os.replace

        def refuse_live_file(source, target):
            if str(source).endswith(server_log.LOG_FILE):
                raise PermissionError("held open by a reader")
            return replace(source, target)

        monkeypatch.setattr(server_log.os, "replace", refuse_live_file)
        for n in range(12):
            log.info("blocked %02d", n)
        assert {p.name for p in server_log.files_newest_first(directory)} == rotated
        monkeypatch.setattr(server_log.os, "replace", replace)
        log.info("after")
    finally:
        installed.uninstall()
    messages = _messages(server_log.read(directory, LogFilter(), limit=1000).items)
    assert messages[:13] == ["after", *(f"blocked {n:02d}" for n in range(11, -1, -1))]


def test_an_unwritable_folder_leaves_the_console_only(tmp_path, caplog):
    blocked = tmp_path / "logs"
    blocked.write_text("a file where the folder should be")
    installed = ServerLog(blocked)
    with caplog.at_level(logging.WARNING, logger="app.services.server_log"):
        installed.install()
    assert "console only" in caplog.text
    assert not any(
        isinstance(h, server_log._LogFile) for h in logging.getLogger().handlers
    )
    installed.uninstall()


def test_failing_writes_are_reported_once(log_dir, capsys):
    handler = next(
        h for h in logging.getLogger().handlers if isinstance(h, server_log._LogFile)
    )
    stream = handler.stream

    class Full:
        def write(self, _text):
            raise OSError(28, "No space left on device")

        def flush(self):
            pass

        def close(self):
            pass

    handler.stream = Full()
    for n in range(3):
        log.info("lost %d", n)
    handler.stream = stream
    log.info("written")
    err = capsys.readouterr().err
    assert err.count("cannot write") == 1
    assert "Traceback" not in err
    assert "again" in err
    assert _messages(server_log.read(log_dir, LogFilter()).items) == ["written"]


def test_a_torn_last_line_does_not_swallow_the_next_run(tmp_path):
    directory = tmp_path / "logs"
    first = ServerLog(directory)
    first.install()
    log.info("before the crash")
    first.uninstall()
    with (directory / server_log.LOG_FILE).open("a", encoding="utf-8") as handle:
        handle.write('{"seq": 2, "ts": "2026-12-0')  # the process died here
    second = ServerLog(directory)
    second.install()
    log.info("after the restart")
    second.uninstall()
    assert _messages(server_log.read(directory, LogFilter()).items) == [
        "after the restart",
        "before the crash",
    ]


def test_a_job_filter_is_exact(log_dir):
    from app.logging_config import job_context

    with job_context("download-1"):
        log.info("one")
    with job_context("download-10"):
        log.info("ten")
    found = server_log.read(log_dir, LogFilter(job_id="download-1")).items
    assert _messages(found) == ["one"]


def test_damaged_lines_are_skipped(log_dir):
    log.info("good")
    log.info("also good")
    last = _lines(log_dir)[-1]["seq"]
    with (log_dir / server_log.LOG_FILE).open("a", encoding="utf-8") as handle:
        handle.write("not a log line\n")
        # The last line of a process that died while writing it.
        handle.write(f'{{"seq": {last + 1}, "ts": "2026-12-0')
    assert _messages(server_log.read(log_dir, LogFilter()).items) == [
        "also good",
        "good",
    ]


def test_render_text_matches_the_console_columns():
    line = server_log.render_text(
        {
            "seq": 1,
            "ts": "2026-12-02T06:42:27.123+00:00",
            "level": "WARNING",
            "logger": "app.x",
            "thread": "MainThread",
            "message": "hello",
            "request_id": "r1",
            "exc_info": "Traceback ...",
        }
    )
    assert line == (
        "2026-12-02 06:42:27.123 WARNING app.x [MainThread] (request_id=r1) hello\n"
        "Traceback ...\n"
    )


# --- API ---------------------------------------------------------------------


def test_the_admin_reads_the_log_with_request_timings(client, app_log):
    pinged = client.get("/api/ping")
    request_id = pinged.headers["X-Request-ID"]
    res = client.get("/api/system/logs", params={"request_id": request_id})
    assert res.status_code == 200
    body = res.json()
    assert body["next_cursor"] is None
    [line] = body["items"]
    assert line["logger"] == "app.http"
    assert line["level"] == "DEBUG"
    assert line["message"].startswith("GET /api/ping 200, ")
    assert "first byte" in line["message"]


def test_a_request_path_cannot_forge_a_line(anon_client, client, app_log):
    forged = "x%0A2026-12-02 06:42:27.123 WARNING app.api.auth forged"
    anon_client.get(f"/api/{forged}")
    anon_client.get("/api/" + "a" * 2000)
    lines = client.get("/api/system/logs", params={"q": "app.http"}).json()["items"]
    messages = [line["message"] for line in lines]
    assert any("/api/x%0A2026-12-02" in m for m in messages)
    assert not any("\n" in m for m in messages)
    long_path = next(m for m in messages if "/api/aaaa" in m)
    assert len(long_path) < 400


def test_a_failed_sign_in_keeps_an_unknown_name_out(
    anon_client, admin_user, app_log, caplog
):
    with caplog.at_level(logging.WARNING, logger="app.api.auth"):
        anon_client.post(
            "/api/auth/login",
            json={"username": "my-password-123", "password": "whatever"},
        )
        anon_client.post(
            "/api/auth/login", json={"username": "admin", "password": "wrong"}
        )
    assert "my-password-123" not in caplog.text
    assert "a name that is no account" in caplog.text
    assert "'admin'" in caplog.text


def test_reading_the_log_is_not_logged(client, app_log):
    client.get("/api/system/logs")
    client.get("/api/system/logs/download")
    res = client.get("/api/system/logs", params={"q": "/api/system/logs"})
    assert res.json()["items"] == []


def test_the_api_pages_with_a_cursor(client, app_log):
    for n in range(3):
        log.info("api line %d", n)
    first = client.get("/api/system/logs", params={"q": "api line", "limit": 2}).json()
    assert _messages(first["items"]) == ["api line 2", "api line 1"]
    second = client.get(
        "/api/system/logs",
        params={"q": "api line", "limit": 2, "cursor": first["next_cursor"]},
    ).json()
    assert _messages(second["items"]) == ["api line 0"]
    assert second["next_cursor"] is None
    assert first["latest_seq"] >= first["items"][0]["seq"]
    newer = client.get(
        "/api/system/logs", params={"q": "api line", "after": first["latest_seq"]}
    ).json()
    assert newer["items"] == []
    log.info("api line 3")
    newer = client.get(
        "/api/system/logs", params={"q": "api line", "after": first["latest_seq"]}
    ).json()
    assert _messages(newer["items"]) == ["api line 3"]


def test_a_bad_cursor_or_filter_is_refused(client, app_log):
    res = client.get("/api/system/logs", params={"cursor": "nonsense"})
    assert res.status_code == 400
    assert res.json()["code"] == "invalid_cursor"
    assert client.get("/api/system/logs", params={"level": "LOUD"}).status_code == 422
    assert (
        client.get("/api/system/logs", params={"request_id": "has space"}).status_code
        == 422
    )


def test_the_download_is_the_whole_log_as_text(client, app_log):
    log.info("first downloadable line")
    log.warning("second downloadable line")
    res = client.get("/api/system/logs/download")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    assert "attachment" in res.headers["content-disposition"]
    text = res.text
    assert text.index("first downloadable line") < text.index(
        "second downloadable line"
    )
    assert " WARNING app.tests.server_log [" in text


def test_the_log_is_for_the_administrator_only(member_client, anon_client, app_log):
    for path in ("/api/system/logs", "/api/system/logs/download"):
        assert member_client.get(path).status_code == 403
        assert anon_client.get(path).status_code == 401


def test_password_reset_codes_never_reach_the_page(
    anon_client, client, app_log, caplog
):
    with caplog.at_level(logging.WARNING, logger="app.api.auth"):
        res = anon_client.post("/api/auth/forgot", json={"username": "admin"})
    assert res.status_code == 204
    assert any("PASSWORD RESET CODE" in r.getMessage() for r in caplog.records)
    found = client.get("/api/system/logs", params={"q": "RESET CODE"}).json()
    assert found["items"] == []
    assert "RESET CODE" not in client.get("/api/system/logs/download").text
