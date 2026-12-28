"""DownloadQueue state transitions with stubbed worker (no yt-dlp)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import event
from sqlmodel import Session, select

from app.models import DownloadJob, DownloadRequester, JobStatus, Playlist, User
from app.services.downloads.progress import progress_store
from app.services.downloads.queue import DownloadQueue, download_queue


def _add_job(session: Session, **fields) -> DownloadJob:
    job = DownloadJob(
        url=fields.pop("url", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
        **{"status": JobStatus.queued, "quality_preset": "best", **fields},
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def test_cancel_completed_returns_false(init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    q = DownloadQueue()
    with Session(init_db["engine"]) as session:
        job = _add_job(session, status=JobStatus.completed)
        job_id = job.id
    assert q.cancel_job(job_id) is False


def test_pause_and_resume_all(init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    q = DownloadQueue()
    with Session(init_db["engine"]) as session:
        queued = _add_job(session)
        downloading = _add_job(session, status=JobStatus.downloading)
        q_id, d_id = queued.id, downloading.id

    q.pause_all()
    assert q.is_paused() is True
    with Session(init_db["engine"]) as session:
        q_job = session.get(DownloadJob, q_id)
        d_job = session.get(DownloadJob, d_id)
        assert q_job.paused is True
        assert d_job.paused is True
        assert d_job.status == JobStatus.queued

    q.resume_all()
    assert q.is_paused() is False
    with Session(init_db["engine"]) as session:
        jobs = session.exec(
            select(DownloadJob).where(DownloadJob.id.in_([q_id, d_id]))
        ).all()
        assert all(not j.paused for j in jobs)


def test_resume_all_while_waiting_jobs_are_cancelled(init_db, monkeypatch):
    """Cancel all may delete a paused job after Resume has read the list."""
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    q = DownloadQueue()
    with Session(init_db["engine"]) as session:
        gone_id = _add_job(session, paused=True).id
        kept_id = _add_job(session, paused=True).id

    def cancel_first(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE download_jobs"):
            cursor.execute("DELETE FROM download_jobs WHERE id = ?", (gone_id,))

    event.listen(init_db["engine"], "before_cursor_execute", cancel_first)
    try:
        q.resume_all()
    finally:
        event.remove(init_db["engine"], "before_cursor_execute", cancel_first)
    with Session(init_db["engine"]) as session:
        assert session.get(DownloadJob, gone_id) is None
        assert session.get(DownloadJob, kept_id).paused is False


def test_pause_does_not_requeue_ffmpeg_jobs(init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    q = DownloadQueue()
    with Session(init_db["engine"]) as session:
        encoding = _add_job(session, status=JobStatus.downloading)
        encoding_id = encoding.id
    q._ffmpeg_running.add(encoding_id)
    q.pause_all()
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, encoding_id)
        assert job.status == JobStatus.downloading
        assert job.paused is False
    q._ffmpeg_running.discard(encoding_id)


def test_recover_stuck_downloading(init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    q = DownloadQueue()
    with Session(init_db["engine"]) as session:
        job = _add_job(session, status=JobStatus.downloading, progress=42.0)
        job_id = job.id

    q.recover()
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, job_id)
        assert job.status == JobStatus.queued
        assert job.progress == 0.0


def test_next_job_id_skips_paused_fifo(init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    q = DownloadQueue()
    now = datetime.now(UTC)
    with Session(init_db["engine"]) as session:
        older = _add_job(session, paused=True)
        older.created_at = now - timedelta(minutes=5)
        session.add(older)
        newer = _add_job(session, paused=False)
        newer.created_at = now
        session.add(newer)
        session.commit()
        newer_id = newer.id

    assert q._next_job_id() == newer_id


def test_run_job_refuses_channel_url_without_invoking_runner(init_db, monkeypatch):
    # #277 backstop: a collection URL that reached the queue (pre-fix row,
    # another enqueue path) must fail fast instead of the runner
    # enumerating the channel and stalling on the first gated entry.
    import threading

    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    calls: list[int] = []
    q = DownloadQueue()
    q.runner = lambda job_id, cancel, queue: calls.append(job_id)
    with Session(init_db["engine"]) as session:
        job = _add_job(session, url="https://www.youtube.com/@SomeChannel/videos")
        job_id = job.id

    q._run_job(job_id, threading.Event())

    assert calls == []
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, job_id)
        assert job.status == JobStatus.error
        assert "channel" in (job.error or "").lower()


def test_waiting_downloads_can_be_put_in_another_order(client, init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    with Session(init_db["engine"]) as session:
        running = _add_job(session, status=JobStatus.downloading).id
        a, b, c, d = (_add_job(session).id for _ in range(4))

    def order() -> list[int]:
        return [j["id"] for j in client.get("/api/downloads").json()]

    def move(job_id: int, after_id: int | None) -> int:
        body = {"after_id": after_id}
        return client.post(f"/api/downloads/{job_id}/move", json=body).status_code

    assert order() == [running, a, b, c, d]
    assert move(d, None) == 200  # to the top
    assert order() == [running, d, a, b, c]
    assert move(d, b) == 200  # down
    assert order() == [running, a, b, d, c]
    assert move(c, a) == 200  # up
    assert order() == [running, a, c, b, d]

    # The queue itself follows it, and a new download still joins at the end.
    assert DownloadQueue()._next_job_id() == a
    assert move(b, None) == 200
    assert DownloadQueue()._next_job_id() == b
    with Session(init_db["engine"]) as session:
        new = _add_job(session).id
    assert order() == [running, b, a, c, d, new]

    # A running download has no place in the queue, nor can one follow it.
    for job_id, after_id in ((running, None), (a, running), (a, 9999)):
        assert move(job_id, after_id) == 409
    assert move(9999, None) == 404
    assert move(a, a) == 200
    assert order() == [running, b, a, c, d, new]


def test_a_move_does_not_reveal_somebody_elses_private_download(
    member_client, admin_user, init_db, monkeypatch
):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    with Session(init_db["engine"]) as session:
        mine = _add_job(session).id
        private = _add_job(session, destination="device").id
        session.add(DownloadRequester(job_id=private, user_id=admin_user.id))
        owner = session.get(User, admin_user.id)
        owner.share_downloads = False
        session.add(owner)
        session.commit()
    assert member_client.get(f"/api/downloads/{private}").status_code == 404
    answers = [
        member_client.post(f"/api/downloads/{mine}/move", json={"after_id": other})
        for other in (private, 9999)
    ]
    assert [a.status_code for a in answers] == [409, 409]
    assert answers[0].json()["code"] == answers[1].json()["code"] == "queue_changed"


def test_ask_tells_the_queue_in_the_order_it_runs(client, admin_user, init_db):
    from app.services.ai import help_data
    from app.services.auth.accounts import AuthUser

    with Session(init_db["engine"]) as session:
        ids = [_add_job(session, title=f"Clip {n}").id for n in range(3)]
    assert (
        client.post(
            f"/api/downloads/{ids[2]}/move", json={"after_id": None}
        ).status_code
        == 200
    )
    with Session(init_db["engine"]) as session:
        text = help_data._downloads(session, AuthUser.of(admin_user)) or ""
    assert text.index("Clip 2") < text.index("Clip 0") < text.index("Clip 1")


def test_cancelling_all_waiting_downloads(client, init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    with Session(init_db["engine"]) as session:
        running = _add_job(session, status=JobStatus.downloading).id
        done = _add_job(session, status=JobStatus.completed).id
        waiting = [_add_job(session).id for _ in range(3)]
        starting = _add_job(session).id
    monkeypatch.setattr(download_queue, "_running", {running, starting})

    answer = client.post("/api/downloads/cancel-waiting")
    assert (answer.status_code, answer.json()) == (200, {"cancelled": 3})
    # Gone, not "cancelled": hundreds of those would push out the recent ones.
    left = {j["id"] for j in client.get("/api/downloads").json()}
    assert left == {running, done, starting}
    # Other open pages are told once, not once per download.
    told = [i for i, snap in progress_store.items() if snap["status"] == "skipped"]
    assert told == waiting[:1]
    assert client.post("/api/downloads/cancel-waiting").json() == {"cancelled": 0}


def test_a_member_cancels_only_their_own_waiting_downloads(
    member_client, member_user, admin_user, init_db, monkeypatch
):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    with Session(init_db["engine"]) as session:
        mine = Playlist(name="Mine", owner_user_id=member_user.id)
        theirs = Playlist(name="Theirs", owner_user_id=admin_user.id)
        session.add_all([mine, theirs])
        session.commit()
        asked = _add_job(session).id
        imported = _add_job(session, playlist_id=mine.id).id
        others = {
            _add_job(session, playlist_id=theirs.id).id,
            _add_job(session, origin="channel_autodownload").id,
            _add_job(session).id,
        }
        # Queued by somebody else, then also wanted by an import of the member's.
        adopted = [
            _add_job(session, playlist_id=mine.id).id,
            _add_job(session, playlist_id=mine.id, origin="channel_autodownload").id,
        ]
        others.update(adopted)
        session.add(DownloadRequester(job_id=adopted[0], user_id=admin_user.id))
        session.add(DownloadRequester(job_id=asked, user_id=member_user.id))
        session.commit()
    answer = member_client.post("/api/downloads/cancel-waiting")
    assert answer.json() == {"cancelled": 2}
    with Session(init_db["engine"]) as session:
        left = set(session.exec(select(DownloadJob.id)).all())
    assert left == others
    assert not left & {asked, imported}


def test_all_waiting_downloads_get_one_quality(client, init_db, monkeypatch):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    with Session(init_db["engine"]) as session:
        running = _add_job(session, status=JobStatus.downloading).id
        plain = _add_job(session).id
        known = _add_job(session, available_presets_json='["720p", "480p"]').id
        same = _add_job(session).id
        music = _add_job(session, quality_preset="audio").id

    def change(preset: str):
        body = {"quality_preset": preset}
        return client.post("/api/downloads/waiting-quality", json=body)

    def presets() -> dict[int, str]:
        jobs = client.get("/api/downloads").json()
        return {j["id"]: j["quality_preset"] for j in jobs}

    assert change("1080p").json() == {"changed": 3}
    assert presets() == {
        running: "best",
        plain: "1080p",
        known: "1080p",
        same: "1080p",
        music: "audio",  # A resolution does not make a video of it.
    }
    assert change("1080p").json() == {"changed": 0}
    # Best is the best there is, where that is known.
    assert change("best").json() == {"changed": 3}
    assert presets()[known] == "720p"
    assert change("8000p").status_code == 400


def test_a_member_changes_only_their_own_waiting_downloads(
    member_client, member_user, init_db, monkeypatch
):
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    with Session(init_db["engine"]) as session:
        other = _add_job(session).id
        mine = _add_job(session).id
        session.add(DownloadRequester(job_id=mine, user_id=member_user.id))
        session.commit()
    answer = member_client.post(
        "/api/downloads/waiting-quality", json={"quality_preset": "480p"}
    )
    assert answer.json() == {"changed": 1}
    with Session(init_db["engine"]) as session:
        assert session.get(DownloadJob, other).quality_preset == "best"
        assert session.get(DownloadJob, mine).quality_preset == "480p"
