"""Where model tests keep their files, under the data folder: the test set,
one report per run, and the folder of the job running now."""

from __future__ import annotations

import json
import logging
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...context import get_paths

logger = logging.getLogger(__name__)


def root() -> Path:
    return get_paths().data / "model-tests"


def test_set_dir() -> Path:
    return root() / "test-set"


def report_path(run_id: int) -> Path:
    return root() / "runs" / f"{run_id}.json"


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
    """The test set by video, for reading (see ``_videos``)."""
    about = read_about()
    if about is None:
        return None
    return {"about": about, "videos": _videos(_toml)}


def _kept_toml(keys: dict[str, Any], relative: str) -> dict[str, Any]:
    text = keys.get(relative)
    if not isinstance(text, str):
        return {}
    try:
        return tomllib.loads(text)
    except ValueError:
        logger.warning("A report's copy of %s does not parse", relative, exc_info=True)
        return {}


def report_keys(report: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The keys a report was scored against, from the copy it keeps: by video
    (as ``read_test_set`` gives them), and every Ask question as it was asked,
    from its video's page and over its channel."""
    keys = report.get("keys")
    if not isinstance(keys, dict):
        return {"videos": [], "questions": []}

    def read(relative: str) -> dict[str, Any]:
        return _kept_toml(keys, relative)

    questions = [
        {
            "id": str(raw.get("id", "")),
            "q": raw.get("q", ""),
            "video": raw.get("video") or next(iter(raw.get("sources") or []), ""),
            "reference": raw.get("reference", ""),
            "facts": [fact.get("says", "") for fact in raw.get("fact", [])],
        }
        for raw in read("ask/questions.toml").get("question", [])
    ]
    return {"videos": _videos(read), "questions": questions}


def _videos(read: Callable[[str], dict[str, Any]]) -> list[dict[str, Any]]:
    """Each video's keys: what a summary must say, the subjects its tags must
    cover, where its chapters begin, the searches that must find it and the
    questions it answers (each once, as asked from its page)."""
    videos: dict[str, dict[str, Any]] = {}
    for raw in read("corpus/library.toml").get("video", []):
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
    for raw in read("tags.toml").get("video", []):
        if raw.get("video") in videos:
            videos[raw["video"]]["topics"] = raw.get("topics", [])
    for raw in read("chapters.toml").get("video", []):
        if raw.get("video") in videos:
            videos[raw["video"]]["parts"] = [
                {"at": part.get("at", ""), "about": part.get("about", [])}
                for part in raw.get("part", [])
            ]
    for raw in read("queries.toml").get("query", []):
        for video in raw.get("expect", []):
            if video in videos:
                videos[video]["searches"].append(
                    {"q": raw.get("q", ""), "kind": raw.get("kind", "")}
                )
    for raw in read("ask/questions.toml").get("question", []):
        if raw.get("route") == "video" and raw.get("video") in videos:
            videos[raw["video"]]["questions"].append(
                {
                    "q": raw.get("q", ""),
                    "reference": raw.get("reference", ""),
                    "facts": [fact.get("says", "") for fact in raw.get("fact", [])],
                }
            )
    return list(videos.values())
