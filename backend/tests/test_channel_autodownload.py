"""Channel autodownload policy, candidate selection, and HTTP."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlmodel import select

from app import config
from app.models import (
    ChannelAutodownload,
    ChannelCatalog,
    ChannelCatalogSkip,
    ChannelCatalogStatus,
    ChannelCatalogVideo,
    DownloadJob,
    JobStatus,
)
from app.services import channel_autodownload as ad
from app.services import channel_catalog, ytdlp_extract
from app.services.channel_catalog.query import catalog_feed_page
from app.services.ytdlp_extract import (
    _map_flat_video_entry,
    is_youtube_short_entry,
    is_youtube_short_url,
)

LTT = "https://www.youtube.com/@LinusTechTips"


def _catalog(session, *, url=LTT, name="Linus Tech Tips") -> ChannelCatalog:
    row = ChannelCatalog(
        channel_url=url,
        channel_name=name,
        status=ChannelCatalogStatus.ready,
        indexed_count=0,
        complete=True,
        max_videos=1000,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _cvid(
    session,
    catalog_id: int,
    *,
    yt_id: str,
    position: int,
    duration: float = 600,
    live_status: str | None = "not_live",
    title: str | None = None,
    url: str | None = None,
) -> ChannelCatalogVideo:
    row = ChannelCatalogVideo(
        catalog_id=catalog_id,
        yt_id=yt_id,
        url=url or f"https://www.youtube.com/watch?v={yt_id}",
        title=title or f"Talk {yt_id}",
        duration=duration,
        live_status=live_status,
        position=position,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _policy(session, **fields) -> ChannelAutodownload:
    row = ChannelAutodownload(
        channel_url=fields.pop("channel_url", LTT),
        channel_name=fields.pop("channel_name", "Linus Tech Tips"),
        enabled=fields.pop("enabled", True),
        previous_mode=fields.pop("previous_mode", "none"),
        previous_count=fields.pop("previous_count", 10),
        quality_preset=fields.pop("quality_preset", "1080p"),
        include_completed_streams=fields.pop("include_completed_streams", False),
        anchor_ready=fields.pop("anchor_ready", True),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def test_should_skip_live_rules():
    assert ad.should_skip_live("is_live", 0, include_completed_streams=False) == "live"
    assert (
        ad.should_skip_live("is_upcoming", None, include_completed_streams=True)
        == "live"
    )
    assert (
        ad.should_skip_live("post_live", None, include_completed_streams=True) == "live"
    )
    assert (
        ad.should_skip_live("was_live", 3600, include_completed_streams=False)
        == "completed_stream"
    )
    assert ad.should_skip_live("was_live", 3600, include_completed_streams=True) is None
    assert ad.should_skip_live("not_live", 600, include_completed_streams=False) is None
    assert ad.should_skip_live(None, None, include_completed_streams=False) == "live"
    assert (
        ad.should_skip_live("not_live", None, include_completed_streams=False) is None
    )


def test_backfill_window_modes():
    rows = [
        ChannelCatalogVideo(
            catalog_id=1, yt_id=f"id{i}aaaaaa", url="https://youtu.be/x", position=i
        )
        for i in range(5)
    ]
    assert ad.backfill_window(rows, "none", 10) == []
    count = ad.backfill_window(rows, "count", 2)
    assert [r.yt_id for r in count] == ["id0aaaaaa", "id1aaaaaa"]
    assert len(ad.backfill_window(rows, "all", None)) == 5


def test_map_flat_drops_duration_shorts_and_keeps_live_status():
    short = _map_flat_video_entry(
        {
            "id": "shorturl111",
            "url": "https://www.youtube.com/watch?v=shorturl111",
            "title": "A reel",
            "duration": 18,
            "timestamp": 1725148800,
        }
    )
    assert short is None
    vod = _map_flat_video_entry(
        {
            "id": "talkurl1111",
            "url": "https://www.youtube.com/watch?v=talkurl1111",
            "title": "Long talk",
            "duration": 900,
            "live_status": "was_live",
        }
    )
    assert vod is not None
    assert vod["live_status"] == "was_live"


def test_is_youtube_short_url_and_pre_shorts_era():
    assert is_youtube_short_url("https://www.youtube.com/shorts/abcdefghijk")
    assert not is_youtube_short_entry(
        {
            "id": "abcdefghijk",
            "url": "https://www.youtube.com/watch?v=abcdefghijk",
            "title": "Old clip",
            "duration": 40,
            "published_at": "2012-05-01",
        }
    )


def test_first_head_sync_seeds_anchor_without_future_enqueue(session, monkeypatch):
    catalog = _catalog(session)
    _cvid(session, catalog.id, yt_id="newvid11111", position=0)
    _policy(session, previous_mode="none", anchor_ready=False)
    monkeypatch.setattr(ad, "enqueue_catalog_row", lambda *a, **k: 1)
    n = ad.after_catalog_update(LTT, new_yt_ids=["newvid11111"], source="head")
    assert n == 0
    row = session.exec(select(ChannelAutodownload)).first()
    session.refresh(row)
    assert row.anchor_ready is True


def test_later_head_sync_enqueues_new_ids(session, monkeypatch):
    catalog = _catalog(session)
    _cvid(session, catalog.id, yt_id="newvid11111", position=0)
    _policy(session, previous_mode="none", anchor_ready=True)
    called: list[str] = []

    def fake_enqueue(_session, row, _policy):
        called.append(row.yt_id)
        return 1

    monkeypatch.setattr(ad, "enqueue_catalog_row", fake_enqueue)
    n = ad.after_catalog_update(LTT, new_yt_ids=["newvid11111"], source="head")
    assert n == 1
    assert called == ["newvid11111"]


def test_count_backfill_skips_library_and_shorts(session, add_video, monkeypatch):
    catalog = _catalog(session)
    _cvid(session, catalog.id, yt_id="keep0000001", position=0, duration=800)
    add_video(yt_id="alreadydown", title="Have it")
    _cvid(session, catalog.id, yt_id="alreadydown", position=1, duration=800)
    _cvid(
        session,
        catalog.id,
        yt_id="short000001",
        position=2,
        duration=20,
        url="https://www.youtube.com/shorts/short000001",
    )
    _cvid(session, catalog.id, yt_id="older000001", position=3, duration=800)
    _policy(session, previous_mode="count", previous_count=3, anchor_ready=True)
    called: list[str] = []

    def fake_enqueue(_session, row, _policy):
        called.append(row.yt_id)
        return 1

    monkeypatch.setattr(ad, "enqueue_catalog_row", fake_enqueue)
    n = ad.after_catalog_update(LTT, new_yt_ids=[], source="index")
    assert n == 1
    assert called == ["keep0000001"]


def test_skip_live_and_include_completed_streams(session, monkeypatch):
    catalog = _catalog(session)
    _cvid(
        session,
        catalog.id,
        yt_id="live0000001",
        position=0,
        duration=None,
        live_status="is_live",
    )
    _cvid(
        session,
        catalog.id,
        yt_id="vod00000001",
        position=1,
        duration=3600,
        live_status="was_live",
    )
    _policy(
        session,
        previous_mode="all",
        include_completed_streams=False,
        anchor_ready=True,
    )
    called: list[str] = []
    monkeypatch.setattr(
        ad,
        "enqueue_catalog_row",
        lambda _s, row, _p: called.append(row.yt_id) or 1,
    )
    ad.after_catalog_update(LTT, new_yt_ids=[], source="index")
    assert called == []

    policy = session.exec(select(ChannelAutodownload)).first()
    policy.include_completed_streams = True
    session.add(policy)
    session.commit()
    called.clear()
    ad.after_catalog_update(LTT, new_yt_ids=[], source="index")
    assert called == ["vod00000001"]


def test_skip_active_download_job(session, monkeypatch):
    catalog = _catalog(session)
    _cvid(session, catalog.id, yt_id="queued00001", position=0)
    session.add(
        DownloadJob(
            url="https://www.youtube.com/watch?v=queued00001",
            quality_preset="720p",
            status=JobStatus.queued,
        )
    )
    session.commit()
    _policy(session, previous_mode="all", anchor_ready=True)
    called: list[str] = []
    monkeypatch.setattr(
        ad,
        "enqueue_catalog_row",
        lambda _s, row, _p: called.append(row.yt_id) or 1,
    )
    ad.after_catalog_update(LTT, new_yt_ids=[], source="index")
    assert called == []


def test_enqueue_catalog_row_creates_job(session, monkeypatch):
    catalog = _catalog(session)
    row = _cvid(session, catalog.id, yt_id="jobvid00001", position=0)
    policy = _policy(session, previous_mode="none")
    enqueued: list[int] = []
    monkeypatch.setattr(
        "app.services.downloads.jobs.enqueue_download",
        lambda job_id: enqueued.append(job_id),
    )
    job_id = ad.enqueue_catalog_row(session, row, policy)
    assert job_id is not None
    assert enqueued == [job_id]
    job = session.get(DownloadJob, job_id)
    assert job is not None
    assert job.quality_preset == "1080p"
    assert "jobvid00001" in job.url
    assert job.destination == "library"
    assert job.origin == "channel_autodownload"


def test_autodownload_api_get_default_and_put(client, session, monkeypatch):
    monkeypatch.setattr(ad, "schedule_apply_saved_policy", lambda *a, **k: None)
    _catalog(session)

    missing = client.get("/api/channels/autodownload", params={"url": LTT})
    assert missing.status_code == 200
    body = missing.json()
    assert body["configured"] is False
    assert body["enabled"] is False
    assert body["quality_preset"] == "1080p"
    assert body["previous_mode"] == "none"

    saved = client.put(
        "/api/channels/autodownload",
        json={
            "url": LTT,
            "channel": "Linus Tech Tips",
            "enabled": True,
            "previous_mode": "count",
            "previous_count": 7,
            "quality_preset": "720p",
            "include_completed_streams": True,
        },
    )
    assert saved.status_code == 200
    out = saved.json()
    assert out["configured"] is True
    assert out["enabled"] is True
    assert out["previous_mode"] == "count"
    assert out["previous_count"] == 7
    assert out["quality_preset"] == "720p"
    assert out["include_completed_streams"] is True

    off = client.put(
        "/api/channels/autodownload",
        json={
            "url": LTT,
            "enabled": False,
            "previous_mode": "count",
            "previous_count": 7,
            "quality_preset": "720p",
            "include_completed_streams": True,
        },
    )
    assert off.status_code == 200
    assert off.json()["enabled"] is False
    assert off.json()["previous_count"] == 7

    # A count or quality outside what Horde offers is brought back inside it.
    for sent, kept in ((9999, 500), (0, 1)):
        odd = client.put(
            "/api/channels/autodownload",
            json={
                "url": LTT,
                "previous_mode": "count",
                "previous_count": sent,
                "quality_preset": "nope",
            },
        ).json()
        assert (odd["previous_count"], odd["quality_preset"]) == (kept, "1080p")


def test_autodownload_api_rejects_non_youtube(client):
    bad = client.get(
        "/api/channels/autodownload",
        params={"url": "https://vimeo.com/channels/staffpicks"},
    )
    assert bad.status_code == 400


@pytest.mark.parametrize("path", ["shorts/talkshort01", "watch?v=talkshort01"])
def test_create_download_accepts_a_short(client, monkeypatch, init_db, path):
    """Someone who asks for one video gets it, whatever its length."""
    from sqlmodel import Session

    from app.services import job_metadata

    monkeypatch.setattr(
        job_metadata,
        "extract_preview",
        lambda url, *, priority=2: {
            "id": "talkshort01",
            "title": "Quick tip #shorts",
            "duration": 22,
            "url": url,
            "published_at": "2024-01-01T00:00:00+00:00",
            "is_playlist": False,
        },
    )
    resp = client.post(
        "/api/downloads", json={"url": f"https://www.youtube.com/{path}"}
    )
    assert resp.status_code == 200
    job_id = resp.json()["id"]
    job_metadata._fill_job(job_id)
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, job_id)
        assert job is not None
        assert (job.status, job.title) == (JobStatus.queued, "Quick tip #shorts")


def test_bulk_download_accepts_shorts(client):
    resp = client.post(
        "/api/downloads/bulk",
        json={
            "urls": [
                "https://www.youtube.com/shorts/talkshort01",
                "https://www.youtube.com/watch?v=longvideo01",
            ]
        },
    )
    assert resp.status_code == 200
    assert resp.json()["skips"] == []
    assert len(resp.json()["jobs"]) == 2


# --- New uploads are found and queued -------------------------------------------


@pytest.fixture
def uploads(monkeypatch):
    """The ids of the channel's uploads as YouTube lists them, newest first.

    Saving the settings applies them at once (not in a thread), and nothing is
    really downloaded.
    """
    ids: list[str] = []

    def fake_feed(channel_url, offset=0, limit=30, *, tab="videos"):
        entries = [
            {
                "id": yt_id,
                "url": f"https://www.youtube.com/watch?v={yt_id}",
                "title": f"Talk {yt_id}",
                "duration": 600,
                "live_status": "not_live",
            }
            for yt_id in ids
        ]
        return {
            "channel": "Linus Tech Tips",
            "channel_url": channel_url,
            "entries": entries[offset : offset + limit],
            "has_more": False,
            "playlist_count": None,
        }

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", fake_feed)
    monkeypatch.setattr(ad, "schedule_apply_saved_policy", ad.apply_saved_policy)
    monkeypatch.setattr(
        "app.services.downloads.jobs.enqueue_download", lambda job_id: None
    )
    return ids


def _turn_on(client, **fields) -> None:
    resp = client.put(
        "/api/channels/autodownload",
        json={"url": LTT, "channel": "Linus Tech Tips", "enabled": True, **fields},
    )
    assert resp.status_code == 200, resp.text


def _queued(client) -> list[tuple[str, str]]:
    """The download jobs: (video id, quality), oldest first."""
    jobs = sorted(client.get("/api/downloads").json(), key=lambda j: j["id"])
    return [(j["url"][-11:], j["quality_preset"]) for j in jobs]


def test_a_new_upload_is_queued_by_the_next_poll(client, session, uploads):
    uploads[:] = ["oldupload01", "oldupload02"]
    _turn_on(client, previous_mode="none", quality_preset="720p")
    # Turning it on fetches nothing that was there already.
    assert _queued(client) == []

    uploads.insert(0, "newupload01")
    ad.poll_enabled_channels()

    assert _queued(client) == [("newupload01", "720p")]
    job = session.exec(select(DownloadJob)).one()
    assert job.origin == "channel_autodownload"
    assert (job.title, job.channel) == ("Talk newupload01", "Linus Tech Tips")
    # It is on the channel's video list too, first.
    page = catalog_feed_page(session, LTT)
    assert [e["id"] for e in page["entries"]][0] == "newupload01"

    # The same upload is not queued twice.
    ad.poll_enabled_channels()
    assert _queued(client) == [("newupload01", "720p")]


def test_turning_it_on_queues_the_latest_videos_asked_for(client, uploads):
    uploads[:] = ["upload00001", "upload00002", "upload00003"]

    _turn_on(client, previous_mode="count", previous_count=2)

    assert sorted(_queued(client)) == [
        ("upload00001", "1080p"),
        ("upload00002", "1080p"),
    ]


def test_a_channel_turned_off_is_not_polled(client, session, uploads):
    uploads[:] = ["oldupload01"]
    _turn_on(client, previous_mode="none")
    client.put("/api/channels/autodownload", json={"url": LTT, "enabled": False})

    uploads.insert(0, "newupload01")
    ad.poll_enabled_channels()

    assert _queued(client) == []
    # YouTube was not asked about it at all: its video list is as it was.
    page = catalog_feed_page(session, LTT)
    assert [e["id"] for e in page["entries"]] == ["oldupload01"]


def test_one_channel_that_cannot_be_read_does_not_stop_the_poll(
    client, uploads, monkeypatch
):
    uploads[:] = ["oldupload01"]
    # Saved first, so it is the first one the poll asks about.
    client.put(
        "/api/channels/autodownload",
        json={
            "url": "https://www.youtube.com/@broken",
            "enabled": True,
            "previous_mode": "none",
        },
    )
    _turn_on(client, previous_mode="none")
    working = ytdlp_extract.fetch_channel_feed
    asked: list[str] = []

    def flaky(channel_url, *args, **kwargs):
        asked.append(channel_url)
        if "broken" in channel_url:
            raise RuntimeError("Sign in to confirm you're not a bot")
        return working(channel_url, *args, **kwargs)

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", flaky)
    uploads.insert(0, "newupload01")
    ad.poll_enabled_channels()

    # The broken channel came first, so the working one was polled after it.
    assert "broken" in asked[0]
    assert [yt_id for yt_id, _ in _queued(client)] == ["newupload01"]


# --- A deleted video is not downloaded again ---------------------------------

GONE = "deletedvid1"
NEW = "newvideo002"


def _gone_setup(session, add_video):
    catalog = _catalog(session)
    gone = _cvid(session, catalog.id, yt_id=GONE, position=1)
    new = _cvid(session, catalog.id, yt_id=NEW, position=0)
    policy = _policy(session, previous_mode="all")
    video = add_video(write_file=True, yt_id=GONE)
    return catalog, gone, new, policy, video


def _eligible_ids(session, policy, rows):
    return [r.yt_id for r in ad._eligible_rows(session, policy, rows, queued_ids=set())]


def _deleted_skips(session):
    return [
        s.yt_id
        for s in session.exec(select(ChannelCatalogSkip)).all()
        if s.reason == "deleted"
    ]


@pytest.mark.parametrize("trash_days", [7, 0])
def test_autodownload_does_not_refetch_a_video_the_user_deleted(
    client, session, add_video, monkeypatch, trash_days
):
    monkeypatch.setattr(config, "TRASH_DAYS", trash_days)
    catalog, gone, new, policy, video = _gone_setup(session, add_video)
    assert _eligible_ids(session, policy, [gone, new]) == [NEW]  # in the library

    assert client.delete(f"/api/videos/{video.id}?delete_file=true").status_code == 204
    if trash_days:
        assert (
            client.post("/api/trash/empty").json()["deleted"] == 1
        )  # and gone for good

    session.expire_all()
    assert _eligible_ids(session, policy, [gone, new]) == [NEW]
    assert ad.enqueue_catalog_row(session, gone, policy) is None
    # Still in the channel feed, as a video that is not downloaded.
    page = catalog_feed_page(session, LTT)
    assert {e["id"] for e in page["entries"]} == {GONE, NEW}
    assert GONE not in channel_catalog.skipped_yt_ids(session, catalog.id)


def test_restoring_a_video_forgets_that_it_was_deleted(
    client, session, add_video, monkeypatch
):
    monkeypatch.setattr(config, "TRASH_DAYS", 7)
    _, _, _, _, video = _gone_setup(session, add_video)
    entry_id = client.delete(f"/api/videos/{video.id}?delete_file=true").headers[
        "x-horde-trash-entry"
    ]
    session.expire_all()
    assert _deleted_skips(session) == [GONE]

    assert client.post(f"/api/trash/{entry_id}/restore").status_code == 200

    session.expire_all()
    assert _deleted_skips(session) == []


def test_a_manual_download_of_a_deleted_video_removes_the_skip(
    client, session, add_video, monkeypatch
):
    from app.services import job_metadata
    from app.services.downloads import jobs

    monkeypatch.setattr(config, "TRASH_DAYS", 7)
    monkeypatch.setattr(jobs, "enqueue_download", lambda job_id: None)
    monkeypatch.setattr(job_metadata, "request_job_metadata", lambda job_id: None)
    _, _, _, _, video = _gone_setup(session, add_video)
    client.delete(f"/api/videos/{video.id}?delete_file=true")
    client.post("/api/trash/empty")
    session.expire_all()
    assert _deleted_skips(session) == [GONE]

    resp = client.post(
        "/api/downloads", json={"url": f"https://www.youtube.com/watch?v={GONE}"}
    )

    assert resp.status_code == 200
    session.expire_all()
    assert _deleted_skips(session) == []


def test_a_bulk_download_of_a_deleted_video_removes_the_skip(
    client, session, add_video, monkeypatch
):
    from app.services import job_metadata
    from app.services.downloads import jobs

    monkeypatch.setattr(config, "TRASH_DAYS", 7)
    monkeypatch.setattr(jobs, "enqueue_download", lambda job_id: None)
    monkeypatch.setattr(job_metadata, "request_job_metadata", lambda job_id: None)
    _, _, _, _, video = _gone_setup(session, add_video)
    client.delete(f"/api/videos/{video.id}?delete_file=true")
    client.post("/api/trash/empty")
    session.expire_all()
    assert _deleted_skips(session) == [GONE]

    resp = client.post(
        "/api/downloads/bulk",
        json={"urls": [f"https://www.youtube.com/watch?v={GONE}"]},
    )

    assert resp.status_code == 200
    session.expire_all()
    assert _deleted_skips(session) == []


def test_a_deleted_skip_does_not_hide_a_members_only_one(session):
    catalog = _catalog(session)
    channel_catalog.skips.record_catalog_skip(
        session, catalog.id, GONE, reason="deleted", commit=True
    )
    channel_catalog.skips.record_catalog_skip(
        session, catalog.id, GONE, reason="members_only", commit=True
    )
    # The members-only finding wins: the video must leave the feed.
    assert channel_catalog.skipped_yt_ids(session, catalog.id) == {GONE}


def test_the_autodownload_module_imports_on_its_own():
    # It and channel_catalog.index import each other. A fresh interpreter sees
    # a cycle that a full run hides (an earlier test has imported app.main).
    backend = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-c", "import app.services.channel_autodownload"],
        cwd=backend,
        env={**os.environ, "PYTHONPATH": str(backend)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
