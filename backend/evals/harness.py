"""Run the golden set through Horde's own search and summary code, and what
every eval shares: a scratch library, the models in use, captions as a file."""

from __future__ import annotations

import json
import math
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app import context
from app.context import get_paths
from app.database import init_db
from app.models import Video, VideoEmbedding, require_id
from app.services import app_settings, library
from app.services.ai import embeddings, tasks
from app.services.ai import text as ai_text
from app.services.ai.search import hybrid_search

from . import metrics
from .cassette import Deck
from .dataset import Dataset, GoldenVideo

#: ``keyword``: search with AI off. ``semantic``: the embedding model's own
#: ranking of every video, with none of search's thresholds. ``hybrid``: what
#: a user's search returns.
MODES = ("keyword", "semantic", "hybrid")

#: The embedding model a run searches with when it tests another kind of model.
EMBED_MODEL = "openai/text-embedding-3-small"

_FIRST_ADDED = datetime(2024, 1, 1, tzinfo=UTC)
_CUE_WORDS = 12
_CUE_SEC = 4


@dataclass(frozen=True)
class Setup:
    """What a run uses besides the model it tests."""

    base_url: str
    #: Where embeddings go when not to ``base_url`` (a server may embed on
    #: Ollama and chat on OpenRouter). Empty: the chat endpoint.
    embed_base_url: str = ""
    #: Summaries: the length asked for (None: the app's default).
    summary_length: str | None = None
    #: The embedding model, for an eval of a chat model whose feature searches.
    embed_model: str = EMBED_MODEL
    #: The model that grades answers (None: they are not graded).
    judge_model: str | None = None


@contextmanager
def scratch_library() -> Iterator[Session]:
    """An empty library in a temporary folder, active for the block."""
    with tempfile.TemporaryDirectory(prefix="horde-evals-") as tmp:
        paths = context.Paths(
            downloads=Path(tmp) / "downloads", data=Path(tmp) / "data"
        )
        paths.downloads.mkdir()
        paths.data.mkdir()
        ctx = context.build_context(paths, e2e=False)
        previous = context.activate(ctx)
        try:
            init_db(ctx.engine)
            with Session(ctx.engine) as session:
                yield session
        finally:
            context.deactivate(previous)
            ctx.engine.dispose()


def stamp(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.000"


def spoken_at(word: int) -> int:
    """The second the cue holding the caption's ``word``-th word starts at."""
    return word // _CUE_WORDS * _CUE_SEC


def spoken_seconds(captions: str) -> float:
    """How long ``captions`` take to say, at the pace ``seed`` times them."""
    return float(math.ceil(len(captions.split()) / _CUE_WORDS) * _CUE_SEC)


def spent(calls: Sequence[dict[str, Any]]) -> dict[str, float]:
    """What model calls cost and how long they took, as recorded."""
    return {
        "cost": round(sum(c["cost"] for c in calls), 6),
        "seconds": round(sum(c["seconds"] for c in calls), 2),
    }


def vtt(captions: str) -> str:
    """``captions`` as a WebVTT file, so the app reads them the way it reads a
    downloaded subtitle track."""
    words = captions.split()
    lines = ["WEBVTT", ""]
    for n, start in enumerate(range(0, len(words), _CUE_WORDS)):
        at = n * _CUE_SEC
        lines += [
            f"{stamp(at)} --> {stamp(at + _CUE_SEC)}",
            " ".join(words[start : start + _CUE_WORDS]),
            "",
        ]
    return "\n".join(lines)


def seed(session: Session, videos: Sequence[GoldenVideo]) -> dict[str, int]:
    """Add ``videos`` to the active library; returns their row ids by golden id."""
    downloads = get_paths().downloads
    rows: dict[str, Video] = {}
    for n, gold in enumerate(videos):
        tracks = []
        if gold.captions:
            rel = f"{gold.id}.en.vtt"
            (downloads / rel).write_text(
                vtt(gold.captions), encoding="utf-8", newline="\n"
            )
            tracks = [{"lang": "en", "path": rel, "auto": False}]
        rows[gold.id] = Video(
            title=gold.title,
            channel=gold.channel,
            description=gold.description or None,
            tags=json.dumps(list(gold.tags)),
            subtitles=json.dumps(tracks),
            file_path=f"{gold.id}.mp4",
            duration_sec=600.0,
            # Keyword results come newest first: fix the order they were added in.
            added_at=_FIRST_ADDED + timedelta(days=n),
        )
        session.add(rows[gold.id])
    session.commit()
    return {gold_id: require_id(row) for gold_id, row in rows.items()}


def use_models(base_url: str, embed_base_url: str = "", **models: str) -> None:
    """Turn the library's AI on with these models (by setting name)."""
    # The key is a placeholder: requests go to the cassettes, which hold the
    # live client (and the real key) when there is one.
    ai = {
        "enabled": True,
        "base_url": base_url,
        "api_key": "evals",
        "embed_base_url": embed_base_url,
        "embed_api_key": "evals" if embed_base_url else "",
        **models,
    }
    app_settings.save({"ai": ai})


def _search(session: Session, q: str, mode: str, library_size: int) -> list[int]:
    if mode == "semantic":
        vector = embeddings.embed_query(q)
        if vector is None:
            return []
        hits = embeddings.similar_video_hits(
            session, vector, limit=library_size, min_score=-1.0
        )
        return [video_id for video_id, _score, _chunk in hits]
    videos, _chunks = hybrid_search(session, q, semantic=mode == "hybrid")
    return [require_id(video) for video in videos]


def _texts(session: Session, dataset: Dataset, row_ids: Iterable[int]) -> list[str]:
    """What a search run is expected to embed: every query and video document."""
    texts = [query.q for query in dataset.queries]
    for row_id in row_ids:
        video = session.get(Video, row_id)
        if video is not None:
            texts += [doc for _chunk, doc in ai_text.documents_for_video(video)]
    return texts


def _related(session: Session, ids: dict[str, int]) -> dict[str, list[str]]:
    """Each video's related videos, nearest first: what a viewer's list on the
    Watch page is laid out from."""
    golden = {row_id: gold_id for gold_id, row_id in ids.items()}
    return {
        gold_id: [
            golden[require_id(video)]
            for video in library.related_videos(session, row_id, metrics.RELATED)
        ]
        for gold_id, row_id in ids.items()
    }


def evaluate_search(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Embed the golden videos with ``model``, run every query and list every
    video's related videos."""
    use_models(setup.base_url, setup.embed_base_url, embed_model=model)
    cassette = deck.tested
    ids = seed(session, dataset.videos)
    golden = {row_id: gold_id for gold_id, row_id in ids.items()}
    records: dict[str, dict[str, dict[str, Any]]] = {}
    with deck.serving():
        cassette.expect(_texts(session, dataset, ids.values()))
        for row_id in ids.values():
            if not embeddings.embed_video(session, row_id):
                raise RuntimeError("no embedding provider is configured")
        for query in dataset.queries:
            records[query.q] = {
                mode: metrics.query_record(
                    [golden[i] for i in _search(session, query.q, mode, len(ids))],
                    query.expect,
                )
                for mode in MODES
            }
        related = _related(session, ids)
    area = {video.id: video.area for video in dataset.videos}
    return {
        "kind": "search",
        "model": model,
        "base_url": setup.base_url,
        "dim": session.exec(select(VideoEmbedding.dim).limit(1)).first(),
        "metrics": metrics.search_metrics(dataset.queries, records)
        | {"related": metrics.related_metrics(related, area)},
        "queries": records,
        "related": related,
    }


def evaluate_summaries(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Summarise every golden video that has a summary key with ``model``, at
    the setup's length (default: the app's default length)."""
    use_models(setup.base_url, setup.embed_base_url, chat_model=model)
    if setup.summary_length:
        app_settings.save({"ai": {"summary_length": setup.summary_length}})
    cassette = deck.tested
    keyed = [video for video in dataset.videos if video.summary]
    ids = seed(session, keyed)
    length = ai_text.normalize_summary_length(
        app_settings.ai_settings().get("summary_length")
    )
    min_words, max_words = ai_text.summary_word_bounds(length)
    records: dict[str, dict[str, Any]] = {}
    with deck.serving():
        for gold in keyed:
            video = session.get(Video, ids[gold.id])
            if video is None or gold.summary is None:
                raise RuntimeError(f"{gold.id} was not seeded")
            asked = len(cassette.chat_log)
            try:
                text = tasks.generate_summary(video).text
            except tasks.SummarizeError as exc:
                if exc.status_code != 502:
                    raise
                # The model returned nothing usable: a bad summary, scored as one.
                text = ""
            replies = cassette.chat_log[asked:]
            records[gold.id] = metrics.summary_record(
                text,
                gold.summary,
                words=ai_text.count_words(text),
                min_words=min_words,
                max_words=max_words,
            ) | spent(replies)  # as recorded: a summary can take several requests
    return {
        "kind": "summary",
        "model": model,
        "base_url": setup.base_url,
        "length": length,
        "metrics": metrics.summary_metrics(list(records.values())),
        "usage": metrics.usage(list(records.values())),
        "videos": records,
    }
