"""The download stage with the real yt-dlp, against a site on this machine.

The other download tests use a stand-in for yt-dlp (``ytdlp_fakes``), which is
only as good as what it is taught. These run the real one, with the options
Horde gives it, so a change in how it reports a failure shows up here.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlmodel import Session
from ytdlp_fakes import run_job_inline, stub_media_probes

from app.models import DownloadJob, JobStatus
from app.services.downloads import runner

MEDIA = bytes(range(256)) * 4096  # 1 MiB


class _Site(ThreadingHTTPServer):
    """A page with one video, whose media can be cut off or refused."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        #: What each request for the media is answered with, in order: "cut" sends
        #: half of it, 403 refuses it; once used up, all of it is sent.
        self.answers: list[str | int] = []
        self.ranges: list[str | None] = []

    @property
    def page(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/watch"


class _Handler(BaseHTTPRequestHandler):
    server: _Site

    def log_message(self, *_args) -> None:
        pass

    def do_GET(self) -> None:
        if self.path != "/media.mp4":
            page = b"<title>Clip</title><video src='/media.mp4'></video>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return
        asked = self.headers.get("Range")
        self.server.ranges.append(asked)
        answer = self.server.answers.pop(0) if self.server.answers else "all"
        if answer == 403:
            self.send_error(403)
            return
        start = int(asked.removeprefix("bytes=").split("-")[0]) if asked else 0
        body = MEDIA[start:]
        self.send_response(206 if asked else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(body)))
        if asked:
            self.send_header(
                "Content-Range", f"bytes {start}-{len(MEDIA) - 1}/{len(MEDIA)}"
            )
        self.end_headers()
        self.wfile.write(body[: len(MEDIA) // 2] if answer == "cut" else body)
        self.close_connection = True


@pytest.fixture
def site(monkeypatch) -> Iterator[_Site]:
    stub_media_probes(monkeypatch)
    monkeypatch.setattr(runner, "REFUSED_MEDIA_RETRY_DELAYS", (0.0, 0.0, 0.0))
    server = _Site()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def _download(init_db, site: _Site) -> tuple[DownloadJob, list[bytes]]:
    with Session(init_db["engine"]) as s:
        job = DownloadJob(url=site.page, quality_preset="best", status=JobStatus.queued)
        s.add(job)
        s.commit()
        job_id = job.id
    run_job_inline(job_id)
    with Session(init_db["engine"]) as s:
        done = s.get(DownloadJob, job_id)
    return done, [p.read_bytes() for p in init_db["downloads"].rglob("*.mp4")]


def test_a_refused_download_goes_on_from_where_it_stopped(init_db, site):
    # As YouTube does it: the start arrives, then the same address answers 403.
    site.answers = ["cut", 403, 403]
    job, files = _download(init_db, site)
    assert job.status == JobStatus.completed, job.error
    assert files == [MEDIA]
    # (yt-dlp takes the last block again, in case it was cut short.)
    asked = site.ranges[-1]
    assert asked and int(asked.removeprefix("bytes=").rstrip("-")) > len(MEDIA) // 4


def test_a_download_refused_for_good_names_the_reason(init_db, site):
    site.answers = [403] * 50
    job, files = _download(init_db, site)
    assert job.status == JobStatus.error
    assert "403" in job.error
    assert files == []


def test_any_other_failure_names_yt_dlps_reason(init_db, site, monkeypatch):
    monkeypatch.setattr(runner, "format_chain", lambda *_a: ["bv*[height=7]"])
    job, files = _download(init_db, site)
    assert job.status == JobStatus.error
    assert "Requested format is not available" in job.error
    assert files == []


def test_ytdlp_accepts_the_curl_cffi_we_ship():
    """yt-dlp turns down a curl_cffi outside its range, and sites that want a
    browser stop working: a bump of either has to keep the two together."""
    from yt_dlp.networking._curlcffi import CurlCFFIRH

    assert CurlCFFIRH._SUPPORTED_IMPERSONATE_TARGET_MAP
