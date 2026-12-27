"""Playlist import enqueues ordinary jobs and attaches them in playlist order."""

from __future__ import annotations

import threading
import time

import pytest
from sqlmodel import Session, select
from ytdlp_fakes import FakeYtdlp, make_info, run_job_inline, stub_media_probes

from app.models import DownloadJob, JobStatus, Playlist, PlaylistItem
from app.services.downloads import dbwrite, jobs, playlist_attach
from app.services.downloads.playlist_import import run_playlist_entries
from app.services.downloads.queue import DownloadQueue, download_queue


def _url(n: int) -> str:
    return f"https://www.youtube.com/watch?v=pppppppp{n:03d}"


@pytest.fixture
def queued_only(monkeypatch):
    """Jobs are created but not run: the import itself must not block."""
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    monkeypatch.setattr(
        "app.services.job_metadata.request_job_metadata", lambda *_a: None
    )


@pytest.fixture
def playlist(init_db):
    with Session(init_db["engine"]) as s:
        pl = Playlist(name="Mix")
        s.add(pl)
        s.commit()
        return pl.id


def _order(init_db, playlist_id) -> list[int]:
    with Session(init_db["engine"]) as s:
        rows = s.exec(
            select(PlaylistItem)
            .where(PlaylistItem.playlist_id == playlist_id)
            .order_by(PlaylistItem.position)
        ).all()
        return [r.video_id for r in rows]


def _finish(init_db, job_id: int, video_id: int) -> None:
    dbwrite.update_job(
        job_id, status=JobStatus.completed, video_id=video_id, progress=100.0
    )
    playlist_attach.attach_download_to_playlist(job_id, video_id)


def test_import_returns_immediately_and_tags_jobs_with_playlist(
    init_db, playlist, add_video, queued_only
):
    lib = add_video(yt_id="pppppppp001", title="Already here")
    started = time.monotonic()
    run_playlist_entries(playlist, [_url(1), _url(2), _url(3)], "720p")
    assert time.monotonic() - started < 5  # the old code polled forever

    with Session(init_db["engine"]) as s:
        jobs = s.exec(select(DownloadJob).order_by(DownloadJob.id)).all()
    assert [j.url for j in jobs] == [_url(2), _url(3)]
    assert all(j.playlist_id == playlist and j.quality_preset == "720p" for j in jobs)
    assert _order(init_db, playlist) == [lib.id]


def test_jobs_record_whether_a_person_or_a_subscription_queued_them(
    init_db, playlist, queued_only, monkeypatch
):
    run_playlist_entries(playlist, [_url(1)], "best")
    run_playlist_entries(playlist, [_url(2)], "best", origin="playlist_sync")

    with Session(init_db["engine"]) as s:
        origins = {j.url: j.origin for j in s.exec(select(DownloadJob)).all()}
    assert origins == {_url(1): "manual", _url(2): "playlist_sync"}

    # A subscribed playlist's sync is the second kind.
    from app.services import playlist_sync

    seen: list[str] = []
    monkeypatch.setattr(
        "app.services.downloads.playlist_import.run_playlist_entries",
        lambda *_a, **kw: seen.append(kw["origin"]),
    )
    monkeypatch.setattr(
        playlist_sync,
        "extract_playlist_entries",
        lambda _source: {"entries": [{"url": _url(3)}]},
    )
    with Session(init_db["engine"]) as s:
        pl = s.get(Playlist, playlist)
        pl.subscribed = True
        pl.source_url = "https://www.youtube.com/playlist?list=PLx"
        s.add(pl)
        s.commit()
    playlist_sync.sync_subscribed_playlist(playlist)
    assert seen == ["playlist_sync"]


def test_importing_a_playlist_lifts_the_deleted_skip_of_its_videos(
    init_db, playlist, queued_only
):
    from app.models import ChannelCatalog, ChannelCatalogSkip
    from app.services.channel_catalog import skips

    with Session(init_db["engine"]) as s:
        catalog = ChannelCatalog(channel_url="https://www.youtube.com/@x")
        s.add(catalog)
        s.commit()
        skips.record_catalog_skip(
            s, catalog.id, "pppppppp001", reason="deleted", commit=True
        )

    run_playlist_entries(playlist, [_url(1)], "best")

    with Session(init_db["engine"]) as s:
        assert s.exec(select(ChannelCatalogSkip)).all() == []


def test_jobs_honour_a_paused_queue(init_db, playlist, queued_only):
    download_queue._global_paused = True
    try:
        run_playlist_entries(playlist, [_url(1)], "best")
    finally:
        download_queue._global_paused = False
    with Session(init_db["engine"]) as s:
        assert s.exec(select(DownloadJob)).one().paused is True


def test_out_of_order_completion_keeps_playlist_order(
    init_db, playlist, add_video, queued_only
):
    # Remote order: lib0, job1, lib2, job3, job4
    lib0 = add_video(yt_id="pppppppp000", title="L0")
    lib2 = add_video(yt_id="pppppppp002", title="L2")
    run_playlist_entries(
        playlist, [_url(0), _url(1), _url(2), _url(3), _url(4)], "best"
    )
    with Session(init_db["engine"]) as s:
        j1, j3, j4 = (
            j.id for j in s.exec(select(DownloadJob).order_by(DownloadJob.id)).all()
        )
    v1 = add_video(yt_id="pppppppp001", title="V1", file_path="a/v1.mp4")
    v3 = add_video(yt_id="pppppppp003", title="V3", file_path="a/v3.mp4")
    v4 = add_video(yt_id="pppppppp004", title="V4", file_path="a/v4.mp4")

    # They finish in the opposite order.
    _finish(init_db, j4, v4.id)
    _finish(init_db, j3, v3.id)
    _finish(init_db, j1, v1.id)

    assert _order(init_db, playlist) == [lib0.id, v1.id, lib2.id, v3.id, v4.id]


def test_failed_entry_does_not_block_later_ones(
    init_db, playlist, add_video, queued_only
):
    run_playlist_entries(playlist, [_url(1), _url(2)], "best")
    with Session(init_db["engine"]) as s:
        j1, j2 = (
            j.id for j in s.exec(select(DownloadJob).order_by(DownloadJob.id)).all()
        )
    dbwrite.update_job(j1, status=JobStatus.error)
    v2 = add_video(yt_id="pppppppp002", title="V2", file_path="a/v2.mp4")
    _finish(init_db, j2, v2.id)
    assert _order(init_db, playlist) == [v2.id]


def test_active_job_for_the_same_video_is_reused(init_db, playlist, queued_only):
    with Session(init_db["engine"]) as s:
        s.add(DownloadJob(url=_url(1), status=JobStatus.queued))
        s.commit()
    run_playlist_entries(playlist, [_url(1)], "best")
    with Session(init_db["engine"]) as s:
        job = s.exec(select(DownloadJob)).one()
    assert job.playlist_id == playlist


def test_items_not_on_the_remote_list_stay_after_it(
    init_db, playlist, add_video, queued_only
):
    mine = add_video(title="Mine")
    lib = add_video(yt_id="pppppppp001", title="Remote")
    with Session(init_db["engine"]) as s:
        s.add(PlaylistItem(playlist_id=playlist, video_id=mine.id, position=0))
        s.commit()
    run_playlist_entries(playlist, [_url(1), _url(2)], "best")
    assert _order(init_db, playlist) == [lib.id, mine.id]


def test_download_completion_attaches_to_playlist_end_to_end(
    init_db, playlist, monkeypatch
):
    """Persisted playlist_id is all a restarted server needs to attach on completion."""
    monkeypatch.setattr(DownloadQueue, "_dispatch", lambda self: None)
    monkeypatch.setattr(
        "app.services.job_metadata.request_job_metadata", lambda *_a: None
    )
    fake = FakeYtdlp()
    fake.install(monkeypatch)
    stub_media_probes(monkeypatch)
    fake.add(_url(7), make_info("pppppppp007", "Seven"))
    run_playlist_entries(playlist, [_url(7)], "best")
    with Session(init_db["engine"]) as s:
        job_id = s.exec(select(DownloadJob)).one().id

    run_job_inline(job_id)

    with Session(init_db["engine"]) as s:
        video_id = s.get(DownloadJob, job_id).video_id
    assert video_id is not None
    assert _order(init_db, playlist) == [video_id]


def test_attach_survives_unique_violation_race(
    init_db, playlist, add_video, queued_only, monkeypatch
):
    """Another writer adds the same (playlist, video) between check and commit."""
    video = add_video(yt_id="pppppppp001", title="V1", file_path="a/v1.mp4")
    run_playlist_entries(playlist, [_url(1)], "best")
    with Session(init_db["engine"]) as s:
        job_id = s.exec(select(DownloadJob)).one().id
    dbwrite.update_job(job_id, status=JobStatus.completed, video_id=video.id)

    real_slot = playlist_attach.attach_slot

    def racing_slot(session, playlist_id, jid):
        with Session(init_db["engine"]) as other:
            other.add(
                PlaylistItem(playlist_id=playlist_id, video_id=video.id, position=0)
            )
            other.commit()
        return real_slot(session, playlist_id, jid)

    monkeypatch.setattr(playlist_attach, "attach_slot", racing_slot)
    playlist_attach.attach_download_to_playlist(job_id, video.id)  # must not raise
    assert _order(init_db, playlist) == [video.id]


def test_import_into_a_deleted_playlist_is_a_noop(init_db, queued_only):
    run_playlist_entries(9999, [_url(1)], "best")
    with Session(init_db["engine"]) as s:
        assert s.exec(select(DownloadJob)).all() == []


def test_playlist_deleted_mid_import_does_not_crash(
    init_db, playlist, queued_only, monkeypatch
):
    real = jobs.library_video_for_url

    def delete_playlist_then_lookup(session, url):
        with Session(init_db["engine"]) as other:
            pl = other.get(Playlist, playlist)
            if pl is not None:
                other.delete(pl)
                other.commit()
        return real(session, url)

    monkeypatch.setattr(jobs, "library_video_for_url", delete_playlist_then_lookup)
    run_playlist_entries(playlist, [_url(1), _url(2)], "best")
    with Session(init_db["engine"]) as s:
        assert s.exec(select(DownloadJob)).all() == []


def test_replace_target_deleted_during_download_imports_as_new(
    init_db, add_video, monkeypatch
):
    from app.models import Video

    fake = FakeYtdlp()
    fake.install(monkeypatch)
    stub_media_probes(monkeypatch)
    url = _url(5)
    fake.add(url, make_info("pppppppp005", "Five"))
    old = add_video(yt_id="pppppppp005", title="Five", file_path="Old/five.mp4")
    with Session(init_db["engine"]) as s:
        job = DownloadJob(
            url=url,
            quality_preset="best",
            status=JobStatus.queued,
            replace_video_id=old.id,
        )
        s.add(job)
        s.commit()
        job_id = job.id
        s.delete(s.get(Video, old.id))  # FK sets job.replace_video_id NULL
        s.commit()
    run_job_inline(job_id)
    with Session(init_db["engine"]) as s:
        assert s.get(DownloadJob, job_id).status == JobStatus.completed
        assert s.get(DownloadJob, job_id).video_id is not None


def test_concurrent_completions_get_distinct_ordered_positions(
    init_db, playlist, add_video, queued_only
):
    run_playlist_entries(playlist, [_url(i) for i in range(1, 7)], "best")
    with Session(init_db["engine"]) as s:
        job_ids = [
            j.id for j in s.exec(select(DownloadJob).order_by(DownloadJob.id)).all()
        ]
    videos = [
        add_video(yt_id=f"pppppppp{i:03d}", title=f"V{i}", file_path=f"a/v{i}.mp4")
        for i in range(1, 7)
    ]
    for jid, v in zip(job_ids, videos, strict=True):
        dbwrite.update_job(jid, status=JobStatus.completed, video_id=v.id)

    barrier = threading.Barrier(len(job_ids))

    def finish(jid, vid):
        barrier.wait()
        playlist_attach.attach_download_to_playlist(jid, vid)

    threads = [
        threading.Thread(target=finish, args=(j, v.id))
        for j, v in zip(job_ids, videos, strict=True)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with Session(init_db["engine"]) as s:
        positions = [
            r.position
            for r in s.exec(
                select(PlaylistItem).where(PlaylistItem.playlist_id == playlist)
            ).all()
        ]
    assert len(positions) == 6 and len(set(positions)) == 6


def test_attach_failure_never_changes_job_status(
    init_db, playlist, add_video, queued_only, monkeypatch
):
    video = add_video(yt_id="pppppppp001", title="V1", file_path="a/v1.mp4")
    run_playlist_entries(playlist, [_url(1)], "best")
    with Session(init_db["engine"]) as s:
        job_id = s.exec(select(DownloadJob)).one().id
    dbwrite.update_job(job_id, status=JobStatus.completed, video_id=video.id)

    def boom(*_a, **_k):
        raise RuntimeError("database exploded")

    monkeypatch.setattr(playlist_attach, "attach_slot", boom)
    playlist_attach.attach_download_to_playlist(job_id, video.id)  # must not raise
    with Session(init_db["engine"]) as s:
        assert s.get(DownloadJob, job_id).status == JobStatus.completed


def _flat(n: int, title: str = "Video") -> dict:
    return {
        "_type": "url",
        "id": f"pppppppp{n:03d}",
        "url": _url(n),
        "title": f"{title} {n}",
        "duration": 600,
        "view_count": 1000 + n,
        "timestamp": 1_700_000_000,
    }


def _channel(*tabs: tuple[str, list[dict]]) -> dict:
    """A bare channel link as yt-dlp lists it: one nested playlist per tab."""
    return {
        "_type": "playlist",
        "id": "@Chan",
        "title": "Chan",
        "uploader": "Chan",
        "webpage_url": "https://www.youtube.com/@Chan",
        "entries": [
            {
                "_type": "playlist",
                "id": "UCchan",
                "title": f"Chan - {tab}",
                "webpage_url": f"https://www.youtube.com/@Chan/{tab}",
                "entries": entries,
            }
            for tab, entries in tabs
        ],
    }


CHANNEL = "https://www.youtube.com/@Chan"


@pytest.fixture
def channel(monkeypatch):
    fake = FakeYtdlp()
    fake.install(monkeypatch)
    stub_media_probes(monkeypatch)
    short = {**_flat(9), "url": "https://www.youtube.com/shorts/pppppppp009"}
    fake.add(
        CHANNEL,
        _channel(
            ("videos", [_flat(1), _flat(2)]),
            ("streams", [_flat(3)]),
            ("shorts", [short]),
        ),
    )
    return fake


def test_a_channel_link_lists_the_videos_of_every_tab(channel, monkeypatch):
    # #277: the tabs themselves were listed as if they were videos.
    from app.services import ytdlp_extract

    videos = [_url(1), _url(2), _url(3)]
    listed = ytdlp_extract.extract_playlist_entries(CHANNEL)
    assert listed["title"] == "Chan"
    assert [e["url"] for e in listed["entries"]] == videos


def test_the_first_look_at_a_channel_does_not_read_its_videos(monkeypatch):
    from app.services import ytdlp_extract

    asked: list[dict] = []

    def extract(_url, opts, **_kw):
        asked.append(opts)
        return {"_type": "playlist", "title": "Chan", "entries": []}

    monkeypatch.setattr(ytdlp_extract, "extract_info_gated", extract)
    preview = ytdlp_extract.extract_preview(CHANNEL)
    assert preview["is_playlist"] is True
    assert preview["entry_count"] is None  # not known yet, rather than 0
    assert asked[0]["playlist_items"] == "0"
    # Other sites' links say what they are only once they are read.
    ytdlp_extract.extract_preview("https://vimeo.com/123")
    assert "playlist_items" not in asked[1]


def test_a_list_of_playlists_has_no_videos_to_import(client, channel):
    # /@Chan/playlists: each entry is a playlist, which cannot be one job either.
    url = f"{CHANNEL}/playlists"
    entry = {
        "_type": "url",
        "id": "PLone",
        "url": "https://www.youtube.com/playlist?list=PLone",
        "title": "One",
    }
    channel.add(url, {"_type": "playlist", "title": "Lists", "entries": [entry]})
    resp = client.post("/api/playlists/import", json={"url": url})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "No videos found in playlist"


def test_a_selected_channel_tab_is_skipped(init_db, playlist, queued_only):
    run_playlist_entries(playlist, [f"{CHANNEL}/videos", _url(1)], "best")
    with Session(init_db["engine"]) as s:
        assert [j.url for j in s.exec(select(DownloadJob)).all()] == [_url(1)]


@pytest.fixture
def import_inline(monkeypatch):
    """The import thread's work runs before the request returns."""
    from app.services.downloads import playlist_import

    monkeypatch.setattr(
        playlist_import, "start_playlist_import", playlist_import.run_playlist_import
    )


def test_importing_a_channel_gives_every_video_its_own_job(
    client, init_db, channel, queued_only, import_inline
):
    """The report in #277: one gated video stopped the channel, and so did a cancel."""
    created = client.post("/api/playlists/import", json={"url": CHANNEL})
    assert created.status_code == 200
    with Session(init_db["engine"]) as s:
        rows = s.exec(select(DownloadJob).order_by(DownloadJob.id)).all()
        assert [j.url for j in rows] == [_url(1), _url(2), _url(3)]
        gated, cancelled, fine = (j.id for j in rows)

    channel.fetch_error = RuntimeError("Sign in to confirm your age")
    run_job_inline(gated)
    channel.fetch_error = None
    assert client.post(f"/api/downloads/{cancelled}/cancel").status_code == 200
    channel.add(_url(3), make_info("pppppppp003", "Three"))
    run_job_inline(fine)

    with Session(init_db["engine"]) as s:
        assert [s.get(DownloadJob, j).status for j in (gated, cancelled, fine)] == [
            JobStatus.error,
            JobStatus.cancelled,
            JobStatus.completed,
        ]
        video_id = s.get(DownloadJob, fine).video_id
    assert _order(init_db, created.json()["id"]) == [video_id]


def _titles(init_db) -> dict[str, str | None]:
    with Session(init_db["engine"]) as s:
        return {j.url: j.title for j in s.exec(select(DownloadJob)).all()}


def test_queued_videos_have_the_titles_of_the_list(
    client, init_db, channel, queued_only, import_inline
):
    # Looked up one by one, thousands of rows stay nameless for an hour.
    listed = client.get("/api/playlists/preview", params={"url": CHANNEL}).json()
    assert listed["reading"] is False
    urls = [e["url"] for e in listed["entries"]]

    client.post("/api/downloads/bulk", json={"urls": urls[:1]})
    client.post("/api/playlists/import", json={"url": CHANNEL, "entries": urls[1:2]})
    client.post("/api/playlists/import", json={"url": CHANNEL, "subscribe": True})
    assert _titles(init_db) == {_url(n): f"Video {n}" for n in (1, 2, 3)}
    # What else the list says needs no lookup either.
    for job in client.get("/api/downloads").json():
        assert job["channel"] == "Chan"
        assert job["view_count"] in (1001, 1002, 1003)
        assert job["duration_sec"] == 600
        assert job["posted_at"].startswith("2023-11")


def test_a_subscription_sync_queues_videos_with_their_titles(
    init_db, playlist, channel, queued_only
):
    from app.services import playlist_sync

    with Session(init_db["engine"]) as s:
        pl = s.get(Playlist, playlist)
        pl.subscribed = True
        pl.source_url = CHANNEL
        s.add(pl)
        s.commit()
    playlist_sync.sync_subscribed_playlist(playlist)
    assert _titles(init_db)[_url(3)] == "Video 3"


def test_a_long_list_is_read_once_in_the_background(client, app, monkeypatch):
    from app.services import ytdlp_extract

    reads: list[str] = []
    ready = threading.Event()

    def slow(url, **_kw):
        reads.append(url)
        assert ready.wait(30)
        return {"title": "Chan", "entries": [{"url": _url(1), "title": "One"}]}

    monkeypatch.setattr(ytdlp_extract, "extract_playlist_entries", slow)
    monkeypatch.setattr("app.api.playlists.LISTING_WAIT_SEC", 0.05)

    def preview():
        return client.get("/api/playlists/preview", params={"url": CHANNEL})

    for _ in range(2):  # asked again while it is being read
        waiting = preview()
        assert waiting.status_code == 200
        assert waiting.json()["reading"] is True
    ready.set()
    monkeypatch.setattr("app.api.playlists.LISTING_WAIT_SEC", 30)
    assert [e["title"] for e in preview().json()["entries"]] == ["One"]
    assert preview().json()["reading"] is False
    assert reads == [CHANNEL]


@pytest.fixture
def listings(monkeypatch):
    """PlaylistListings over answers a test hands out, with its clock."""
    from app.services import playlist_listings, ytdlp_extract

    class Clock:
        now = 1000.0
        answers: list = []

        def read(self, url, **kw):
            answer = self.answers.pop(0)
            if callable(answer):
                answer = answer(**kw)
            if isinstance(answer, Exception):
                raise answer
            return {"title": answer, "entries": []}

    clock = Clock()
    clock.answers = []
    monkeypatch.setattr(ytdlp_extract, "extract_playlist_entries", clock.read)
    monkeypatch.setattr(playlist_listings.time, "monotonic", lambda: clock.now)
    return playlist_listings.PlaylistListings(), clock


def _join_listings() -> None:
    for thread in threading.enumerate():
        if thread.name == "playlist-listing":
            thread.join(30)


def test_a_link_pasted_again_later_is_read_again(listings):
    lists, clock = listings
    clock.answers = ["old", "new"]
    assert lists.read(CHANNEL, 5, refresh=True)["title"] == "old"
    clock.now += 30  # a moment later the list is as good as new
    assert lists.read(CHANNEL, 5, refresh=True)["title"] == "old"
    clock.now += 60
    assert lists.read(CHANNEL, 5)["title"] == "old"  # the import: what was shown
    assert lists.read(CHANNEL, 5, refresh=True)["title"] == "new"


def test_an_error_nobody_saw_is_not_shown_for_the_next_paste(listings):
    lists, clock = listings
    gone = threading.Event()

    def fail_later(**_kw):
        gone.wait(30)
        return RuntimeError("no such channel")

    clock.answers = [fail_later, "fine", RuntimeError("again")]
    assert lists.read(CHANNEL, 0) is None
    gone.set()  # the page was closed before the answer
    _join_listings()
    assert lists.read(CHANNEL, 5, refresh=True)["title"] == "fine"
    with pytest.raises(RuntimeError, match="again"):
        lists.read(f"{CHANNEL}2", 5)


def test_a_read_nobody_waits_for_any_more_ends(listings):
    lists, clock = listings
    seen: list[bool] = []
    asked = threading.Event()

    def long_read(wanted):
        asked.wait(30)
        seen.append(wanted())
        clock.now += 300  # the page was closed
        seen.append(wanted())
        return "never used"

    clock.answers = [long_read]
    assert lists.read(CHANNEL, 0) is None
    asked.set()
    _join_listings()
    assert seen == [True, False]


def test_the_listing_of_a_channel_can_be_ended_between_pages(monkeypatch):
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled

    from app.services import ytdlp_extract

    pages: list[int] = []

    class Pager:
        def __init__(self, opts):
            self.logger = opts["logger"]

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def extract_info(self, _url, download):
            for page in range(5):
                self.logger.debug(f"page {page}: Downloading API JSON")
                pages.append(page)
            return {"entries": []}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Pager)
    with pytest.raises(DownloadCancelled):
        ytdlp_extract.extract_playlist_entries(CHANNEL, wanted=lambda: len(pages) < 2)
    assert pages == [0, 1]


def test_cancelling_during_a_subscriptions_listing_keeps_it_out(
    client, init_db, playlist, queued_only, monkeypatch
):
    from app.services import playlist_sync

    def listed(_source):
        assert client.post("/api/downloads/cancel-waiting").status_code == 200
        return {"entries": [{"url": _url(n), "title": "x"} for n in (1, 2)]}

    monkeypatch.setattr(playlist_sync, "extract_playlist_entries", listed)
    with Session(init_db["engine"]) as s:
        pl = s.get(Playlist, playlist)
        pl.subscribed, pl.source_url = True, CHANNEL
        s.add(pl)
        s.commit()
    playlist_sync.sync_subscribed_playlist(playlist)
    assert _titles(init_db) == {}


def test_cancelling_ends_a_bulk_request_that_is_filling_the_queue(
    client, init_db, queued_only, monkeypatch
):
    real = jobs.library_video_for_url

    def cancel_at_the_third(session, url):
        if url == _url(3):
            jobs.job_mutate_lock.release()
            try:
                client.post("/api/downloads/cancel-waiting")
            finally:
                jobs.job_mutate_lock.acquire()
        return real(session, url)

    monkeypatch.setattr(jobs, "library_video_for_url", cancel_at_the_third)
    answer = client.post(
        "/api/downloads/bulk", json={"urls": [_url(n) for n in range(1, 6)]}
    )
    assert answer.status_code == 200
    assert answer.json()["cancelled"] is True
    assert [j["url"] for j in answer.json()["jobs"]] == [_url(3)]
    assert list(_titles(init_db)) == [_url(3)]


def test_cancelling_the_queue_stops_an_import_that_is_filling_it(
    client, init_db, playlist, queued_only, monkeypatch
):
    real = jobs.library_video_for_url

    def cancel_at_the_third(session, url):
        if url == _url(3):
            jobs.job_mutate_lock.release()
            try:
                assert client.post("/api/downloads/cancel-waiting").json() == {
                    "cancelled": 2
                }
            finally:
                jobs.job_mutate_lock.acquire()
        return real(session, url)

    monkeypatch.setattr(jobs, "library_video_for_url", cancel_at_the_third)
    run_playlist_entries(playlist, [_url(n) for n in range(1, 6)], "best")
    # The third was past the check when the queue was cancelled; no more follow.
    assert list(_titles(init_db)) == [_url(3)]
    # The next import is a new one.
    monkeypatch.setattr(jobs, "library_video_for_url", real)
    run_playlist_entries(playlist, [_url(8)], "best")
    assert _url(8) in _titles(init_db)


def test_queueing_a_link_does_not_read_every_waiting_job(init_db, monkeypatch):
    """Each link of a large batch is checked against the queue the batch fills."""
    with Session(init_db["engine"]) as s:
        s.add_all(DownloadJob(url=_url(n), status=JobStatus.queued) for n in range(200))
        s.commit()
        parsed: list[str] = []
        real = jobs.youtube_video_id
        monkeypatch.setattr(
            jobs, "youtube_video_id", lambda url: parsed.append(url) or real(url)
        )
        found = jobs.find_active_job_for_identity(s, "https://youtu.be/pppppppp150")
        assert found is not None and found.url == _url(150)
        assert len(parsed) < 5
        assert jobs.find_active_job_for_identity(s, _url(900)) is None
