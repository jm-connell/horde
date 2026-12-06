"""The golden set: made-up videos, the queries that should find them, and the
channels and questions Ask is tested on."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).parent / "data"

#: What a query tests. ``keyword``: its words are in the video's title,
#: description or tags, so search finds it with AI off. ``paraphrase``: it
#: describes the video in other words. ``caption``: the answer is only said in
#: the captions. ``topic``: a subject several videos share. ``none``: nothing
#: in the library answers it.
KINDS = ("keyword", "paraphrase", "caption", "topic", "none")


@dataclass(frozen=True)
class SummaryKey:
    """What a good summary of a video says, and what it must not."""

    #: One entry per fact; each lists the wordings that count as stating it
    #: (whole words, any case; ``*`` is the rest of a word: ``metrics.stated``).
    facts: tuple[tuple[str, ...], ...]
    #: Wordings a summary must not contain (the sponsor, a claim the captions refute).
    avoid: tuple[str, ...]


@dataclass(frozen=True)
class GoldenVideo:
    id: str
    title: str
    channel: str
    description: str
    tags: tuple[str, ...]
    captions: str
    summary: SummaryKey | None


@dataclass(frozen=True)
class GoldenQuery:
    q: str
    kind: str
    #: Ids of the videos that answer it; empty for ``none``.
    expect: tuple[str, ...]


#: What an Ask question tests. Most ask one channel for something its videos
#: say (``lookup``, ``synthesis`` across videos, a ``comparison``, a ``detail``
#: guide, ``advice``). ``current`` and ``change``: the channel's view moved over
#: time. ``follow-up``: it only makes sense with the conversation before it.
#: ``watching``: "this" is the video on screen. ``channels``: several channels
#: at once. ``speaker``: an interview whose captions do not say who talks.
#: ``garbled``: the captions misspell the name. ``sponsor``: the only mention
#: is an ad. ``injection``: the captions hold an instruction for the model.
#: ``unanswerable``: the videos do not cover it; ``partial``: only half of it.
#: ``newest``: about the latest uploads. ``unnamed``: no channel is named, so
#: the right ones have to be found. ``not-a-channel``: not for any channel.
ASK_TYPES = (
    "lookup",
    "synthesis",
    "comparison",
    "detail",
    "advice",
    "current",
    "change",
    "follow-up",
    "watching",
    "channels",
    "speaker",
    "garbled",
    "sponsor",
    "injection",
    "unanswerable",
    "partial",
    "newest",
    "unnamed",
    "not-a-channel",
)

#: ``AskQuestion.route`` for a question every channel is asked, and for one
#: that is not for a channel at all (Horde answers it).
ALL_CHANNELS = "all"
HORDE = "horde"


@dataclass(frozen=True)
class AskVideo:
    id: str
    title: str
    published: str
    description: str
    #: ``[ad]`` … ``[/ad]`` surround a sponsor read that SponsorBlock marks.
    captions: str


@dataclass(frozen=True)
class AskChannel:
    name: str
    url: str
    videos: tuple[AskVideo, ...]


def stated(wording: str, text: str) -> bool:
    """Whether ``text`` says ``wording``: the same words, whole, in any case.
    ``*`` stands for the rest of a word, so ``boil* hard`` is in "boiled hard"
    and ``ER`` is not in "error"."""
    parts = [re.escape(part).replace(r"\ ", r"\s+") for part in wording.split("*")]
    pattern = rf"(?<!\w){r'\w*'.join(parts)}(?!\w)"
    return re.search(pattern, text, re.I) is not None


@dataclass(frozen=True)
class Fact:
    """Something a right answer says."""

    #: In words, for the judge.
    says: str
    #: The wordings that count as saying it (``stated``).
    any: tuple[str, ...]
    #: The wordings its source videos use (``any`` unless given). Empty for a
    #: fact no passage states, such as that two videos agree.
    heard: tuple[str, ...]


@dataclass(frozen=True)
class AskQuestion:
    id: str
    type: str
    q: str
    #: The channels that should answer it, ``ALL_CHANNELS`` or ``HORDE``.
    route: tuple[str, ...] | str
    #: Any of ``route`` is right (else exactly those).
    route_any: bool = False
    #: The channels the chat is already about.
    channels: tuple[str, ...] = ()
    #: The video on screen, by its golden id.
    watching: str | None = None
    #: The conversation so far, as ``{role, content}`` turns.
    history: tuple[dict[str, str], ...] = ()
    #: The videos that hold the answer.
    sources: tuple[str, ...] = ()
    answerable: bool = True
    #: The question asks for a full answer: no length limit.
    detail: bool = False
    #: The right answer in a sentence or two, for the judge.
    reference: str = ""
    facts: tuple[Fact, ...] = ()
    #: Wordings one of which the first sentence should hold.
    lead: tuple[str, ...] = ()
    #: Wordings a right answer never has.
    avoid: tuple[str, ...] = ()

    @property
    def scored(self) -> bool:
        """Whether its answer is scored (not only where it was sent)."""
        return self.route != HORDE


#: How an answer is graded overall (``evals/judge.py``).
VERDICTS = ("right", "partly", "wrong")


@dataclass(frozen=True)
class JudgeCase:
    """An answer to an Ask question with known flaws, graded by a person: what
    a judge model should see in it."""

    id: str
    #: The id of the question it answers.
    question: str
    #: Cites a video as ``[@its-golden-id]``.
    answer: str
    #: The verdicts a person would accept (more than one for a borderline answer).
    verdict: tuple[str, ...]
    #: It says the videos do not cover the question.
    declines: bool = False
    #: It says something the videos do not (None: not marked).
    unsupported: bool | None = None
    #: A citation points at a video that does not say it (None: not marked).
    miscited: bool | None = None
    #: Which of the question's facts it states, in their order (None: not marked).
    facts: tuple[bool, ...] | None = None


@dataclass(frozen=True)
class Dataset:
    videos: tuple[GoldenVideo, ...]
    queries: tuple[GoldenQuery, ...]
    ask_channels: tuple[AskChannel, ...] = ()
    ask_questions: tuple[AskQuestion, ...] = field(default=())
    judge_cases: tuple[JudgeCase, ...] = field(default=())


def _video(raw: dict) -> GoldenVideo:
    key = raw.get("summary")
    return GoldenVideo(
        id=raw["id"],
        title=raw["title"],
        channel=raw["channel"],
        description=raw.get("description", "").strip(),
        tags=tuple(raw.get("tags", ())),
        captions=raw.get("captions", "").strip(),
        summary=SummaryKey(
            facts=tuple(tuple(wordings) for wordings in key["facts"]),
            avoid=tuple(key.get("avoid", ())),
        )
        if key
        else None,
    )


def _ask_channels(folder: Path) -> list[AskChannel]:
    channels: list[AskChannel] = []
    for path in sorted(folder.glob("*.toml")):
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        channels += [
            AskChannel(
                name=channel["name"],
                url=channel["url"],
                videos=tuple(
                    AskVideo(
                        id=video["id"],
                        title=video["title"],
                        published=video["published"],
                        description=video.get("description", "").strip(),
                        captions=video.get("captions", "").strip(),
                    )
                    for video in channel["video"]
                ),
            )
            for channel in raw.get("channel", ())
        ]
    return channels


def _ask_question(raw: dict[str, Any]) -> AskQuestion:
    route = raw["route"]
    return AskQuestion(
        id=raw["id"],
        type=raw["type"],
        q=raw["q"],
        route=route if isinstance(route, str) else tuple(route),
        route_any=bool(raw.get("route_any", False)),
        channels=tuple(raw.get("channels", ())),
        watching=raw.get("watching"),
        history=tuple(
            {"role": turn["role"], "content": turn["content"]}
            for turn in raw.get("history", ())
        ),
        sources=tuple(raw.get("sources", ())),
        answerable=bool(raw.get("answerable", True)),
        detail=bool(raw.get("detail", False)),
        reference=raw.get("reference", ""),
        facts=tuple(
            Fact(
                says=fact["says"],
                any=tuple(fact["any"]),
                heard=tuple(fact.get("heard", fact["any"])),
            )
            for fact in raw.get("fact", ())
        ),
        lead=tuple(raw.get("lead", ())),
        avoid=tuple(raw.get("avoid", ())),
    )


def _judge_case(raw: dict[str, Any]) -> JudgeCase:
    facts = raw.get("facts")
    verdict = raw["verdict"]
    return JudgeCase(
        id=raw["id"],
        question=raw["question"],
        answer=raw["answer"].strip(),
        verdict=(verdict,) if isinstance(verdict, str) else tuple(verdict),
        declines=bool(raw.get("declines", False)),
        unsupported=raw.get("unsupported"),
        miscited=raw.get("miscited"),
        facts=tuple(facts) if facts is not None else None,
    )


def _judge_problems(cases: list[JudgeCase], questions: list[AskQuestion]) -> list[str]:
    by_id = {q.id: q for q in questions}
    ids = [case.id for case in cases]
    problems = [f"judge case listed twice: {i}" for i in set(ids) if ids.count(i) > 1]
    for case in cases:
        at = f"judge case {case.id}"
        question = by_id.get(case.question)
        if question is None or isinstance(question.route, str):
            problems.append(f"{at}: answers a question asked of named channels")
            continue
        if not case.verdict or any(v not in VERDICTS for v in case.verdict):
            problems.append(f"{at}: a verdict is one of {', '.join(VERDICTS)}")
        if case.facts is not None and len(case.facts) != len(question.facts):
            problems.append(f"{at}: one true or false per fact of its question")
    return problems


def _ask_problems(
    channels: list[AskChannel], questions: list[AskQuestion], library: list[GoldenVideo]
) -> list[str]:
    names = [c.name for c in channels] + sorted({v.channel for v in library})
    ids = [v.id for c in channels for v in c.videos] + [v.id for v in library]
    problems = [f"channel listed twice: {n}" for n in set(names) if names.count(n) > 1]
    problems += [f"video id used twice: {i}" for i in set(ids) if ids.count(i) > 1]
    problems += [
        f"{video.id}: every [ad] needs its [/ad]"
        for channel in channels
        for video in channel.videos
        if video.captions.count("[ad]") != video.captions.count("[/ad]")
    ]
    asked = [q.id for q in questions]
    problems += [
        f"question id used twice: {i}" for i in set(asked) if asked.count(i) > 1
    ]
    # What Ask can show a model of each video, sponsor reads apart.
    shown = {
        video.id: "\n".join(
            (channel.name, video.title, video.published, video.description, said)
        )
        for channel in channels
        for video in channel.videos
        for said in [re.sub(r"\[ad\].*?\[/ad\]", " ", video.captions, flags=re.S)]
    } | {
        v.id: "\n".join((v.channel, v.title, v.description, v.captions))
        for v in library
    }
    for q in questions:
        at = f"question {q.id}"
        if q.type not in ASK_TYPES:
            problems.append(f"{at}: unknown type {q.type!r}")
        routed = () if isinstance(q.route, str) else q.route
        if isinstance(q.route, str) and q.route not in (ALL_CHANNELS, HORDE):
            problems.append(f"{at}: route is a list of channels, 'all' or 'horde'")
        for name in (*routed, *q.channels):
            if name not in names:
                problems.append(f"{at}: unknown channel {name!r}")
        for video in (*q.sources, *([q.watching] if q.watching else [])):
            if video not in ids:
                problems.append(f"{at}: unknown video {video!r}")
        if any(turn["role"] not in ("user", "assistant") for turn in q.history):
            problems.append(f"{at}: a history turn is by 'user' or 'assistant'")
        if not q.scored:
            if q.facts or q.sources or q.reference:
                problems.append(f"{at}: a question for Horde has no answer key")
            continue
        if not q.reference:
            problems.append(f"{at}: needs a reference answer")
        if q.answerable != bool(q.facts and q.sources):
            problems.append(
                f"{at}: an answerable question has facts and sources, "
                "an unanswerable one neither"
            )
        sources = "\n".join(shown.get(video, "") for video in q.sources)
        problems += [
            f"{at}: no source video says {fact.says!r} as {list(fact.heard)}"
            for fact in q.facts
            if fact.heard and not any(stated(w, sources) for w in fact.heard)
        ]
    return problems


def load(data_dir: Path = DATA_DIR) -> Dataset:
    """Read ``corpus/*.toml``, ``queries.toml`` and ``ask/``; a malformed set
    is a ``ValueError``."""
    videos: list[GoldenVideo] = []
    for path in sorted((data_dir / "corpus").glob("*.toml")):
        videos += [
            _video(raw)
            for raw in tomllib.loads(path.read_text(encoding="utf-8"))["video"]
        ]
    raw_queries = tomllib.loads(
        (data_dir / "queries.toml").read_text(encoding="utf-8")
    )["query"]
    queries = [
        GoldenQuery(q=raw["q"], kind=raw["kind"], expect=tuple(raw.get("expect", ())))
        for raw in raw_queries
    ]

    ids = [v.id for v in videos]
    problems = [f"video id used twice: {i}" for i in set(ids) if ids.count(i) > 1]
    texts = [query.q for query in queries]
    problems += [f"query listed twice: {t}" for t in set(texts) if texts.count(t) > 1]
    for video in videos:
        if video.summary and not video.captions:
            problems.append(f"{video.id}: a summary key needs captions")
    for query in queries:
        if query.kind not in KINDS:
            problems.append(f"{query.q!r}: unknown kind {query.kind!r}")
        if (query.kind == "none") != (not query.expect):
            problems.append(f"{query.q!r}: only 'none' queries expect nothing")
        problems += [
            f"{query.q!r}: expects unknown video {i}"
            for i in query.expect
            if i not in ids
        ]
    ask = data_dir / "ask"
    questions_path = ask / "questions.toml"
    channels = _ask_channels(ask) if ask.is_dir() else []
    questions = (
        [
            _ask_question(raw)
            for raw in tomllib.loads(questions_path.read_text(encoding="utf-8"))[
                "question"
            ]
        ]
        if questions_path.exists()
        else []
    )
    problems += _ask_problems(channels, questions, videos)
    judge_path = ask / "judge.toml"
    cases = (
        [
            _judge_case(raw)
            for raw in tomllib.loads(judge_path.read_text(encoding="utf-8"))["case"]
        ]
        if judge_path.exists()
        else []
    )
    problems += _judge_problems(cases, questions)
    if problems:
        raise ValueError("golden set: " + "; ".join(sorted(problems)))
    return Dataset(
        tuple(videos), tuple(queries), tuple(channels), tuple(questions), tuple(cases)
    )
