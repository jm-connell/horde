"""The AI job runner and its controls, through the API and one worker pass.

``worker._process_one()`` is one turn of the background loop: claim the next
runnable job, run it, record the outcome. The provider is a fake OpenAI-compatible
server answered in process (``serve_ai``).
"""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
from sqlmodel import select

from app.models import (
    AiJob,
    AiJobKind,
    AiJobStatus,
    VideoAiMeta,
    VideoEmbedding,
    as_utc,
    utcnow,
)
from app.services import app_settings
from app.services.ai import text as ai_text
from app.services.ai import worker
from app.services.ai.provider import invalidate_resolved_url

GPU = "http://gpu.lan:8000/v1"


class FakeServer:
    """``/models``, ``/embeddings`` and ``/chat/completions`` of one host.

    ``down`` hosts refuse connections; ``embed_status`` other than 200 makes
    every embeddings call fail with that status.
    """

    def __init__(self, *, down=(), embed_status: int = 200):
        self.down = set(down)
        self.embed_status = embed_status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host in self.down:
            raise httpx.ConnectError("refused", request=request)
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "chat-m"}]})
        if path.endswith("/embeddings"):
            if self.embed_status != 200:
                return httpx.Response(self.embed_status, json={"error": "boom"})
            texts = json.loads(request.content)["input"]
            n = len(texts) if isinstance(texts, list) else 1
            data = [{"index": i, "embedding": [0.1, 0.2, 0.3]} for i in range(n)]
            return httpx.Response(200, json={"data": data})
        if path.endswith("/chat/completions"):
            reply = {"message": {"content": '{"summary": "x"}'}}
            return httpx.Response(200, json={"choices": [reply]})
        return httpx.Response(404)


def _configure(**extra) -> None:
    ai = {"base_url": GPU, "chat_model": "chat-m", "embed_model": "emb-m"}
    app_settings.save({"ai": ai | extra})


def _job(session, job_id: int) -> AiJob:
    session.expire_all()
    job = session.get(AiJob, job_id)
    assert job is not None
    return job


def test_worker_embeds_a_queued_video_and_status_reports_it(
    client, serve_ai, add_video, session
):
    serve_ai(FakeServer())
    _configure()
    video = add_video(title="Ridge ride at dawn", description="Gear and weather")
    assert (
        client.post("/api/ai/process", json={"action": "embeds"}).json()["enqueued"]
        == 1
    )
    assert client.get("/api/ai/status").json()["queue_depth"] == 1

    assert worker._process_one() is True

    [row] = client.get("/api/ai/jobs").json()
    assert (row["kind"], row["status"], row["attempts"]) == (
        "embed_video",
        "completed",
        1,
    )
    stored = session.exec(
        select(VideoEmbedding).where(VideoEmbedding.video_id == video.id)
    ).all()
    assert stored and all(e.model == "emb-m" for e in stored)
    status = client.get("/api/ai/status").json()
    assert (status["indexed_videos"], status["total_videos"]) == (1, 1)
    assert status["queue_depth"] == 0
    assert status["blocked_reason"] is None
    # Nothing left: the next pass claims nothing.
    assert worker._process_one() is False


def test_a_failing_embed_is_retried_later_then_listed_as_a_failure(
    client, serve_ai, add_video, session
):
    serve_ai(FakeServer(embed_status=500))
    _configure()
    video = add_video(title="Ridge ride")
    job_id = worker.enqueue_job(AiJobKind.embed_video, video.id)
    assert job_id is not None

    assert worker._process_one() is True
    job = _job(session, job_id)
    assert job.status == AiJobStatus.queued
    assert job.attempts == 1
    assert job.error
    assert as_utc(job.run_after) > utcnow()
    # Not due yet: the worker leaves it alone.
    assert worker._process_one() is False

    for attempt in (2, 3):
        job.run_after = utcnow() - timedelta(seconds=1)
        session.add(job)
        session.commit()
        assert worker._process_one() is True
        job = _job(session, job_id)
        assert job.attempts == attempt

    assert job.status == AiJobStatus.error
    status = client.get("/api/ai/status").json()
    assert status["error_count"] == 1
    [failure] = status["recent_failures"]
    assert (failure["id"], failure["title"], failure["attempts"]) == (
        job_id,
        "Ridge ride",
        3,
    )
    assert [r["id"] for r in client.get("/api/ai/jobs?status=error").json()] == [job_id]


def test_summarize_job_for_a_video_without_captions_is_skipped(
    client, serve_ai, add_video, session
):
    server = FakeServer()
    serve_ai(server)
    _configure()
    video = add_video(title="No captions")
    job_id = worker.enqueue_job(AiJobKind.summarize, video.id)
    assert job_id is not None

    assert worker._process_one() is True

    job = _job(session, job_id)
    assert job.status == AiJobStatus.cancelled
    assert job.error is not None and job.error.startswith("skipped: ")
    assert "subtitles" in job.error
    assert not any(r.url.path.endswith("/chat/completions") for r in server.requests)
    meta = session.get(VideoAiMeta, video.id)
    assert meta is None or not meta.summary


def test_jobs_wait_with_a_reason_while_their_provider_is_unreachable(
    client, serve_ai, add_video, session
):
    # Nothing answers (the autouse fixture's offline transport).
    _configure()
    video = add_video(title="Waiting")
    job_id = worker.enqueue_job(AiJobKind.summarize, video.id)
    assert job_id is not None
    job = _job(session, job_id)
    job.created_at = utcnow() - timedelta(minutes=10)
    session.add(job)
    session.commit()

    assert worker._process_one() is False
    reason = "No AI provider reachable (Settings → AI)"
    assert client.get("/api/ai/status").json()["blocked_reason"] == reason
    job = _job(session, job_id)
    assert (job.status, job.attempts) == (AiJobStatus.queued, 0)
    assert job.error == f"waiting: {reason}"

    # Embeddings answer on their own server, chat is still down: the summary
    # job waits for the chat side only.
    serve_ai(FakeServer(down={"gpu.lan"}))
    _configure(embed_base_url="http://embed.lan:8000/v1")
    invalidate_resolved_url()
    assert worker._process_one() is False
    reason = "Waiting for the chat provider (Settings → AI)"
    assert client.get("/api/ai/status").json()["blocked_reason"] == reason
    assert _job(session, job_id).error == f"waiting: {reason}"


def test_recovery_requeues_jobs_left_running(init_db, add_video, session):
    video = add_video()
    running = AiJob(
        kind=AiJobKind.embed_video,
        video_id=video.id,
        status=AiJobStatus.running,
        attempts=1,
        run_after=utcnow() + timedelta(hours=1),
    )
    done = AiJob(kind=AiJobKind.enrich_tags, status=AiJobStatus.completed)
    session.add(running)
    session.add(done)
    session.commit()

    assert worker.recover_ai_jobs() == 1

    job = _job(session, running.id)
    assert job.status == AiJobStatus.queued
    assert job.run_after is None  # due at once
    assert _job(session, done.id).status == AiJobStatus.completed


def test_process_actions_queue_the_matching_jobs(client, serve_ai, add_video, session):
    serve_ai(FakeServer())
    _configure()
    stale = add_video(title="Stale")
    missing = add_video(title="Missing")
    locked = add_video(title="Locked tags")
    session.add(VideoEmbedding(video_id=stale.id, model="old-model"))
    session.add(VideoAiMeta(video_id=locked.id, tags_locked=True))
    session.commit()

    def process(action: str) -> dict:
        r = client.post("/api/ai/process", json={"action": action})
        assert r.status_code == 200, r.text
        return r.json()["breakdown"]

    assert process("all") == {"embed": 3, "tags": 2, "categories": 1}
    queued = client.get("/api/ai/jobs?status=queued").json()
    assert sorted(r["kind"] for r in queued) == [
        "embed_video",
        "embed_video",
        "embed_video",
        "enrich_tags",
        "enrich_tags",
        "refresh_categories",
    ]
    assert locked.id not in {
        r["video_id"] for r in queued if r["kind"] == "enrich_tags"
    }

    # Re-embedding forces a new job per video whose embeddings do not match the
    # current model, whether or not one is queued already.
    session.add(VideoEmbedding(video_id=missing.id, model="emb-m"))
    current = ai_text.content_hash(missing)
    session.add(
        VideoAiMeta(video_id=missing.id, embed_status="ready", content_hash=current)
    )
    session.commit()
    assert process("reindex_embeds")["embed"] == 2

    # A full tag refresh forgets when unlocked videos were last tagged.
    meta = session.get(VideoAiMeta, missing.id)
    meta.tags_enriched_at = utcnow()
    session.add(meta)
    session.commit()
    assert process("full_tags")["tags"] == 2
    session.expire_all()
    assert session.get(VideoAiMeta, missing.id).tags_enriched_at is None
    assert session.get(VideoAiMeta, locked.id).tags_locked is True


def test_job_controls_cancel_retry_and_clear(client, add_video, session):
    app_settings.save({"ai": {"base_url": GPU, "chat_model": "chat-m"}})
    video = add_video()
    queued = AiJob(kind=AiJobKind.embed_video, video_id=video.id)
    failed = AiJob(
        kind=AiJobKind.summarize,
        video_id=video.id,
        status=AiJobStatus.error,
        attempts=3,
        error="boom",
    )
    failed_too = AiJob(
        kind=AiJobKind.chapters, status=AiJobStatus.error, attempts=3, error="boom"
    )
    for job in (queued, failed, failed_too):
        session.add(job)
    session.commit()

    assert client.post(f"/api/ai/jobs/{queued.id}/cancel").json()["ok"] is True
    job = _job(session, queued.id)
    assert (job.status, job.error) == (AiJobStatus.cancelled, "cancelled_by_user")
    # Only a queued job can be cancelled, only a finished-badly one retried.
    assert client.post(f"/api/ai/jobs/{queued.id}/cancel").status_code == 404
    assert client.post(f"/api/ai/jobs/{failed.id}/cancel").status_code == 404
    assert client.post("/api/ai/jobs/999999/retry").status_code == 404

    assert client.post(f"/api/ai/jobs/{failed.id}/retry").json()["ok"] is True
    job = _job(session, failed.id)
    assert (job.status, job.attempts, job.error) == (AiJobStatus.queued, 0, None)
    assert client.post(f"/api/ai/jobs/{failed.id}/retry").status_code == 404

    assert client.post("/api/ai/jobs/retry-failed").json()["retried"] == 1
    assert _job(session, failed_too.id).status == AiJobStatus.queued

    # Clearing deletes cancelled and failed jobs and keeps the queue.
    assert client.post("/api/ai/jobs/clear-failed").json()["deleted"] == 1
    left = {r["id"] for r in client.get("/api/ai/jobs").json()}
    assert left == {failed.id, failed_too.id}

    r = client.get("/api/ai/jobs?status=bogus")
    assert r.status_code == 400
    assert "bogus" in r.json()["detail"]
