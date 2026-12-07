"""What a model test starts from: the test writer, the judge and, for each
setting, the model in use and the one Horde recommends; and what the jobs
chosen are estimated to cost (``estimate.py``)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlmodel import Session

from ...context import AppContext
from .. import app_settings
from ..ai import help_model, provider
from . import estimate, sample, store
from .estimate import Counts, RunEstimate

Setting = Literal["embedding", "background", "assistant"]
SETTINGS: tuple[Setting, ...] = ("embedding", "background", "assistant")

#: The test writer on OpenRouter: a strong model, used once per test set.
WRITER_ON_OPENROUTER = "openai/gpt-6.1-terra"
#: The judge the evals calibrated (ADR 0049, ``evals/judge.py``).
JUDGE_ON_OPENROUTER = "openai/gpt-6-luna"
#: The embedding model an OpenRouter install starts with (``app_settings``).
EMBED_ON_OPENROUTER = "openai/text-embedding-3-small"


@dataclass(frozen=True)
class SettingModels:
    current: str
    #: "" where Horde has no recommendation (providers other than OpenRouter).
    recommended: str


@dataclass(frozen=True)
class Defaults:
    writer: str
    judge: str
    settings: dict[Setting, SettingModels]


def _on_openrouter() -> bool:
    chat = provider.chat_connection()
    return chat is not None and chat.is_openrouter


def assistant_model() -> str:
    """The model Ask answers with. Not ``help_model.assistant_model``: on a
    stock local model that one saves a larger one, and reading the defaults
    must change nothing."""
    ai = app_settings.ai_settings()
    chosen = str(ai.get("help_model") or "").strip()
    return chosen or help_model.default_model() or str(ai.get("chat_model") or "")


def writer_default() -> str:
    return WRITER_ON_OPENROUTER if _on_openrouter() else assistant_model()


def judge_default() -> str:
    return JUDGE_ON_OPENROUTER if _on_openrouter() else writer_default()


def defaults() -> Defaults:
    ai = app_settings.ai_settings()
    openrouter = _on_openrouter()
    embed = provider.embed_endpoint()
    return Defaults(
        writer=writer_default(),
        judge=judge_default(),
        settings={
            "embedding": SettingModels(
                str(ai.get("embed_model") or ""),
                EMBED_ON_OPENROUTER
                if embed is not None and embed.is_openrouter
                else "",
            ),
            "background": SettingModels(
                str(ai.get("chat_model") or ""),
                provider.OPENROUTER_DEFAULT_MODEL if openrouter else "",
            ),
            "assistant": SettingModels(
                assistant_model(),
                provider.OPENROUTER_ASSISTANT_MODEL if openrouter else "",
            ),
        },
    )


@dataclass(frozen=True)
class WritePlan:
    """Writing a test set: what it costs, and what the test set will hold at
    most (for the runs queued after it)."""

    estimate: RunEstimate
    counts: Counts


def plan_write(
    ctx: AppContext, session: Session, writer: str, sample_size: int
) -> WritePlan | None:
    """Writing a test set from ``sample_size`` videos; None when no video
    qualifies for the sample."""
    picked = sample.pick_sample(session, sample_size)
    if not picked:
        return None
    # The writer is shown the opening captions tagging reads, then the captions.
    chars = sum(
        min(len(video["captions"]), estimate.TAG_CAPTION_CHARS)
        + min(len(video["captions"]), estimate.WRITER_CAPTION_CHARS)
        for video in picked
    )
    pricing = estimate.prices_for(ctx, embedding=False, models=[writer])
    return WritePlan(
        estimate.estimate_write(writer, chars, len(picked), pricing),
        Counts.planned(picked),
    )


def estimate_run(
    ctx: AppContext,
    setting: Setting,
    models: Sequence[str],
    judge: str | None,
    counts: Counts | None = None,
) -> RunEstimate:
    """What testing ``models`` for ``setting`` costs, on the current test set
    or on one that will hold ``counts``."""
    pricing = estimate.prices_for(
        ctx,
        embedding=setting == "embedding",
        models=[*models, judge] if judge and setting == "assistant" else models,
    )
    summary_length = app_settings.ai_settings().get("summary_length")
    return estimate.estimate_run(
        setting,
        models,
        counts if counts is not None else Counts.of(store.read_about() or {}),
        pricing,
        judge=judge if setting == "assistant" else None,
        summary_length=str(summary_length) if summary_length else None,
        embeddings=provider.embed_connection() is not None,
    )
