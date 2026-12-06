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


def _move_back(session, user, **ago: float) -> None:
    """Date what the user watched of the stream so far that long ago."""
    from datetime import timedelta

    from app.models import UserLiveWatch, UserStreamState, as_utc

    live = session.get(UserLiveWatch, (user.id, "resumeme001"))
    live.watched_at = as_utc(live.watched_at) - timedelta(**ago)
    session.add(live)
    state = session.get(UserStreamState, (user.id, "resumeme001"))
    if state is not None:
        state.last_watched_at = as_utc(state.last_watched_at) - timedelta(**ago)
        session.add(state)
    session.commit()


def test_a_broadcast_watched_live_stays_out_of_continue_watching(client, member_client):
    # Watched while it was live: nothing to resume and no history entry.
    _watch(client, 0, live=True)
    assert _continue_ids(client) == []
    assert _resume_sec(client) == 0
    assert client.get("/api/history/watches").json()["items"] == []

    # Its recording played right afterwards (the page loads it from the start
    # when it is opened again) is not something to continue. It still resumes.
    _watch(client, 2640)
    assert _continue_ids(client) == []
    assert _resume_sec(client) == 2640

    # Someone who only watched the recording is offered it as usual.
    _watch(member_client, 2640)
    assert _continue_ids(member_client) == ["resumeme001"]


def test_the_recording_belongs_to_the_live_watch_for_half_an_hour(
    client, session, admin_user
):
    # The sidebar can list a broadcast as live for 20 minutes after it ended.
    _watch(client, 0, live=True)
    _move_back(session, admin_user, minutes=29)
    _watch(client, 2640)
    assert _continue_ids(client) == []
    _move_back(session, admin_user, minutes=2)
    _watch(client, 2700)
    assert _continue_ids(client) == ["resumeme001"]


def test_a_recording_watched_later_is_continued_like_any_other(
    client, session, admin_user
):
    # Two hours ago: the broadcast, live, and a moment of its recording.
    _watch(client, 0, live=True)
    _watch(client, 120)
    _move_back(session, admin_user, hours=2)
    assert _continue_ids(client) == []
    # Coming back to the finished stream is a watch like any other.
    _watch(client, 2640)
    assert _continue_ids(client) == ["resumeme001"]


def test_a_long_broadcast_counts_from_when_it_was_last_watched_live(
    client, session, admin_user
):
    _watch(client, 0, live=True)
    _move_back(session, admin_user, hours=5)
    _watch(client, 0, live=True)  # still on, and still watched, hours later
    _watch(client, 2640)
    assert _continue_ids(client) == []


def test_a_downloaded_recording_follows_the_same_rule(
    client, session, admin_user, add_video
):
    def continued() -> list[int]:
        resp = client.get("/api/videos", params={"continue_watching": True})
        assert resp.status_code == 200, resp.text
        return [v["id"] for v in resp.json()["items"]]

    def play(video_id: int, position_sec: float) -> None:
        resp = client.patch(
            f"/api/videos/{video_id}/progress", json={"position_sec": position_sec}
        )
        assert resp.status_code == 204, resp.text

    _watch(client, 0, live=True)
    video = add_video(title="The recording", yt_id="resumeme001", duration_sec=3600.0)
    other = add_video(title="Another video", duration_sec=3600.0)
    play(video.id, 600)
    play(other.id, 600)
    assert continued() == [other.id]

    _move_back(session, admin_user, hours=2)
    play(video.id, 900)
    assert continued() == [video.id, other.id]


def test_removing_a_video_from_history_forgets_it_was_watched_live(client):
    _watch(client, 0, live=True)
    _watch(client, 2640)
    resp = client.post("/api/history/watches/remove", json={"keys": ["resumeme001"]})
    assert resp.status_code == 200, resp.text
    # Unwatched again: a later watch of the recording counts like any other.
    _watch(client, 2640)
    assert _continue_ids(client) == ["resumeme001"]


def test_a_live_watch_needs_a_youtube_video(client):
    resp = client.post(
        "/api/discover/history",
        json={"url": "https://example.com/video", "position_sec": 0, "live": True},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "not_youtube_video"
