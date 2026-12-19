"""Catch-up enqueue must tolerate SQLite naive timestamps."""

from datetime import timedelta

from sqlmodel import select

from app.models import AiJob, AiJobKind, AiJobStatus, VideoAiMeta, utcnow
from app.services.ai import embeddings, worker
from app.services.ai import text as ai_text


def _store_naive_tags_enriched_at(session, video_id: int) -> None:
    """Write the legacy no-offset form SQLite already has on older libraries."""
    session.commit()
    session.connection().exec_driver_sql(
        "UPDATE video_ai_meta SET tags_enriched_at = ? WHERE video_id = ?",
        ("2020-01-01 12:00:00", video_id),
    )
    session.commit()


def _ai(**overrides):
    settings = {
        "paused": False,
        "enabled": True,
        "base_url": "http://ai.test/v1",
        "chat_model": "chat-model",
        "embed_model": "embed-model",
        "schedule": "on_download",
        "enrich_tags": True,
        "ai_summaries": False,
        "tag_rescan_days": 90,
    }
    settings.update(overrides)
    return settings


def test_enqueue_all_recent_compares_naive_tags_enriched_at(
    add_video, session, monkeypatch
):
    video = add_video(added_at=utcnow() - timedelta(days=1))
    session.add(VideoAiMeta(video_id=video.id))
    _store_naive_tags_enriched_at(session, video.id)

    captured: list[tuple] = []
    monkeypatch.setattr(
        worker,
        "enqueue_job",
        lambda kind, vid, **k: captured.append((kind, vid)) or 1,
    )
    monkeypatch.setattr(worker.app_settings, "ai_settings", lambda: _ai())
    monkeypatch.setattr(worker.embeddings, "videos_needing_embed", lambda *a, **k: [])

    result = worker.enqueue_all_recent()
    assert result["breakdown"]["tags"] == 1
    assert any(vid == video.id for _, vid in captured)


def test_enqueue_missing_tags_compares_naive_tags_enriched_at(
    add_video, session, monkeypatch
):
    video = add_video()
    session.add(VideoAiMeta(video_id=video.id))
    _store_naive_tags_enriched_at(session, video.id)

    captured: list[tuple] = []
    monkeypatch.setattr(
        worker,
        "enqueue_job",
        lambda kind, vid, **k: captured.append((kind, vid)) or 1,
    )
    monkeypatch.setattr(worker.app_settings, "ai_settings", lambda: _ai())

    result = worker.enqueue_missing_tags()
    assert result["breakdown"]["tags"] == 1
    assert any(vid == video.id for _, vid in captured)


def test_catch_up_queues_only_videos_worth_another_try(add_video, session):
    """Under the default schedule, videos nothing embedded yet are queued by
    the timer; ones that already failed, or have no text to embed, are not
    tried again every minute. Other schedules and a paused queue add nothing."""
    from app.services import app_settings

    clean = add_video()
    failed = add_video()
    empty = add_video()
    session.add(
        AiJob(
            kind=AiJobKind.embed_video,
            video_id=failed.id,
            status=AiJobStatus.error,
            error="boom",
        )
    )
    session.add(
        VideoAiMeta(
            video_id=empty.id,
            embed_status="error",
            embed_error="empty_document",
            content_hash=ai_text.content_hash(empty, use_subtitles=True),
        )
    )
    session.commit()

    def queued() -> list[int | None]:
        session.expire_all()
        rows = session.exec(
            select(AiJob).where(
                AiJob.kind == AiJobKind.embed_video,
                AiJob.status == AiJobStatus.queued,
            )
        ).all()
        return [job.video_id for job in rows]

    endpoint = {"base_url": "http://ai.test/v1", "embed_model": "embed-model"}
    app_settings.save({"ai": {**endpoint, "schedule": "on_request"}})
    assert worker.maybe_enqueue_index_catchup()["enqueued"] == 0
    app_settings.save({"ai": {"schedule": "on_download", "paused": True}})
    assert worker.maybe_enqueue_index_catchup()["enqueued"] == 0
    assert queued() == []

    app_settings.save({"ai": {"paused": False}})
    result = worker.maybe_enqueue_index_catchup()
    assert result["breakdown"]["embed"] == 1
    assert queued() == [clean.id]


def test_enqueue_missing_embeds_skip_failed(add_video, session, monkeypatch):
    video = add_video()
    session.add(
        AiJob(
            kind=AiJobKind.embed_video,
            video_id=video.id,
            status=AiJobStatus.error,
            error="boom",
        )
    )
    session.commit()
    monkeypatch.setattr(worker.app_settings, "ai_settings", lambda: _ai())

    skipped = worker.enqueue_missing_embeds(skip_failed=True)
    assert skipped["breakdown"]["embed"] == 0

    retried = worker.enqueue_missing_embeds()
    assert retried["breakdown"]["embed"] == 1
    queued = session.exec(
        select(AiJob).where(
            AiJob.video_id == video.id,
            AiJob.kind == AiJobKind.embed_video,
            AiJob.status == AiJobStatus.queued,
        )
    ).all()
    assert queued


def test_videos_needing_embed_skips_empty_document(add_video, session):
    video = add_video()
    digest = ai_text.content_hash(video, use_subtitles=True)
    session.add(
        VideoAiMeta(
            video_id=video.id,
            embed_status="error",
            embed_error="empty_document",
            content_hash=digest,
        )
    )
    session.commit()

    skipped = embeddings.videos_needing_embed(session, skip_empty_document=True)
    assert video.id not in skipped
    included = embeddings.videos_needing_embed(session)
    assert video.id in included
