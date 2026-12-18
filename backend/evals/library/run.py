"""Test 1 to 4 models for one setting on a written test set (and the built-in
set for what a test set cannot hold), and write a report with every result."""

from __future__ import annotations

import json
import logging
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .. import dataset, harness, tasks
from ..cassette import Deck
from ..dataset import Dataset
from ..harness import Setup
from . import spec as specs
from .spec import RunSpec

logger = logging.getLogger(__name__)

Emit = Callable[[dict[str, Any]], None]

#: The jobs each setting runs, and on which set: ``library`` (the written test
#: set) or ``builtin`` (the evals' own golden set).
SETTING_TASKS: dict[str, tuple[tuple[str, str], ...]] = {
    "embedding": (("search", "library"),),
    "background": (
        ("summary", "library"),
        ("tags", "library"),
        ("chapters", "library"),
        ("duplicates", "builtin"),
        ("discovery", "builtin"),
    ),
    "assistant": (("ask", "library"), ("help", "builtin"), ("categories", "builtin")),
}

#: The jobs that need the embedding model: Ask finds its passages with it,
#: and categories file videos with it.
NEEDS_EMBEDDINGS = frozenset({"ask", "categories"})
NO_EMBEDDINGS = "No embedding model is set (Settings → AI)."

#: A test-set job's keys, as the test set's ``about.json`` counts them.
_KEY_NAMES = {
    "search": "search",
    "summary": "summary",
    "tags": "tag",
    "chapters": "chapter",
    "ask": "question",
}


def _keys(test_set: Path) -> dict[str, str]:
    """The test set's files as text, by path: the report keeps what it was
    scored against even after the test set is written again."""
    return {
        path.relative_to(test_set).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(test_set.rglob("*.toml"))
    }


def _job(
    kind: str,
    golden: Dataset,
    deck: Deck,
    model: str,
    setup: Setup,
) -> dict[str, Any]:
    """One job's result, or what went wrong (the other jobs still run)."""
    try:
        with harness.scratch_library() as session:
            return tasks.evaluate(
                kind, session, golden, deck, model, tasks.narrowed(kind, setup)
            )
    except Exception as exc:
        logger.warning("model test %s on %s failed", kind, model, exc_info=True)
        return {"error": str(exc) or type(exc).__name__}


def run_tests(
    spec: RunSpec,
    emit: Emit,
    *,
    live: httpx.Client | None = None,
    embed_live: httpx.Client | None = None,
) -> dict[str, Any]:
    """Run ``spec`` and write its report to ``spec.out``. ``live`` and
    ``embed_live`` replace the endpoints the spec names (tests). Raises when
    every job of every model failed; nothing is written then."""
    about = json.loads((spec.test_set / "about.json").read_text(encoding="utf-8"))
    keys = _keys(spec.test_set)
    jobs = SETTING_TASKS[spec.setting]
    sets = {
        source: dataset.load(spec.test_set) if source == "library" else dataset.load()
        for source in {source for _, source in jobs}
    }
    separate = bool(spec.embed_base_url) and spec.embed_base_url != spec.chat_base_url
    setup = Setup(
        base_url=spec.chat_base_url,
        embed_base_url=spec.embed_base_url if separate else "",
        summary_length=spec.summary_length,
        embed_model=spec.embed_model,
        judge_model=spec.judge_model,
    )
    chat = live or specs.chat_client(spec.chat_base_url)
    embed = embed_live or (
        specs.embed_client(spec.embed_base_url) if separate else None
    )
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    results: dict[str, dict[str, Any]] = {}
    # A model's own spend (not a judge's or the embedding model's); None when
    # the provider says nothing of cost.
    cost: dict[str, float | None] = {}
    seconds: dict[str, float] = {}
    done, total = 0, len(spec.models) * len(jobs)
    try:
        for model in spec.models:
            clock = time.monotonic()
            results[model] = {}
            spent, priced = 0.0, False
            for kind, source in jobs:
                emit(
                    {
                        "event": "progress",
                        "step": kind,
                        "model": model,
                        "done": done,
                        "total": total,
                    }
                )
                if source == "library" and not about["counts"].get(kind):
                    results[model][kind] = {
                        "skipped": f"The test set has no {_KEY_NAMES[kind]} keys."
                    }
                elif kind in NEEDS_EMBEDDINGS and not spec.embed_model:
                    results[model][kind] = {"skipped": NO_EMBEDDINGS}
                else:
                    # A deck per job: a provider failure stays with the deck
                    # it happened on, not the jobs after it.
                    with tempfile.TemporaryDirectory(prefix="horde-model-test-") as tmp:
                        # Each reply's cost is reported as it arrives (for
                        # the model it came from): a cancel kills this
                        # process without warning.
                        deck = Deck(
                            Path(tmp),
                            model,
                            live=chat,
                            embed_live=embed,
                            on_cost=lambda name, spent: emit(
                                {"event": "cost", "model": name, "cost_usd": spent}
                            ),
                        )
                        try:
                            results[model][kind] = _job(
                                kind, sets[source], deck, model, setup
                            )
                        finally:
                            spent += deck.tested.cost_usd
                            priced = priced or deck.tested.priced
                done += 1
            cost[model] = round(spent, 6) if priced else None
            seconds[model] = round(time.monotonic() - clock, 1)
        emit({"event": "progress", "step": "done", "done": done, "total": total})
    finally:
        if live is None:
            chat.close()
        if embed is not None and embed_live is None:
            embed.close()
    ran = [
        r for by_job in results.values() for r in by_job.values() if "skipped" not in r
    ]
    failed = [r["error"] for r in ran if "error" in r]
    if ran and len(failed) == len(ran):
        raise RuntimeError(failed[0])
    report = {
        "setting": spec.setting,
        "models": list(spec.models),
        "judge_model": spec.judge_model,
        "test_set": about,
        "keys": keys,
        "results": results,
        "cost_usd": cost,
        "seconds": seconds,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    partial = spec.out.with_name(spec.out.name + ".partial")
    partial.write_text(json.dumps(report), encoding="utf-8")
    partial.replace(spec.out)
    return report
