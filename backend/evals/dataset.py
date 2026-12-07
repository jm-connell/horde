"""The golden set: made-up videos, the queries that should find them, the
channels and questions Ask is tested on, and the answer keys of the other AI
features (tags, chapters, duplicate checks, searches for Recommended)."""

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
    #: The subject area it is filed under (its file in ``corpus/``).
    area: str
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
#: ``video``: about one library video, answered from that video alone.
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
    "video",
)

#: ``AskQuestion.route`` for a question every channel is asked, for one that
#: is not for a channel at all (Horde answers it), and for one about the
#: library video the chat is on.
ALL_CHANNELS = "all"
HORDE = "horde"
VIDEO = "video"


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
    #: Wordings that say it (``stated``). No answer is graded by them: the
    #: judge reads meaning. They are what ``heard`` is unless given.
    any: tuple[str, ...]
    #: The wordings its source videos use (``any`` unless given). Empty for a
    #: fact no passage states, such as that two videos agree.
    heard: tuple[str, ...]


@dataclass(frozen=True)
class AskQuestion:
    id: str
    type: str
    q: str
    #: The channels that should answer it, ``ALL_CHANNELS``, ``HORDE`` or
    #: ``VIDEO``.
    route: tuple[str, ...] | str
    #: Any of ``route`` is right (else exactly those).
    route_any: bool = False
    #: The channels the chat is already about.
    channels: tuple[str, ...] = ()
    #: The video on screen, by its golden id.
    watching: str | None = None
    #: The library video the chat is about, by its golden id (``VIDEO``).
    video: str | None = None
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
    """An answer with known flaws, graded by a person: what a judge model
    should see in it. One to a question about Horde or the asker's own things
    marks only its verdict and facts."""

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
class HelpQuestion:
    """A question about Horde itself, answered from its documentation."""

    id: str
    q: str
    #: What a good answer says, for the judge.
    reference: str = ""
    #: The buttons a good answer offers: one of these tokens, written without
    #: the brackets (``setting:trash``, ``set:theme=nord``, ``page:download``).
    links: tuple[str, ...] = ()
    #: The points a good answer makes, in plain words, for the judge.
    facts: tuple[str, ...] = ()
    #: False when Horde cannot do it: a good answer says so.
    answerable: bool = True


@dataclass(frozen=True)
class Watched:
    """A library video the asker watched: to the end, or ``minutes`` of it."""

    video: str
    days_ago: int
    minutes: int | None = None


@dataclass(frozen=True)
class Download:
    """One of the asker's downloads: a library ``video`` once it is done,
    else a ``title`` still to come or one that failed with ``error``."""

    status: str
    days_ago: int
    video: str | None = None
    title: str = ""
    error: str = ""
    progress: int = 0


@dataclass(frozen=True)
class OwnPlaylist:
    name: str
    videos: tuple[str, ...]


@dataclass(frozen=True)
class MyData:
    """The asker's own things, for the questions about them."""

    watched: tuple[Watched, ...] = ()
    downloads: tuple[Download, ...] = ()
    playlists: tuple[OwnPlaylist, ...] = ()


@dataclass(frozen=True)
class DataQuestion:
    """A question about the asker's own things, answered from ``MyData``."""

    id: str
    q: str
    #: What a good answer says, for the judge.
    reference: str
    #: The points a good answer makes, in plain words, for the judge.
    facts: tuple[str, ...]
    #: What the data holds that does not answer the question: a good answer
    #: does not give it as part of its answer.
    wrong: tuple[str, ...] = ()


@dataclass(frozen=True)
class TagKey:
    """What a good set of tags for a library video covers. The video is tagged
    from nothing: its own tags are held back."""

    video: str
    #: One entry per subject; each lists wordings one of which a tag states.
    topics: tuple[tuple[str, ...], ...]
    #: Tags other videos of the library carry that fit this one: a model
    #: should reuse them as spelled, so related videos share tags.
    reuse: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChapterPart:
    #: Where it starts: the index of its first word in the captions.
    word: int
    #: Wordings one of which a fitting title states.
    about: tuple[str, ...]
    #: A change of subject, not a step within one.
    main: bool = True


@dataclass(frozen=True)
class ChapterKey:
    """A video and where its parts begin, after its opening."""

    id: str
    title: str
    channel: str
    description: str
    captions: str
    parts: tuple[ChapterPart, ...]


@dataclass(frozen=True)
class Listing:
    """A library entry as the duplicate check sees it."""

    title: str
    channel: str
    seconds: float
    description: str = ""


#: What the duplicate check calls a pair.
PAIR_VERDICTS = ("same", "similar", "different")
DOWNLOAD_STATUSES = ("queued", "downloading", "error", "done")


@dataclass(frozen=True)
class DuplicatePair:
    id: str
    a: Listing
    b: Listing
    #: The verdicts a person would accept.
    verdict: tuple[str, ...]


@dataclass(frozen=True)
class InterestGroup:
    """Library videos one person watched on one subject: what Recommended
    asks a model to name and to write YouTube searches for."""

    id: str
    videos: tuple[str, ...]
    #: Wordings one of which a search on the subject states.
    topic: tuple[str, ...]
    #: Wordings one of which a fitting name states.
    name: tuple[str, ...]


@dataclass(frozen=True)
class Dataset:
    videos: tuple[GoldenVideo, ...]
    queries: tuple[GoldenQuery, ...]
    ask_channels: tuple[AskChannel, ...] = ()
    ask_questions: tuple[AskQuestion, ...] = field(default=())
    judge_cases: tuple[JudgeCase, ...] = field(default=())
    #: Marked answers to the questions about Horde and the asker's own things.
    horde_judge_cases: tuple[JudgeCase, ...] = field(default=())
    help_questions: tuple[HelpQuestion, ...] = field(default=())
    my_data: MyData = field(default=MyData())
    data_questions: tuple[DataQuestion, ...] = field(default=())
    tags: tuple[TagKey, ...] = field(default=())
    chapters: tuple[ChapterKey, ...] = field(default=())
    duplicates: tuple[DuplicatePair, ...] = field(default=())
    interests: tuple[InterestGroup, ...] = field(default=())


def _video(raw: dict, area: str) -> GoldenVideo:
    key = raw.get("summary")
    return GoldenVideo(
        id=raw["id"],
        area=area,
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
        video=raw.get("video"),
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


def _horde_judge_problems(
    cases: list[JudgeCase],
    ask_cases: list[JudgeCase],
    questions: list[HelpQuestion | DataQuestion],
) -> list[str]:
    by_id = {q.id: q for q in questions}
    ids = [case.id for case in cases]
    every = ids + [case.id for case in ask_cases]
    problems = [f"judge case listed twice: {i}" for i in set(ids) if every.count(i) > 1]
    for case in cases:
        at = f"judge case {case.id}"
        question = by_id.get(case.question)
        if question is None:
            problems.append(
                f"{at}: answers no question about Horde or the asker's own things"
            )
            continue
        if not case.verdict or any(v not in VERDICTS for v in case.verdict):
            problems.append(f"{at}: a verdict is one of {', '.join(VERDICTS)}")
        if case.facts is not None and len(case.facts) != len(question.facts):
            problems.append(f"{at}: one true or false per fact of its question")
        if case.declines or case.unsupported is not None or case.miscited is not None:
            problems.append(f"{at}: marks only its verdict and facts")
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
    captioned = {v.id: bool(v.captions) for v in library}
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
        if isinstance(q.route, str) and q.route not in (ALL_CHANNELS, HORDE, VIDEO):
            problems.append(
                f"{at}: route is a list of channels, 'all', 'horde' or 'video'"
            )
        if (q.route == VIDEO) != (q.video is not None):
            problems.append(f"{at}: a question about one video names it as `video`")
        if q.video is not None and not captioned.get(q.video):
            problems.append(f"{at}: `video` is a library video with captions")
        if q.video is not None and q.sources not in ((), (q.video,)):
            problems.append(f"{at}: its only source is its video")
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


def _table(path: Path, name: str) -> list[dict[str, Any]]:
    """The ``[[name]]`` entries of a TOML file; none when there is no file."""
    if not path.exists():
        return []
    return list(tomllib.loads(path.read_text(encoding="utf-8")).get(name, ()))


def _groups(raw: Any) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(wordings) for wordings in raw)


def _help_questions(rows: list[dict[str, Any]]) -> tuple[list[HelpQuestion], list[str]]:
    questions = [
        HelpQuestion(
            id=raw["id"],
            q=raw["q"],
            reference=raw.get("reference", ""),
            links=tuple(raw.get("links", ())),
            facts=tuple(raw.get("facts", ())),
            answerable=bool(raw.get("answerable", True)),
        )
        for raw in rows
    ]
    ids = [q.id for q in questions]
    problems = [
        f"help question listed twice: {i}" for i in set(ids) if ids.count(i) > 1
    ]
    problems += [
        f"help question {q.id}: an answerable one has links or facts, "
        "an unanswerable one neither"
        for q in questions
        if q.answerable != bool(q.links or q.facts)
    ]
    problems += [
        f"help question {q.id}: no reference" for q in questions if not q.reference
    ]
    return questions, problems


def _my_data(
    path: Path, library: list[GoldenVideo]
) -> tuple[MyData, list[DataQuestion], list[str]]:
    mine = MyData(
        watched=tuple(
            Watched(
                video=raw["video"], days_ago=raw["days_ago"], minutes=raw.get("minutes")
            )
            for raw in _table(path, "watched")
        ),
        downloads=tuple(
            Download(
                status=raw["status"],
                days_ago=raw["days_ago"],
                video=raw.get("video"),
                title=raw.get("title", ""),
                error=raw.get("error", ""),
                progress=raw.get("progress", 0),
            )
            for raw in _table(path, "download")
        ),
        playlists=tuple(
            OwnPlaylist(name=raw["name"], videos=tuple(raw["videos"]))
            for raw in _table(path, "playlist")
        ),
    )
    questions = [
        DataQuestion(
            id=raw["id"],
            q=raw["q"],
            reference=raw.get("reference", ""),
            facts=tuple(raw["facts"]),
            wrong=tuple(raw.get("wrong", ())),
        )
        for raw in _table(path, "question")
    ]
    ids = {v.id for v in library}
    named = [w.video for w in mine.watched]
    named += [d.video for d in mine.downloads if d.video]
    named += [v for playlist in mine.playlists for v in playlist.videos]
    problems = [f"my data: unknown video {v}" for v in named if v not in ids]
    problems += [
        f"my data: a download is one of {', '.join(DOWNLOAD_STATUSES)}, "
        f"and a library video once done, else a title: {d}"
        for d in mine.downloads
        if d.status not in DOWNLOAD_STATUSES
        or (d.status == "done") != bool(d.video)
        or bool(d.video) == bool(d.title)
    ]
    asked = [q.id for q in questions]
    problems += [
        f"my-data question listed twice: {i}" for i in set(asked) if asked.count(i) > 1
    ]
    problems += [f"my-data question {q.id}: no facts" for q in questions if not q.facts]
    problems += [
        f"my-data question {q.id}: no reference" for q in questions if not q.reference
    ]
    return mine, questions, problems


def _tag_keys(
    rows: list[dict[str, Any]], library: list[GoldenVideo]
) -> tuple[list[TagKey], list[str]]:
    keys = [
        TagKey(
            video=raw["video"],
            topics=_groups(raw["topics"]),
            reuse=tuple(raw.get("reuse", ())),
        )
        for raw in rows
    ]
    keyed = [key.video for key in keys]
    ids = {v.id for v in library}
    problems = [f"tags: {i} is keyed twice" for i in set(keyed) if keyed.count(i) > 1]
    problems += [f"tags: unknown video {i}" for i in keyed if i not in ids]
    # A model is offered the tags two or more other videos carry.
    offered = [tag.lower() for v in library if v.id not in keyed for tag in v.tags]
    problems += [
        f"tags: {key.video} reuses {tag!r}, which fewer than two other videos carry"
        for key in keys
        for tag in key.reuse
        if offered.count(tag.lower()) < 2
    ]
    return keys, problems


def word_at(captions: str, phrase: str) -> int | None:
    """The index of the word ``phrase`` starts at in ``captions``, when it is
    there exactly once."""
    words = [w.strip(".,;:!?") for w in captions.lower().split()]
    wanted = [w.strip(".,;:!?") for w in phrase.lower().split()]
    if not any(wanted):
        return None
    found = [i for i in range(len(words)) if words[i : i + len(wanted)] == wanted]
    return found[0] if len(found) == 1 else None


def _chapter_keys(
    rows: list[dict[str, Any]], library: list[GoldenVideo]
) -> tuple[list[ChapterKey], list[str]]:
    by_id = {v.id: v for v in library}
    keys: list[ChapterKey] = []
    problems: list[str] = []
    for raw in rows:
        at = f"chapters: {raw.get('video') or raw.get('id')}"
        stitched = [by_id.get(i) for i in raw.get("stitch", ())]
        video = by_id.get(raw.get("video", ""))
        if "stitch" in raw and all(stitched) and len(stitched) > 1:
            # Several videos back to back: a part begins where each one does.
            sources = [v for v in stitched if v is not None]
            about = _groups(raw.get("about", ()))
            if len(about) != len(sources) - 1:
                problems.append(f"{at}: one `about` per stitched video after the first")
                continue
            lengths = [len(v.captions.split()) for v in sources]
            parts = [
                ChapterPart(word=sum(lengths[: n + 1]), about=wordings)
                for n, wordings in enumerate(about)
            ]
            keys.append(
                ChapterKey(
                    id=raw["id"],
                    title=raw["title"],
                    channel=raw.get("channel", ""),
                    description=raw.get("description", ""),
                    captions=" ".join(v.captions for v in sources),
                    parts=tuple(parts),
                )
            )
        elif video is not None and video.captions:
            starts = [word_at(video.captions, part["at"]) for part in raw["part"]]
            problems += [
                f"{at}: {part['at']!r} is in its captions exactly once"
                for part, word in zip(raw["part"], starts, strict=True)
                if word is None
            ]
            if None in starts:
                continue
            if re.search(r"\b\d{1,2}:\d{2}\b", video.description):
                problems.append(f"{at}: its description already lists chapters")
            keys.append(
                ChapterKey(
                    id=video.id,
                    title=video.title,
                    channel=video.channel,
                    description=video.description,
                    captions=video.captions,
                    parts=tuple(
                        ChapterPart(
                            word=word or 0,
                            about=tuple(part["about"]),
                            main=bool(part.get("main", True)),
                        )
                        for part, word in zip(raw["part"], starts, strict=True)
                    ),
                )
            )
        else:
            problems.append(f"{at}: a library video with captions, or videos to stitch")
    for key in keys:
        words = [part.word for part in key.parts]
        if words != sorted(set(words)) or not words or words[0] == 0:
            problems.append(f"chapters: {key.id}: parts in order, after the opening")
        if not any(part.main for part in key.parts):
            problems.append(f"chapters: {key.id}: a part that is a change of subject")
    return keys, problems


def _listing(raw: dict[str, Any]) -> Listing:
    return Listing(
        title=raw["title"],
        channel=raw.get("channel", ""),
        seconds=float(raw["seconds"]),
        description=raw.get("description", "").strip(),
    )


def _duplicate_pairs(
    rows: list[dict[str, Any]],
) -> tuple[list[DuplicatePair], list[str]]:
    pairs = [
        DuplicatePair(
            id=raw["id"],
            a=_listing(raw["a"]),
            b=_listing(raw["b"]),
            verdict=(raw["verdict"],)
            if isinstance(raw["verdict"], str)
            else tuple(raw["verdict"]),
        )
        for raw in rows
    ]
    ids = [pair.id for pair in pairs]
    problems = [
        f"duplicate pair listed twice: {i}" for i in set(ids) if ids.count(i) > 1
    ]
    problems += [
        f"duplicate pair {pair.id}: a verdict is one of {', '.join(PAIR_VERDICTS)}"
        for pair in pairs
        if not pair.verdict or any(v not in PAIR_VERDICTS for v in pair.verdict)
    ]
    return pairs, problems


def _interest_groups(
    rows: list[dict[str, Any]], library: list[GoldenVideo]
) -> tuple[list[InterestGroup], list[str]]:
    groups = [
        InterestGroup(
            id=raw["id"],
            videos=tuple(raw["videos"]),
            topic=tuple(raw["topic"]),
            name=tuple(raw["name"]),
        )
        for raw in rows
    ]
    ids = {v.id for v in library}
    problems = [
        f"interest group {group.id}: unknown video {video}"
        for group in groups
        for video in group.videos
        if video not in ids
    ]
    return groups, problems


def load(data_dir: Path = DATA_DIR) -> Dataset:
    """Read the golden set: the library (``corpus/*.toml``), its searches
    (``queries.toml``), the answer keys of the other features and ``ask/``.
    A malformed set is a ``ValueError``."""
    videos: list[GoldenVideo] = []
    for path in sorted((data_dir / "corpus").glob("*.toml")):
        videos += [
            _video(raw, path.stem)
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
    asked_help, found = _help_questions(_table(ask / "help.toml", "question"))
    problems += found
    my_data, data_questions, found = _my_data(ask / "my-data.toml", videos)
    problems += found
    horde_cases = [_judge_case(raw) for raw in _table(ask / "judge-horde.toml", "case")]
    problems += _horde_judge_problems(
        horde_cases, cases, [*asked_help, *data_questions]
    )
    tag_keys, found = _tag_keys(_table(data_dir / "tags.toml", "video"), videos)
    problems += found
    chapter_keys, found = _chapter_keys(
        _table(data_dir / "chapters.toml", "video"), videos
    )
    problems += found
    pairs, found = _duplicate_pairs(_table(data_dir / "duplicates.toml", "pair"))
    problems += found
    groups, found = _interest_groups(
        _table(data_dir / "interests.toml", "group"), videos
    )
    problems += found
    if problems:
        raise ValueError("golden set: " + "; ".join(sorted(problems)))
    return Dataset(
        videos=tuple(videos),
        queries=tuple(queries),
        ask_channels=tuple(channels),
        ask_questions=tuple(questions),
        judge_cases=tuple(cases),
        horde_judge_cases=tuple(horde_cases),
        help_questions=tuple(asked_help),
        my_data=my_data,
        data_questions=tuple(data_questions),
        tags=tuple(tag_keys),
        chapters=tuple(chapter_keys),
        duplicates=tuple(pairs),
        interests=tuple(groups),
    )
