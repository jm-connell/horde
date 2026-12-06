"""Ask on the golden channels.

Every question goes through Horde's own routing, search and answering, the way
the Ask page sends it, and is scored on where it was sent, which videos the
model was given, and what it said and cited. The made-up channels of
``data/ask/`` and the golden library's channels are indexed as Ask channels;
"today" is fixed, so the prompt (which carries the date) and the weight given
to recent videos are the same on every run.

The channels are small: nearly a whole channel fits in what the model reads.
This measures how a model routes, answers and cites from what search found,
not how search copes with a channel of a thousand videos.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Self
from unittest.mock import patch

from sqlmodel import Session

from app.context import current
from app.models import KbChannel, KbChannelStatus, KbVideo, require_id
from app.services.auth import accounts
from app.services.auth.accounts import AuthUser
from app.services.knowledge import (
    ask_chat,
    captions,
    embed,
    indexing,
    retrieval,
    threads,
)

from . import judge, metrics
from .cassette import Deck
from .dataset import (
    HORDE,
    AskChannel,
    AskQuestion,
    AskVideo,
    Dataset,
    JudgeCase,
)
from .harness import Setup, stamp, use_models

#: The day every question is asked on.
TODAY = date(2026, 6, 1)

#: One cue per caption line (``chunking.LINE_WINDOW_SEC``), at speaking pace.
_LINE_SEC = 5
_LINE_WORDS = 15
_AD = re.compile(r"\[/?ad\]")
#: A citation of a video by its golden id, in a judge case's answer.
_CITES_VIDEO = re.compile(r"\[@([\w-]+)\]")
#: Characters of excerpts a judge case's answer is graded against: Ask's own
#: budget for a hosted mid-size model.
_CASE_BUDGET = 36000


class _Today(date):
    @classmethod
    def today(cls) -> Self:
        return cls(TODAY.year, TODAY.month, TODAY.day)


class _Now(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls(TODAY.year, TODAY.month, TODAY.day, 12, tzinfo=tz)


@contextmanager
def on_the_day() -> Iterator[None]:
    """Ask reads the clock twice (the date in its prompt, the age of a video
    for a question about what is current): both say ``TODAY`` in the block."""
    with (
        patch.object(ask_chat, "date", _Today),
        patch.object(retrieval, "datetime", _Now),
    ):
        yield


def captions_file(text: str) -> tuple[str, list[tuple[int, int]]]:
    """``text`` as a WebVTT file with one cue per caption line, and the spans
    (in seconds) of the sponsor reads that ``[ad]`` … ``[/ad]`` surround."""
    cues: list[str] = []
    spans: list[tuple[int, int]] = []
    for n, part in enumerate(_AD.split(text)):
        words = part.split()
        start = len(cues) * _LINE_SEC
        cues += [
            " ".join(words[i : i + _LINE_WORDS])
            for i in range(0, len(words), _LINE_WORDS)
        ]
        if n % 2 and words:
            spans.append((start, len(cues) * _LINE_SEC))
    lines = ["WEBVTT", ""]
    for n, cue in enumerate(cues):
        at = n * _LINE_SEC
        lines += [f"{stamp(at)} --> {stamp(at + _LINE_SEC)}", cue, ""]
    return "\n".join(lines), spans


def _digest(golden_id: str) -> bytes:
    return hashlib.sha256(golden_id.encode()).digest()


def _yt_id(golden_id: str) -> str:
    """A stand-in for the YouTube id of a made-up video."""
    return base64.urlsafe_b64encode(_digest(golden_id))[:11].decode()


def _library_channels(dataset: Dataset) -> list[AskChannel]:
    """The golden library's channels as Ask channels. Its videos have no
    upload date: each gets one from its id, between 2023 and 2025."""
    by_channel: dict[str, list[AskVideo]] = {}
    for video in dataset.videos:
        days = int.from_bytes(_digest(video.id)[:2]) % 1000
        by_channel.setdefault(video.channel, []).append(
            AskVideo(
                id=video.id,
                title=video.title,
                published=(date(2023, 1, 1) + timedelta(days=days)).isoformat(),
                description=video.description,
                captions=video.captions,
            )
        )
    return [
        AskChannel(
            name=name,
            url="https://www.youtube.com/@" + re.sub(r"\W+", "", name.lower()),
            videos=tuple(videos),
        )
        for name, videos in sorted(by_channel.items())
    ]


@dataclass
class Index:
    """The seeded Ask index: row ids by channel name, and golden ids by the
    stand-in YouTube id (and back)."""

    channels: dict[str, int] = field(default_factory=dict)
    golden: dict[str, str] = field(default_factory=dict)
    yt: dict[str, str] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)


def seed(session: Session, dataset: Dataset) -> Index:
    """Index every golden channel for Ask, as the indexer would have: captions
    cut into passages, sponsor reads marked. Nothing is embedded yet."""
    index = Index()
    for channel in [*dataset.ask_channels, *_library_channels(dataset)]:
        row = KbChannel(
            channel_url=channel.url,
            channel_name=channel.name,
            status=KbChannelStatus.ready,
        )
        session.add(row)
        session.commit()
        index.channels[channel.name] = require_id(row)
        newest_first = sorted(channel.videos, key=lambda v: v.published, reverse=True)
        for position, gold in enumerate(newest_first):
            yt_id = _yt_id(gold.id)
            index.golden[yt_id] = gold.id
            index.yt[gold.id] = yt_id
            index.titles[gold.id] = gold.title
            video = KbVideo(
                kb_channel_id=require_id(row),
                yt_id=yt_id,
                title=gold.title,
                description=gold.description or None,
                published_at=gold.published,
                position=position,
            )
            vtt, ads = captions_file(gold.captions)
            if ads:
                video.sponsor_segments = json.dumps(
                    [[start, end, "sponsor"] for start, end in ads]
                )
            session.add(video)
            session.commit()
            result = (
                captions.CaptionResult(captions.FETCHED, vtt=vtt, auto=True)
                if gold.captions
                else captions.CaptionResult(captions.NO_CAPTIONS)
            )
            indexing.apply_result(session, video, result)
    return index


def embed_index(session: Session, index: Index) -> None:
    for channel_id in index.channels.values():
        # A channel here has fewer videos than one batch holds.
        skipped = embed.embed_channel_batch(session, channel_id)
        if skipped:
            raise RuntimeError(f"Ask channels were not embedded: {skipped}")


def _user(session: Session) -> AuthUser:
    """The account that asks: the library's first, so its administrator."""
    return AuthUser.of(
        accounts.create_user(session, "evals", secrets.token_urlsafe(24))
    )


@dataclass
class Turn:
    """One question as Ask handled it."""

    #: The channels it was sent to, or ``HORDE``.
    routed: list[str] | str
    #: The reply as the model wrote it, citing excerpts by their own numbers.
    raw: str = ""
    #: The reply as the user reads it, its citations renumbered.
    answer: str = ""
    #: Whether the model wrote it (not Horde, having found nothing to read).
    by_model: bool = False
    #: Golden ids of the videos cited, and of those the model was given.
    cited: list[str] = field(default_factory=list)
    retrieved: list[str] = field(default_factory=list)
    #: The excerpts as the model read them.
    excerpts: str = ""
    error: str | None = None


def _events(stream: Iterator[str]) -> Iterator[dict[str, Any]]:
    for event in stream:
        yield json.loads(event.removeprefix("data: "))


def ask(session: Session, user: AuthUser, question: AskQuestion, index: Index) -> Turn:
    """Send ``question`` the way the Ask page does: pick where it is answered
    from, then (for channels) run the turn."""
    thread_id: int | None = None
    if question.history:
        thread_id = require_id(
            threads.start(session, user.id, question.history[0]["content"])
        )
        for said in question.history:
            threads.add(session, thread_id, role=said["role"], content=said["content"])
    route = ask_chat.pick_route(
        session,
        question.q,
        channel_ids=[index.channels[name] for name in question.channels] or None,
    )
    if not route.channels:
        return Turn(routed=HORDE)
    turn = Turn(routed=[c.channel_name or c.channel_url for c in route.channels])
    # The session read the channels; the turn below writes in its own.
    session.commit()

    found: list[retrieval.Excerpt] = []
    retrieve = retrieval.retrieve

    def spy(*args: Any, **kwargs: Any) -> list[retrieval.Excerpt]:
        found[:] = retrieve(*args, **kwargs)
        return found

    with patch.object(retrieval, "retrieve", spy):
        stream = ask_chat.stream_ask_events(
            user,
            question.q,
            thread_id=thread_id,
            route=route,
            page=None,
            data_consent="",
            page_video_id=index.yt[question.watching] if question.watching else None,
        )
        for event in _events(stream):
            kind = event.get("type")
            if kind == "token":
                turn.raw += event["text"]
            elif kind == "references":
                turn.cited = list(
                    dict.fromkeys(
                        index.golden[ref["yt_id"]] for ref in event["references"]
                    )
                )
            elif kind == "done":
                turn.answer = event["message"]["content"]
            elif kind == "error":
                turn.error = str(event.get("detail") or "error")
    turn.by_model = bool(turn.raw)
    turn.retrieved = list(dict.fromkeys(index.golden[e.yt_id] for e in found))
    turn.excerpts = retrieval.format_excerpts(found)
    return turn


def _record(
    question: AskQuestion, turn: Turn, channels: int, calls: Sequence[dict[str, float]]
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "type": question.type,
        "routed": turn.routed,
        "route_ok": metrics.ask_route_ok(question, turn.routed, channels),
    }
    if not question.scored:
        return record
    record |= metrics.ask_record(
        question,
        answer=turn.answer,
        cited=turn.cited,
        retrieved=turn.retrieved,
        excerpts=turn.excerpts,
    )
    if turn.error:
        record["error"] = turn.error
    if calls:
        # As recorded. The first word comes after the calls before the answer
        # (which channel, what to search for) and the model's own wait.
        last = calls[-1]
        record["cost"] = round(sum(c["cost"] for c in calls), 6)
        record["seconds"] = round(sum(c["seconds"] for c in calls), 2)
        if "first_seconds" in last:
            before = sum(c["seconds"] for c in calls[:-1])
            record["first_seconds"] = round(before + last["first_seconds"], 2)
    return record


def _grade(
    model: str, question: AskQuestion, turn: Turn, index: Index
) -> dict[str, Any] | None:
    if not turn.by_model:
        return judge.unread(question)
    watching = index.titles[question.watching] if question.watching else None
    return judge.grade(model, question, turn.excerpts, turn.raw, watching)


def _models(setup: Setup, **models: str) -> None:
    use_models(setup.base_url, embed_model=setup.embed_model, **models)


def evaluate(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Ask every golden question with ``model`` as the Assistant model."""
    # Ask never calls the chat model, but nothing else is configured either.
    _models(setup, help_model=model, chat_model=model)
    index = seed(session, dataset)
    user = _user(session)
    asked = deck.tested.chat_log
    records: dict[str, dict[str, Any]] = {}
    turns: dict[str, Turn] = {}
    with deck.serving(), on_the_day():
        embed_index(session, index)
        for question in dataset.ask_questions:
            before = len(asked)
            turn = ask(session, user, question, index)
            turns[question.id] = turn
            records[question.id] = _record(
                question, turn, len(index.channels), asked[before:]
            )
            if deck.problem() is not None:
                break  # raised on leaving the block: no use asking the rest
        if setup.judge_model:
            for question in dataset.ask_questions:
                if question.id in records and question.scored:
                    records[question.id]["judge"] = _grade(
                        setup.judge_model, question, turns[question.id], index
                    )
    scored = list(records.values())
    return {
        "kind": "ask",
        "model": model,
        "base_url": setup.base_url,
        "embed_model": setup.embed_model,
        "judge_model": setup.judge_model,
        "asked_on": TODAY.isoformat(),
        "metrics": metrics.ask_metrics(scored),
        "by_type": metrics.ask_by_type(scored),
        "usage": metrics.ask_usage(scored),
        "questions": records,
    }


def _case_excerpts(
    session: Session, question: AskQuestion, index: Index
) -> list[retrieval.Excerpt]:
    """What Ask's search finds for ``question`` in its channels, with nothing
    a chat model adds: the same for every judge."""
    channels = [
        channel
        for name in question.route
        if (channel := session.get(KbChannel, index.channels[name])) is not None
    ]
    return retrieval.retrieve(
        session,
        current().knowledge.vectors,
        channels,
        question.q,
        retrieval.Expansion(),
        budget_chars=_CASE_BUDGET,
    )


def _numbered(case: JudgeCase, excerpts: list[retrieval.Excerpt], index: Index) -> str:
    """The case's answer citing excerpts by number, as a model would."""

    def number(match: re.Match[str]) -> str:
        yt_id = index.yt.get(match.group(1))
        cited = [e.n for e in excerpts if e.yt_id == yt_id and not e.is_description]
        if not cited:
            raise ValueError(
                f"judge case {case.id}: no passage of {match.group(1)} is among "
                "the excerpts of its question"
            )
        return f"[{cited[0]}]"

    return _CITES_VIDEO.sub(number, case.answer)


def evaluate_judge(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Have ``model`` grade the answers with known flaws, and score how often
    it sees what a person marked."""
    _models(setup, chat_model=model)
    index = seed(session, dataset)
    questions = {q.id: q for q in dataset.ask_questions}
    asked = deck.tested.chat_log
    cases: dict[str, dict[str, Any]] = {}
    with deck.serving(), on_the_day():
        embed_index(session, index)
        for case in dataset.judge_cases:
            question = questions[case.question]
            excerpts = _case_excerpts(session, question, index)
            before = len(asked)
            graded = judge.grade(
                model,
                question,
                retrieval.format_excerpts(excerpts),
                _numbered(case, excerpts, index),
            )
            calls = asked[before:]
            cases[case.id] = {
                "agrees": judge.agreement(case, graded),
                "graded": graded,
                "cost": round(sum(c["cost"] for c in calls), 6),
                "seconds": round(sum(c["seconds"] for c in calls), 2),
            }
            if deck.problem() is not None:
                break
    return {
        "kind": "judge",
        "model": model,
        "base_url": setup.base_url,
        "embed_model": setup.embed_model,
        "metrics": metrics.judge_metrics(list(cases.values())),
        "usage": metrics.judge_usage(list(cases.values())),
        "cases": cases,
    }
