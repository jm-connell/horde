"""Horde's other AI features on the golden set: tags, chapters, the duplicate
check, Recommended's searches and invented categories.

Each eval calls the app's own function for its feature, the way the app's
worker does, and scores what came back against an answer key of ``data/``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlmodel import Session, select

from app.models import AiCategory, Video
from app.services import chapters as chapter_rules
from app.services import library
from app.services.ai import duplicates, embeddings, recommend, tasks
from app.services.discovery import interests
from app.services.discovery.history import Watch

from . import harness, metrics
from .cassette import Deck
from .dataset import Dataset, GoldenVideo, Listing
from .harness import Setup, seed, spent, use_models

_WATCHED = datetime(2026, 6, 1, tzinfo=UTC)


def _result(
    kind: str, model: str, setup: Setup, records: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    return {
        "kind": kind,
        "model": model,
        "base_url": setup.base_url,
        "usage": metrics.usage(list(records.values())),
    }


def evaluate_tags(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Tag every keyed video with ``model``, from nothing: no keyed video
    keeps its tags, and the rest of the library keeps theirs (the ones Horde
    offers for reuse; ``dataset`` checks that every tag a key expects to be
    reused is among them)."""
    use_models(setup.base_url, setup.embed_base_url, chat_model=model)
    keyed = {key.video for key in dataset.tags}
    ids = seed(
        session, [replace(v, tags=()) if v.id in keyed else v for v in dataset.videos]
    )
    asked = deck.tested.chat_log
    records: dict[str, dict[str, Any]] = {}
    with deck.serving():
        for key in dataset.tags:
            before = len(asked)
            skipped = tasks.run_enrich_tags(session, ids[key.video])
            video = session.get(Video, ids[key.video])
            if skipped or video is None:
                raise RuntimeError(f"{key.video} was not tagged: {skipped}")
            session.refresh(video)
            tags = library.parse_tags(video.tags)
            records[key.video] = metrics.tags_record(key, tags) | spent(asked[before:])
            # Held back again: the next video is offered the library's tags,
            # not what a model made of this one.
            video.tags = library.dump_tags([])
            session.add(video)
            session.commit()
    return _result("tags", model, setup, records) | {
        "metrics": metrics.tags_metrics(list(records.values())),
        "videos": records,
    }


def evaluate_chapters(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Have ``model`` divide every video with known parts into chapters."""
    use_models(setup.base_url, setup.embed_base_url, chat_model=model)
    ids = seed(
        session,
        [
            GoldenVideo(
                id=key.id,
                area="",
                title=key.title,
                channel=key.channel,
                description=key.description,
                tags=(),
                captions=key.captions,
                summary=None,
            )
            for key in dataset.chapters
        ],
    )
    asked = deck.tested.chat_log
    records: dict[str, dict[str, Any]] = {}
    with deck.serving():
        for key in dataset.chapters:
            video = session.get(Video, ids[key.id])
            if video is None:
                raise RuntimeError(f"{key.id} was not seeded")
            video.duration_sec = harness.spoken_seconds(key.captions)
            session.add(video)
            session.commit()
            before = len(asked)
            try:
                chapters = tasks.run_chapters(session, ids[key.id])
            except tasks.ChaptersError as exc:
                if exc.code != "no_breaks" and exc.status_code != 502:
                    raise RuntimeError(f"{key.id}: {exc}") from exc
                # One part, or nothing usable: no chapters, scored as none.
                chapters = []
            records[key.id] = metrics.chapters_record(
                [(harness.spoken_at(part.word), part) for part in key.parts],
                chapters,
                limit=chapter_rules.max_chapter_count(video.duration_sec),
            ) | spent(asked[before:])
    return _result("chapters", model, setup, records) | {
        "metrics": metrics.chapters_metrics(list(records.values())),
        "videos": records,
    }


def _entry(listing: Listing) -> Video:
    """A library entry that is in no library: the duplicate check then has
    no embeddings to go by and asks the model."""
    return Video(
        title=listing.title,
        channel=listing.channel,
        duration_sec=listing.seconds,
        description=listing.description or None,
        file_path="",
    )


def evaluate_duplicates(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Ask ``model`` whether each pair of library entries is one video."""
    use_models(setup.base_url, setup.embed_base_url, chat_model=model)
    asked = deck.tested.chat_log
    records: dict[str, dict[str, Any]] = {}
    with deck.serving():
        for pair in dataset.duplicates:
            before = len(asked)
            verdict = duplicates.score_pair(session, _entry(pair.a), _entry(pair.b))[
                "ai_verdict"
            ]
            records[pair.id] = {
                "verdict": verdict,
                "right": verdict in pair.verdict,
            } | spent(asked[before:])
    return _result("duplicates", model, setup, records) | {
        "metrics": metrics.duplicates_metrics(dataset.duplicates, records),
        "pairs": records,
    }


def evaluate_discovery(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Ask ``model``, in one request as Recommended does, to name every group
    of watched videos and to write YouTube searches for it."""
    use_models(setup.base_url, setup.embed_base_url, chat_model=model)
    by_id = {video.id: video for video in dataset.videos}
    groups = [
        interests.Interest(
            era="recent",
            watches=[
                Watch(
                    key=gold_id,
                    yt_id=None,
                    video_id=None,
                    title=by_id[gold_id].title,
                    channel=by_id[gold_id].channel,
                    channel_url="",
                    watched_at=_WATCHED,
                    engagement=1.0,
                    finished=True,
                )
                for gold_id in group.videos
            ],
            weights=[1.0] * len(group.videos),
        )
        for group in dataset.interests
    ]
    asked = deck.tested.chat_log
    with deck.serving():
        interests.llm_queries(groups)
    records = {
        group.id: metrics.discovery_record(
            group, found.queries, found.name, found.channels
        )
        for group, found in zip(dataset.interests, groups, strict=True)
    }
    request = spent(asked)
    return {
        "kind": "discovery",
        "model": model,
        "base_url": setup.base_url,
        "metrics": metrics.discovery_metrics(list(records.values())),
        # One request covers every group.
        "usage": {
            "usd_per_1000": round(request["cost"] * 1000, 3),
            "median_seconds": round(request["seconds"], 1),
        },
        "groups": records,
    }


def evaluate_categories(
    session: Session, dataset: Dataset, deck: Deck, model: str, setup: Setup
) -> dict[str, Any]:
    """Have ``model``, as the Assistant model, invent the library's browse
    categories, and see which videos Horde then files under each."""
    # The job never calls the chat model, but nothing else is configured either.
    use_models(
        setup.base_url,
        setup.embed_base_url,
        help_model=model,
        chat_model=model,
        embed_model=setup.embed_model,
    )
    ids = seed(session, dataset.videos)
    golden = {row_id: gold_id for gold_id, row_id in ids.items()}
    asked = deck.tested.chat_log
    with deck.serving():
        for row_id in ids.values():
            if not embeddings.embed_video(session, row_id):
                raise RuntimeError("no embedding provider is configured")
        tasks.run_refresh_categories(session)
        filed = {
            name: [golden[row_id] for row_id, _score in hits]
            for name, hits in recommend._category_assignments(session).items()
        }
    # A category nothing was filed under is still one the model made.
    names = sorted(row.name for row in session.exec(select(AiCategory)).all())
    categories = {name: filed.get(name, []) for name in names}
    request = spent(asked)
    return {
        "kind": "categories",
        "model": model,
        "base_url": setup.base_url,
        "embed_model": setup.embed_model,
        "metrics": metrics.categories_metrics(
            categories, {video.id: video.area for video in dataset.videos}
        ),
        "usage": {
            "usd_per_1000": round(request["cost"] * 1000, 3),
            "median_seconds": round(request["seconds"], 1),
        },
        "categories": categories,
    }
