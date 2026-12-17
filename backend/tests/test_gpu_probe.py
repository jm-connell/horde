"""The GPU probes skip a vendor tool that is not installed.

The system stats poll probes about once a minute; on a server without
``nvidia-smi`` or ``rocm-smi`` each probe used to start the missing program and
log the FileNotFoundError with its traceback, a third of the server log.
"""

from __future__ import annotations

import logging
import subprocess

import pytest

from app.services.ai import workload


@pytest.mark.parametrize(
    "probe", [workload.probe_nvidia_gpu, workload.probe_amd_rocm_gpu]
)
def test_a_missing_tool_is_not_run_or_logged(probe, monkeypatch, caplog):
    monkeypatch.setattr(workload.shutil, "which", lambda _name: None)

    def run(*_args, **_kwargs):
        raise AssertionError("a missing tool must not be started")

    monkeypatch.setattr(subprocess, "run", run)
    caplog.set_level(logging.DEBUG, logger=workload.logger.name)

    assert probe() is None
    assert not caplog.records


def test_an_installed_tool_is_still_read(monkeypatch):
    monkeypatch.setattr(workload.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_k: subprocess.CompletedProcess(
            [], 0, stdout="37, 61, 2048, 8192, NVIDIA GeForce RTX 3070\n"
        ),
    )

    stats = workload.probe_nvidia_gpu()

    assert stats is not None
    assert stats["name"] == "NVIDIA GeForce RTX 3070"
    assert stats["vram_total_bytes"] == 8192 * 1024 * 1024
