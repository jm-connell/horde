"""HORDE_E2E empties the library, so it needs folders marked as a test runtime."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import context
from app.e2e_mode import RUNTIME_MARKER, NotATestRuntime, mark_test_runtime
from app.e2e_seed import prepare
from app.services.downloads.queue import download_queue

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def e2e_ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(download_queue, "dispatch_enabled", True)  # restored after
    ctx = context.build_context(
        context.Paths(tmp_path / "downloads", tmp_path / "data"), e2e=True
    )
    ctx.paths.downloads.mkdir(parents=True)
    ctx.paths.data.mkdir(parents=True)
    (ctx.paths.downloads / "My Channel").mkdir()
    (ctx.paths.downloads / "My Channel" / "keep.mp4").write_bytes(b"precious")
    try:
        yield ctx
    finally:
        ctx.engine.dispose()


def test_the_seed_refuses_unmarked_folders(e2e_ctx):
    with pytest.raises(NotATestRuntime, match="unset HORDE_E2E"):
        prepare(e2e_ctx, "setup")
    assert (e2e_ctx.paths.downloads / "My Channel" / "keep.mp4").read_bytes() == (
        b"precious"
    )


def test_one_marked_folder_is_not_enough(e2e_ctx):
    mark_test_runtime(e2e_ctx.paths.data)
    with pytest.raises(NotATestRuntime):
        prepare(e2e_ctx, "setup")
    assert (e2e_ctx.paths.downloads / "My Channel" / "keep.mp4").exists()


def test_marked_folders_are_seeded_and_stay_marked(e2e_ctx):
    mark_test_runtime(e2e_ctx.paths.data, e2e_ctx.paths.downloads)
    prepare(e2e_ctx, "setup")
    assert [p.name for p in e2e_ctx.paths.downloads.iterdir()] == [RUNTIME_MARKER]
    assert (e2e_ctx.paths.data / RUNTIME_MARKER).is_file()
    # /api/e2e/reset seeds again: the markers must survive the first pass.
    prepare(e2e_ctx, "setup")


def test_the_server_refuses_to_start_on_unmarked_folders(tmp_path):
    data, downloads = tmp_path / "data", tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "keep.mp4").write_bytes(b"precious")
    env = {
        **os.environ,
        "HORDE_E2E": "1",
        "DATA_DIR": str(data),
        "DOWNLOADS_DIR": str(downloads),
        "PYTHONPATH": str(BACKEND),
    }
    proc = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode != 0
    assert "HORDE_E2E is a test-only switch" in proc.stderr
    assert (downloads / "keep.mp4").read_bytes() == b"precious"
