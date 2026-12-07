"""Where model tests keep their files, under the data folder: the test set,
one report per run, and the folder of the job running now."""

from __future__ import annotations

import json
import logging
import tomllib
from pathlib import Path
from typing import Any

from ...context import get_paths

logger = logging.getLogger(__name__)


def root() -> Path:
    return get_paths().data / "model-tests"


def test_set_dir() -> Path:
    return root() / "test-set"


def report_path(run_id: int) -> Path:
    return root() / "reports" / f"{run_id}.json"


def job_dir(run_id: int) -> Path:
    return root() / "jobs" / str(run_id)


def _json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError, ValueError:
        logger.warning("Could not read %s", path, exc_info=True)
        return None
    return data if isinstance(data, dict) else None


def read_about() -> dict[str, Any] | None:
    """What the test set's ``about.json`` says, or None without a test set."""
    return _json(test_set_dir() / "about.json")


def read_report(run_id: int) -> dict[str, Any] | None:
    return _json(report_path(run_id))


def _toml(relative: str) -> dict[str, Any]:
    try:
        return tomllib.loads((test_set_dir() / relative).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except OSError, ValueError:
        logger.warning("Could not read the test set's %s", relative, exc_info=True)
        return {}


def read_test_set() -> dict[str, Any] | None:
    """The test set by video, for reading: what a summary must say, the
    subjects its tags must cover, where its chapters begin, the searches that
    must find it and the questions it answers (each once, as asked from its
    page)."""
    about = read_about()
    if about is None:
        return None
    videos: dict[str, dict[str, Any]] = {}
    for raw in _toml("corpus/library.toml").get("video", []):
        videos[str(raw["id"])] = {
            "id": str(raw["id"]),
            "title": raw.get("title", ""),
            "channel": raw.get("channel", ""),
            "facts": (raw.get("summary") or {}).get("facts", []),
            "topics": [],
            "parts": [],
            "searches": [],
            "questions": [],
        }
    for raw in _toml("tags.toml").get("video", []):
        if raw.get("video") in videos:
            videos[raw["video"]]["topics"] = raw.get("topics", [])
    for raw in _toml("chapters.toml").get("video", []):
        if raw.get("video") in videos:
            videos[raw["video"]]["parts"] = [
                {"at": part.get("at", ""), "about": part.get("about", [])}
                for part in raw.get("part", [])
            ]
    for raw in _toml("queries.toml").get("query", []):
        for video in raw.get("expect", []):
            if video in videos:
                videos[video]["searches"].append(
                    {"q": raw.get("q", ""), "kind": raw.get("kind", "")}
                )
    for raw in _toml("ask/questions.toml").get("question", []):
        if raw.get("route") == "video" and raw.get("video") in videos:
            videos[raw["video"]]["questions"].append(
                {
                    "q": raw.get("q", ""),
                    "reference": raw.get("reference", ""),
                    "facts": [fact.get("says", "") for fact in raw.get("fact", [])],
                }
            )
    return {"about": about, "videos": list(videos.values())}
