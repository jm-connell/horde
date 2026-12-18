"""``GET /api/stats/summary``: the numbers, who may read them, their cost and cache."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from query_counter import count_queries

from app.models import (
    AiJob,
    AiJobKind,
    AiJobStatus,
    ChannelFollow,
    DownloadJob,
    JobStatus,
    KbChannel,
    KbVideo,
    TrashEntry,
    UserWatchTime,
)
from app.services import stats_summary
from app.services.live.directory import ChannelLiveState
from app.services.live.page import LiveBroadcast

URL = "/api/stats/summary"
NOW = datetime.now(UTC)


@pytest.fixture
def library(add_video, session, admin_user, member_user, app, monkeypatch):
    """A small library with something in every section; returns the private names."""
    # The last failed YouTube request is process-wide; start from none.
    monkeypatch.setattr("app.services.ytdlp_common._last_extract_failure", None)
    recent = add_video(
        title="Secret Recent Title",
        channel="Hidden Channel",
        duration_sec=100.0,
        file_size=1000,
        added_at=NOW - timedelta(hours=2),
    )
    add_video(
        title="Week Old",
        channel="Hidden Channel",
        duration_sec=50.5,
        file_size=500,
        added_at=NOW - timedelta(days=3),
    )
    old = add_video(
        title="Ancient",
        channel="Other Channel",
        duration_sec=30.0,
        file_size=250,
        added_at=NOW - timedelta(days=30),
    )
    # Waiting for review: not in the library yet.
    add_video(title="Pending", channel="Review Channel", needs_review=True, file_size=9)
    session.add(
        TrashEntry(video_id=999, title="Trashed", relative_path="x.mp4", size_bytes=70)
    )
    session.add_all(
        [
            DownloadJob(url="https://y/1", status=JobStatus.error),
            DownloadJob(url="https://y/2", status=JobStatus.error),
            DownloadJob(
                url="https://y/3", status=JobStatus.completed, video_id=recent.id
            ),
            DownloadJob(url="https://y/4", status=JobStatus.completed, video_id=old.id),
            DownloadJob(url="https://y/5", status=JobStatus.cancelled),
        ]
    )
    session.add_all(
        [
            ChannelFollow(user_id=admin_user.id, channel_url="https://youtube.com/@a"),
            ChannelFollow(user_id=member_user.id, channel_url="https://youtube.com/@a"),
            ChannelFollow(user_id=member_user.id, channel_url="https://youtube.com/@b"),
            ChannelFollow(
                user_id=member_user.id,
                channel_url="https://youtube.com/@c",
                followed=False,
            ),
        ]
    )
    hour = NOW.replace(minute=0, second=0, microsecond=0)
    session.add_all(
        [
            UserWatchTime(
                user_id=admin_user.id,
                video_id=recent.id,
                hour_start=hour,
                seconds=600.4,
                finished=1,
            ),
            UserWatchTime(
                user_id=member_user.id,
                yt_id="zzzzzzzzzzz",
                hour_start=hour - timedelta(days=2),
                seconds=120,
                finished=2,
            ),
            UserWatchTime(
                user_id=member_user.id,
                video_id=old.id,
                hour_start=hour - timedelta(days=9),
                seconds=5000,
                finished=5,
            ),
        ]
    )
    session.add_all(
        [
            AiJob(
                kind=AiJobKind.embed_video,
                video_id=recent.id,
                status=AiJobStatus.queued,
            ),
            AiJob(
                kind=AiJobKind.embed_video, video_id=old.id, status=AiJobStatus.queued
            ),
            AiJob(
                kind=AiJobKind.embed_video, video_id=old.id, status=AiJobStatus.running
            ),
            AiJob(
                kind=AiJobKind.embed_video, video_id=old.id, status=AiJobStatus.error
            ),
        ]
    )
    kb = KbChannel(channel_url="https://youtube.com/@kb", channel_name="KB Name")
    session.add(kb)
    session.commit()
    session.add_all(
        [
            KbVideo(kb_channel_id=kb.id, yt_id="kkkkkkkkkk1", fetch_status="fetched"),
            KbVideo(kb_channel_id=kb.id, yt_id="kkkkkkkkkk2", fetch_status="fetched"),
            KbVideo(kb_channel_id=kb.id, yt_id="kkkkkkkkkk3", fetch_status="pending"),
        ]
    )
    session.commit()
    live = LiveBroadcast("lllllllllll", "Live Title", "Live Name", None, 10, None)
    app.state.ctx.live.directory.seed(
        [
            ChannelLiveState(
                "https://youtube.com/@a", "A", live, time.time(), time.time()
            ),
            ChannelLiveState("https://youtube.com/@b", "B", None, time.time()),
        ]
    )
    return [
        "Secret Recent Title",
        "Hidden Channel",
        "Other Channel",
        "Trashed",
        "Live Title",
        "Live Name",
        "KB Name",
        "admin",
        "member",
    ]


def test_summary_shape_and_values(client, library):
    resp = client.get(URL)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {
        "library",
        "disk",
        "downloads",
        "live",
        "watch",
        "ai",
        "youtube",
        "system",
        "generated_at",
    }
    assert body["library"] == {
        "video_count": 3,
        "review_pending": 1,
        "channel_count": 2,
        "total_duration_seconds": 180,
        "video_bytes": 1750,
        "total_bytes": 1750 + 70,
        "trash_bytes": 70,
        "added_24h": 1,
        "added_7d": 2,
    }
    assert body["downloads"] == {
        "active": 0,
        "queued": 0,
        "failed": 2,
        "completed_24h": 1,
        "paused": False,
        "held_code": None,
    }
    assert body["live"] == {"followed_channels": 2, "live_now": 1, "recording_now": 0}
    assert body["watch"] == {"watch_seconds_7d": 720, "videos_finished_7d": 3}
    assert body["ai"] == {"jobs_queued": 2, "jobs_running": 1, "videos_indexed": 2}
    disk = body["disk"]
    assert disk["downloads_total_bytes"] >= disk["downloads_free_bytes"] > 0
    assert disk["data_free_bytes"] > 0
    system = body["system"]
    assert set(system) == {
        "version",
        "update_available",
        "uptime_seconds",
        "ready",
        "workers_down",
        "last_backup_age_seconds",
        "memory_rss_bytes",
        "storage_warning",
    }
    assert system["version"]
    assert system["ready"] is True and system["workers_down"] == 0
    assert system["uptime_seconds"] >= 0
    assert system["last_backup_age_seconds"] is None
    assert system["memory_rss_bytes"] > 0
    assert system["storage_warning"] is False
    youtube = body["youtube"]
    assert youtube["paused"] is False and youtube["paused_seconds_left"] == 0
    assert youtube["last_failure_kind"] is None
    assert youtube["last_failure_age_seconds"] is None
    assert youtube["pot_provider_up"] is None


def test_summary_has_no_names(client, library):
    text = client.get(URL).text
    for name in library:
        assert f'"{name}"' not in text and name not in text, name


def test_summary_reports_a_backup_and_a_held_queue(client, init_db, app, monkeypatch):
    from app.context import get_paths
    from app.services.backup import schedule
    from app.services.downloads.space import Hold

    directory = Path(schedule.load_settings(get_paths()).dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"horde-backup-{NOW:%Y%m%d-%H%M%S}.zip"
    path.write_bytes(b"x")
    old = time.time() - 3600
    import os

    os.utime(path, (old, old))
    queue = app.state.ctx.download_queue
    monkeypatch.setattr(queue, "space_hold", lambda: Hold("library_full", "Full"))
    body = client.get(URL).json()
    assert 3590 <= body["system"]["last_backup_age_seconds"] <= 3700
    assert body["downloads"]["held_code"] == "library_full"


def test_summary_treats_a_backup_folder_it_cannot_read_as_no_backup(
    client, monkeypatch
):
    from app.services.backup import schedule

    def unreadable(_paths):
        raise PermissionError(13, "Permission denied", "/nas/backups")

    monkeypatch.setattr(schedule, "newest_archive", unreadable)

    resp = client.get(URL)

    assert resp.status_code == 200
    assert resp.json()["system"]["last_backup_age_seconds"] is None


def test_summary_is_for_administrators_and_the_token(member_client, anon_client):
    assert member_client.get(URL).status_code == 403
    assert anon_client.get(URL).status_code == 401


def test_summary_costs_a_few_queries_and_no_more_with_a_bigger_library(
    app, init_db, add_video, library
):
    ctx = app.state.ctx
    engine = init_db["engine"]
    with count_queries(engine) as small:
        stats_summary.build_summary(app, ctx, 0)
    for _ in range(25):
        add_video(added_at=NOW)
    with count_queries(engine) as big:
        stats_summary.build_summary(app, ctx, 0)
    assert len(small) <= 15, small
    assert len(big) == len(small)


def test_summary_is_cached(app, init_db, add_video, monkeypatch):
    clock = [1000.0]
    walks = []
    monkeypatch.setattr(stats_summary, "thumbnail_bytes", lambda: walks.append(1) or 0)
    cache = stats_summary.SummaryCache(clock=lambda: clock[0])
    ctx = app.state.ctx
    first = cache.get(app, ctx)
    add_video()
    with count_queries(init_db["engine"]) as queries:
        again = cache.get(app, ctx)
    assert again is first and queries == []

    clock[0] += stats_summary.TTL_SEC
    fresh = cache.get(app, ctx)
    assert fresh.library.video_count == first.library.video_count + 1
    # The thumbnail folder is walked once per THUMBNAIL_TTL_SEC, not per build.
    assert len(walks) == 1
    clock[0] += stats_summary.THUMBNAIL_TTL_SEC
    cache.get(app, ctx)
    assert len(walks) == 2


def test_route_uses_one_cache_per_app(client, add_video):
    first = client.get(URL).json()
    add_video()
    assert client.get(URL).json() == first


def test_metrics_export_the_summary_numbers(client, library):
    text = client.get("/api/metrics").text
    for line in (
        "horde_library_channels 2",
        "horde_library_duration_seconds 180",
        'horde_library_bytes{kind="trash"} 70',
        'horde_library_videos_added{window="24h"} 1',
        "horde_download_queue_held 0",
        "horde_downloads_completed_24h 1",
        "horde_live_followed_channels 2",
        "horde_live_channels_live 1",
        "horde_live_recording 0",
        "horde_watch_seconds_7d 720",
        "horde_watch_videos_finished_7d 3",
        "horde_ask_videos_indexed 2",
        "horde_ready 1",
        "horde_review_pending_videos 1",
        "horde_youtube_paused 0",
        "horde_youtube_paused_seconds 0",
        "horde_storage_warning 0",
    ):
        assert f"\n{line}\n" in text, line
    assert 'horde_build_info{version="' in text
    assert "horde_uptime_seconds " in text
    assert "horde_process_resident_memory_bytes " in text
    # Nothing has failed and there is no PO-token provider: no such samples.
    assert "horde_youtube_last_failure_timestamp_seconds{" not in text
    assert "horde_pot_provider_up " not in text


def test_summary_reports_youtube_trouble_without_naming_the_video(client, monkeypatch):
    failure = {
        "kind": "bot",
        "message": "Sign in to confirm you are not a bot",
        "at": (datetime.now(UTC) - timedelta(seconds=120)).isoformat(),
        "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
        "title": "Secret Video",
        "channel": "Secret Channel",
    }
    monkeypatch.setattr(stats_summary, "get_last_extract_failure", lambda: failure)
    monkeypatch.setattr(
        stats_summary,
        "youtube_resume_at",
        lambda ctx: datetime.now(UTC) + timedelta(seconds=300),
    )
    monkeypatch.setattr(stats_summary, "cookie_configured", lambda: True)
    resp = client.get(URL)
    youtube = resp.json()["youtube"]
    assert youtube["paused"] is True
    assert 290 <= youtube["paused_seconds_left"] <= 300
    assert youtube["last_failure_kind"] == "bot"
    assert 115 <= youtube["last_failure_age_seconds"] <= 130
    assert youtube["cookies_configured"] is True
    assert "Secret" not in resp.text and "youtube.com" not in resp.text

    metrics = client.get("/api/metrics").text
    assert "\nhorde_youtube_paused 1\n" in metrics
    assert "\nhorde_youtube_cookies_configured 1\n" in metrics
    assert 'horde_youtube_last_failure_timestamp_seconds{kind="bot"} ' in metrics
    assert "Secret" not in metrics


def test_pot_provider_state(app, client, monkeypatch):
    from app.services.health import health_cache

    cache = health_cache(app)
    monkeypatch.setattr(cache, "pot_status", lambda: {"status": "error", "url": "x"})
    assert client.get(URL).json()["youtube"]["pot_provider_up"] is False
    assert "\nhorde_pot_provider_up 0\n" in client.get("/api/metrics").text


def test_storage_warning(app, client):
    app.state.storage_warning = "DATA_DIR /data is on nfs4"
    body = client.get(URL)
    assert body.json()["system"]["storage_warning"] is True
    assert "/data" not in body.text
    assert "\nhorde_storage_warning 1\n" in client.get("/api/metrics").text


def test_finished_downloads_are_counted_since_start(client, session):
    from app.services.downloads import dbwrite

    jobs = [DownloadJob(url=f"https://y/{n}") for n in range(3)]
    session.add_all(jobs)
    session.commit()
    dbwrite.update_job(jobs[0].id, status=JobStatus.completed)
    dbwrite.update_job(jobs[1].id, status=JobStatus.error, error="boom")
    dbwrite.update_job(jobs[2].id, status=JobStatus.error, error="boom")
    dbwrite.update_job(jobs[2].id, progress=0.5)  # not an ending
    text = client.get("/api/metrics").text
    assert '\nhorde_downloads_finished_total{outcome="completed"} 1\n' in text
    assert '\nhorde_downloads_finished_total{outcome="error"} 2\n' in text
    assert "# TYPE horde_downloads_finished_total counter" in text
