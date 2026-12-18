"""Write a test set from a sample of the user's library.

A strong model (the *test writer*) reads each sampled video once and writes
its answer key: the facts a summary states, the subjects its tags cover,
where its subject changes, two searches that should find it and two questions
its captions answer. Every key is then checked against the captions with no
model call, and what fails is dropped with the reason: a key that is wrong
would mark a right answer wrong. What is left is saved in the golden set's
own format, so ``dataset.load`` reads and validates it like the golden set.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import httpx

from app.services import chapters as chapter_rules
from app.services.ai import provider
from app.services.ai.text import SummaryLength, summary_caption_chars

from .. import dataset, harness, tomlw
from ..cassette import Deck
from . import spec as specs
from .spec import SampleVideo, WriteSpec

#: The captions the writer reads, and the test set keeps: every key is about
#: text the writer saw.
CAPTION_CAP_CHARS = 24_000
_DESCRIPTION_CAP_CHARS = 2_000
#: Chapters are only keyed for videos this long (spoken length aside).
CHAPTER_MIN_SEC = 480
FACTS = (3, 6)
SUBJECTS = (2, 4)
MIN_PARTS = 2
QUESTIONS = 2
_REPLY_TOKENS = 3_000
_TIMEOUT_SEC = 240.0

#: What a ``description`` listing chapters looks like (``dataset`` refuses a
#: chapter key for one: the model could copy them).
_LISTED_CHAPTERS = re.compile(r"\b\d{1,2}:\d{2}\b")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "about",
        "also",
        "been",
        "being",
        "could",
        "does",
        "dont",
        "from",
        "have",
        "here",
        "into",
        "just",
        "like",
        "make",
        "many",
        "more",
        "most",
        "much",
        "only",
        "over",
        "should",
        "some",
        "than",
        "that",
        "thats",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "used",
        "using",
        "very",
        "video",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "would",
        "your",
        "youre",
    ]
)

Emit = Callable[[dict[str, Any]], None]

#: Heads the captions tagging reads, shown on their own so the writer takes a
#: tag's subjects from them.
TAGS_HEADING = (
    "Opening captions (tagging reads only these, the title and the description):"
)
#: Marks where a summary stops reading long captions (``SUMMARY_READS``).
SUMMARY_STOP = "[A summary reads no further than this line.]"


WRITER_SYSTEM = (
    """You write the answer key for testing AI features on one video, from its captions.

A program checks every wording you give against the captions and drops any it cannot find, so copy wordings exactly as the captions say them: the same words, the same spelling, short (one to four words).

Reply with one JSON object and nothing else:
{
  "facts": [["wording", "another wording"], ...],
  "subjects": [["wording", ...], ...],
  "parts": [{"at": "the opening words of a part", "about": ["word", ...]}, ...],
  "searches": {"describes": "...", "captions_only": "..."},
  "questions": [{"q": "...", "reference": "...", "facts": [{"says": "...", "any": ["wording", ...]}]}]
}

- facts: 3 to 6 things a good summary of the video states, most important first, from the captions above the line """
    + f'"{SUMMARY_STOP}"'
    + """ when there is one. Each is a list of wordings, any one of which shows a summary stated it: a number, a name, a key term.
- subjects: 2 to 4 subjects the video's tags should cover, each a list of words that a fitting tag would contain, from the title, the description or the opening captions: tagging reads nothing else.
- parts: only when asked for. Where the video moves to a new subject: "at" quotes the first 4 to 8 words of the new part exactly as the captions say them, "about" lists words a fitting chapter title would use. Leave out the opening. An empty list when the subject never changes.
- searches: what a person might type to find this video. "describes" says what it is about without any word from its title. "captions_only" asks about something said only in the captions, with no word from the title, description or tags.
- questions: two questions someone might ask about what the video says, answered by the captions. Do not say "this video" or "the creator" in them. "reference" is the right answer in a sentence or two; each fact has "says" in your own words and "any", the wordings from the captions that show an answer stated it."""
)


@dataclass(frozen=True)
class WrittenQuestion:
    q: str
    reference: str
    #: (what it says, the wordings that show it was said)
    facts: list[tuple[str, list[str]]]


@dataclass
class VideoKeys:
    facts: list[list[str]] = field(default_factory=list)
    subjects: list[list[str]] = field(default_factory=list)
    #: (the opening words, wordings a fitting title uses), in caption order
    parts: list[tuple[str, list[str]]] = field(default_factory=list)
    #: (the search, its golden-set kind: ``paraphrase`` or ``caption``)
    searches: list[tuple[str, str]] = field(default_factory=list)
    questions: list[WrittenQuestion] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (
            self.facts or self.subjects or self.parts or self.searches or self.questions
        )


def _at_word(text: str, size: int) -> str:
    """``text`` cut to ``size`` characters at most, at a word."""
    if len(text) <= size:
        return text
    cut = text[:size]
    space = cut.rfind(" ")
    return (cut[:space] if space > size // 2 else cut).rstrip()


def capped(captions: str) -> str:
    """``captions`` cut to what the writer reads, at a word."""
    return _at_word(captions.strip(), CAPTION_CAP_CHARS).strip()


def _unchaptered(video: SampleVideo) -> str | None:
    """Why the app would not chapter ``video`` as the eval seeds it, if it
    would not: the scratch library times a video by its captions, not by its
    real length, and the app skips captions that read like song lyrics."""
    if harness.spoken_seconds(video.captions) < chapter_rules.MIN_CHAPTER_DURATION_SEC:
        return "too few captions to time its parts"
    cues = chapter_rules.parse_vtt_cues(harness.vtt(video.captions))
    if chapter_rules.is_music_like(cues):
        return "its captions read like song lyrics"
    return None


def writer_prompt(video: SampleVideo) -> str:
    """The writer's message for ``video``. Each key is checked against what its
    feature reads, so the message shows where tagging and a summary stop."""
    parts = video.duration_sec >= CHAPTER_MIN_SEC and _unchaptered(video) is None
    captions = capped(video.captions)
    summarized = _at_word(captions, SUMMARY_READS)
    if summarized != captions:
        captions = "\n".join(
            (summarized, SUMMARY_STOP, captions[len(summarized) :].strip())
        )
    return "\n".join(
        (
            f"Title: {video.title}",
            f"Channel: {video.channel}",
            f"Tags: {', '.join(video.tags) or '(none)'}",
            f"Description: {video.description[:_DESCRIPTION_CAP_CHARS] or '(none)'}",
            f"Write parts: {'yes' if parts else 'no (leave parts empty)'}",
            "",
            TAGS_HEADING,
            _at_word(video.captions.strip(), TAGS_READ),
            "",
            "Captions:",
            captions,
        )
    )


# -- the checks ----------------------------------------------------------------


def _content(text: str) -> set[str]:
    """The words of ``text`` that say something (no short or filler words),
    with a plural ``s`` taken off."""
    words = _WORD.findall(text.lower())
    return {
        w[:-1] if len(w) > 4 and w.endswith("s") else w
        for w in words
        if (len(w) >= 4 or w.isdigit()) and w not in _STOP
    }


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return []


def _lists(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


#: The captions a summary reads at its shortest length: a summary key's facts
#: come from here, so a summary of any length could say them.
SUMMARY_READS = min(summary_caption_chars(n) for n in get_args(SummaryLength))
#: The captions tagging reads, after the title and description
#: (``ai.text.tag_enrich_prompt``).
TAGS_READ = 1500
TAGS_READ_DESCRIPTION = 2000


def _checked(
    wordings: Any,
    captions: str,
    reasons: list[str],
    what: str,
    where: str = "the captions",
) -> list[str]:
    """The wordings that are in ``captions`` (which a reason calls ``where``)
    and say enough to be checked."""
    kept: list[str] = []
    for raw in _strings(wordings):
        wording = raw.strip()
        if not wording or wording in kept:
            continue
        if not _content(wording):
            reasons.append(f"{what}: {wording!r} says too little to check")
        elif not dataset.stated(wording, captions):
            reasons.append(f"{what}: {wording!r} is not in {where}")
        else:
            kept.append(wording)
    return kept


def _groups(
    raw: Any, captions: str, reasons: list[str], what: str, where: str
) -> list[list[str]]:
    groups = [_checked(group, captions, reasons, what, where) for group in _lists(raw)]
    return [group for group in groups if group]


def _parts(
    video: SampleVideo, raw: Any, reasons: list[str]
) -> list[tuple[str, list[str]]]:
    if video.duration_sec < CHAPTER_MIN_SEC:
        return []
    refused = _unchaptered(video)
    if refused is not None:
        reasons.append(f"chapters: {refused}")
        return []
    if _LISTED_CHAPTERS.search(video.description):
        reasons.append("chapters: its description already lists chapters")
        return []
    found: dict[int, tuple[str, list[str]]] = {}
    for part in _lists(raw):
        if not isinstance(part, dict) or not isinstance(part.get("at"), str):
            continue
        at = part["at"].strip()
        word = dataset.word_at(video.captions, at)
        about = [a.strip() for a in _strings(part.get("about")) if a.strip()]
        if word is None:
            reasons.append(f"chapters: {at!r} is not in the captions exactly once")
        elif word == 0:
            reasons.append(f"chapters: {at!r} is the opening, not a new part")
        elif not about:
            reasons.append(f"chapters: {at!r} says nothing about its part")
        else:
            found.setdefault(word, (at, about))
    if len(found) < MIN_PARTS:
        reasons.append(
            f"chapters: {len(found)} part(s) checked out, a chapter key needs {MIN_PARTS}"
        )
        return []
    return [found[word] for word in sorted(found)]


def _searches(
    video: SampleVideo, raw: Any, reasons: list[str]
) -> list[tuple[str, str]]:
    searches = raw if isinstance(raw, dict) else {}
    kept: list[tuple[str, str]] = []
    title = _content(video.title)
    shown = _content(" ".join((video.title, video.description, *video.tags)))
    said = _content(video.captions)
    describes = searches.get("describes")
    if isinstance(describes, str) and describes.strip():
        q = describes.strip()
        words = _content(q)
        shared = sorted(words & title)
        if not words:
            reasons.append(f"search {q!r} says too little to check")
        elif shared:
            reasons.append(f"search {q!r} shares {shared[0]!r} with the title")
        else:
            kept.append((q, "paraphrase"))
    only = searches.get("captions_only")
    if isinstance(only, str) and only.strip():
        q = only.strip()
        words = _content(q)
        shared = sorted(words & shown)
        if not words:
            reasons.append(f"search {q!r} says too little to check")
        elif shared:
            reasons.append(
                f"search {q!r} shares {shared[0]!r} with the title, description or tags"
            )
        elif not words & said:
            reasons.append(f"search {q!r}: none of its words are in the captions")
        else:
            kept.append((q, "caption"))
    return kept


def _questions(raw: Any, captions: str, reasons: list[str]) -> list[WrittenQuestion]:
    kept: list[WrittenQuestion] = []
    for item in _lists(raw):
        if not isinstance(item, dict) or not isinstance(item.get("q"), str):
            continue
        q = item["q"].strip()
        reference = item.get("reference")
        if not q:
            continue
        if not isinstance(reference, str) or not reference.strip():
            reasons.append(f"question {q!r}: no reference answer")
            continue
        facts: list[tuple[str, list[str]]] = []
        for fact in _lists(item.get("facts")):
            if not isinstance(fact, dict) or not isinstance(fact.get("says"), str):
                continue
            wordings = _checked(fact.get("any"), captions, reasons, f"question {q!r}")
            if fact["says"].strip() and wordings:
                facts.append((fact["says"].strip(), wordings))
        if not facts:
            reasons.append(f"question {q!r}: no fact of its answer checked out")
            continue
        kept.append(WrittenQuestion(q=q, reference=reference.strip(), facts=facts))
    return kept[:QUESTIONS]


def check_keys(video: SampleVideo, raw: Any) -> tuple[VideoKeys | None, list[str]]:
    """The keys of ``raw`` (the writer's reply) that the captions bear out,
    and why the rest were dropped. ``None`` when nothing is left."""
    if not isinstance(raw, dict):
        return None, ["the reply is not a JSON object"]
    reasons: list[str] = []
    captions = video.captions
    # Each key is checked against what its feature reads, so no model is
    # marked as missing what it was never shown.
    facts = _groups(
        raw.get("facts"),
        captions[:SUMMARY_READS],
        reasons,
        "summary",
        f"the first {SUMMARY_READS:,} characters of the captions, which a summary reads",
    )[: FACTS[1]]
    if facts and len(facts) < FACTS[0]:
        reasons.append(
            f"summary: {len(facts)} fact(s) checked out, a summary key needs {FACTS[0]}"
        )
        facts = []
    tagged = "\n".join(
        (
            video.title,
            video.description[:TAGS_READ_DESCRIPTION],
            captions[:TAGS_READ],
        )
    )
    subjects = _groups(
        raw.get("subjects"),
        tagged,
        reasons,
        "tags",
        "the title, the description or the opening captions, which tagging reads",
    )[: SUBJECTS[1]]
    if subjects and len(subjects) < SUBJECTS[0]:
        reasons.append(
            f"tags: {len(subjects)} subject(s) checked out, a tag key needs {SUBJECTS[0]}"
        )
        subjects = []
    keys = VideoKeys(
        facts=facts,
        subjects=subjects,
        parts=_parts(video, raw.get("parts"), reasons),
        searches=_searches(video, raw.get("searches"), reasons),
        questions=_questions(raw.get("questions"), captions, reasons),
    )
    if keys.empty:
        return None, [*reasons, "nothing in the reply checked out"]
    return keys, reasons


# -- the tables ----------------------------------------------------------------


def _of_channel(q: str, channel: str) -> str:
    return f"{q.rstrip().rstrip('?').rstrip()}, according to {channel}?"


def tables_for(
    kept: Sequence[tuple[SampleVideo, VideoKeys]],
) -> dict[str, dict[str, Any]]:
    """The test set's files (path → TOML document), in the golden set's format.
    Each question is asked from its video's page and over its channel, when
    it has one."""
    corpus: list[dict[str, Any]] = []
    queries: list[dict[str, Any]] = []
    tags: list[dict[str, Any]] = []
    chapters: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    searched: set[str] = set()
    for video, keys in kept:
        entry: dict[str, Any] = {
            "id": video.id,
            "title": video.title,
            "channel": video.channel,
            "description": video.description,
            "tags": list(video.tags),
            "captions": video.captions,
        }
        if keys.facts:
            entry["summary"] = {"facts": keys.facts}
        corpus.append(entry)
        for q, kind in keys.searches:
            if q.lower() not in searched:
                searched.add(q.lower())
                queries.append({"q": q, "kind": kind, "expect": [video.id]})
        if keys.subjects:
            tags.append({"video": video.id, "topics": keys.subjects})
        if keys.parts:
            chapters.append(
                {
                    "video": video.id,
                    "part": [
                        {"at": at, "about": about, "main": True}
                        for at, about in keys.parts
                    ],
                }
            )
        for n, question in enumerate(keys.questions, 1):
            key = {
                "sources": [video.id],
                "reference": question.reference,
                "fact": [
                    {"says": s, "any": wordings} for s, wordings in question.facts
                ],
            }
            questions.append(
                {
                    "id": f"{video.id}-q{n}-page",
                    "type": "video",
                    "q": question.q,
                    "route": "video",
                    "video": video.id,
                    **key,
                }
            )
            if not video.channel.strip():
                continue  # no channel to ask over (a local file)
            questions.append(
                {
                    "id": f"{video.id}-q{n}-channel",
                    "type": "lookup",
                    "q": _of_channel(question.q, video.channel),
                    "route": [video.channel],
                    **key,
                }
            )
    return {
        "corpus/library.toml": {"video": corpus},
        "queries.toml": {"query": queries},
        "tags.toml": {"video": tags},
        "chapters.toml": {"video": chapters},
        "ask/questions.toml": {"question": questions},
    }


def _save(folder: Path, tables: dict[str, dict[str, Any]]) -> None:
    for relative, doc in tables.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tomlw.dumps(doc), encoding="utf-8")


def _loads(tables: dict[str, dict[str, Any]]) -> str | None:
    """Why ``dataset.load`` refuses these tables, or None when it reads them."""
    with tempfile.TemporaryDirectory(prefix="horde-test-set-") as tmp:
        _save(Path(tmp), tables)
        try:
            dataset.load(Path(tmp))
        except ValueError as exc:
            return str(exc)
    return None


# -- writing ---------------------------------------------------------------------


def _parsed(reply: str) -> Any:
    """The JSON object in a reply, fenced or not; None when there is none."""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        return json.loads(reply[start : end + 1])
    except json.JSONDecodeError:
        return None


def _ask_writer(
    llm: provider.OpenAICompatProvider, model: str, video: SampleVideo
) -> Any:
    prompt = writer_prompt(video)
    for again in (False, True):
        asked = prompt + ("\n\nReply with the JSON object only." if again else "")
        raw = _parsed(
            llm.chat(
                asked,
                model,
                system=WRITER_SYSTEM,
                format="json",
                num_predict=_REPLY_TOKENS,
                timeout=_TIMEOUT_SEC,
                usage_kind="model_test",
                think=False,
            )
        )
        if isinstance(raw, dict):
            return raw
    return None


def _cost(emit: Emit) -> Callable[[str, float], None]:
    return lambda model, spent: emit(
        {"event": "cost", "model": model, "cost_usd": spent}
    )


def write_test_set(
    spec: WriteSpec, emit: Emit, *, live: httpx.Client | None = None
) -> dict[str, Any]:
    """Write the test set ``spec`` asks for into ``spec.out_dir`` and return
    what ``about.json`` says of it. ``live`` replaces the endpoint the spec
    names (tests). Nothing is written when no video keeps a key."""
    sample = [
        replace(video, captions=capped(video.captions))
        for video in specs.read_sample(spec.sample)
    ]
    if not sample:
        raise ValueError("the sample holds no video")
    client = live or specs.chat_client(spec.chat_base_url)
    kept: list[tuple[SampleVideo, VideoKeys]] = []
    dropped: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="horde-writer-") as tmp:
        # Each reply's cost is reported as it arrives: a cancel kills this
        # process without warning.
        deck = Deck(Path(tmp), spec.writer_model, live=client, on_cost=_cost(emit))
        try:
            with harness.scratch_library():
                harness.use_models(spec.chat_base_url, chat_model=spec.writer_model)
                with deck.serving():
                    llm = provider.get_llm_provider()
                    if llm is None:
                        raise RuntimeError("the provider cannot be reached")
                    for done, video in enumerate(sample, 1):
                        keys, reasons = check_keys(
                            video, _ask_writer(llm, spec.writer_model, video)
                        )
                        if keys is not None:
                            refused = _loads(tables_for([(video, keys)]))
                            if refused is not None:
                                keys, reasons = None, [*reasons, refused]
                        if keys is not None:
                            kept.append((video, keys))
                        dropped += [
                            {"video": video.id, "title": video.title, "reason": reason}
                            for reason in reasons
                        ]
                        emit(
                            {
                                "event": "progress",
                                "step": "writing",
                                "done": done,
                                "total": len(sample),
                            }
                        )
        finally:
            cost = round(deck.cost_usd, 6)
            if live is None:
                client.close()
    if not kept:
        raise ValueError(
            "no video kept a checked key: the writer's keys did not match the captions"
        )
    tables = tables_for(kept)
    about = {
        "writer_model": spec.writer_model,
        "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sampled": len(sample),
        "videos": [
            {"id": v.id, "title": v.title, "channel": v.channel} for v, _ in kept
        ],
        "dropped": dropped,
        "cost_usd": cost,
        "counts": {
            "summary": len([1 for _, k in kept if k.facts]),
            "tags": len(tables["tags.toml"]["video"]),
            "chapters": len(tables["chapters.toml"]["video"]),
            "search": len(tables["queries.toml"]["query"]),
            "ask": len(tables["ask/questions.toml"]["question"]),
        },
        "caption_chars": sum(len(v.captions) for v, _ in kept),
    }
    partial = spec.out_dir.with_name(spec.out_dir.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    _save(partial, tables)
    dataset.load(partial)
    (partial / "about.json").write_text(json.dumps(about, indent=1), encoding="utf-8")
    shutil.rmtree(spec.out_dir, ignore_errors=True)
    partial.rename(spec.out_dir)
    return about
