"""The evals there are, by name, and the model setting each one tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from . import ask, features, harness, metrics
from .cassette import Deck
from .dataset import Dataset
from .harness import Setup


@dataclass(frozen=True)
class Task:
    #: The kind of model it tests: ``embed`` (the embedding model), ``chat``
    #: (the chat model: background work), ``assistant`` (the Assistant model:
    #: Ask and the library's categories) or ``judge`` (the model that grades
    #: the Assistant's answers).
    slot: str
    run: Callable[[Session, Dataset, Deck, str, Setup], dict[str, Any]]
    #: The parts of a ``Setup`` it reads, besides the endpoint.
    reads: tuple[str, ...] = ()
    #: Whether a recording of it is committed and replayed by the gate. One
    #: that is not can only be compared, against the live provider.
    gated: bool = True
    #: How several runs become one result, for an eval whose answers differ
    #: from one run to the next (``compare --runs``).
    runs: Callable[[Sequence[dict[str, Any]]], dict[str, Any]] | None = None


TASKS: dict[str, Task] = {
    "search": Task("embed", harness.evaluate_search),
    "summary": Task("chat", harness.evaluate_summaries, ("summary_length",)),
    "tags": Task("chat", features.evaluate_tags),
    "chapters": Task("chat", features.evaluate_chapters),
    "duplicates": Task("chat", features.evaluate_duplicates),
    "discovery": Task("chat", features.evaluate_discovery),
    # One open request whose result also depends on the embedding model: a
    # recording would hold the library's embeddings a second time.
    "categories": Task(
        "assistant",
        features.evaluate_categories,
        ("embed_model",),
        gated=False,
        runs=metrics.categories_runs,
    ),
    "ask": Task(
        "assistant",
        ask.evaluate,
        ("embed_model", "judge_model"),
        runs=metrics.ask_runs,
    ),
    # Horde's documentation is part of what the model is sent: a recording
    # would go stale with every change to the docs.
    "help": Task("assistant", ask.evaluate_help, ("judge_model",), gated=False),
    "judge": Task("judge", ask.evaluate_judge, ("embed_model",)),
}


def evaluate(
    kind: str, session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Run the eval ``kind`` on ``model``."""
    return TASKS[kind].run(session, dataset, deck, model, setup)


def narrowed(kind: str, setup: Setup) -> Setup:
    """``setup`` with only what the eval ``kind`` reads: two runs of it with
    the same one give the same result."""
    read = {name: getattr(setup, name) for name in TASKS[kind].reads}
    return Setup(base_url=setup.base_url, embed_base_url=setup.embed_base_url, **read)


def setup_of(result: dict[str, Any]) -> Setup:
    """The setup a stored result was made with: what replays it. (A summary
    baseline is always at the app's default length.)"""
    stored = Setup(
        base_url=result["base_url"],
        embed_model=result.get("embed_model") or harness.EMBED_MODEL,
        judge_model=result.get("judge_model"),
    )
    return narrowed(result["kind"], stored)
