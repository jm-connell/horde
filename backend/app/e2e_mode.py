"""Gate for the Playwright browser suite.

Set ``HORDE_E2E=1`` only from ``e2e/serve.py``. Production and pytest leave it unset.

The e2e seed empties the media folder and parts of the data folder, so the
variable alone is not enough: both folders must also hold ``RUNTIME_MARKER``,
which only a test launcher writes (``mark_test_runtime``) into folders it just
created. A real install with ``HORDE_E2E=1`` left in its environment refuses to
start instead of erasing its library.
"""

from __future__ import annotations

import os
from pathlib import Path

RUNTIME_MARKER = ".horde-e2e-runtime"
_MARKER_TEXT = (
    "Throwaway folder of a Horde browser-test run (HORDE_E2E). Horde empties "
    "it at start-up and on every test reset.\n"
)


class NotATestRuntime(RuntimeError):
    """``HORDE_E2E`` is set but the folders were not made by a test launcher."""


def enabled() -> bool:
    return os.environ.get("HORDE_E2E", "").strip().lower() in {"1", "true", "yes"}


def mark_test_runtime(*folders: Path) -> None:
    """Mark freshly created folders as safe for the e2e seed to empty."""
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / RUNTIME_MARKER).write_text(_MARKER_TEXT, encoding="utf-8")


def require_test_runtime(data: Path, downloads: Path) -> None:
    """Raise unless both folders carry ``RUNTIME_MARKER``."""
    missing = [str(d) for d in (data, downloads) if not (d / RUNTIME_MARKER).is_file()]
    if missing:
        raise NotATestRuntime(
            "HORDE_E2E is a test-only switch that erases the media and data "
            "folders. Horde refused to start because these folders are not marked "
            f"as a test runtime (no {RUNTIME_MARKER} file): {', '.join(missing)}. "
            "Nothing was deleted; unset HORDE_E2E to run Horde normally."
        )
