"""What a related list is made of: the video's channel, its topic on other
channels, and the viewer's other interests.

The vectors keep apart what real ones mix up: what a video is about, and the
links and thanks its channel puts under every upload (``_doc``). Two uploads of
one channel are then far closer to each other than two channels' videos about
the same game, which is what made a list one channel deep.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx
import numpy as np
import pytest
from sqlalchemy import event
from sqlmodel import col, select

from app.context import current, get_engine
from app.models import (
    ChannelCatalog,
    ChannelCatalogEmbedding,
    ChannelCatalogSkip,
    ChannelCatalogVideo,
    DiscoveryHit,
    UserStreamState,
    VideoEmbedding,
)
from app.services import app_settings, parental, stream_preview, stream_related
from app.services.ai import embeddings
from app.services.discovery import closeness, history, related_mix, tuning
from app.services.discovery.history import Watch
from app.services.discovery.other_interests import LEAD, Viewer
from app.services.discovery.related_mix import Shares, arrange, channel_turns
from app.services.discovery.relevance import channel_habits
from app.services.video_delete import delete_video_cascade
from tests.test_discovery import _catalog, _discovered, _embed, _watched, _yt

pytestmark = pytest.mark.usefixtures("plain_vectors")

STREAM_ID = "flostream01"
STREAM_TITLE = "When streamers play new maps"

#: What a video can be about, and each channel's own link block: one axis each.
_AXES = ["cs", "cooking", "tech", "scams", "hype", "shared", "chess"]
_AXES += [
    f"{channel} links"
    for channel in ("Flo", "Blast", "Coop", "Pgl", "Cook", "Tech", "Scam", "Hype")
]
_GAME_CHANNELS = ("Blast", "Coop", "Pgl")
#: What the viewer watches (``two_interests``).
_INTERESTS = ("Cook", "Tech")


def _vector(**parts: float) -> list[float]:
    out = np.zeros(len(_AXES) + 1, dtype=np.float32)
    for name, value in parts.items():
        out[_AXES.index(name.replace("_", " "))] = value
    return out.tolist()


def _doc(topic: str, channel: str, n: int = 0, **extra: float) -> list[float]:
    """A video about ``topic`` with ``channel``'s link block; a higher ``n`` is
    a little less close to every other video."""
    vec = np.asarray(_vector(**{topic: 1.0, f"{channel}_links": 1.6} | extra))
    vec[-1] = 0.02 * n
    return (vec / np.linalg.norm(vec)).tolist()


def _uploads(channel: str, topic: str, count: int, **extra: float):
    return [
        (
            f"{channel.lower()[:5]:x<5}up{n:04d}",
            f"{channel} upload {n}",
            n + 1,
            _doc(topic, channel, n, **extra),
        )
        for n in range(count)
    ]


@pytest.fixture
def ai_on(monkeypatch):
    """Embeddings count as available (vectors are written by the tests)."""
    for target in (
        "app.services.discovery.feed.get_embed_provider",
        "app.services.discovery.relevance.get_embed_provider",
        "app.services.discovery.topics.get_embed_provider",
        "app.services.ai.provider.get_embed_provider",
        "app.services.stream_related.get_embed_provider",
    ):
        monkeypatch.setattr(target, lambda: object())


@pytest.fixture
def embedded_titles(monkeypatch):
    """Embedding a title says what it is about, and nothing of its channel.
    Returns the texts that were embedded."""
    asked: list[str] = []

    def embed(text):
        asked.append(text)
        return _vector(cs=1.0)

    monkeypatch.setattr("app.services.discovery.topics.embed_query", embed)
    return asked


@pytest.fixture
def stream(monkeypatch):
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url: {
            "id": STREAM_ID,
            "title": STREAM_TITLE,
            "channel": "Flo",
            "channel_url": "https://www.youtube.com/@flo",
            "description": "Links. Thanks for watching!",
            "source_url": _yt(STREAM_ID),
        },
    )


def _known_channels(
    session, *, listed: bool = True, game_elsewhere: bool = True
) -> None:
    """Listed channels: the stream's own (all one game), others on that game,
    two about the viewer's interests, and one on another subject whose link
    block is much like the stream's channel's."""
    if listed:
        _catalog(
            session,
            "Flo",
            [(STREAM_ID, STREAM_TITLE, 0, _doc("cs", "Flo"))]
            + _uploads("Flo", "cs", 40),
        )
    if game_elsewhere:
        for name in _GAME_CHANNELS:
            _catalog(session, name, _uploads(name, "cs", 8))
    _catalog(session, "Cook", _uploads("Cook", "cooking", 14))
    _catalog(session, "Tech", _uploads("Tech", "tech", 14))
    _catalog(session, "Scam", _uploads("Scam", "scams", 8, Flo_links=0.95))


def _watch(session, add_video, set_watch, user, channel: str, topic: str, count: int):
    for n in range(count):
        _watched(
            session,
            add_video,
            set_watch,
            user,
            _doc(topic, channel, n),
            channel=channel,
            title=f"{channel} watched {n}",
            yt_id=f"{channel.lower()[:5]:x<5}wat{n:03d}",
            days_ago=2,
        )


@pytest.fixture
def two_interests(session, add_video, set_watch, admin_user):
    """The viewer watches cooking and tech, and not the stream's channel."""
    _watch(session, add_video, set_watch, admin_user, "Cook", "cooking", 5)
    _watch(session, add_video, set_watch, admin_user, "Tech", "tech", 5)


def _stream_list(client) -> list[str]:
    res = client.get("/api/preview/related", params={"url": _yt(STREAM_ID)})
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    assert len({i["id"] for i in items}) == len(items)
    assert STREAM_ID not in {i["id"] for i in items}
    return [i["channel"] for i in items]


def _parts(channels: list[str]) -> dict[str, int]:
    count = Counter(channels)
    return {
        "own": count["Flo"],
        "topic": sum(count[c] for c in _GAME_CHANNELS),
        "others": count["Cook"] + count["Tech"],
        "stray": count["Scam"],
    }


def test_a_channel_the_viewer_hardly_watches_gets_a_handful_of_places(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session)
    channels = _stream_list(client)
    parts = _parts(channels)
    assert len(channels) == 24
    assert parts["own"] <= 5, channels
    # The rest is the same game from other channels, and what the viewer watches.
    assert parts["topic"] >= 7, channels
    assert parts["others"] >= 7, channels
    # A channel on another subject is not on the topic for having the same links.
    assert parts["stray"] == 0, channels
    # The list starts with the video's channel and its game.
    assert channels[0] == "Flo"
    assert set(channels[:LEAD]) <= {"Flo", *_GAME_CHANNELS}
    # Each of the game's channels has a turn.
    assert set(_GAME_CHANNELS) <= set(channels[:12]), channels


def test_the_channel_a_viewer_watches_most_gets_many_more(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    two_interests,
    ai_on,
    embedded_titles,
):
    _watch(session, add_video, set_watch, admin_user, "Flo", "cs", 12)
    _known_channels(session)
    parts = _parts(_stream_list(client))
    assert 9 <= parts["own"] <= 13, parts
    assert parts["topic"] and parts["others"] >= 7, parts


def test_a_topic_no_other_channel_covers_leaves_its_places_to_other_interests(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session, game_elsewhere=False)
    channels = _stream_list(client)
    parts = _parts(channels)
    assert len(channels) == 24
    # Not more of the channel, and nothing passed off as being on the topic.
    assert parts["own"] <= 9, channels
    assert parts["stray"] == 0, channels
    assert parts["others"] == 24 - parts["own"]


def test_a_viewer_without_a_history_gets_the_topic_from_every_channel(
    client, session, stream, ai_on, embedded_titles
):
    _known_channels(session)
    channels = _stream_list(client)
    parts = _parts(channels)
    assert len(channels) == 24
    assert parts["own"] + parts["topic"] == 24, channels
    assert parts["own"] <= 8, channels


def test_a_list_has_only_the_channel_when_that_is_all_there_is(
    client, session, stream, ai_on, embedded_titles
):
    # The newest is the least close.
    rows = [
        (yt_id, title, days, _doc("cs", "Flo", 60 - n))
        for n, (yt_id, title, days, _vec) in enumerate(_uploads("Flo", "cs", 40))
    ]
    _catalog(session, "Flo", [(STREAM_ID, STREAM_TITLE, 0, _doc("cs", "Flo")), *rows])
    res = client.get("/api/preview/related", params={"url": _yt(STREAM_ID)})
    assert [i["title"] for i in res.json()["items"]] == [
        f"Flo upload {n}" for n in range(39, 15, -1)
    ]


def test_a_title_like_another_is_not_enough_to_be_on_the_topic(
    client, session, stream, two_interests, ai_on, monkeypatch
):
    """A title that says little ("It's finally happening") is close to every
    other like it, whatever the videos are about."""
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query", lambda _text: _vector(hype=1.0)
    )
    _known_channels(session)
    _catalog(session, "Hype", _uploads("Hype", "cooking", 8, hype=1.5))
    channels = _stream_list(client)
    assert "Hype" not in channels
    # Nothing fits both texts, so the places go to the viewer's interests.
    parts = _parts(channels)
    assert parts["own"] <= 9 and parts["others"] == 24 - parts["own"], channels


def test_a_topic_few_cover_is_not_filled_up_with_what_is_only_a_bit_like_it(
    client, session, admin_user, stream, two_interests, ai_on, embedded_titles
):
    """Next to the game's own videos, one that has a little of it is about
    something else. With nothing closer to go by, it is on the topic."""

    def loose() -> list[str]:
        return [c for c in _stream_list(client) if c == "Loose"]

    _known_channels(session, game_elsewhere=False)
    vec = np.asarray(_vector(cs=0.27, scams=1.0))
    rows = [
        (f"loosevide{n:02d}", f"Loose {n}", n + 1, (vec / np.linalg.norm(vec)).tolist())
        for n in range(8)
    ]
    _catalog(session, "Loose", rows)
    assert len(loose()) >= 3
    _catalog(session, "Blast", _uploads("Blast", "cs", 4))
    current().discovery.forget_feeds(admin_user.id)
    assert not loose()


def test_videos_a_list_may_not_show_do_not_say_how_close_its_topic_is(
    client, session, admin_user, stream, two_interests, ai_on, embedded_titles
):
    """The closest are found videos whose channel is not known yet."""
    _known_channels(session, game_elsewhere=False)
    vec = np.asarray(_vector(cs=0.4, scams=1.0))
    rows = [
        (f"loosevide{n:02d}", f"Loose {n}", n + 1, (vec / np.linalg.norm(vec)).tolist())
        for n in range(8)
    ]
    _catalog(session, "Loose", rows)
    for n in range(4):
        found = _discovered(
            session, admin_user, f"nonamevid{n:02d}", "Maps", "", _vector(cs=1.0)
        )
        found.channel = found.channel_url = None
        session.add(found)
    session.commit()
    channels = _stream_list(client)
    assert None not in channels
    assert channels.count("Loose") >= 5, channels


def test_the_only_other_channel_on_a_topic_does_not_get_all_its_places(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session, game_elsewhere=False)
    _catalog(session, "Blast", _uploads("Blast", "cs", 30))
    channels = _stream_list(client)
    parts = _parts(channels)
    assert 5 <= parts["topic"] <= 7, channels
    assert parts["own"] <= 6 and parts["others"] >= 11, channels


def test_it_does_when_there_is_nothing_else_to_show(
    client, session, stream, ai_on, embedded_titles
):
    _catalog(session, "Flo", _uploads("Flo", "cs", 5))
    _catalog(session, "Blast", _uploads("Blast", "cs", 30))
    channels = _stream_list(client)
    assert channels.count("Blast") == 19 and len(channels) == 24, channels


def test_only_the_title_is_embedded_and_only_for_those_who_may_use_ai(
    client,
    member_client,
    session,
    stream,
    two_interests,
    ai_on,
    embedded_titles,
    admin_user,
    member_user,
):
    _known_channels(session)
    _stream_list(client)
    # Not the description, which is the channel's links and thanks.
    assert embedded_titles == [STREAM_TITLE]

    res = client.patch(
        f"/api/users/{member_user.id}", json={"permissions": ["download"]}
    )
    assert res.status_code == 200, res.text
    embedded_titles.clear()
    channels = _stream_list(member_client)
    assert embedded_titles == []
    # The stored vector of the whole text still tells the game's channels.
    assert channels.count("Flo") <= 8 and set(_GAME_CHANNELS) <= set(channels)


@pytest.fixture
def ai_server(serve_ai):
    """An embedding server at the end of the real provider code. ``fail`` makes
    it answer with an error; ``sent`` is what it was asked to embed."""

    class Server:
        fail = False
        sent: list[str] = []

        def __call__(self, request: httpx.Request) -> httpx.Response:
            if not request.url.path.endswith("/embeddings"):
                return httpx.Response(200, json={"data": [{"id": "e"}]})
            self.sent.append(json.loads(request.content)["input"])
            if self.fail:
                return httpx.Response(500, json={"error": {"message": "no memory"}})
            return httpx.Response(
                200, json={"data": [{"index": 0, "embedding": _vector(cs=1.0)}]}
            )

    server = Server()
    server.sent = []
    app_settings.save(
        {"ai": {"enabled": True, "base_url": "http://ai.lan/v1", "embed_model": "e"}}
    )
    serve_ai(server)
    return server


def test_the_title_is_embedded_once_as_it_is(
    client, session, stream, two_interests, ai_server
):
    _known_channels(session)
    parts = _parts(_stream_list(client))
    assert parts["own"] <= 5 and parts["topic"] >= 7 and parts["stray"] == 0, parts
    # Opened again: its vector is kept.
    assert _parts(_stream_list(client)) == parts
    assert ai_server.sent == [STREAM_TITLE]


def test_a_server_that_fails_costs_a_list_the_title_not_the_list(
    client, session, stream, two_interests, ai_server
):
    _known_channels(session)
    ai_server.fail = True
    for _ in range(2):
        channels = _stream_list(client)
        assert len(channels) == 24 and channels.count("Flo") <= 5, channels
    # Not asked again right away for a title it has just failed on.
    assert ai_server.sent == [STREAM_TITLE]


def test_a_slow_embedding_does_not_hold_the_list_up(
    client, session, stream, two_interests, ai_on, monkeypatch
):
    _known_channels(session)
    asked, release, done = threading.Event(), threading.Event(), threading.Event()

    def stuck(_text):
        asked.set()
        release.wait(10)
        done.set()

    monkeypatch.setattr("app.services.discovery.topics.embed_query", stuck)
    monkeypatch.setattr(stream_related, "_EMBED_WAIT_SEC", 0.05)
    try:
        channels = _stream_list(client)
        assert asked.is_set() and not done.is_set()
        assert len(channels) == 24 and channels.count("Flo") <= 5
    finally:
        release.set()
        assert done.wait(10)


def test_a_stream_of_an_unlisted_channel_goes_by_its_title(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session, listed=False)
    parts = _parts(_stream_list(client))
    assert parts["own"] == 0
    assert parts["topic"] >= 10 and parts["others"] >= 7 and parts["stray"] == 0


def test_a_channel_listed_under_another_name_is_still_the_videos_own(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session)
    # YouTube names it "Flo" now; its video list was read when it was "FloTV".
    catalog = session.exec(
        select(ChannelCatalog).where(ChannelCatalog.channel_name == "Flo")
    ).one()
    catalog.channel_name = "FloTV"
    session.add(catalog)
    session.commit()
    channels = _stream_list(client)
    assert channels[0] == "FloTV"
    assert channels.count("FloTV") <= 5, channels


def test_videos_without_a_channel_name_are_not_one_channel(
    client,
    session,
    admin_user,
    stream,
    two_interests,
    ai_on,
    embedded_titles,
    monkeypatch,
):
    """A stream whose channel is unknown has no videos of its own to list, and
    the videos of other unknown channels are not taken for them."""
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url: {"id": STREAM_ID, "title": STREAM_TITLE, "source_url": url},
    )
    _known_channels(session, listed=False)
    for n in range(12):
        _discovered(
            session,
            admin_user,
            f"nonamevid{n:02d}",
            f"No name {n}",
            "",
            _doc("scams", "Scam", n),
        )
    channels = _stream_list(client)
    assert None not in channels
    assert set(channels[:LEAD]) <= set(_GAME_CHANNELS)


def test_a_found_video_of_an_unknown_channel_waits_until_it_is_known(
    client, session, admin_user, stream, two_interests, ai_on, embedded_titles
):
    """It may be one more of the stream's channel, or of one the viewer blocked."""
    _known_channels(session)
    found = _discovered(
        session, admin_user, "nonamevid01", "New maps", "", _doc("cs", "Blast")
    )
    found.channel = found.channel_url = None
    session.add(found)
    session.commit()
    assert None not in _stream_list(client)

    found.channel, found.channel_url = "Newcomer", "https://www.youtube.com/@newcomer"
    session.add(found)
    session.commit()
    current().discovery.forget_feeds(admin_user.id)
    assert "Newcomer" in _stream_list(client)


def test_two_streams_do_not_have_the_same_other_picks(
    client, session, two_interests, ai_on, embedded_titles, monkeypatch
):
    """The best picks of each interest are shared out: under every video of a
    channel the same few would be passed over again and again."""
    _known_channels(session)

    def picks(yt_id: str) -> list[str]:
        meta = {
            "id": yt_id,
            "title": STREAM_TITLE,
            "channel": "Flo",
            "channel_url": "https://www.youtube.com/@flo",
        }
        monkeypatch.setattr(
            stream_preview, "extract_stream_preview_meta", lambda url: meta
        )
        res = client.get("/api/preview/related", params={"url": _yt(yt_id)})
        return [i["id"] for i in res.json()["items"] if i["channel"] in _INTERESTS]

    lists = [picks(f"floxxup{n:04d}") for n in range(4)]
    assert all(len(ids) >= 6 for ids in lists)
    assert len({frozenset(ids[:4]) for ids in lists}) == 4, lists
    assert picks("floxxup0000") == lists[0]


def test_two_downloads_do_not_have_the_same_other_picks(
    client, session, add_video, two_interests, ai_on
):
    _known_channels(session)
    for channel, topic in (("Cook", "cooking"), ("Tech", "tech")):
        for n in range(12):
            video = add_video(
                title=f"{channel} kept {n}",
                channel=channel,
                yt_id=f"{channel.lower()}kept{n:03d}",
            )
            _embed(session, video, _doc(topic, channel, n))
    # Alike in all but their ids, so nothing else can set their lists apart.
    playing = [
        add_video(title="Map", channel="Flo", yt_id=f"flodownl{n:03d}")
        for n in range(4)
    ]
    for video in playing:
        _embed(session, video, _doc("cs", "Flo"))
    lists = [
        [v["title"] for v in _related(client, video) if v["channel"] in _INTERESTS]
        for video in playing
    ]
    assert all(len(titles) >= 6 for titles in lists)
    assert len({frozenset(titles[:4]) for titles in lists}) == 4, lists
    # Picks, in which the interests take turns, not videos at random to fill up.
    assert all(
        {t.split()[0] for t in titles[:2]} == {"Cook", "Tech"} for titles in lists
    )


def test_without_ai_the_channel_and_other_interests_share_the_list(
    client, session, stream, two_interests
):
    _known_channels(session)
    channels = _stream_list(client)
    assert channels[0] == "Flo"
    assert len(channels) == 24
    assert 6 <= channels.count("Flo") <= 12, channels


def test_a_library_video_of_a_channel_hardly_watched_gets_a_handful_too(
    client, session, add_video, two_interests, ai_on
):
    def download(channel: str, topic: str, count: int):
        for n in range(count):
            video = add_video(
                title=f"{channel} {n}",
                channel=channel,
                yt_id=f"{channel.lower()[:5]:x<5}lib{n:03d}",
            )
            _embed(session, video, _doc(topic, channel, n))
        return video

    source = download("Flo", "cs", 1)
    # More of one channel than the nearest videos that are looked at.
    for n in range(210):
        video = add_video(title=f"Flo {n}", channel="Flo", yt_id=f"flomany{n:04d}")
        _embed(session, video, _doc("cs", "Flo", n))
    for name in _GAME_CHANNELS:
        download(name, "cs", 6)
    download("Cook", "cooking", 12)
    download("Tech", "tech", 12)

    def page(offset: int, limit: int) -> list[dict]:
        res = client.get(
            f"/api/videos/{source.id}/related",
            params={"limit": limit, "offset": offset},
        )
        assert res.status_code == 200, res.text
        return res.json()

    whole = page(0, 24)
    channels = [v["channel"] for v in whole]
    parts = _parts(channels)
    assert len({v["id"] for v in whole}) == 24
    assert parts["own"] <= 5, channels
    assert parts["topic"] >= 7 and parts["others"] >= 7, channels
    # Every page is a slice of the same list.
    assert [v["id"] for o in (0, 8, 16) for v in page(o, 8)] == [v["id"] for v in whole]


def test_a_restricted_members_stream_list_has_only_their_channels(
    client,
    member_client,
    member_user,
    session,
    stream,
    ai_on,
    embedded_titles,
):
    _known_channels(session)
    res = client.put(
        f"/api/users/{member_user.id}/allowed-channels",
        json={
            "channels": [
                {"url": f"https://www.youtube.com/@{name.lower()}", "name": name}
                for name in ("Flo", "Blast")
            ]
        },
    )
    assert res.status_code == 200, res.text
    channels = _stream_list(member_client)
    assert len(channels) == 24
    assert set(channels) == {"Flo", "Blast"}


def test_a_list_is_full_whatever_the_viewer_watched_or_filters_out(
    client, session, add_video, set_watch, admin_user, stream, ai_on, embedded_titles
):
    """What Recommended leaves out comes back when a list would run short."""
    _known_channels(session, listed=False)
    everything = _stream_list(client)
    assert len(everything) == 24
    for changes in ({"max_age_days": 7}, {"min_minutes": 30}, {"use_catalogs": False}):
        values = tuning.Tuning(**changes)
        tuning.save(
            session, admin_user.id, tuning.Selection(active="custom", custom=values)
        )
        channels = _stream_list(client)
        assert len(channels) == 24, changes
        assert set(_GAME_CHANNELS) <= set(channels[:12]), (changes, channels)


def test_watched_videos_come_after_the_ones_that_are_not(
    client, session, stream, admin_user, ai_on, embedded_titles
):
    _known_channels(session)
    for n in range(8):
        # Blast's are watched; Coop's and Pgl's are not.
        history.record_stream_watch(
            session,
            admin_user.id,
            url=_yt(f"blastup{n:04d}"),
            title="",
            channel="Blast",
            channel_url="https://www.youtube.com/@blast",
            position_sec=600,
            duration_sec=600,
            finished=True,
        )
    channels = _stream_list(client)
    assert len(channels) == 24
    first = {c: channels.index(c) for c in _GAME_CHANNELS if c in channels}
    assert first["Coop"] < 5 and first["Pgl"] < 5
    assert first.get("Blast", 24) > max(first["Coop"], first["Pgl"])


def test_the_whole_text_counts_too_for_a_stream_of_an_unlisted_channel(
    client, session, stream, two_interests, ai_on, monkeypatch
):
    """Nothing is stored for it, so both of its texts are embedded: a hype title
    does not make it about whatever has titles like it."""
    asked: list[str] = []

    def embed(text):
        asked.append(text)
        return _vector(hype=1.0) if text == STREAM_TITLE else _vector(cs=1.0)

    monkeypatch.setattr("app.services.discovery.topics.embed_query", embed)
    _known_channels(session, listed=False)
    _catalog(session, "Hype", _uploads("Hype", "scams", 8, hype=2.0))
    channels = _stream_list(client)
    assert len(asked) == 2 and "Thanks for watching!" in asked[0]
    assert len(channels) == 24
    assert "Hype" not in channels[:12], channels


def test_nobody_waits_twice_for_a_busy_ai_server(
    client, session, stream, two_interests, ai_on, monkeypatch
):
    _known_channels(session)
    asked: list[str] = []
    release = threading.Event()

    def stuck(text):
        asked.append(text)
        release.wait(10)
        return _vector(cs=1.0)

    monkeypatch.setattr("app.services.discovery.topics.embed_query", stuck)
    monkeypatch.setattr(stream_related, "_EMBED_WAIT_SEC", 0.2)
    try:
        _stream_list(client)
        started = time.perf_counter()
        monkeypatch.setattr(stream_related, "_EMBED_WAIT_SEC", 5.0)
        _stream_list(client)
        assert time.perf_counter() - started < 4
        assert asked == [STREAM_TITLE]
    finally:
        release.set()
        embedder = current().discovery.text_embedder
        assert embedder is not None
        embedder.join(10)
    # It came back in the end, and is there for the next time.
    assert _parts(_stream_list(client))["stray"] == 0
    assert asked == [STREAM_TITLE]


def test_vectors_nothing_can_be_compared_with_are_as_good_as_none(
    client, session, stream, two_interests, ai_on, monkeypatch
):
    """The embed model was changed: only the stream's texts are of the new one."""
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query", lambda _text: [1.0, 0.0, 0.0]
    )
    _known_channels(session, listed=False)
    channels = _stream_list(client)
    assert channels and set(channels) <= {"Cook", "Tech"}


# --- An interest that many channels cover ---------------------------------------


def _chess(n: int = 0, **extra: float) -> list[float]:
    """A video about chess, found on YouTube: not a word on its channel."""
    vec = np.asarray(_vector(chess=1.0, **extra), dtype=np.float32)
    vec[-1] = 0.02 * n
    return (vec / np.linalg.norm(vec)).tolist()


def _chess_channels(
    session, user, title: str = "Game {n}", minutes: float = 10, **extra
) -> None:
    """Found videos about chess, each from a channel of its own ("Club")."""
    for n in range(24):
        _discovered(
            session,
            user,
            f"clubvide{n:03d}",
            title.format(n=n),
            f"Club {n}",
            _chess(n, **extra),
            duration=60 * minutes,
        )


def _watched_chess(session, add_video, set_watch, user, count: int, days_ago: int):
    for n in range(count):
        _watched(
            session,
            add_video,
            set_watch,
            user,
            _chess(n),
            channel=f"Club of old {n}",
            title=f"Chess {n}",
            yt_id=f"chesswatc{n:02d}",
            days_ago=days_ago + n,
        )


def _watched_once(session, add_video, set_watch, user, chess: float) -> None:
    """A recent watch that belongs to no interest, and is a little like chess:
    more than anything else watched lately."""
    _watched(
        session,
        add_video,
        set_watch,
        user,
        _vector(shared=1.0, chess=chess),
        channel="Once",
        title="One of a kind",
        yt_id="oneofakind1",
        days_ago=2,
    )


@pytest.fixture(
    params=[0.0, 0.3], ids=["nothing-like-it-since", "one-a-little-like-it"]
)
def older_interest(request, session, add_video, set_watch, admin_user):
    """The viewer watched chess half a year ago, and none since. The recent watch
    that is most like it is any, or one that belongs to no interest."""
    _watched_chess(session, add_video, set_watch, admin_user, 4, days_ago=200)
    if request.param:
        _watched_once(session, add_video, set_watch, admin_user, request.param)


def _by_kind(channels: list[str]) -> Counter[str]:
    """How many places each kind of channel has."""
    kinds = {"Flo": "own"} | dict.fromkeys(_GAME_CHANNELS, "game")
    return Counter(kinds.get(c, c.split()[0].lower()) for c in channels)


def _take_turns(channels: list[str]) -> bool:
    """Whether chess has as many places as each other interest."""
    places = _by_kind(channels)
    turns = [places[kind] for kind in ("club", "cook", "tech")]
    return min(turns) >= 3 and max(turns) - min(turns) <= 1


def test_an_older_interest_has_one_turn_not_one_for_each_channel(
    client,
    session,
    admin_user,
    stream,
    two_interests,
    older_interest,
    ai_on,
    embedded_titles,
):
    """Every channel that covers it is one the viewer does not know."""
    _known_channels(session)
    _chess_channels(session, admin_user)
    channels = _stream_list(client)
    assert _take_turns(channels), channels


def test_picks_like_one_watch_have_one_turn_between_them(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    two_interests,
    ai_on,
    embedded_titles,
):
    """One watch is no interest yet, and Horde finds as much like it."""
    _watched_chess(session, add_video, set_watch, admin_user, 1, days_ago=2)
    open_to_new = tuning.Tuning.model_validate({"strictness": {"new": 20}})
    tuning.save(
        session, admin_user.id, tuning.Selection(active="custom", custom=open_to_new)
    )
    _known_channels(session)
    _chess_channels(session, admin_user)
    channels = _stream_list(client)
    assert _take_turns(channels), channels


def test_a_typed_interest_has_one_turn_too(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    two_interests,
    ai_on,
    monkeypatch,
):
    _watched_once(session, add_video, set_watch, admin_user, 0.3)
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query",
        lambda text: _vector(chess=1.0) if "chess" in text else _vector(cs=1.0),
    )
    res = client.post(
        "/api/discover/topics", json={"kind": "interest", "text": "chess openings"}
    )
    assert res.status_code == 200, res.text
    _known_channels(session)
    _chess_channels(session, admin_user, "Chess openings: game {n}")
    channels = _stream_list(client)
    assert _take_turns(channels), channels


def test_without_ai_an_older_interest_has_one_turn_as_well(
    client, session, admin_user, stream, two_interests, monkeypatch
):
    """Then it is known by the searches that were made for it."""
    _known_channels(session)
    _chess_channels(session, admin_user)
    for hit in session.exec(select(DiscoveryHit)).all():
        hit.era = "throwback"
        session.add(hit)
    session.commit()
    channels = _stream_list(client)
    assert _take_turns(channels), channels


def _stream_text(session, vector: list[float]) -> None:
    """What the stream's whole text says (``vector``)."""
    row = session.exec(
        select(ChannelCatalogEmbedding)
        .join(
            ChannelCatalogVideo,
            col(ChannelCatalogEmbedding.catalog_video_id)
            == col(ChannelCatalogVideo.id),
        )
        .where(ChannelCatalogVideo.yt_id == STREAM_ID)
    ).one()
    row.vector = embeddings.pack_vector(vector)
    session.add(row)
    session.commit()
    current().discovery.vectors.changed()


def test_a_title_that_reads_like_an_older_interest_is_not_about_it(
    client,
    session,
    admin_user,
    stream,
    two_interests,
    older_interest,
    ai_on,
    monkeypatch,
):
    """A clip of a game titled "CHECKMATE! One last move for the crown" is, to an
    embed model, as close to chess as to other clips of the game."""
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query",
        lambda _text: _vector(cs=0.3, hype=1.0),
    )
    _known_channels(session)
    _stream_text(session, _doc("cs", "Flo", hype=0.8))
    _chess_channels(session, admin_user, hype=0.5)
    channels = _stream_list(client)
    assert _take_turns(channels), channels
    assert _by_kind(channels)["game"] >= 7, channels
    assert set(channels[:LEAD]) <= {"Flo", *_GAME_CHANNELS}, channels
    # Nor is it next to the topic, which would put it first under every video.
    first = set()
    for n in range(12):
        mix = related_mix.RelatedMix(
            session,
            Viewer(admin_user.id, current().discovery),
            key=f"video {n}",
            channel="Flo",
            channel_url=None,
            vectors=[_doc("cs", "Flo", hype=0.8), _vector(cs=0.3, hype=1.0)],
        )
        first.add(mix.others()[0].channel.split()[0])
    assert first >= {"Cook", "Tech"}, first


def test_found_videos_the_viewer_filters_out_are_not_the_topic_either(
    client, session, admin_user, stream, two_interests, ai_on, monkeypatch
):
    """Recommended does not rank them, so nothing says what they were found
    for: only that it was something else the viewer watches."""
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query",
        lambda _text: _vector(cs=0.3, hype=1.0),
    )
    no_shorts = tuning.Selection(active="custom", custom=tuning.Tuning(min_minutes=5))
    tuning.save(session, admin_user.id, no_shorts)
    _known_channels(session, game_elsewhere=False)
    _stream_text(session, _doc("cs", "Flo", hype=0.8))
    _chess_channels(session, admin_user, minutes=1, hype=0.5)
    channels = _stream_list(client)
    assert len(channels) == 24
    assert _by_kind(channels)["club"] == 0, channels


def test_a_video_about_an_older_interest_has_its_picks_as_the_topic(
    client,
    session,
    admin_user,
    stream,
    two_interests,
    older_interest,
    ai_on,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query", lambda _text: _vector(chess=1.0)
    )
    _known_channels(session)
    _stream_text(session, _doc("chess", "Flo"))
    _chess_channels(session, admin_user)
    channels = _stream_list(client)
    assert _by_kind(channels)["club"] >= 7, channels
    assert channels[1].startswith("Club"), channels


def test_channels_with_links_of_their_own_can_cover_an_older_interest(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    two_interests,
    ai_on,
    monkeypatch,
):
    """Uploads of one channel are alike for their links. How much its picks
    are alike is told by those of different channels, or no video of another
    channel would seem to be about it."""
    monkeypatch.setattr("app.services.discovery.topics.embed_query", lambda _text: None)
    for n in range(4):
        _watched(
            session,
            add_video,
            set_watch,
            admin_user,
            _vector(cs=1.0),
            channel=f"Old game {n}",
            title=f"Old match {n}",
            yt_id=f"oldmatchv{n:02d}",
            days_ago=200 + n,
        )
    _catalog(
        session,
        "Flo",
        [(STREAM_ID, STREAM_TITLE, 0, _doc("cs", "Flo"))] + _uploads("Flo", "cs", 40),
    )
    _catalog(session, "Cook", _uploads("Cook", "cooking", 14))
    _catalog(session, "Tech", _uploads("Tech", "tech", 14))
    for name in _GAME_CHANNELS:
        # Close enough to the old watches to be what that interest is about.
        links = {f"{name}_links": 1.4}
        _catalog(session, name, _uploads(name, "cs", 8, **links))
    channels = _stream_list(client)
    assert _by_kind(channels)["game"] >= 7, channels


def test_a_download_is_not_about_an_older_interest_for_its_title_either(
    client, session, add_video, two_interests, older_interest, ai_on
):
    def download(channel: str, n: int, vector: list[float]):
        video = add_video(
            title=f"{channel} {n}",
            channel=channel,
            yt_id=f"{channel.lower().replace(' ', '')[:7]:x<8}{n:03d}",
        )
        _embed(session, video, vector)
        return video

    source = download("Flo", 0, _doc("cs", "Flo", hype=0.8))
    for name in _GAME_CHANNELS:
        for n in range(6):
            download(name, n, _doc("cs", name, n))
    for n in range(12):
        download("Cook", n, _doc("cooking", "Cook", n))
        download("Tech", n, _doc("tech", "Tech", n))
    for n in range(24):
        download(f"Club {n}", n, _chess(n, hype=0.9))
    channels = [v["channel"] for v in _related(client, source)]
    assert _take_turns(channels), channels
    assert _by_kind(channels)["game"] >= 7, channels
    assert set(channels[:LEAD]) <= set(_GAME_CHANNELS), channels


def test_found_videos_embedded_by_another_model_do_not_break_a_list(
    client, session, admin_user, two_interests, add_video, ai_on
):
    """The embed model was changed, and only the library has its vectors yet. A
    typed interest finds videos by their words, whatever their vectors."""
    res = client.post(
        "/api/discover/topics", json={"kind": "interest", "text": "chess openings"}
    )
    assert res.status_code == 200, res.text
    for n in range(24):
        _discovered(
            session,
            admin_user,
            f"oldmodel{n:03d}",
            f"Chess openings: game {n}",
            f"Club {n}",
            [1.0, 0.0, 0.01 * n],
        )
    for n in range(12):
        for channel, topic in (("Cook", "cooking"), ("Tech", "tech"), ("Blast", "cs")):
            video = add_video(
                title=f"{channel} {n}",
                channel=channel,
                yt_id=f"{channel.lower():x<6}new{n:02d}",
            )
            _embed(session, video, _doc(topic, channel, n))
    source = add_video(title="Map", channel="Flo", yt_id="flosource01")
    _embed(session, source, _doc("cs", "Flo"))
    channels = [v["channel"] for v in _related(client, source)]
    # Laid out in its parts, and not just the nearest first.
    assert channels[:LEAD] == ["Blast"] * LEAD, channels
    assert {"Cook", "Tech"} <= set(channels[:12]), channels


def _found(session, user, prefix: str, topic: str, count: int, seed: str = "q"):
    """Found videos on ``topic``, each of a channel of its own (``prefix`` n),
    by a search for an interest from a while back."""
    for n in range(count):
        vec = np.asarray(_vector(**{topic: 1.0}))
        vec[-1] = 0.02 * n
        row = _discovered(
            session,
            user,
            f"{prefix.lower():x<8}{n:03d}",
            f"{prefix} {n}",
            f"{prefix} {n}",
            (vec / np.linalg.norm(vec)).tolist(),
            duration=600,
        )
        hit = session.exec(
            select(DiscoveryHit).where(DiscoveryHit.discovery_video_id == row.id)
        ).one()
        hit.era, hit.seed = "throwback", seed
        session.add(hit)
    session.commit()


def test_going_back_to_an_older_interest_finds_it_as_the_topic(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    two_interests,
    older_interest,
    ai_on,
    monkeypatch,
):
    """One watch of it lately, and it is no older interest any more. What was
    found for it is not put down to another older one, which it does not fit."""
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query", lambda _text: _vector(chess=1.0)
    )
    for n in range(4):
        _watched(
            session,
            add_video,
            set_watch,
            admin_user,
            _vector(scams=1.0),
            channel=f"Fraud of old {n}",
            title=f"Fraud of old {n}",
            yt_id=f"fraudofol{n:02d}",
            days_ago=220 + n,
        )
    _watched(
        session,
        add_video,
        set_watch,
        admin_user,
        (np.asarray(_vector(chess=1.0, hype=1.0)) / np.sqrt(2)).tolist(),
        channel="Back",
        title="Back to chess",
        yt_id="backtochess",
        days_ago=1,
    )
    _known_channels(session)
    _stream_text(session, _doc("chess", "Flo"))
    _found(session, admin_user, "Club", "chess", 16)
    _found(session, admin_user, "Fraud", "scams", 48)
    channels = _stream_list(client)
    # The clubs' videos, not only the ones that were watched.
    assert sum(c.startswith("Club ") and "old" not in c for c in channels) >= 7, (
        channels
    )


def test_two_older_interests_have_a_turn_each_without_ai(
    client, session, admin_user, stream, two_interests
):
    _known_channels(session)
    _found(session, admin_user, "Club", "chess", 16, seed="chess openings")
    _found(session, admin_user, "Knit", "hype", 16, seed="knitting")
    places = _by_kind(_stream_list(client))
    assert places["club"] >= 3 and places["knit"] >= 3, places


def test_a_broad_typed_interest_does_not_take_the_videos_own_topic(
    client, session, admin_user, stream, two_interests, ai_on, embedded_titles
):
    """It matches the videos of the game too. Most of what it matches is about
    another one, so the video is not about it: they still are on its topic."""
    res = client.post(
        "/api/discover/topics", json={"kind": "interest", "text": "esports"}
    )
    assert res.status_code == 200, res.text
    _known_channels(session, game_elsewhere=False)
    for name in _GAME_CHANNELS:
        rows = _uploads(name, "cs", 8)
        _catalog(session, name, [(y, f"{t} esports", d, v) for y, t, d, v in rows])
    for n in range(80):
        _discovered(
            session,
            admin_user,
            f"leaguevid{n:02d}",
            f"League esports {n}",
            f"League {n}",
            _chess(n // 2),
        )
    channels = _stream_list(client)
    places = _by_kind(channels)
    assert places["game"] >= 9 and places["own"] <= 5, channels


def test_old_favourites_on_the_topic_are_not_something_else(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    two_interests,
    ai_on,
    embedded_titles,
):
    _known_channels(session, game_elsewhere=False)
    for n in range(6):
        yt_id = f"favourite{n:02d}"
        _discovered(session, admin_user, yt_id, f"Fav {n}", f"Fav {n}", _vector(cs=1.0))
        history.record_stream_watch(
            session,
            admin_user.id,
            url=_yt(yt_id),
            title=f"Fav {n}",
            channel=f"Fav {n}",
            channel_url=f"https://www.youtube.com/@fav{n}",
            position_sec=600,
            duration_sec=600,
            finished=True,
        )
    for row in session.exec(select(UserStreamState)).all():
        row.last_watched_at = datetime.now(UTC) - timedelta(days=100)
        session.add(row)
    session.commit()
    channels = _stream_list(client)
    # On the topic: right after the channel's own, and not nearly half of the rest.
    assert channels[1].startswith("Fav "), channels
    others = [c for c in channels if c in _INTERESTS]
    assert len(others) >= 10, channels


# --- Scrolling on ----------------------------------------------------------------


def _page(client, cursor: str | None = None, limit: int = 24, url: str = "") -> dict:
    params = {"url": url or _yt(STREAM_ID), "limit": limit}
    if cursor:
        params["cursor"] = cursor
    res = client.get("/api/preview/related", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def test_a_streams_list_goes_on_for_as_long_as_there_are_videos(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session)
    pages = [_page(client)]
    while pages[-1]["next_cursor"] and len(pages) < 10:
        assert len(pages[-1]["items"]) == 24
        pages.append(_page(client, pages[-1]["next_cursor"]))
    assert pages[-1]["next_cursor"] is None
    ids = [i["id"] for page in pages for i in page["items"]]
    assert len(set(ids)) == len(ids)
    # Everything there is: the stream's channel, the game's, the viewer's
    # interests, the look-alike, and at last what they have watched.
    assert len(ids) == 40 + 24 + 28 + 8 + 10
    # Pages of any size are slices of the one list.
    small = _page(client, limit=10)
    assert [i["id"] for i in small["items"]] == ids[:10]
    second = _page(client, small["next_cursor"], limit=10)
    assert [i["id"] for i in second["items"]] == ids[10:20]


def test_a_forged_place_in_a_list_is_refused(client, session, stream):
    params = {"url": _yt(STREAM_ID), "cursor": "nonsense"}
    res = client.get("/api/preview/related", params=params)
    assert res.status_code == 400
    assert res.json()["code"] == "invalid_cursor"


def test_a_list_ends_somewhere(
    client, session, stream, two_interests, ai_on, embedded_titles, monkeypatch
):
    """Each page is laid out from the first place on: not without end."""
    monkeypatch.setattr(related_mix, "MOST_PLACES", 30)
    _known_channels(session)
    first = _page(client)
    last = _page(client, first["next_cursor"])
    assert len(last["items"]) == 6 and last["next_cursor"] is None


def test_the_list_of_a_downloaded_video_asks_youtube_nothing(
    client, session, add_video, two_interests, ai_on, embedded_titles, monkeypatch
):
    """A download's page goes on with videos that are not downloaded: what it
    is about is known."""

    def asked(_url):
        raise AssertionError("YouTube was asked")

    monkeypatch.setattr(stream_preview, "extract_stream_preview_meta", asked)
    _known_channels(session)
    add_video(
        title=STREAM_TITLE,
        channel="Flo",
        channel_url="https://www.youtube.com/@flo",
        yt_id=STREAM_ID,
    )
    items = _page(client)["items"]
    assert len(items) == 24 and STREAM_ID not in {i["id"] for i in items}
    parts = _parts([i["channel"] for i in items])
    assert parts["own"] <= 5 and parts["topic"] >= 7, parts


def test_the_next_pages_of_a_live_streams_list_ask_youtube_nothing(
    client, session, stream, two_interests, ai_on, embedded_titles, monkeypatch
):
    """A live stream is looked up anew each time it is opened. yt-dlp adds
    the time to its title, which is another title a minute later."""
    asked: list[str] = []

    def meta(url):
        asked.append(url)
        return {
            "id": STREAM_ID,
            "title": f"{STREAM_TITLE} 2026-12-22 14:0{len(asked)}",
            "channel": "Flo",
            "channel_url": "https://www.youtube.com/@flo",
            "description": "",
            "is_live": True,
        }

    monkeypatch.setattr(stream_preview, "extract_stream_preview_meta", meta)
    monkeypatch.setattr(stream_related, "live_now_on_channel", lambda url: [])
    _known_channels(session)
    first = _page(client)
    _page(client, first["next_cursor"])
    assert len(asked) == 1
    assert len(embedded_titles) == 1
    # Opened again, it is looked up again.
    _page(client)
    assert len(asked) == 2


def test_a_download_without_a_channel_is_looked_up(client, session, add_video, stream):
    """Its channel's videos could not be told from the others' otherwise."""
    video = add_video(title=STREAM_TITLE, channel="Flo", yt_id=STREAM_ID)
    video.channel = None
    session.add(video)
    session.commit()
    assert stream_related.downloaded_meta(STREAM_ID) is None


def test_a_page_reads_its_videos_together(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    """And not one query after another for each: a long list would take
    seconds."""
    _known_channels(session)
    _page(client)
    cursor = _page(client, limit=48)["next_cursor"]
    asked: list[str] = []

    def note(_conn, _cur, statement, *_args):
        asked.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        _page(client, cursor, limit=48)
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)
    assert len(asked) < 60, len(asked)


# --- Entries as they are now, not as they were ranked --------------------------


def test_a_ranking_kept_for_a_while_lists_what_is_there_now(
    client, session, add_video, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session)

    def items() -> dict[str, dict]:
        res = client.get("/api/preview/related", params={"url": _yt(STREAM_ID)})
        return {i["id"]: i for i in res.json()["items"]}

    before = items()
    game = [k for k, i in before.items() if i["channel"] in _GAME_CHANNELS]
    downloaded, waiting, unplayable = game[:3]
    copy = add_video(title="Got it", channel="Blast", yt_id=downloaded)
    add_video(title="In review", channel="Blast", yt_id=waiting, needs_review=True)
    row = session.exec(
        select(ChannelCatalogVideo).where(ChannelCatalogVideo.yt_id == unplayable)
    ).one()
    session.add(
        ChannelCatalogSkip(
            catalog_id=row.catalog_id, yt_id=unplayable, reason="members_only"
        )
    )
    session.commit()

    after = items()
    assert after[downloaded]["in_library"] is True
    assert after[downloaded]["video_id"] == copy.id
    assert after[waiting]["in_library"] is False
    assert unplayable not in after
    assert len(after) == 24


def test_a_download_deleted_since_the_ranking_is_left_out(
    client, session, add_video, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session)
    kept = add_video(title="Kept", channel="Blast", yt_id="kept0000001")
    gone = add_video(title="Gone", channel="Coop", yt_id="gone0000001")
    for n, video in enumerate((kept, gone)):
        _embed(session, video, _doc("cs", video.channel, n))
    ranked = related_mix.ranked_feed

    def items():
        return {i["title"] for i in _page(client)["items"]}

    feeds: list = []

    def same(*args, **kwargs):
        """The ranking kept from before."""
        if not feeds:
            feeds.append(ranked(*args, **kwargs))
        return feeds[0]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(related_mix, "ranked_feed", same)
        assert {"Kept", "Gone"} <= items()
        delete_video_cascade(session, gone, delete_files=False)
        after = items()
    assert "Kept" in after and "Gone" not in after


def test_the_channels_uploads_are_listed_when_nothing_can_be_ranked(
    client, session, add_video, stream, ai_on, embedded_titles, monkeypatch
):
    _known_channels(session)
    source = add_video(title="Flo here", channel="Flo", yt_id="flohere0001")
    add_video(title="Flo there", channel="Flo", yt_id="flothere001")

    def broken(*_args, **_kwargs):
        raise RuntimeError("no ranking")

    monkeypatch.setattr(related_mix, "ranked_feed", broken)
    assert _stream_list(client) == ["Flo"] * 24
    res = client.get(f"/api/videos/{source.id}/related", params={"limit": 8})
    assert res.status_code == 200
    assert [v["title"] for v in res.json()] == ["Flo there"]


def test_the_next_part_is_one_of_the_channels_places(
    client, session, stream, two_interests, ai_on, embedded_titles
):
    _known_channels(session, listed=False)
    _catalog(
        session,
        "Flo",
        [("flopart0002", "Rank up | Silver Climb #2", 1, _doc("cs", "Flo"))]
        + [(STREAM_ID, "Rank up | Silver Climb #1", 2, _doc("cs", "Flo"))]
        + _uploads("Flo", "cs", 40),
    )
    res = client.get("/api/preview/related", params={"url": _yt(STREAM_ID)})
    items = res.json()["items"]
    assert items[0]["id"] == "flopart0002"
    assert [i["channel"] for i in items].count("Flo") <= 5
    assert items[1]["channel"] in _GAME_CHANNELS


# --- Parental controls ---------------------------------------------------------


@pytest.mark.parametrize("ranked", [True, False])
def test_a_download_of_a_channel_named_like_an_allowed_one_is_not_listed(
    client,
    member_client,
    member_user,
    session,
    add_video,
    stream,
    ai_on,
    embedded_titles,
    monkeypatch,
    ranked,
):
    """A library video's channel is told by its URL when it has one, as on its
    own page: anyone can name a channel like an allowed one."""
    _known_channels(session)
    for title, url in (("Theirs", "@flo"), ("Not theirs", "@flo-reuploads")):
        video = add_video(
            title=title,
            channel="Flo",
            channel_url=f"https://www.youtube.com/{url}",
            yt_id=f"{title[:3].lower()}video{len(url):03d}",
        )
        _embed(session, video, _doc("cs", "Flo"))
    flo = {"url": "https://www.youtube.com/@flo", "name": "Flo"}
    res = client.put(
        f"/api/users/{member_user.id}/allowed-channels", json={"channels": [flo]}
    )
    assert res.status_code == 200, res.text
    if not ranked:
        monkeypatch.setattr(related_mix, "ranked_feed", lambda *_a, **_k: 1 / 0)
    res = member_client.get("/api/preview/related", params={"url": _yt(STREAM_ID)})
    titles = [i["title"] for i in res.json()["items"]]
    assert "Theirs" in titles and "Not theirs" not in titles


def test_the_channels_a_member_may_watch_are_worked_out_once():
    """They are asked for once for every video Horde knows of."""
    allowed = parental.AllowList(
        (parental.AllowedChannel("https://www.youtube.com/@flo", "Flo"),)
    )
    for name in ("urls", "raw_urls", "names", "names_without_url"):
        assert getattr(allowed, name) is getattr(allowed, name)


# --- Library videos ------------------------------------------------------------


def _related(client, video, limit: int = 24) -> list[dict]:
    res = client.get(f"/api/videos/{video.id}/related", params={"limit": limit})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.parametrize("embedded", [True, False])
def test_imports_without_a_channel_are_not_one_channel(
    client, session, add_video, two_interests, ai_on, embedded
):
    trip = [
        add_video(
            title=f"Trip {n}", channel=None, yt_id=f"tripclip{n:03d}", tags=["alps"]
        )
        for n in range(8)
    ]
    for n in range(12):
        video = add_video(title=f"Cook {n}", channel="Cook", yt_id=f"cookmore{n:03d}")
        _embed(session, video, _doc("cooking", "Cook", n))
    if embedded:
        for n, video in enumerate(trip):
            _embed(session, video, _vector(hype=1.0, tech=0.02 * n))
    titles = [v["title"] for v in _related(client, trip[0])]
    # All of the trip, in the topic's places, not seven "from the channel".
    assert sum(t.startswith("Trip") for t in titles[:12]) == 7, titles
    assert titles[0].startswith("Trip")


def test_a_renamed_channel_is_still_one_channel_in_the_library(
    client, session, add_video, two_interests, ai_on
):
    url = "https://www.youtube.com/@flo"
    for name, count in (("Flo", 20), ("FloTV", 20)):
        for n in range(count):
            source = add_video(
                title=f"{name} {n}",
                channel=name,
                channel_url=url,
                yt_id=f"{name.lower():x<6}ren{n:02d}",
            )
            _embed(session, source, _doc("cs", "Flo", n))
    for name in _GAME_CHANNELS:
        for n in range(6):
            video = add_video(title="x", channel=name, yt_id=f"{name:x<6}ren{n:02d}")
            _embed(session, video, _doc("cs", name, n))
    channels = [v["channel"] for v in _related(client, source)]
    # A quarter: the other interests have no downloads to list.
    assert channels.count("Flo") + channels.count("FloTV") <= 7, channels
    assert set(_GAME_CHANNELS) <= set(channels)


def test_what_is_said_in_a_video_tells_its_topic_from_its_channels_links(
    client, session, add_video, two_interests, ai_on
):
    def download(channel: str, topic: str, count: int, **extra: float):
        for n in range(count):
            video = add_video(
                title=f"{channel} {n}",
                channel=channel,
                yt_id=f"{channel.lower()[:5]:x<5}cap{n:03d}",
            )
            _embed(session, video, _doc(topic, channel, n, **extra))
        return video

    source = download("Flo", "cs", 10)
    for name in _GAME_CHANNELS:
        download(name, "cs", 6)
    download("Scam", "scams", 8, Flo_links=0.95)
    # By its description alone the look-alike is the closest ...
    assert "Scam" in [v["channel"] for v in _related(client, source)]
    # ... but not by what is said in it.
    session.add(
        VideoEmbedding(
            video_id=source.id,
            chunk_index=0,
            model="m",
            dim=len(_vector()),
            vector=embeddings.pack_vector(_vector(cs=1.0)),
            content_hash="h",
        )
    )
    session.commit()
    channels = [v["channel"] for v in _related(client, source)]
    assert "Scam" not in channels, channels
    assert set(_GAME_CHANNELS) <= set(channels[:12])


def test_tags_find_the_topic_past_a_channel_with_hundreds_of_downloads(
    client, session, add_video
):
    """Without AI the topic is who shares the tags, from other channels."""
    for n in range(210):
        source = add_video(
            title=f"Flo {n}", channel="Flo", yt_id=f"flotag{n:05d}", tags=["cs"]
        )
    for n in range(12):
        add_video(title="x", channel="Blast", yt_id=f"blasttag{n:03d}", tags=["cs"])
    channels = [v["channel"] for v in _related(client, source)]
    assert channels.count("Blast") == 12, channels[:12]


# --- Measured against what Horde really knows ----------------------------------


def _shared(topic: str, channel: str, n: int = 0) -> list[float]:
    """``_doc`` with the direction an embed model gives all its text, which
    makes any two videos look alike until it is taken off."""
    return _doc(topic, channel, n, shared=2.5)


def _real_library(session, channels: dict[str, tuple[str, int]]) -> None:
    for name, (topic, count) in channels.items():
        rows = [
            (yt_id, title, days, _shared(topic, name, n))
            for n, (yt_id, title, days, _vec) in enumerate(_uploads(name, topic, count))
        ]
        if name == "Flo":
            rows.insert(0, (STREAM_ID, STREAM_TITLE, 0, _shared("cs", "Flo")))
        _catalog(session, name, rows)


@pytest.fixture
def real_reference(monkeypatch, plain_vectors):
    """What all videos share is taken from the videos, as in use."""
    monkeypatch.setattr(closeness, "reference", plain_vectors)
    monkeypatch.setattr(
        "app.services.discovery.topics.embed_query",
        lambda _text: _vector(cs=1.0, shared=1.5),
    )


_GAMES = {name: ("cs", 9) for name in ("Flo", *_GAME_CHANNELS)}


@pytest.mark.parametrize(
    "others",
    [
        {"Cook": ("cooking", 14), "Tech": ("tech", 14), "Scam": ("scams", 14)},
        # Few subjects: the game is a good part of what all videos share.
        {"Cook": ("cooking", 20)},
    ],
)
def test_the_topic_is_found_whatever_else_horde_knows(
    client,
    session,
    add_video,
    set_watch,
    admin_user,
    stream,
    ai_on,
    real_reference,
    others,
):
    _real_library(session, _GAMES | others)
    for n in range(4):
        _watched(
            session,
            add_video,
            set_watch,
            admin_user,
            _shared("cooking", "Cook", n),
            channel="Cook",
            title=f"Cook watched {n}",
            yt_id=f"cookseen{n:03d}",
        )
    channels = _stream_list(client)
    parts = _parts(channels)
    assert len(channels) == 24
    assert parts["own"] <= 5 and parts["topic"] >= 7 and parts["stray"] == 0, channels
    assert parts["others"] >= 7, channels


def test_a_library_about_one_thing_is_not_a_list_of_one_channel(
    client, session, stream, ai_on, real_reference
):
    """Its subject is what all its videos share, so none stands out as being on
    the topic, and a new user has no interests yet: the nearest come in."""
    _real_library(session, {name: ("cs", 20) for name in ("Flo", *_GAME_CHANNELS)})
    channels = _stream_list(client)
    assert len(channels) == 24
    assert channels.count("Flo") <= 9, channels
    assert set(_GAME_CHANNELS) <= set(channels)


# --- Laying a list out --------------------------------------------------------


def _laid_out(
    own: int,
    topic: int,
    others: int,
    shares: Shares,
    places: int,
    placed: int = 0,
    loose: int = 0,
) -> str:
    """The parts of a list, a letter a place: own, topic, elsewhere ("e"),
    loosely related."""
    out = [f"o{-n}" for n in range(1, placed + 1)]

    def add(item: str) -> bool:
        if item in out:
            return False
        out.append(item)
        return True

    arrange(
        [f"o{n}" for n in range(own)],
        [f"t{n}" for n in range(topic)],
        [f"e{n}" for n in range(others)],
        add,
        shares,
        places=places,
        placed=placed,
        loose=[f"l{n}" for n in range(loose)],
    )
    return "".join(item[0] for item in out)


def test_each_part_gets_its_share_and_other_interests_more_further_down():
    for own in (0.25, 0.5, 0.75):
        for others in (0.3, 0.45, 0.6):
            laid = _laid_out(99, 99, 99, Shares(own, others), 24)
            assert len(laid) == 24
            assert laid[0] == "o"
            assert "e" not in laid[:LEAD]
            assert abs(laid.count("e") - others * 24) <= 2, laid
            about = 24 - laid.count("e")
            assert abs(laid.count("o") - own * about) <= 1.5, laid
            assert laid[12:].count("e") > laid[:12].count("e"), laid


def test_a_shorter_list_is_the_start_of_a_longer_one():
    shares = Shares(0.3, 0.45)
    whole = _laid_out(99, 5, 7, shares, 48)
    for places in (1, 3, 8, 24):
        assert _laid_out(99, 5, 7, shares, places) == whole[:places]


def test_a_part_that_runs_out_leaves_its_places_to_the_others():
    shares = Shares(0.25, 0.45)
    assert _laid_out(99, 0, 0, shares, 24) == "o" * 24
    assert _laid_out(0, 0, 99, shares, 24) == "e" * 24
    assert _laid_out(2, 2, 2, shares, 24).count("e") == 2
    assert len(_laid_out(2, 2, 2, shares, 24)) == 6
    # No other interests: the channel still does not take the topic's places.
    assert _laid_out(99, 99, 0, shares, 24).count("o") <= 7


def test_loosely_related_videos_wait_for_the_topic_and_other_interests():
    shares = Shares(0.25, 0.45)
    laid = _laid_out(99, 3, 4, shares, 24, loose=99)
    assert laid.count("t") == 3 and laid.count("e") == 4
    assert laid.index("l") > max(laid.rindex("t"), laid.rindex("e"))
    # The channel does not get all that is left.
    assert laid.count("o") <= 9, laid
    assert "l" not in _laid_out(99, 99, 0, shares, 24, loose=99)
    assert "l" not in _laid_out(99, 0, 99, shares, 24, loose=99)


def test_what_leads_a_list_counts_as_the_channels_places():
    shares = Shares(0.25, 0.45)
    laid = _laid_out(99, 99, 99, shares, 24, placed=3)
    assert laid.startswith("ooo")
    assert "o" not in laid[3:6]


def test_items_not_taken_are_no_places():
    out: list[str] = []

    def add(item: str) -> bool:
        if item in out or item == "hidden":
            return False
        out.append(item)
        return True

    arrange(
        ["a", "a", "b"], ["hidden", "c"], ["b", "d"], add, Shares(0.5, 0.5), places=4
    )
    assert sorted(out) == ["a", "b", "c", "d"]


def test_channels_take_turns_by_closeness():
    close = [(0.40 - 0.001 * n, "Big", f"big{n}") for n in range(20)]
    near = [(0.33, "Other", "other0"), (0.32, "Other", "other1")]
    far = [(0.16, "Far", "far0")]
    order = list(channel_turns(close + near + far))
    assert len(order) == 23
    # Closest first; the second channel comes in once the first has had a few
    # turns, and a far one waits for longer.
    assert order[0] == "big0"
    assert order.index("other0") < 5
    assert 5 < order.index("far0") < 12
    assert [i for i in order if i.startswith("big")] == [f"big{n}" for n in range(20)]
    # Videos without a channel name do not wait for each other.
    nameless = [(0.3 - 0.001 * n, "", f"none{n}") for n in range(9)]
    assert list(channel_turns([*nameless, (0.28, "Other", "other")]))[-1] == "other"


def test_one_watch_is_no_habit_however_short_the_history():
    now = datetime(2026, 12, 21, tzinfo=UTC)

    def watch(channel: str, days_ago: float, engagement: float = 1.0) -> Watch:
        return Watch(
            key=f"{channel}{days_ago}",
            yt_id=None,
            video_id=None,
            title="",
            channel=channel,
            channel_url="",
            watched_at=now - timedelta(days=days_ago),
            engagement=engagement,
            finished=True,
        )

    assert channel_habits([], now) == {}
    assert channel_habits([watch("Flo", 0)], now)["flo"] == pytest.approx(0.2)
    habits = channel_habits(
        [watch("Often", n) for n in range(20)]
        + [watch("Some", n) for n in range(5)]
        + [watch("Flo", 0, 0.35), watch("Long ago", 900)],
        now,
    )
    assert habits["often"] == 1.0
    assert 0.2 < habits["some"] < 0.35
    assert habits["flo"] < 0.05 and habits["long ago"] < 0.05
