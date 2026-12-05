"""yt-dlp runs the JavaScript runtime without a time limit; Horde stops one that
hangs, so it cannot hold the extract gate for every later YouTube request."""

from __future__ import annotations

import shutil
import subprocess
import time
from typing import Any

import pytest

from app.services import ytdlp_common as yc

SLEEP = shutil.which("sleep")
pytestmark = pytest.mark.skipif(SLEEP is None, reason="needs a sleep binary")


@pytest.fixture
def runtime(monkeypatch):
    """``sleep`` stands in for Deno: a child that never finishes on its own."""
    monkeypatch.setattr(yc, "YTDLP_JS_RUNTIME", f"sleep:{SLEEP}")
    started: list[subprocess.Popen[bytes]] = []

    def start() -> subprocess.Popen[bytes]:
        assert SLEEP is not None
        proc = subprocess.Popen([SLEEP, "30"])
        started.append(proc)
        return proc

    yield start
    for proc in started:
        proc.kill()
        proc.wait(5)


def test_only_a_runtime_that_has_run_too_long_is_stopped(runtime):
    proc = runtime()
    assert yc.stop_stuck_js_runtimes(older_than=60) == 0
    assert proc.poll() is None
    assert yc.stop_stuck_js_runtimes(older_than=0) == 1
    assert proc.wait(5) != 0


def test_nothing_is_stopped_without_a_runtime_setting(runtime, monkeypatch):
    proc = runtime()
    monkeypatch.setattr(yc, "YTDLP_JS_RUNTIME", "")
    assert yc.stop_stuck_js_runtimes(older_than=0) == 0
    assert proc.poll() is None


def test_an_extract_whose_runtime_hangs_comes_back(runtime, monkeypatch):
    monkeypatch.setattr(yc, "JS_RUNTIME_LIMIT_SEC", 0.2)
    monkeypatch.setattr(yc, "JS_RUNTIME_CHECK_SEC", 0.05)

    class HangingYoutubeDL:
        def __init__(self, opts: dict[str, Any]) -> None:
            pass

        def __enter__(self) -> HangingYoutubeDL:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
            # yt-dlp waits for the runtime with no timeout of its own.
            code = runtime().wait()
            return {"id": "x", "runtime_exit": code}

    import yt_dlp

    monkeypatch.setattr(yt_dlp, "YoutubeDL", HangingYoutubeDL)
    began = time.monotonic()
    info = yc._ytdlp_extract("https://www.youtube.com/watch?v=abcdefghijk", {})
    assert time.monotonic() - began < 5
    assert info["runtime_exit"] != 0
