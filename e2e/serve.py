#!/usr/bin/env python3
"""Serve Horde for Playwright.

Uses a throwaway data directory, the built SPA in frontend/dist, and HORDE_E2E=1
so background workers and yt-dlp never start. Build the frontend first.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DIST = ROOT / "frontend" / "dist"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("app", "setup"), required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    index = DIST / "index.html"
    if not index.is_file():
        sys.exit(f"Missing {index}. From frontend/, run: npm run build")

    # Keyed by port so several runs can share a checkout (scripts/e2e-shards.sh);
    # frontend/e2e/runtime.ts finds the app's downloads the same way.
    runtime = ROOT / "e2e" / ".runtime" / f"{args.mode}-{args.port}"
    if runtime.exists():
        shutil.rmtree(runtime)
    data = runtime / "data"
    downloads = runtime / "downloads"
    data.mkdir(parents=True)
    downloads.mkdir(parents=True)
    sys.path.insert(0, str(BACKEND))
    from app.e2e_mode import mark_test_runtime

    # HORDE_E2E empties these folders; the app refuses unless they carry this mark.
    mark_test_runtime(data, downloads)

    os.environ["HORDE_E2E"] = "1"
    os.environ["HORDE_E2E_MODE"] = args.mode
    os.environ["TZ"] = "UTC"
    os.environ["DATA_DIR"] = str(data)
    os.environ["DOWNLOADS_DIR"] = str(downloads)
    os.environ["HORDE_FRONTEND_DIR"] = str(DIST)
    # Do not inherit a developer machine's YouTube or AI endpoints.
    os.environ.pop("YTDLP_POT_BASE_URL", None)
    os.environ.pop("OLLAMA_BASE_URL", None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    # HORDE_BASE_PATH does pass: frontend/e2e/base-path.spec.ts sets it.

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=args.port,
        log_level="info",
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
