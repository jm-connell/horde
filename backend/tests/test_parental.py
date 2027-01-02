"""Parental controls: a member limited to some channels sees nothing else."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlmodel import select

from app.context import current as get_ctx
from app.context import get_paths
from app.models import (
    ChannelAutodownload,
    ChannelCatalog,
    ChannelCatalogVideo,
    DownloadJob,
    DownloadRequester,
    JobStatus,
    UserWatchTime,
    Video,
    VideoComment,
)
from app.services import (
    app_settings,
    follows,
    parental,
    stream_preview,
    ytdlp_extract,
)
from app.services.chat_replay import service as chat_service
from app.services.comments import live as comments_live
from app.services.downloads import staging
from app.services.live.directory import LiveCheck

KIDS_URL = "https://www.youtube.com/@kidscraft"


@pytest.fixture
def library(add_video):
    """One video of an allowed channel, one of another."""
    kids = add_video(
        title="Paper boats",
        channel="Kids Craft",
        channel_url=KIDS_URL,
        yt_id="kidsvideo01",
    )
    other = add_video(
        title="Late night horror",
        channel="Night Frights",
        channel_url="https://www.youtube.com/@nightfrights",
        yt_id="otherviden1",
    )
    return kids, other


def _restrict(client, member_user, channels):
    resp = client.put(
        f"/api/users/{member_user.id}/allowed-channels", json={"channels": channels}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
def restricted(client, member_user, library):
    _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])
    return library


def test_an_admin_sets_and_lifts_the_list(client, member_client, member_user):
    body = _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])
    listed = [{"url": KIDS_URL, "name": "Kids Craft", "also": None}]
    assert body["allowed_channels"] == listed
    # The grants are kept (lifting the list restores them), but the member
    # holds only what stays inside the list.
    assert "download" in body["permissions"]
    me = member_client.get("/api/auth/state").json()["user"]
    assert me["allowed_channels"] == listed
    assert set(me["permissions"]) <= {"offline_download"}

    lifted = client.put(
        f"/api/users/{member_user.id}/allowed-channels", json={"channels": None}
    ).json()
    assert lifted["allowed_channels"] is None
    assert "download" in lifted["permissions"]


def test_the_last_list_is_offered_again(client, member_client, member_user):
    kids = [
        {"url": KIDS_URL, "name": "Kids Craft", "also": None},
        {"url": None, "name": "Home", "also": None},
    ]

    def last():
        users = client.get("/api/users").json()
        return next(u for u in users if u["id"] == member_user.id)[
            "last_allowed_channels"
        ]

    assert last() is None
    _restrict(client, member_user, kids)
    assert last() is None  # in force: allowed_channels says it
    lifted = _restrict(client, member_user, None)
    # Off is off, also for a Horde that does not know of the kept list.
    assert lifted["allowed_channels"] is None
    assert lifted["last_allowed_channels"] == kids
    # Lifting what is lifted keeps it, and the member is not told.
    _restrict(client, member_user, None)
    assert last() == kids
    me = member_client.get("/api/auth/state").json()["user"]
    assert "last_allowed_channels" not in me

    # Nothing of a removed account stays behind.
    assert client.delete(f"/api/users/{member_user.id}").status_code == 204
    assert KIDS_URL not in json.dumps(app_settings.load())


def test_limits_can_be_lifted_when_the_settings_cannot_be_written(
    client, member_user, monkeypatch
):
    _restrict(client, member_user, [{"url": KIDS_URL}])

    def broken(change):
        raise OSError("disk full")

    monkeypatch.setattr(app_settings, "edit", broken)
    assert _restrict(client, member_user, None)["allowed_channels"] is None


@pytest.mark.parametrize("damaged", ["a list", ["a list"], {"2": ["a list"]}])
def test_a_damaged_note_of_the_last_list_is_ignored(client, member_user, damaged):
    assert member_user.id == 2
    app_settings.save({parental.LAST_LISTS: damaged})
    users = client.get("/api/users")
    assert users.status_code == 200
    assert [u["last_allowed_channels"] for u in users.json()] == [None, None]
    # It is replaced by the next one that is lifted.
    _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])
    lifted = _restrict(client, member_user, None)
    assert [c["name"] for c in lifted["last_allowed_channels"]] == ["Kids Craft"]


def _hide(client, member_user, **options):
    """Save what is hidden, with the allowed channel, like the panel does."""
    return client.put(
        f"/api/users/{member_user.id}/allowed-channels",
        json={"channels": [{"url": KIDS_URL, "name": "Kids Craft"}], **options},
    )


def _hidden(body):
    return body["hide_comments"], body["hide_youtube_links"]


def test_what_is_hidden_is_kept_and_applies_only_while_limited(
    client, member_client, member_user
):
    def state():
        return _hidden(member_client.get("/api/auth/state").json()["user"])

    # An older client names no choice: none is made, and nothing is hidden.
    assert _hidden(_hide(client, member_user).json()) == (None, None)
    assert state() == (False, False)
    chosen = _hide(
        client, member_user, hide_comments=True, hide_youtube_links=False
    ).json()
    assert _hidden(chosen) == (True, False)
    assert state() == (True, False)
    # Left out, each stays as it is.
    _hide(client, member_user)
    assert _hidden(_hide(client, member_user, hide_youtube_links=True).json()) == (
        True,
        True,
    )
    # Without limits it is only remembered, for the form.
    assert _hidden(_restrict(client, member_user, None)) == (True, True)
    assert state() == (False, False)

    assert client.delete(f"/api/users/{member_user.id}").status_code == 204
    assert not app_settings.load()[parental.OPTIONS]


def test_limits_do_not_come_on_without_what_was_to_be_hidden(
    client, member_user, monkeypatch
):
    def broken(change):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(app_settings, "edit", broken)
        resp = _hide(client, member_user, hide_comments=True)
    assert resp.status_code == 503
    assert resp.json()["code"] == "settings_not_saved"
    row = next(u for u in client.get("/api/users").json() if u["id"] == member_user.id)
    assert row["allowed_channels"] is None


def test_a_factory_reset_does_not_show_what_was_hidden(
    client, member_client, member_user
):
    _hide(client, member_user, hide_comments=True, hide_youtube_links=False)
    resp = client.post("/api/setup/reset", json={"confirm": "RESET"})
    assert resp.status_code == 200, resp.text
    # The account and its limits are still there.
    me = member_client.get("/api/auth/state").json()["user"]
    assert me["allowed_channels"]
    assert _hidden(me) == (True, False)


def test_a_restored_settings_file_does_not_show_what_was_hidden(
    client, member_client, member_user
):
    _hide(client, member_user, hide_comments=False, hide_youtube_links=False)
    _hide(client, member_user, hide_comments=True)
    # Cut off in the middle, it comes back from the copy of the save before.
    path = get_ctx().paths.data / "app_settings.json"
    path.write_bytes(path.read_bytes()[:40])
    assert member_client.get("/api/auth/state").json()["user"]["hide_comments"]


def test_what_is_hidden_goes_back_when_the_limits_are_not_saved(
    client, member_client, member_user, monkeypatch
):
    _hide(client, member_user, hide_comments=True, hide_youtube_links=True)

    def broken(channels):
        raise RuntimeError("database is locked")

    with monkeypatch.context() as patch:
        patch.setattr(parental, "dump", broken)
        with pytest.raises(RuntimeError):
            _hide(client, member_user, hide_comments=False, hide_youtube_links=False)
    me = member_client.get("/api/auth/state").json()["user"]
    assert _hidden(me) == (True, True)


@pytest.mark.parametrize(
    "damaged", ["yes", {"2": None}, {"2": {}}, {"2": {"hide_comments": 0}}]
)
def test_a_damaged_choice_hides(client, member_client, member_user, damaged):
    assert member_user.id == 2
    _hide(client, member_user)
    app_settings.save({parental.OPTIONS: damaged})
    assert member_client.get("/api/auth/state").json()["user"]["hide_comments"]
    # Saving again repairs it.
    fixed = _hide(client, member_user, hide_comments=False, hide_youtube_links=False)
    assert _hidden(fixed.json()) == (False, False)


def test_hidden_comments_and_live_chat_are_withheld(
    client, member_client, member_user, library, session, monkeypatch
):
    kids, _ = library
    session.add(
        VideoComment(
            video_id=kids.id,
            comment_id="c1",
            author="stranger",
            text="zanzibar",
            position=0,
        )
    )
    session.commit()

    def youtube(*args, **kwargs):
        raise AssertionError("YouTube was asked")

    monkeypatch.setattr(comments_live, "fetch_live", youtube)
    monkeypatch.setattr(chat_service, "read_at", youtube)
    monkeypatch.setattr(get_ctx().live_chat, "read", youtube)
    saved = f"/api/videos/{kids.id}/comments"
    search = {"q": "zanzibar"}

    _hide(client, member_user)
    assert len(member_client.get(saved).json()["items"]) == 1
    # Found through its comment, in the ranking everybody shares.
    for who in (client, member_client):
        assert len(who.get("/api/videos", params=search).json()["items"]) == 1

    _hide(client, member_user, hide_comments=True)
    # As if comments were turned off, and the video had no chat.
    body = member_client.get(saved).json()
    assert (body["status"], body["items"]) == ("off", [])
    assert member_client.get("/api/settings").json()["comments_enabled"] is False
    resp = member_client.get(f"/api/comments/youtube/{kids.youtube_id}")
    assert (resp.status_code, resp.json()["code"]) == (409, "comments_off")
    for path in (
        f"/api/chat-replay/youtube/{kids.youtube_id}",
        f"/api/live/{kids.youtube_id}/chat",
    ):
        resp = member_client.get(path)
        assert resp.status_code == 200, (path, resp.text)
        assert (resp.json()["status"], resp.json()["items"]) == ("none", [])
    # Nor does search find or quote one.
    assert member_client.get("/api/videos", params=search).json()["items"] == []
    # Everybody else still has them.
    assert len(client.get(saved).json()["items"]) == 1
    assert client.get("/api/settings").json()["comments_enabled"] is True


def test_an_admin_cannot_be_restricted(client, admin_user):
    resp = client.put(
        f"/api/users/{admin_user.id}/allowed-channels",
        json={"channels": [{"url": KIDS_URL}]},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "admin_unrestricted"


def test_members_cannot_set_the_list(member_client, member_user):
    resp = member_client.put(
        f"/api/users/{member_user.id}/allowed-channels", json={"channels": None}
    )
    assert resp.status_code == 403


def test_the_library_shows_only_allowed_channels(member_client, restricted):
    kids, other = restricted
    titles = [v["title"] for v in member_client.get("/api/videos").json()["items"]]
    assert titles == ["Paper boats"]
    # Search too, and the channel list.
    found = member_client.get("/api/videos", params={"q": "night"}).json()["items"]
    assert found == []
    channels = [c["channel"] for c in member_client.get("/api/channels").json()]
    assert channels == ["Kids Craft"]

    assert member_client.get(f"/api/videos/{kids.id}").status_code == 200
    # Another channel's video is not there at all.
    for path in (
        f"/api/videos/{other.id}",
        f"/api/videos/{other.id}/stream",
        f"/api/videos/{other.id}/related",
        f"/api/videos/{other.id}/comments",
        f"/api/thumbnails/{other.id}",
    ):
        resp = member_client.get(path)
        assert resp.status_code == 404, path


def test_what_a_browser_kept_is_not_shown_to_the_next_account(
    client, member_client, restricted, session
):
    """Review finding: after a parent had looked at them, the browser showed its
    copies of pictures and subtitles to the child without asking."""
    _kids, other = restricted
    paths = get_paths()
    paths.thumbnails.mkdir(parents=True, exist_ok=True)
    picture = paths.thumbnails / f"{other.id}.jpg"
    picture.write_bytes(b"jpeg")
    media = paths.downloads / other.file_path
    media.parent.mkdir(parents=True, exist_ok=True)
    media.write_bytes(b"video")
    media.with_suffix(".en.vtt").write_text("WEBVTT", encoding="utf-8")
    video = session.get(Video, other.id)
    video.thumbnail_path = str(picture)
    track = media.with_suffix(".en.vtt").relative_to(paths.downloads)
    video.subtitles = json.dumps([{"lang": "en", "path": str(track)}])
    session.add(video)
    session.commit()

    for path in (f"thumbnails/{other.id}", f"videos/{other.id}/subtitles/en"):
        seen = client.get(f"/api/{path}")
        assert seen.status_code == 200, path
        assert seen.headers["cache-control"] == "private, no-cache"
        kept = {"If-None-Match": seen.headers["etag"]}
        again = client.get(f"/api/{path}", headers=kept)
        assert (again.status_code, again.content) == (304, b""), path
        assert member_client.get(f"/api/{path}", headers=kept).status_code == 404
    for path in ("stream", "file"):
        whole = client.get(f"/api/videos/{other.id}/{path}")
        assert whole.status_code == 200, path
        assert whole.headers["cache-control"] == "private, no-cache"


def test_an_unrestricted_member_sees_everything(member_client, library):
    titles = {v["title"] for v in member_client.get("/api/videos").json()["items"]}
    assert titles == {"Paper boats", "Late night horror"}


def test_youtube_search_is_closed(member_client, restricted):
    for path, params in (
        ("/api/youtube/search", {"q": "anything"}),
        ("/api/channels/search", {"q": "anything"}),
        ("/api/follows/preview", {"q": "@someone"}),
    ):
        resp = member_client.get(path, params=params)
        assert resp.status_code == 403, path
    # A channel page outside the list is refused.
    resp = member_client.get(
        "/api/channels/feed", params={"url": "https://www.youtube.com/@nightfrights"}
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "channel_not_allowed"


def test_a_stream_plays_only_from_an_allowed_channel(
    member_client, restricted, monkeypatch
):
    channels = {
        "streamkids1": ("Kids Craft", KIDS_URL),
        "streamnight": ("Night Frights", "https://www.youtube.com/@nightfrights"),
    }

    def meta(url, **_kw):
        yt = url.rsplit("=", 1)[-1]
        name, channel_url = channels[yt]
        return {
            "id": yt,
            "title": "A stream",
            "channel": name,
            "channel_url": channel_url,
        }

    monkeypatch.setattr(stream_preview, "extract_stream_preview_meta", meta)
    other = "https://www.youtube.com/watch?v=streamnight"
    resp = member_client.get("/api/preview/meta", params={"url": other})
    assert resp.status_code == 403
    assert resp.json()["code"] == "channel_not_allowed"
    # Nor can its parts be fetched directly.
    assert (
        member_client.get("/api/preview/subtitles", params={"url": other, "lang": "en"})
    ).status_code == 403
    assert member_client.get("/api/comments/youtube/streamnight").status_code == 403

    kids = "https://www.youtube.com/watch?v=streamkids1"
    assert (
        member_client.get("/api/preview/meta", params={"url": kids}).status_code == 200
    )

    # Its metadata named an allowed channel: its other requests pass the guard.
    async def captions(_request, _url, _lang):
        return b"WEBVTT\n"

    monkeypatch.setattr("app.api.preview.fetch_preview_vtt", captions)
    resp = member_client.get(
        "/api/preview/subtitles", params={"url": kids, "lang": "en"}
    )
    assert resp.status_code == 200


NIGHT_URL = "https://www.youtube.com/@nightfrights"
NASA_ID_URL = "https://youtube.com/channel/UCnasa0000000000000000A"
NASA_HANDLE_URL = "https://www.youtube.com/@NASA"


def test_channels_somebody_subscribes_to_can_be_chosen(
    client, member_client, member_user, admin_user, session, library
):
    """One row a channel: the library's, and what anybody here follows."""
    follows.follow(session, member_user.id, NASA_ID_URL, "NASA")
    follows.follow(session, admin_user.id, NASA_HANDLE_URL, "NASA")
    # Already in the library, under its other address.
    follows.follow(
        session, admin_user.id, "https://www.youtube.com/channel/UCkids", "Kids Craft"
    )
    follows.follow(session, admin_user.id, "https://www.youtube.com/@gone", "Gone")
    follows.unfollow(session, admin_user.id, "https://youtube.com/@gone")

    def listed(who, **params):
        params = {"sort": "alphabetical", "order": "asc", **params}
        rows = who.get("/api/channels", params=params).json()
        return [(r["channel"], r["channel_url"], r["count"]) for r in rows]

    in_library = [("Kids Craft", KIDS_URL, 1), ("Night Frights", NIGHT_URL, 1)]
    assert listed(client) == in_library
    # By its handle: that is how streams and downloads name it.
    nasa = ("NASA", "https://youtube.com/@nasa", 0)
    assert listed(client, subscribed=True) == [*in_library, nasa]
    # Whom the others subscribe to is not for a member to see.
    assert listed(member_client, subscribed=True) == in_library
    # A limited member's own list names what they may watch, and only that.
    _restrict(
        client,
        member_user,
        [{"url": nasa[1], "name": "NASA"}, {"url": KIDS_URL, "name": "Kids Craft"}],
    )
    assert listed(member_client) == [in_library[0], nasa]


def test_two_allowed_channels_of_one_name_are_both_listed(
    client, member_client, member_user, add_video
):
    urls = [f"https://youtube.com/@{handle}" for handle in ("trainsa", "trainsb")]
    add_video(title="A ride", channel="Trains", channel_url=urls[0])
    _restrict(client, member_user, [{"url": u, "name": "Trains"} for u in urls])
    rows = member_client.get("/api/channels").json()
    assert [(r["channel"], r["channel_url"], r["count"]) for r in rows] == [
        ("Trains", urls[0], 1),
        ("Trains (@trainsb)", urls[1], 0),
    ]


@pytest.mark.parametrize("url", [NASA_ID_URL, "https://youtube.com/@nasa"])
def test_a_channel_without_downloads_opens_and_streams(
    client, member_client, member_user, library, monkeypatch, url
):
    """Chosen by either address; yt-dlp names a stream's channel by both."""
    _restrict(client, member_user, [{"url": url, "name": "NASA"}])
    pages = []

    def feed(channel_url, **_kw):
        pages.append(channel_url)
        return {"entries": [], "has_more": False}

    def info(url, *_args, **_kw):
        nasa = url.endswith("nasastream1")
        return {
            "id": url.rsplit("=", 1)[-1],
            "title": "A stream",
            "uploader": "NASA",
            "uploader_url": NASA_HANDLE_URL if nasa else NIGHT_URL,
            "channel_url": NASA_ID_URL if nasa else f"{NASA_ID_URL}x",
            "is_live": True,  # nothing is built ahead for a broadcast
        }

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", feed)
    monkeypatch.setattr(stream_preview, "_extract_preview_info", info)
    assert (
        member_client.get("/api/channels/feed", params={"url": url}).status_code == 200
    )
    assert pages == [url]
    watch = "https://www.youtube.com/watch?v="
    meta = member_client.get("/api/preview/meta", params={"url": f"{watch}nasastream1"})
    assert meta.status_code == 200, meta.text
    # One that only carries its name is still another channel.
    fake = member_client.get("/api/preview/meta", params={"url": f"{watch}fakestream1"})
    assert fake.status_code == 403
    other = member_client.get("/api/channels/feed", params={"url": NIGHT_URL})
    assert other.status_code == 403


TRAINS_ID_URL = "https://youtube.com/channel/UCslowtrains0000000000A"
TRAINS_HANDLE_URL = "https://www.youtube.com/@SlowTrains"
TRAINS_HANDLE = "https://youtube.com/@slowtrains"


def _allowed(member_client):
    return member_client.get("/api/auth/state").json()["user"]["allowed_channels"]


def test_a_stream_shows_the_other_address_of_its_channel(
    client, member_client, member_user, add_video, monkeypatch
):
    """Found by search, a channel is chosen by its id; what is downloaded from it
    names its handle. Review finding: its first download took the video away."""
    chosen = {"url": TRAINS_ID_URL, "name": "Slow Trains"}
    _restrict(client, member_user, [chosen, {"url": KIDS_URL, "name": "Kids Craft"}])
    monkeypatch.setattr(
        stream_preview,
        "_extract_preview_info",
        lambda url, *_a, **_kw: {
            "id": url.rsplit("=", 1)[-1],
            "title": "A long ride",
            "uploader": "Slow Trains",
            "uploader_url": TRAINS_HANDLE_URL,
            "channel_url": TRAINS_ID_URL,
            "is_live": True,  # nothing is built ahead for a broadcast
        },
    )
    watch = {"url": "https://www.youtube.com/watch?v=slowtrains1"}
    assert member_client.get("/api/preview/meta", params=watch).status_code == 200
    kids = {"url": KIDS_URL, "name": "Kids Craft", "also": None}
    assert _allowed(member_client) == [{**chosen, "also": TRAINS_HANDLE}, kids]

    # What they watched is in their history, which names the handle.
    member_client.post(
        "/api/discover/history",
        json={
            **watch,
            "title": "A long ride",
            "channel": "Slow Trains",
            "channel_url": TRAINS_HANDLE_URL,
            "position_sec": 600,
            "duration_sec": 3600,
        },
    )
    left = member_client.get("/api/history/continue-streams").json()["items"]
    assert [i["id"] for i in left] == ["slowtrains1"]

    # Downloaded, it is in the library, and the stream leads there.
    video = add_video(
        title="A long ride",
        channel="Slow Trains",
        channel_url=TRAINS_HANDLE_URL,
        yt_id="slowtrains1",
    )
    meta = member_client.get("/api/preview/meta", params=watch).json()
    assert meta["library_video_id"] == video.id
    assert member_client.get(f"/api/videos/{video.id}").status_code == 200
    titles = [v["title"] for v in member_client.get("/api/videos").json()["items"]]
    assert titles == ["A long ride"]
    counts = {
        c["channel"]: c["count"] for c in member_client.get("/api/channels").json()
    }
    assert counts == {"Slow Trains": 1, "Kids Craft": 0}


def test_a_stream_never_leads_to_a_video_the_member_may_not_open(
    client, member_client, member_user, add_video, monkeypatch
):
    _restrict(client, member_user, [{"url": TRAINS_ID_URL, "name": "Slow Trains"}])
    # In the library by an address nothing ties to the channel.
    add_video(
        title="A long ride",
        channel_url="https://www.youtube.com/c/SlowTrains",
        yt_id="slowtrains1",
    )
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url, **_kw: {
            "id": "slowtrains1",
            "channel_url": TRAINS_ID_URL,
            "is_live": True,
        },
    )
    meta = member_client.get(
        "/api/preview/meta",
        params={"url": "https://www.youtube.com/watch?v=slowtrains1"},
    )
    assert meta.status_code == 200
    assert meta.json()["library_video_id"] is None


def test_a_download_shows_the_other_address_of_its_channel(
    client, member_client, member_user, session, monkeypatch
):
    """Nobody has streamed anything: the first download is there for the member."""
    from ytdlp_fakes import FakeYtdlp, make_info, run_job_inline, stub_media_probes

    _restrict(client, member_user, [{"url": TRAINS_ID_URL, "name": "Slow Trains"}])
    fake = FakeYtdlp()
    fake.install(monkeypatch)
    stub_media_probes(monkeypatch)
    url = "https://www.youtube.com/watch?v=slowtrains1"
    fake.add(
        url,
        make_info(
            "slowtrains1",
            "A long ride",
            uploader="Slow Trains",
            uploader_url=TRAINS_HANDLE_URL,
            channel_url=TRAINS_ID_URL,
        ),
    )
    job = DownloadJob(url=url, quality_preset="best", status=JobStatus.queued)
    session.add(job)
    session.commit()
    run_job_inline(job.id)
    titles = [v["title"] for v in member_client.get("/api/videos").json()["items"]]
    assert titles == ["A long ride"]
    assert _allowed(member_client)[0]["also"] == TRAINS_HANDLE


def test_the_other_address_stays_with_the_channel(client, member_user, session):
    chosen = [
        {"url": TRAINS_ID_URL, "name": "Slow Trains"},
        {"url": None, "name": "Home Videos"},
    ]
    _restrict(client, member_user, chosen)
    assert parental.learn_addresses(session, TRAINS_HANDLE_URL, TRAINS_ID_URL)
    session.commit()

    def also(user):
        listed = user["allowed_channels"] or user["last_allowed_channels"]
        return {c["name"]: c["also"] for c in listed}

    known = {"Slow Trains": TRAINS_HANDLE, "Home Videos": None}
    # Saved again without it, lifted, and put back.
    kids = {"url": KIDS_URL, "name": "Kids Craft"}
    saved = _restrict(client, member_user, [*chosen, kids])
    assert also(saved) == {**known, "Kids Craft": None}
    assert also(_restrict(client, member_user, None)) == {**known, "Kids Craft": None}
    assert also(_restrict(client, member_user, chosen)) == known

    # The handle belongs to another channel by now: it goes.
    another = "https://www.youtube.com/channel/UCothertrains0000000000A"
    assert parental.learn_addresses(session, TRAINS_HANDLE_URL, another)
    session.commit()
    users = client.get("/api/users").json()
    member = next(u for u in users if u["id"] == member_user.id)
    assert also(member) == {"Slow Trains": None, "Home Videos": None}


@pytest.mark.parametrize(
    "urls",
    [
        # Of another channel, whatever its name.
        (NIGHT_URL, "https://www.youtube.com/channel/UCnightfrights000000000A"),
        # Not a handle and an id: what one site calls uploader and channel.
        ("https://vimeo.com/slowtrains", TRAINS_ID_URL),
        (TRAINS_ID_URL, "https://www.youtube.com/channel/UCnightfrights000000000A"),
        (TRAINS_ID_URL, None),
    ],
)
def test_nothing_else_becomes_an_address_of_the_channel(
    client, member_user, session, urls
):
    before = [{"url": TRAINS_ID_URL, "name": "Slow Trains"}]
    _restrict(client, member_user, before)
    assert not parental.learn_addresses(session, *urls)


def test_an_address_found_meanwhile_does_not_bring_limits_back(
    client, member_user, session, monkeypatch
):
    _restrict(client, member_user, [{"url": TRAINS_ID_URL, "name": "Slow Trains"}])
    dump = parental.dump

    def lifted_meanwhile(channels):
        monkeypatch.setattr(parental, "dump", dump)
        _restrict(client, member_user, None)
        return dump(channels)

    monkeypatch.setattr(parental, "dump", lifted_meanwhile)
    assert not parental.learn_addresses(session, TRAINS_HANDLE_URL, TRAINS_ID_URL)
    session.commit()
    users = client.get("/api/users").json()
    member = next(u for u in users if u["id"] == member_user.id)
    assert member["allowed_channels"] is None


def test_a_chosen_subscription_covers_its_later_downloads(
    client, member_client, member_user, add_video
):
    """A subscription's address is normalized, a download's is as YouTube has it."""
    _restrict(
        client, member_user, [{"url": "https://youtube.com/@nasa", "name": "NASA"}]
    )
    add_video(title="Liftoff", channel="NASA", channel_url=NASA_HANDLE_URL)
    add_video(title="Not it", channel="NASA", channel_url=f"{NASA_HANDLE_URL}2")
    titles = [v["title"] for v in member_client.get("/api/videos").json()["items"]]
    assert titles == ["Liftoff"]


def test_subscriptions_outside_the_list_are_not_named(
    client, member_client, member_user, session
):
    follows.follow(session, member_user.id, NIGHT_URL, "Night Frights")
    follows.follow(session, member_user.id, KIDS_URL, "Kids Craft")
    follows.unfollow(session, member_user.id, "https://youtube.com/@scarytales")
    _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])
    listed = member_client.get("/api/follows").json()
    assert [f["channel_name"] for f in listed["items"]] == ["Kids Craft"]
    assert listed["declined"] == []
    # They are kept: lifting the limits shows them again.
    _restrict(client, member_user, None)
    listed = member_client.get("/api/follows").json()
    assert len(listed["items"]) == 2
    assert listed["declined"] == ["https://youtube.com/@scarytales"]


def test_downloads_reach_only_allowed_videos(member_client, restricted):
    resp = member_client.post(
        "/api/downloads",
        json={
            "url": "https://www.youtube.com/watch?v=otherviden1",
            "destination": "device",
        },
    )
    assert resp.status_code == 403
    assert member_client.get("/api/downloads").json() == []


def test_their_own_downloads_from_before_the_limits_are_hidden(
    client, member_client, member_user, library, session
):
    """Saved to the device while there were none: the server still has the files."""
    for channel, yt_id in [("Kids Craft", "kidsvideo02"), ("Night Frights", "scary01")]:
        job = DownloadJob(
            url=f"https://www.youtube.com/watch?v={yt_id}",
            title=f"From {channel}",
            channel=channel,
            destination="device",
            status=JobStatus.completed,
        )
        session.add(job)
        session.flush()
        folder = staging.device_job_dir(job.id)
        folder.mkdir(parents=True)
        (folder / "video.mp4").write_bytes(b"video")
        root = get_paths().downloads
        job.device_file_path = str((folder / "video.mp4").relative_to(root))
        session.add(DownloadRequester(job_id=job.id, user_id=member_user.id))
    session.commit()

    def reachable():
        jobs = member_client.get("/api/downloads").json()
        files = [
            member_client.get(f"/api/downloads/{job_id}/file").status_code
            for job_id in (1, 2)
        ]
        return sorted(j["title"] for j in jobs), files

    both = ["From Kids Craft", "From Night Frights"]
    assert reachable() == (both, [200, 200])
    _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])
    assert reachable() == (["From Kids Craft"], [200, 404])
    _restrict(client, member_user, None)
    assert reachable() == (both, [200, 200])


def test_a_url_without_a_readable_youtube_id_is_refused(
    member_client, restricted, monkeypatch
):
    """Review finding: unusual YouTube forms and other sites passed the guard."""
    monkeypatch.setattr("app.api.live.check_channel", lambda url: LiveCheck(None))
    for url in (
        "https://www.youtube.com/watch_popup?v=otherviden1",
        "https://www.youtube-nocookie.com/embed/otherviden1",
        "https://vimeo.com/123456",
    ):
        for path in ("/api/preview/manifest", "/api/preview/stream"):
            resp = member_client.get(path, params={"url": url})
            assert resp.status_code == 403, (path, url)
    # An allowed channel's own URL (its live broadcast) still passes the guard.
    resp = member_client.get("/api/live/channel", params={"url": KIDS_URL})
    assert resp.status_code != 403


def test_bulk_device_downloads_are_checked_too(member_client, restricted):
    resp = member_client.post(
        "/api/downloads/bulk",
        json={
            "urls": ["https://www.youtube.com/watch?v=zzzzzzzzzzz"],
            "destination": "device",
        },
    )
    assert resp.status_code == 403
    assert member_client.get("/api/downloads").json() == []


def test_a_look_alike_channel_name_is_not_enough(
    member_client, restricted, monkeypatch
):
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url, **_kw: {
            "id": "lookalike01",
            "title": "Not really",
            "channel": "kids craft",
            "channel_url": "https://www.youtube.com/@impostor",
        },
    )
    resp = member_client.get(
        "/api/preview/meta",
        params={"url": "https://www.youtube.com/watch?v=lookalike01"},
    )
    assert resp.status_code == 403


def test_a_look_alike_library_video_is_hidden(member_client, restricted, add_video):
    add_video(
        title="Impostor upload",
        channel="Kids Craft",
        channel_url="https://www.youtube.com/@impostor",
        yt_id="impostor001",
    )
    titles = [v["title"] for v in member_client.get("/api/videos").json()["items"]]
    assert titles == ["Paper boats"]


def test_the_import_queue_is_closed(member_client, restricted):
    assert member_client.get("/api/review").status_code == 403


def test_changing_the_list_forgets_checked_streams(
    client, member_client, member_user, restricted, monkeypatch
):
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url, **_kw: {
            "id": "streamkids1",
            "title": "A stream",
            "channel": "Kids Craft",
            "channel_url": KIDS_URL,
        },
    )
    kids = "https://www.youtube.com/watch?v=streamkids1"
    assert (
        member_client.get("/api/preview/meta", params={"url": kids}).status_code == 200
    )
    _restrict(
        client,
        member_user,
        [{"url": "https://www.youtube.com/@other", "name": "Other"}],
    )
    resp = member_client.get(
        "/api/preview/subtitles", params={"url": kids, "lang": "en"}
    )
    assert resp.status_code == 403


def test_continue_watching_streams_shows_only_allowed_channels(
    member_client, member_user, client, library
):
    for yt_id, channel, channel_url in [
        ("kidsstrm001", "Kids Craft", KIDS_URL),
        ("otherstrm01", "Night Frights", "https://www.youtube.com/@nightfrights"),
    ]:
        resp = member_client.post(
            "/api/discover/history",
            json={
                "url": f"https://www.youtube.com/watch?v={yt_id}",
                "channel": channel,
                "channel_url": channel_url,
                "position_sec": 600,
                "duration_sec": 3600,
            },
        )
        assert resp.status_code == 200, resp.text
    _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])
    resp = member_client.get("/api/history/continue-streams")
    assert resp.status_code == 200, resp.text
    assert [i["id"] for i in resp.json()["items"]] == ["kidsstrm001"]


def test_an_allowed_channel_url_cannot_carry_another_video(
    member_client, restricted, monkeypatch
):
    """Review finding: ``@allowed?v=OTHER`` passed the guard as the allowed
    channel's own URL, and yt-dlp then played OTHER."""
    seen: list[str] = []

    def resolve(url):
        seen.append(url)
        return object()

    monkeypatch.setattr(stream_preview, "resolve_preview_manifest", resolve)
    monkeypatch.setattr(stream_preview, "build_dash_manifest", lambda s: "<MPD/>")
    for url in (
        f"{KIDS_URL}?v=otherviden1",
        f"{KIDS_URL}/live?v=otherviden1",
        f"{KIDS_URL}#v=otherviden1",
        f"{KIDS_URL}/videos",
        "https://www.youtube.com/channel/UCkidscraft0000000000000?v=otherviden1",
    ):
        for method, path in (
            ("GET", "/api/preview/manifest"),
            ("HEAD", "/api/preview/manifest"),
            ("GET", "/api/preview/stream"),
            ("GET", "/api/preview/subtitles"),
        ):
            resp = member_client.request(
                method, path, params={"url": url, "lang": "en"}
            )
            assert resp.status_code == 403, (method, path, url)
    assert seen == []


def test_the_live_check_takes_only_an_allowed_channel(
    member_client, restricted, monkeypatch
):
    monkeypatch.setattr("app.api.live.check_channel", lambda url: LiveCheck(None))
    resp = member_client.get(
        "/api/live/channel", params={"url": "https://www.youtube.com/@nightfrights"}
    )
    assert resp.status_code == 403
    for url in (KIDS_URL, f"{KIDS_URL}/live", f"{KIDS_URL}?v=otherviden1"):
        # The check reads only the channel's own /live page, whatever the query.
        resp = member_client.get("/api/live/channel", params={"url": url})
        assert resp.status_code == 200, (url, resp.text)


HOME = {"url": None, "name": "Home Videos"}


def test_a_name_counts_only_without_a_url():
    """Review finding: a name-only entry matched YouTube data that named it
    under any channel URL."""
    allowed = parental.parse(
        '[{"url": null, "name": "Home Videos"}, '
        '{"url": "https://www.youtube.com/@kidscraft", "name": "Kids Craft"}]'
    )
    assert allowed is not None
    assert allowed.allows(KIDS_URL, "Anything")
    assert allowed.allows(None, "home videos")
    assert allowed.allows(None, "Kids Craft")
    assert not allowed.allows(NIGHT_URL, "Home Videos")
    assert not allowed.allows(NIGHT_URL, "Kids Craft")
    # A library video was downloaded, so its channel is what it says: a
    # channel allowed by name only covers its videos with a URL too.
    assert allowed.allows_library(NIGHT_URL, "Home Videos")
    assert not allowed.allows_library(NIGHT_URL, "Kids Craft")


#: Videos saved on a device go by the same rule, in the browser: one list for both
#: (frontend/src/offline/limits.test.ts runs it too).
SAVED_CASES = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "offline"
        / "limits.cases.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", SAVED_CASES, ids=lambda case: case["why"])
def test_the_rule_the_device_has_too(case, session, add_video):
    allowed = parental.parse(json.dumps(case["allowed"]))
    assert allowed is not None
    allows = allowed.allows_library(case["channel_url"], case["channel"])
    assert allows is case["expected"]
    # And the lists, which leave it to the database.
    add_video(channel=case["channel"], channel_url=case["channel_url"])
    listed = session.exec(select(Video).where(parental.video_clause(allowed))).all()
    assert bool(listed) is case["expected"]


def test_a_channel_page_named_like_an_allowed_channel_is_refused(
    member_client, member_user, client, monkeypatch
):
    _restrict(client, member_user, [HOME])

    def fetch(*_args, **_kwargs):
        raise AssertionError("fetched a channel outside the list")

    monkeypatch.setattr(ytdlp_extract, "fetch_channel_feed", fetch)
    resp = member_client.get(
        "/api/channels/feed",
        params={"url": NIGHT_URL, "channel": "Home Videos", "tab": "streams"},
    )
    assert resp.status_code == 403


def test_a_catalog_named_like_an_allowed_channel_plays_nothing(
    member_client, member_user, client, session
):
    """Anyone who opens a channel page names its catalog; the name proves nothing."""
    catalog = ChannelCatalog(channel_url=NIGHT_URL, channel_name="Home Videos")
    session.add(catalog)
    session.commit()
    session.add(
        ChannelCatalogVideo(
            catalog_id=catalog.id,
            yt_id="nightvid001",
            url="https://www.youtube.com/watch?v=nightvid001",
        )
    )
    session.commit()
    _restrict(client, member_user, [HOME])
    resp = member_client.get(
        "/api/preview/subtitles",
        params={"url": "https://www.youtube.com/watch?v=nightvid001", "lang": "en"},
    )
    assert resp.status_code == 403


def test_a_stream_of_a_channel_named_like_an_allowed_one_is_refused(
    member_client, member_user, client, monkeypatch
):
    _restrict(client, member_user, [HOME])
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url, **_kw: {
            "id": "impostor001",
            "title": "Not home videos",
            "channel": "Home Videos",
            "channel_url": NIGHT_URL,
        },
    )
    resp = member_client.get(
        "/api/preview/meta",
        params={"url": "https://www.youtube.com/watch?v=impostor001"},
    )
    assert resp.status_code == 403


def test_playlists_show_only_allowed_videos(client, member_client, restricted, session):
    """Review finding: a playlist's cover and counts came from every entry."""
    kids, other = restricted
    thumbs = get_paths().thumbnails
    thumbs.mkdir(parents=True, exist_ok=True)
    thumb = thumbs / "night.jpg"
    thumb.write_bytes(b"\xff\xd8\xffNIGHT")
    other.thumbnail_path = str(thumb)
    session.add(other)
    session.commit()
    resp = client.post("/api/playlists", json={"name": "Mixed", "visibility": "public"})
    assert resp.status_code == 200, resp.text
    mixed = resp.json()["id"]
    assert (
        client.post(
            f"/api/playlists/{mixed}/items/bulk", json={"video_ids": [other.id]}
        ).status_code
        == 204
    )
    assert client.get(f"/api/playlists/{mixed}/thumbnail").status_code == 200

    (listed,) = [
        p for p in member_client.get("/api/playlists").json() if p["id"] == mixed
    ]
    assert listed["item_count"] == 0
    assert listed["downloaded_count"] == 0
    assert listed["thumbnail_video_id"] is None
    detail = member_client.get(f"/api/playlists/{mixed}").json()
    assert (detail["videos"], detail["entries"]) == ([], [])
    assert member_client.get(f"/api/playlists/{mixed}/thumbnail").status_code == 404
    copies = member_client.get(f"/api/playlists/{mixed}/server-copies").json()
    assert copies["removable_video_ids"] == []

    # Nor can the member put another channel's video in a playlist of their own.
    own = member_client.post("/api/playlists", json={"name": "Mine"}).json()["id"]
    for path, body in (
        (f"/api/playlists/{own}/items/bulk", {"video_ids": [other.id]}),
        (f"/api/playlists/{own}/items", {"video_id": other.id}),
    ):
        resp = member_client.post(path, json=body)
        assert resp.status_code == 404, (path, resp.text)
    assert (
        member_client.post(
            f"/api/playlists/{own}/items", json={"video_id": kids.id}
        ).status_code
        == 200
    )
    assert member_client.get(f"/api/playlists/{own}").json()["videos"] != []


def test_a_streamed_playlist_entry_must_be_of_an_allowed_channel(
    member_client, restricted, monkeypatch
):
    monkeypatch.setattr(
        stream_preview,
        "extract_stream_preview_meta",
        lambda url, **_kw: {
            "id": "streamnight",
            "channel": "Night Frights",
            "channel_url": NIGHT_URL,
        },
    )
    own = member_client.post("/api/playlists", json={"name": "Mine"}).json()["id"]
    resp = member_client.post(
        f"/api/playlists/{own}/items",
        json={"url": "https://www.youtube.com/watch?v=streamnight"},
    )
    assert resp.status_code == 403
    assert member_client.get(f"/api/playlists/{own}").json()["entries"] == []


def test_lists_do_not_name_other_channels(
    client, member_client, member_user, add_video, set_watch, session
):
    """Review finding: tags, subscriptions, catalog status and the member's own
    history still named other channels and their videos."""
    add_video(
        title="Paper boats",
        channel="Kids Craft",
        channel_url=KIDS_URL,
        yt_id="kidsvideo01",
        tags=["origami"],
    )
    other = add_video(
        title="Late night horror",
        channel="Night Frights",
        channel_url=NIGHT_URL,
        yt_id="otherviden1",
        tags=["slasher"],
    )
    set_watch(member_user, other, 30.0)
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    session.add(
        UserWatchTime(
            user_id=member_user.id,
            video_id=other.id,
            channel="Night Frights",
            hour_start=hour,
            seconds=30.0,
        )
    )
    session.add(
        ChannelAutodownload(
            channel_url=NIGHT_URL, channel_name="Night Frights", enabled=True
        )
    )
    session.add(ChannelCatalog(channel_url=NIGHT_URL, channel_name="Night Frights"))
    session.commit()
    before = member_client.get("/api/history/stats", params={"range": "all"}).json()
    assert [c["name"] for c in before["channels"]] == ["Night Frights"]
    assert member_client.get("/api/history/watches").json()["items"] != []
    _restrict(client, member_user, [{"url": KIDS_URL, "name": "Kids Craft"}])

    assert member_client.get("/api/tags").json()["items"] == ["origami"]
    stats = member_client.get("/api/tags/stats", params={"channel": "Night Frights"})
    assert stats.json()["items"] == []
    subs = member_client.get("/api/channels/subscriptions").json()["items"]
    assert [s["channel_name"] for s in subs] == []
    status = member_client.get(
        "/api/channels/catalog/status", params={"channel_url": NIGHT_URL}
    ).json()
    assert (status["catalogs"], status["channel_catalog"]) == ([], None)
    watches = member_client.get("/api/history/watches").json()
    assert watches["items"] == []
    history = member_client.get("/api/history/stats", params={"range": "all"}).json()
    assert [c["name"] for c in history["channels"]] == []
    assert [t["tag"] for t in history["tags"]] == []


def test_ai_stays_withheld_from_a_restricted_member(member_client, restricted):
    """The help chat (``services/ai/help_data``) and Ask read the whole library
    unfiltered: they are safe only while ``use_ai`` is never held under a list.
    Changing ``KEPT_PERMISSIONS`` must filter them first."""
    assert frozenset({"offline_download"}) == parental.KEPT_PERMISSIONS
    assert member_client.get("/api/ai/help/catalog").status_code == 403
