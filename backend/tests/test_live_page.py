"""Reading a channel's /live page: broadcast details from the embedded JSON."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.services import channel_avatar, url_safety
from app.services.live.page import (
    LiveBroadcast,
    LivePageUnreadable,
    fetch_live_page,
    last_live_at,
    parse_channel_name,
    parse_live_page,
)

VID = "abcdefghijk"


def _player(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "videoDetails": {
            "videoId": VID,
            "title": " Speedrun night ",
            "author": "Some Channel",
            "isLive": True,
        },
        "microformat": {
            "playerMicroformatRenderer": {
                "liveBroadcastDetails": {
                    "isLiveNow": True,
                    "startTimestamp": "2026-10-01T12:30:00+00:00",
                }
            }
        },
    }
    base.update(over)
    return base


def _box_art(title: str) -> dict[str, Any]:
    return {
        "richMetadataRenderer": {
            "style": "RICH_METADATA_RENDERER_STYLE_BOX_ART",
            "title": {"simpleText": title},
        }
    }


def _viewers(**fields: Any) -> dict[str, Any]:
    return {"videoViewCountRenderer": fields}


def _page(
    player: Any = None,
    data: Any = None,
    *,
    canonical: bool = True,
    raw_player: str | None = None,
) -> str:
    parts = ["<html><head>"]
    if canonical:
        parts.append(
            f'<link rel="canonical" href="https://www.youtube.com/watch?v={VID}">'
        )
    parts.append("</head><body><script>")
    if raw_player is not None:
        parts.append(f"var ytInitialPlayerResponse = {raw_player};")
    elif player is not None:
        parts.append(f"var ytInitialPlayerResponse = {json.dumps(player)};")
    parts.append("</script><script>")
    if data is not None:
        parts.append(f"var ytInitialData = {json.dumps(data)};")
    parts.append("</script></body></html>")
    return "".join(parts)


def test_live_page_with_box_art_game_and_exact_viewers():
    data = {
        "contents": [
            _box_art("Celeste"),
            _viewers(originalViewCount="1234", viewCount={"simpleText": "9 watching"}),
        ]
    }
    got = parse_live_page(_page(_player(), data))
    assert got == LiveBroadcast(
        video_id=VID,
        title="Speedrun night",
        channel_name="Some Channel",
        game="Celeste",
        viewers=1234,
        started_at=datetime(2026, 10, 1, 12, 30, tzinfo=UTC),
    )
    assert got is not None
    assert got.thumbnail_url == f"https://i.ytimg.com/vi/{VID}/hqdefault_live.jpg"


def test_viewers_from_watching_now_text_with_runs():
    data = {
        "x": _viewers(
            viewCount={"runs": [{"text": "1,234"}, {"text": " watching now"}]}
        )
    }
    got = parse_live_page(_page(_player(), data))
    assert got is not None and got.viewers == 1234
    data = {"x": _viewers(viewCount={"simpleText": "1,234 watching now"})}
    got = parse_live_page(_page(_player(), data))
    assert got is not None and got.viewers == 1234


def test_viewers_none_when_text_has_no_number():
    data = {"x": _viewers(viewCount={"simpleText": "Waiting"})}
    got = parse_live_page(_page(_player(), data))
    assert got is not None and got.viewers is None


def test_game_from_gaming_section_media_lockup():
    data = {
        "engagementPanels": [
            {
                "videoDescriptionGamingSectionRenderer": {
                    "items": [
                        {
                            "mediaLockupRenderer": {
                                "title": {
                                    "runs": [{"text": "Hollow "}, {"text": "Knight"}]
                                }
                            }
                        }
                    ]
                }
            }
        ]
    }
    got = parse_live_page(_page(_player(), data))
    assert got is not None and got.game == "Hollow Knight"


def test_non_box_art_rich_metadata_is_not_a_game():
    data = {
        "richMetadataRenderer": {
            "style": "RICH_METADATA_RENDERER_STYLE_SOMETHING_ELSE",
            "title": {"simpleText": "A Movie"},
        }
    }
    got = parse_live_page(_page(_player(), data))
    assert got is not None and got.game is None


def test_live_without_initial_data_still_parses():
    got = parse_live_page(_page(_player()))
    assert got is not None
    assert got.video_id == VID and got.game is None and got.viewers is None


def test_live_flag_from_microformat_alone():
    player = _player()
    del player["videoDetails"]["isLive"]
    assert parse_live_page(_page(player)) is not None


def test_started_at_missing_or_invalid_is_none_and_naive_is_utc():
    player = _player()
    live = player["microformat"]["playerMicroformatRenderer"]["liveBroadcastDetails"]
    live["startTimestamp"] = "not a date"
    got = parse_live_page(_page(player))
    assert got is not None and got.started_at is None
    live["startTimestamp"] = "2026-10-01T12:30:00"
    got = parse_live_page(_page(player))
    assert got is not None and got.started_at == datetime(
        2026, 10, 1, 12, 30, tzinfo=UTC
    )
    del live["startTimestamp"]
    got = parse_live_page(_page(player))
    assert got is not None and got.started_at is None


def test_upcoming_stream_is_not_live():
    player = _player()
    player["videoDetails"]["isUpcoming"] = True
    assert parse_live_page(_page(player)) is None


def test_finished_video_is_not_live():
    player = _player()
    player["videoDetails"]["isLive"] = False
    player["microformat"]["playerMicroformatRenderer"]["liveBroadcastDetails"][
        "isLiveNow"
    ] = False
    assert parse_live_page(_page(player)) is None


def test_invalid_video_id_is_none():
    player = _player()
    player["videoDetails"]["videoId"] = "short"
    assert parse_live_page(_page(player)) is None


def test_channel_page_without_player_response_is_none():
    html = "<html><body><h1>A channel</h1></body></html>"
    assert parse_live_page(html) is None
    assert parse_live_page(_page(canonical=False)) is None


def test_canonical_watch_link_without_player_json_raises():
    with pytest.raises(LivePageUnreadable) as exc:
        parse_live_page(_page(canonical=True))
    assert exc.value.video_id == VID


def test_canonical_watch_link_with_broken_json_raises():
    with pytest.raises(LivePageUnreadable):
        parse_live_page(_page(raw_player='{"videoDetails": {"videoId": '))


def test_canonical_watch_link_with_player_lacking_details_raises():
    with pytest.raises(LivePageUnreadable):
        parse_live_page(_page({"streamingData": {}}))


def test_broken_json_without_canonical_is_none():
    assert parse_live_page(_page(raw_player="{oops", canonical=False)) is None


def test_parse_channel_name_unescapes_entities():
    html = '<meta property="og:title" content="Tom &amp; Jerry&#39;s &quot;Show&quot;">'
    assert parse_channel_name(html) == 'Tom & Jerry\'s "Show"'


def test_parse_channel_name_missing_or_blank():
    assert parse_channel_name("<html></html>") is None
    assert parse_channel_name('<meta property="og:title" content="  ">') is None


DAY = 86_400.0


@pytest.mark.parametrize(
    ("html", "days_ago"),
    [
        # The Live tab lists the newest stream first, each in a short form too.
        (
            '"/@a/streams" "Streamed 3d ago" "Streamed 3 days ago" "Streamed 2 weeks ago"',
            3,
        ),
        ('"/@a/streams" "Streamed 1 month ago"', 30),
        ('"/@a/streams" "Streamed 9 years ago"', 9 * 365),
        ('"/@a/streams" "Streamed 1 hour ago"', 1 / 24),
        # A broadcast that is scheduled, or just over.
        (
            '<link rel="canonical" href="https://www.youtube.com/watch?v=abcdefghijk">',
            0,
        ),
    ],
)
def test_the_page_says_when_a_channel_was_last_live(html, days_ago):
    now = 2_000_000_000.0
    assert last_live_at(html, now) == pytest.approx(now - days_ago * DAY)


def test_a_channel_without_a_live_tab_never_streamed():
    page = (
        '<link rel="canonical" href="https://www.youtube.com/channel/UCabc">'
        '"/@a/videos" "3 weeks ago"'
    )
    assert last_live_at(page, 2_000_000_000.0) == 0.0


@pytest.mark.parametrize("html", ["", "Before you continue to YouTube", "<html>"])
def test_a_page_that_is_no_channel_says_nothing(html):
    assert last_live_at(html, 2_000_000_000.0) is None


def test_a_live_tab_that_says_nothing_we_know_is_unknown():
    assert (
        last_live_at('"/@a/streams" "Gestreamt vor 3 Tagen"', 2_000_000_000.0) is None
    )


@pytest.fixture
def eu_youtube(monkeypatch):
    """YouTube as seen from the EU; the hosts asked, in order.

    The bare and mobile hosts redirect to ``www``, which sends a visitor without
    the consent cookie through ``consent.youtube.com`` and back.
    """
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        host = request.headers["host"]
        asked.append(host)
        path = request.url.path
        www = f"https://www.youtube.com{path}"
        if host == "consent.youtube.com":
            return httpx.Response(302, headers={"Location": f"{www}?ucbcb=1"})
        if host != "www.youtube.com":
            return httpx.Response(301, headers={"Location": www})
        if "SOCS=" not in request.headers.get("cookie", "") and not request.url.query:
            consent = f"https://consent.youtube.com{path}"
            return httpx.Response(302, headers={"Location": consent})
        return httpx.Response(200, text=f"page {path}")

    real_client = httpx.Client
    monkeypatch.setattr(
        url_safety.httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(answer), **kw),
    )
    return asked


@pytest.mark.parametrize("host", ["youtube.com", "m.youtube.com", "www.youtube.com"])
def test_a_channel_is_read_in_one_request(eu_youtube, host):
    """Follows are stored without ``www.``. Each redirect was one more request and
    DNS lookup for every channel on every live check (#275)."""
    assert fetch_live_page(f"https://{host}/@some") == "page /@some/live"
    assert channel_avatar.read_channel_page(f"https://{host}/@some") == "page /@some"

    assert eu_youtube == ["www.youtube.com", "www.youtube.com"]
