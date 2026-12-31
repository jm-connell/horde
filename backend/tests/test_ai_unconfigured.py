"""Without an AI provider nothing piles up in the AI queue, and what was not queued
is found once one is set up."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlmodel import Session, col, select

from app.models import (
    AiJob,
    AiJobKind,
    AiJobStatus,
    ChannelCatalog,
    ChannelCatalogStatus,
    ChannelCatalogVideo,
    VideoAiMeta,
    require_id,
)
from app.services import app_settings
from app.services.ai import worker
from app.services.channel_catalog.index import _enqueue_catalog_embeds

EMBEDDINGS = {"embed_base_url": "http://embed.test/v1", "embed_model": "embed-model"}
CHAT = {"base_url": "http://chat.test/v1", "chat_model": "chat-model"}
EMBED_KINDS = [
    AiJobKind.embed_video,
    AiJobKind.embed_catalog_video,
    AiJobKind.embed_kb_channel,
]


@pytest.fixture(autouse=True)
def nothing_answers(monkeypatch):
    """Providers in these tests are set up, not reachable."""
    monkeypatch.setattr("app.services.ai.provider._reachable", lambda _conn: False)


def _catalog(session: Session, titles: list[str]) -> tuple[int, set[int]]:
    catalog = ChannelCatalog(
        channel_url="https://www.youtube.com/@someone",
        channel_name="Someone",
        status=ChannelCatalogStatus.ready,
    )
    session.add(catalog)
    session.commit()
    rows = [
        ChannelCatalogVideo(
            catalog_id=require_id(catalog),
            yt_id=f"vid{i}",
            url=f"https://www.youtube.com/watch?v=vid{i}",
            title=title,
            position=i,
        )
        for i, title in enumerate(titles)
    ]
    session.add_all(rows)
    session.commit()
    return require_id(catalog), {require_id(row) for row in rows}


def _queued(session: Session) -> list[AiJob]:
    session.expire_all()
    return list(
        session.exec(select(AiJob).where(AiJob.status == AiJobStatus.queued)).all()
    )


class OnePass:
    """The timer's worker: one round of its loop, and one more after each of
    ``between``, which are called where it would sleep."""

    stopping = False

    def __init__(self, *between: Callable[[], object]) -> None:
        self.between = list(between)

    def sleep(self, _seconds: float) -> bool:
        if not self.between:
            return True
        self.between.pop(0)()
        return False


def test_a_followed_channel_queues_nothing_without_a_provider(session):
    catalog_id, _ = _catalog(session, ["One", "Two", "Three"])
    _enqueue_catalog_embeds(catalog_id)
    assert _queued(session) == []


@pytest.mark.parametrize("kind", list(AiJobKind))
def test_a_job_that_cannot_run_is_not_queued(session, add_video, kind):
    video = add_video()
    assert worker.enqueue_job(kind, video.id, force=True) is None

    # Each side only takes what it can run.
    app_settings.save({"ai": EMBEDDINGS})
    queued = worker.enqueue_job(kind, video.id, force=True) is not None
    assert queued == (kind in EMBED_KINDS)


@pytest.mark.parametrize(
    "action",
    ["embeds", "reindex_embeds", "missing_tags", "full_tags", "categories"]
    + ["all_recent", "all_full"],
)
def test_processing_the_library_says_that_nothing_is_set_up(
    client, session, add_video, action
):
    video = add_video()
    tagged = video.added_at
    session.add(VideoAiMeta(video_id=video.id, tags_enriched_at=tagged))
    session.commit()

    result = client.post("/api/ai/process", json={"action": action}).json()

    assert result["enqueued"] == 0
    assert "configured (Settings → AI)" in result["detail"]
    assert _queued(session) == []
    # A tag refresh that cannot run does not forget when tags were made.
    meta = session.get(VideoAiMeta, video.id)
    assert meta is not None and meta.tags_enriched_at is not None


def test_what_waits_for_nothing_goes_and_is_found_once_set_up(session, add_video):
    video = add_video()
    _, listed = _catalog(session, ["One", "Two"])
    # As an older version left them.
    for catalog_video_id in listed:
        session.add(
            AiJob(kind=AiJobKind.embed_catalog_video, catalog_video_id=catalog_video_id)
        )
    session.add(AiJob(kind=AiJobKind.embed_video, video_id=video.id))
    session.commit()

    seen: list[int] = []
    worker._timer_loop(
        OnePass(
            lambda: seen.append(len(_queued(session))),
            lambda: app_settings.save({"ai": EMBEDDINGS}),
        )
    )

    assert seen == [0]
    queued = _queued(session)
    assert {
        job.catalog_video_id
        for job in queued
        if job.kind == AiJobKind.embed_catalog_video
    } == listed
    assert [j.video_id for j in queued if j.kind == AiJobKind.embed_video] == [video.id]
    assert len(queued) == 3


def test_a_set_up_provider_that_is_away_keeps_its_jobs(session, add_video):
    app_settings.save({"ai": {**EMBEDDINGS, "schedule": "on_request"}})
    video = add_video()
    assert worker.enqueue_job(AiJobKind.embed_video, video.id) is not None
    worker._timer_loop(OnePass())
    assert [job.video_id for job in _queued(session)] == [video.id]


def test_a_failed_job_is_not_retried_without_a_provider(client, session, add_video):
    job = AiJob(
        kind=AiJobKind.embed_video, video_id=add_video().id, status=AiJobStatus.error
    )
    session.add(job)
    session.commit()
    job_id = require_id(job)
    assert client.post("/api/ai/jobs/retry-failed").json()["retried"] == 0
    assert client.post(f"/api/ai/jobs/{job_id}/retry").status_code == 404

    app_settings.save({"ai": EMBEDDINGS})
    assert client.post("/api/ai/jobs/retry-failed").json()["retried"] == 1
    assert [j.id for j in _queued(session)] == [job_id]


def test_channel_lists_are_gone_through_once_not_every_minute(session, monkeypatch):
    app_settings.save({"ai": EMBEDDINGS})
    _, listed = _catalog(session, ["One"])

    def finish() -> None:
        for job in _queued(session):
            job.status = AiJobStatus.cancelled
            session.add(job)
        session.commit()

    worker._timer_loop(OnePass(finish, lambda: None))
    assert _queued(session) == []
    jobs = session.exec(
        select(AiJob).where(col(AiJob.catalog_video_id).in_(listed))
    ).all()
    assert len(jobs) == 1


def test_a_category_refresh_waits_for_both_providers(session):
    app_settings.save({"ai": {**EMBEDDINGS, "pending_category_refresh": True}})
    worker._maybe_pending_category_refresh()
    assert app_settings.ai_settings()["pending_category_refresh"] is True

    app_settings.save({"ai": CHAT})
    worker._maybe_pending_category_refresh()
    assert app_settings.ai_settings()["pending_category_refresh"] is False
    assert [job.kind for job in _queued(session)] == [AiJobKind.refresh_categories]
