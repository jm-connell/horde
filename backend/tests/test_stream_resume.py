"""A streamed (not downloaded) video resumes where the user left it."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

URL = "https://www.youtube.com/watch?v=resumeme001"


@pytest.fixture(autouse=True)
def info(monkeypatch) -> dict[str, Any]:
    state: dict[str, Any] = {
        "id": "resumeme001",
        "title": "An hour-long stream",
        "duration": 3600.0,
        "webpage_url": URL,
        "formats": [
            {"format_id": "18", "url": "https://rr1.googlevideo.com/v", "height": 360},
        ],
    }
    monkeypatch.setattr(
        "app.services.stream_preview._extract_preview_info",
        lambda url, **_kw: state,
    )
    return state


def _watch(client, position_sec: float, **extra: Any) -> None:
    resp = client.post(
        "/api/discover/history",
        json={
            "url": URL,
            "position_sec": position_sec,
            "duration_sec": 3600,
            **extra,
        },
    )
    assert resp.status_code == 200, resp.text


def _resume_sec(client) -> float:
    resp = client.get("/api/preview/meta", params={"url": URL})
    assert resp.status_code == 200, resp.text
    return resp.json()["resume_sec"]


def test_a_stream_never_watched_starts_at_the_beginning(client):
    assert _resume_sec(client) == 0


def test_a_stream_resumes_where_it_was_left(client):
    _watch(client, 2640)
    assert _resume_sec(client) == 2640


def test_resume_follows_the_last_position_not_the_furthest(client):
    _watch(client, 2640)
    _watch(client, 600)
    assert _resume_sec(client) == 600


def test_a_finished_stream_starts_over(client):
    _watch(client, 2640)
    _watch(client, 3500)  # past 90%
    assert _resume_sec(client) == 0
    _watch(client, 1200)
    _watch(client, 3600, finished=True)
    assert _resume_sec(client) == 0


def test_resume_is_per_user(client, member_client):
    _watch(client, 2640)
    assert _resume_sec(member_client) == 0


def _continue_ids(client) -> list[str]:
    resp = client.get("/api/history/continue-streams")
    assert resp.status_code == 200, resp.text
    return [i["id"] for i in resp.json()["items"]]


def test_a_part_watched_stream_joins_continue_watching(client, member_client):
    _watch(client, 20)  # only opened
    assert _continue_ids(client) == []
    _watch(client, 2640, title="An hour-long stream", channel="Chan")
    body = client.get("/api/history/continue-streams").json()
    assert body["items"] == [
        {
            **body["items"][0],
            "id": "resumeme001",
            "url": URL,
            "title": "An hour-long stream",
            "channel": "Chan",
            "duration": 3600.0,
            "position_sec": 2640.0,
        }
    ]
    # When it was watched, so the row can order it among library videos.
    watched = datetime.fromisoformat(body["items"][0]["last_watched_at"])
    assert abs((datetime.now(UTC) - watched).total_seconds()) < 60
    assert _continue_ids(member_client) == []
    _watch(client, 3500)  # finished
    assert _continue_ids(client) == []


def test_a_downloaded_or_old_stream_leaves_continue_watching(
    client, session, admin_user, add_video
):
    from datetime import UTC, datetime, timedelta

    from app.models import UserStreamState

    _watch(client, 2640)
    row = session.get(UserStreamState, (admin_user.id, "resumeme001"))
    row.last_watched_at = datetime.now(UTC) - timedelta(days=60)
    session.add(row)
    session.commit()
    assert _continue_ids(client) == []

    _watch(client, 2640)
    assert _continue_ids(client) == ["resumeme001"]
    add_video(title="Downloaded since", yt_id="resumeme001")
    assert _continue_ids(client) == []


def test_a_recording_that_played_on_from_a_live_watch_is_not_continued(
    client, member_client
):
    # The broadcast ended and the page went on with its recording by itself:
    # kept (it resumes, History lists it) but not something to continue.
    _watch(client, 2640, began_live=True)
    assert _continue_ids(client) == []
    assert _resume_sec(client) == 2640
    keys = [i["key"] for i in client.get("/api/history/watches").json()["items"]]
    assert keys == ["resumeme001"]

    # Someone who opened the finished stream is offered it as usual.
    _watch(member_client, 2640)
    assert _continue_ids(member_client) == ["resumeme001"]


def test_opening_the_finished_stream_afterwards_counts_like_any_other(client):
    _watch(client, 120, began_live=True)
    assert _continue_ids(client) == []
    _watch(client, 2640)
    assert _continue_ids(client) == ["resumeme001"]


def test_a_playback_that_began_live_does_not_replace_a_watch_of_the_recording(
    client,
):
    # Caught up on the finished stream on one device...
    _watch(client, 2640)
    # ...while a page left on the live broadcast goes on with the recording.
    _watch(client, 45, began_live=True)
    assert _continue_ids(client) == ["resumeme001"]
    assert _resume_sec(client) == 2640


def test_a_first_report_racing_one_that_began_live_is_not_replaced(client, monkeypatch):
    # Two tabs report the video for the first time at once. The one left on
    # the live broadcast reads no row yet; the one that opened the finished
    # stream saves first, so the other's insert fails and is tried again.
    from sqlmodel import Session

    from app.context import get_engine
    from app.services.discovery import history

    user_id = client.get("/api/auth/state").json()["user"]["id"]
    normalize = history.normalize_channel_url
    raced: list[bool] = []

    def other_tab_saves_first(channel_url: str) -> str | None:
        if not raced:
            raced.append(True)
            with Session(get_engine()) as other:
                history.record_stream_watch(
                    other,
                    user_id,
                    url=URL,
                    title=None,
                    channel=None,
                    channel_url=None,
                    position_sec=2640,
                    duration_sec=3600,
                    finished=False,
                )
        return normalize(channel_url)

    monkeypatch.setattr(history, "normalize_channel_url", other_tab_saves_first)
    _watch(client, 45, began_live=True)
    assert _continue_ids(client) == ["resumeme001"]
    assert _resume_sec(client) == 2640
