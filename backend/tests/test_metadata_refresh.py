"""Refreshing details from the source: one video, many at once, and what is kept."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from app.services import metadata_sync
from app.services.subtitle_retry import SubtitleFetchOutcome

BULK = "/api/videos/refresh-metadata"


def _url(n: int) -> str:
    return f"https://www.youtube.com/watch?v=refreshme{n:02d}"


@pytest.fixture(autouse=True)
def source(monkeypatch) -> dict[str, Any]:
    """What each video's page says now, by URL (stands in for yt-dlp).

    A value is the page's details, an exception the read fails with, or a
    function returning either (to hold a read open).
    """
    pages: dict[str, Any] = {}

    def extract(url: str) -> dict[str, Any]:
        page = pages[url]
        if callable(page):
            page = page()
        if isinstance(page, Exception):
            raise page
        return page

    monkeypatch.setattr(metadata_sync, "_extract_metadata", extract)
    # A refresh of everything also asks YouTube for captions.
    monkeypatch.setattr(
        "app.services.downloads.subtitles.download_subtitles",
        lambda _media, _url: SubtitleFetchOutcome(),
    )
    # The bulk job's progress is process-wide: start each test with none.
    monkeypatch.setattr(
        metadata_sync,
        "_job_state",
        {
            "running": False,
            "total": 0,
            "done": 0,
            "failed": 0,
            "skipped": 0,
            "current_title": None,
            "current_video_id": None,
            "fields": [],
            "last_error": None,
            "finished_at": None,
        },
    )
    return pages


def _refresh(client, video_id: int, **params: str):
    return client.post(f"/api/videos/{video_id}/refresh-metadata", params=params)


def _bulk_job_done() -> None:
    for thread in threading.enumerate():
        if thread.name == "metadata-sync-bulk":
            thread.join(30)
            assert not thread.is_alive(), "the bulk refresh never finished"


# --- One video ------------------------------------------------------------------


def test_a_refresh_keeps_a_title_and_description_the_user_edited(
    client, add_video, source
):
    edited = add_video(title="Upload", description="Words", source_url=_url(1))
    untouched = add_video(title="Upload", description="Words", source_url=_url(2))
    patched = client.patch(
        f"/api/videos/{edited.id}",
        json={"title": "My own title", "description": "My own notes"},
    )
    assert patched.status_code == 200
    for n in (1, 2):
        source[_url(n)] = {
            "title": "Renamed upstream",
            "description": "Rewritten upstream",
            "view_count": 99,
        }

    kept = _refresh(client, edited.id)
    assert kept.status_code == 200, kept.text
    body = kept.json()
    assert (body["title"], body["description"]) == ("My own title", "My own notes")
    # What the source says now is still recorded, and the numbers follow it.
    assert body["source_title"] == "Renamed upstream"
    assert body["source_description"] == "Rewritten upstream"
    assert body["view_count"] == 99

    followed = _refresh(client, untouched.id).json()
    assert (followed["title"], followed["description"]) == (
        "Renamed upstream",
        "Rewritten upstream",
    )
    assert client.get(f"/api/videos/{untouched.id}").json()["title"] == (
        "Renamed upstream"
    )


def test_a_refresh_of_the_view_count_leaves_the_title_alone(client, add_video, source):
    video = add_video(title="Before", source_url=_url(1), view_count=5)
    source[_url(1)] = {"title": "After", "description": "new", "view_count": 6}

    body = _refresh(client, video.id, fields="views").json()

    assert (body["title"], body["view_count"]) == ("Before", 6)


def test_a_refresh_that_cannot_read_the_source_is_refused(client, add_video, source):
    upload = add_video(title="Home movie", file_path="imports/home.mp4")
    resp = _refresh(client, upload.id)
    assert resp.status_code == 400
    assert "No source URL" in resp.json()["detail"]

    gone = add_video(title="Still here", source_url=_url(1))
    source[_url(1)] = RuntimeError("Video unavailable")
    resp = _refresh(client, gone.id)
    assert resp.status_code == 400
    assert "Video unavailable" in resp.json()["detail"]
    assert client.get(f"/api/videos/{gone.id}").json()["title"] == "Still here"

    assert _refresh(client, 999).status_code == 404


# --- Many at once -----------------------------------------------------------------


def test_a_bulk_refresh_runs_in_the_background_and_reports_what_happened(
    client, add_video, source
):
    fresh = add_video(title="Old title", source_url=_url(1))
    broken = add_video(title="Broken", source_url=_url(2))
    upload = add_video(title="Home movie", file_path="imports/home.mp4")
    source[_url(1)] = {"title": "New title", "view_count": 7}
    source[_url(2)] = RuntimeError("Video unavailable")

    started = client.post(
        BULK, json={"video_ids": [fresh.id, broken.id, upload.id], "fields": ["all"]}
    )
    assert started.status_code == 200, started.text
    assert started.json() == {
        "started": True,
        "detail": "Syncing 3 video(s)",
        "total": 3,
        "refreshed": 0,
        "failed": 0,
        "skipped": 0,
    }
    _bulk_job_done()

    status = client.get(f"{BULK}/status").json()
    assert status["running"] is False and status["finished_at"]
    assert (status["total"], status["done"], status["failed"], status["skipped"]) == (
        3,
        1,
        1,
        1,  # nothing to refresh an upload from
    )
    assert "Video unavailable" in status["last_error"]
    assert status["current_video_id"] is None
    assert client.get(f"/api/videos/{fresh.id}").json()["title"] == "New title"
    assert client.get(f"/api/videos/{broken.id}").json()["title"] == "Broken"


def test_a_bulk_refresh_without_ids_takes_every_video_that_has_a_source(
    client, add_video, source
):
    one = add_video(title="One", source_url=_url(1))
    two = add_video(title="Two", source_url=_url(2))
    add_video(title="Home movie", file_path="imports/home.mp4")
    source[_url(1)] = {"title": "One again"}
    source[_url(2)] = {"title": "Two again"}

    started = client.post(BULK, json={"fields": ["titles_descriptions"]}).json()
    assert (started["started"], started["total"]) == (True, 2)
    _bulk_job_done()

    status = client.get(f"{BULK}/status").json()
    assert (status["done"], status["skipped"]) == (2, 0)
    assert status["fields"] == ["titles_descriptions"]
    titles = {client.get(f"/api/videos/{v.id}").json()["title"] for v in (one, two)}
    assert titles == {"One again", "Two again"}


def test_a_second_bulk_refresh_does_not_start_while_one_is_running(
    client, add_video, source
):
    video = add_video(title="Slow one", source_url=_url(1))
    reading, release = threading.Event(), threading.Event()

    def held_open() -> dict[str, Any]:
        reading.set()
        release.wait(30)
        return {"title": "Done"}

    source[_url(1)] = held_open
    try:
        assert client.post(BULK, json={"video_ids": [video.id]}).json()["started"]
        assert reading.wait(30), "the refresh never read the source"

        status = client.get(f"{BULK}/status").json()
        assert status["running"] is True
        assert (status["current_video_id"], status["current_title"]) == (
            video.id,
            "Slow one",
        )
        again = client.post(BULK, json={"video_ids": [video.id]}).json()
        assert again["started"] is False
        assert again["detail"] == "Metadata sync already running"
    finally:
        release.set()
        _bulk_job_done()

    status = client.get(f"{BULK}/status").json()
    assert (status["running"], status["done"]) == (False, 1)


def test_a_bulk_refresh_with_nothing_to_do_or_an_unknown_video_does_not_start(
    client, add_video
):
    add_video(title="Home movie", file_path="imports/home.mp4")
    nothing = client.post(BULK, json={}).json()
    assert (nothing["started"], nothing["total"]) == (False, 0)
    assert nothing["detail"] == "No videos to sync"

    unknown = client.post(BULK, json={"video_ids": [999]})
    assert unknown.status_code == 404
    assert client.get(f"{BULK}/status").json()["running"] is False
