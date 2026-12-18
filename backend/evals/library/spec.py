"""What the app hands a model-test job: a JSON spec file (and, to write a test
set, a JSON sample of the library), and the provider keys in the
environment, never in a file or an argument.

Write spec: ``{"kind": "write", "chat_base_url", "writer_model", "sample",
"out_dir"}``. Run spec: ``{"kind": "run", "setting", "models",
"chat_base_url", "embed_base_url", "embed_model", "judge_model",
"summary_length", "test_set", "out"}``. Paths are absolute.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

from app.services.ai import provider

#: The key for the chat endpoint (the app's chat connection).
KEY_ENV = "HORDE_EVAL_API_KEY"
#: The key for a separate embedding endpoint. Never the chat key: that would
#: send one provider's key to another host.
EMBED_KEY_ENV = "HORDE_EVAL_EMBED_API_KEY"

SETTINGS = ("embedding", "background", "assistant")
MAX_MODELS = 4


@dataclass(frozen=True)
class SampleVideo:
    """One library video as the app copied it out for a job."""

    id: str
    title: str
    channel: str
    description: str
    tags: tuple[str, ...]
    captions: str
    duration_sec: float
    published: str


@dataclass(frozen=True)
class WriteSpec:
    chat_base_url: str
    writer_model: str
    sample: Path
    out_dir: Path
    kind: Literal["write"] = "write"


@dataclass(frozen=True)
class RunSpec:
    setting: str
    models: tuple[str, ...]
    chat_base_url: str
    embed_base_url: str
    embed_model: str
    judge_model: str | None
    summary_length: str | None
    test_set: Path
    out: Path
    kind: Literal["run"] = "run"


def _text(raw: dict[str, Any], key: str, *, optional: bool = False) -> str:
    value = raw.get(key)
    if value is None and optional:
        return ""
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError(f"spec: {key!r} must be a non-empty string")
    return value


def _path(raw: dict[str, Any], key: str) -> Path:
    path = Path(_text(raw, key))
    if not path.is_absolute():
        raise ValueError(f"spec: {key!r} must be an absolute path")
    return path


def read_spec(path: Path) -> WriteSpec | RunSpec:
    """The spec in ``path``; a malformed one is a ``ValueError``."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"spec: cannot read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("spec: not a JSON object")
    kind = raw.get("kind")
    if kind == "write":
        return WriteSpec(
            chat_base_url=_text(raw, "chat_base_url"),
            writer_model=_text(raw, "writer_model"),
            sample=_path(raw, "sample"),
            out_dir=_path(raw, "out_dir"),
        )
    if kind == "run":
        setting = _text(raw, "setting")
        if setting not in SETTINGS:
            raise ValueError(f"spec: unknown setting {setting!r}")
        models = raw.get("models")
        if (
            not isinstance(models, list)
            or not 1 <= len(models) <= MAX_MODELS
            or not all(isinstance(m, str) and m.strip() for m in models)
            or len(set(models)) != len(models)
        ):
            raise ValueError(f"spec: 'models' is 1 to {MAX_MODELS} different names")
        judge = raw.get("judge_model")
        length = raw.get("summary_length")
        return RunSpec(
            setting=setting,
            models=tuple(models),
            chat_base_url=_text(raw, "chat_base_url"),
            embed_base_url=_text(raw, "embed_base_url", optional=True),
            embed_model=_text(raw, "embed_model", optional=True),
            judge_model=judge if isinstance(judge, str) and judge.strip() else None,
            summary_length=length if isinstance(length, str) and length else None,
            test_set=_path(raw, "test_set"),
            out=_path(raw, "out"),
        )
    raise ValueError(f"spec: unknown kind {kind!r}")


def read_sample(path: Path) -> list[SampleVideo]:
    """The library sample in ``path``; a malformed one is a ``ValueError``."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"sample: cannot read {path}: {exc}") from exc
    if not isinstance(raw, list):
        raise ValueError("sample: not a JSON list")
    videos: list[SampleVideo] = []
    for n, row in enumerate(raw):
        try:
            videos.append(
                SampleVideo(
                    id=str(row["id"]),
                    title=str(row["title"]),
                    channel=str(row["channel"]),
                    description=str(row.get("description") or ""),
                    tags=tuple(str(t) for t in row.get("tags") or ()),
                    captions=str(row["captions"]),
                    duration_sec=float(row.get("duration_sec") or 0.0),
                    published=str(row.get("published") or ""),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"sample: video {n} is malformed: {exc}") from exc
    ids = [v.id for v in videos]
    if len(set(ids)) != len(ids):
        raise ValueError("sample: a video id is listed twice")
    return videos


def live_client(base_url: str, key: str) -> httpx.Client:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return httpx.Client(
        base_url=base_url, headers=headers, timeout=httpx.Timeout(300.0, connect=10.0)
    )


def chat_client(base_url: str) -> httpx.Client:
    """The live chat endpoint, with its key from the environment."""
    return live_client(
        base_url, os.environ.get(KEY_ENV) or provider.env_key_for(base_url)
    )


def embed_client(base_url: str) -> httpx.Client:
    """A separate live embedding endpoint, with its own key only."""
    return live_client(base_url, os.environ.get(EMBED_KEY_ENV, ""))
