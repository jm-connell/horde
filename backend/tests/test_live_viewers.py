"""GET /api/live/{video_id}/viewers: a broadcast's live viewer count."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from app.services.live import viewers
from app.services.live.page import LiveBroadcast

VID = "abcdefghijk"
CHAN = "https://youtube.com/@chan"


def _renderer(**fields: Any) -> dict[str, Any]:
    return {
        "actions": [
            {"clickTrackingParams": "x", "updateDateTextAction": {}},
            {
                "clickTrackingParams": "y",
                "updateViewershipAction": {
                    "viewCount": {"videoViewCountRenderer": fields}
                },
            },
        ]
    }


@pytest.fixture
def live(app):
    return app.state.ctx.live


@pytest.fixture
def fetches(monkeypatch):
    """The YouTube reads asked for; each answers ``answer["viewers"]`` or raises
    ``answer["raise"]``."""
    calls: list[str] = []
    answer: dict[str, Any] = {"viewers": 9776}

    def fetch(video_id: str) -> int | None:
        calls.append(video_id)
        if isinstance(answer.get("raise"), BaseException):
            raise answer["raise"]
        return answer["viewers"]

    monkeypatch.setattr(viewers, "fetch_viewers", fetch)
    return calls, answer


def _seed(live, count: int | None = 1234) -> None:
    live.directory.record(
        CHAN, "Chan", LiveBroadcast(VID, "Stream", "Chan", None, count, None)
    )


def _get(client) -> int | None:
    res = client.get(f"/api/live/{VID}/viewers")
    assert res.status_code == 200
    return res.json()["viewers"]


# --- parsing -------------------------------------------------------------------


def test_reads_the_exact_count_of_a_live_broadcast():
    response = _renderer(
        isLive=True,
        viewCount={"simpleText": "9,776 watching now"},
        originalViewCount="9776",
    )
    assert viewers.parse_viewers(response) == 9776


def test_falls_back_to_the_unlabeled_count():
    response = _renderer(isLive=True, unlabeledViewCountValue={"simpleText": "1,203"})
    assert viewers.parse_viewers(response) == 1203


def test_a_video_that_is_not_live_has_no_count():
    """Once a broadcast ends (or for any upload) the same renderer carries the
    total views, without ``isLive``."""
    response = _renderer(
        viewCount={"simpleText": "1,847,615,470 views"},
        originalViewCount="1847615470",
    )
    assert viewers.parse_viewers(response) is None


@pytest.mark.parametrize(
    "response",
    [
        None,
        {},
        {"actions": "x"},
        {"actions": [7]},
        _renderer(isLive=True, viewCount={"simpleText": "watching now"}),
    ],
)
def test_an_answer_without_a_count_is_unreadable_not_ended(response):
    """Review finding: an answer the parser could not read counted as a
    broadcast that ended, so a YouTube layout change hid every count."""
    with pytest.raises(viewers.ViewersUnreadable):
        viewers.parse_viewers(response)


# --- the endpoint ----------------------------------------------------------------


def test_every_viewer_shares_one_read(client, fetches):
    calls, _ = fetches
    assert _get(client) == 9776
    assert _get(client) == 9776
    assert calls == [VID]


def test_a_count_older_than_the_fresh_window_is_read_again(
    client, fetches, monkeypatch
):
    calls, answer = fetches
    monkeypatch.setattr(viewers, "FRESH_SEC", 0.0)
    assert _get(client) == 9776
    answer["viewers"] = 9801
    assert _get(client) == 9801
    assert calls == [VID, VID]


def test_an_ended_broadcast_has_no_count_even_with_an_older_check(
    client, live, fetches
):
    _, answer = fetches
    answer["viewers"] = None
    _seed(live)
    assert _get(client) is None


def test_a_failed_read_falls_back_to_the_live_check(client, live, fetches):
    _, answer = fetches
    answer["raise"] = RuntimeError("connection reset")
    assert _get(client) is None  # nothing known at all
    _seed(live)
    assert _get(client) == 1234
    assert live.viewers.paused_until == 0


def test_an_unreadable_answer_falls_back_to_the_live_check(client, live, fetches):
    _, answer = fetches
    answer["raise"] = viewers.ViewersUnreadable("no view count renderer")
    _seed(live)
    assert _get(client) == 1234


def test_an_ended_broadcast_is_asked_again_only_now_and_then(
    client, fetches, monkeypatch
):
    """Review finding: a page opened while the broadcast was live kept asking
    YouTube every 15 seconds after it ended."""
    calls, answer = fetches
    monkeypatch.setattr(viewers, "FRESH_SEC", 0.0)
    assert _get(client) == 9776
    answer["viewers"] = None
    assert _get(client) is None
    assert _get(client) is None
    assert calls == [VID, VID]  # the third read waits ENDED_SEC


def test_a_failed_read_keeps_the_last_answer(client, fetches, monkeypatch):
    _, answer = fetches
    monkeypatch.setattr(viewers, "FRESH_SEC", 0.0)
    assert _get(client) == 9776
    answer["raise"] = RuntimeError("connection reset")
    assert _get(client) == 9776


def test_youtube_pushing_back_pauses_reads(client, live, fetches):
    calls, answer = fetches
    answer["raise"] = RuntimeError("HTTP Error 429: Too Many Requests")
    _seed(live)
    assert _get(client) == 1234
    assert live.viewers.paused_until > 0
    live.viewers._entries.clear()  # past the fresh window: only the pause holds
    assert _get(client) == 1234
    assert calls == [VID]


def test_nothing_is_read_while_live_checks_are_paused(client, live, fetches):
    calls, _ = fetches
    live.directory.paused_until = 1e12
    _seed(live)
    assert _get(client) == 1234
    assert calls == []


def test_the_browser_suite_reads_the_seeded_count(client, live, fetches, monkeypatch):
    calls, _ = fetches
    monkeypatch.setattr("app.api.live.e2e_mode.enabled", lambda: True)
    _seed(live)
    assert _get(client) == 1234
    assert calls == []


def test_a_read_in_flight_does_not_hold_up_other_viewers(fetches, monkeypatch):
    """A second request gets the last answer instead of waiting on YouTube."""
    started, release = threading.Event(), threading.Event()

    def slow(video_id: str) -> int:
        started.set()
        assert release.wait(5)
        return 50

    monkeypatch.setattr(viewers, "fetch_viewers", slow)
    counts = viewers.LiveViewers()
    first: list[viewers.ViewerCount] = []
    worker = threading.Thread(
        target=lambda: first.append(counts.read(VID, may_fetch=True))
    )
    worker.start()
    try:
        assert started.wait(5)
        assert counts.read(VID, may_fetch=True) == viewers.ViewerCount(False, None)
    finally:
        release.set()
        worker.join(5)
    assert first == [viewers.ViewerCount(True, 50)]


def test_idle_broadcasts_are_dropped(fetches, monkeypatch):
    monkeypatch.setattr(viewers, "IDLE_SEC", -1.0)
    counts = viewers.LiveViewers()
    counts.read(VID, may_fetch=True)
    counts.read("zzzzzzzzzzz", may_fetch=True)
    assert list(counts._entries) == ["zzzzzzzzzzz"]


def test_rejects_a_malformed_video_id(client, fetches):
    calls, _ = fetches
    assert client.get("/api/live/not-an-id/viewers").status_code == 422
    assert calls == []


def test_requires_sign_in(anon_client):
    assert anon_client.get(f"/api/live/{VID}/viewers").status_code == 401
