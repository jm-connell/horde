"""The golden set: made-up videos and the queries that should find them."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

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


@dataclass(frozen=True)
class Dataset:
    videos: tuple[GoldenVideo, ...]
    queries: tuple[GoldenQuery, ...]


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


def load(data_dir: Path = DATA_DIR) -> Dataset:
    """Read ``corpus/*.toml`` and ``queries.toml``; a malformed set is a ``ValueError``."""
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
    if problems:
        raise ValueError("golden set: " + "; ".join(sorted(problems)))
    return Dataset(tuple(videos), tuple(queries))
