"""Followed channels: the API, library seeding and follow-on-download."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import Session, select

from app.models import ChannelFollow, DownloadRequester, JobStatus
from app.services import follows
from app.services.url_safety import UrlFetchError

CHANNEL_PAGE = (
    '<html><head><meta property="og:title" content="Tom &amp; Jerry"></head></html>'
)


@pytest.fixture
def fetched(monkeypatch) -> list[str]:
    """Channel page lookups answered with a synthetic channel page; no network."""
    seen: list[str] = []

    def fake(url: str, *, timeout: float = 20.0) -> str:
        seen.append(url)
        return CHANNEL_PAGE

    monkeypatch.setattr("app.api.follows.fetch_live_page", fake)
    return seen


def _rows(engine, **where: Any) -> list[ChannelFollow]:
    with Session(engine) as s:
        stmt = select(ChannelFollow)
        for k, v in where.items():
            stmt = stmt.where(getattr(ChannelFollow, k) == v)
        return list(s.exec(stmt).all())


def test_follow_by_handle_normalizes_and_names_from_page(client, fetched):
    resp = client.put("/api/follows", json={"channel_url": "@TomJerry"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["channel_url"] == "https://youtube.com/@tomjerry"
    assert body["channel_name"] == "Tom & Jerry"
    assert body["source"] == "manual"
    assert fetched == ["https://youtube.com/@tomjerry"]

    listed = client.get("/api/follows").json()["items"]
    assert [i["channel_url"] for i in listed] == ["https://youtube.com/@tomjerry"]


def test_follow_by_full_url_with_tab_and_www(client, fetched):
    resp = client.put(
        "/api/follows",
        json={"channel_url": "https://www.youtube.com/@Some.Chan/videos/"},
    )
    assert resp.status_code == 200
    assert resp.json()["channel_url"] == "https://youtube.com/@some.chan"


def test_explicit_name_wins_over_the_page(client, fetched):
    resp = client.put(
        "/api/follows",
        json={"channel_url": "@named", "channel_name": "  My Name "},
    )
    assert resp.json()["channel_name"] == "My Name"


def test_name_hint_comes_from_the_library(client, fetched, add_video):
    add_video(channel="Library Name", channel_url="https://www.youtube.com/@libchan")
    resp = client.put("/api/follows", json={"channel_url": "@libchan"})
    assert resp.json()["channel_name"] == "Library Name"


def test_follow_survives_a_failed_lookup(client, monkeypatch):
    def boom(url: str, *, timeout: float = 20.0) -> str:
        raise UrlFetchError("Server answered 500")

    monkeypatch.setattr("app.api.follows.fetch_live_page", boom)
    resp = client.put("/api/follows", json={"channel_url": "@offline"})
    assert resp.status_code == 200
    assert resp.json()["channel_name"] is None


def test_follow_records_the_live_state_from_the_page(client, monkeypatch, app):
    from app.services.live.page import LiveBroadcast

    monkeypatch.setattr("app.api.follows.fetch_live_page", lambda *a, **k: "<html>")
    broadcast = LiveBroadcast("abcdefghijk", "t", "Live Chan", None, None, None)
    monkeypatch.setattr("app.api.follows.parse_live_page", lambda html: broadcast)
    resp = client.put("/api/follows", json={"channel_url": "@livechan"})
    assert resp.json()["channel_name"] == "Live Chan"
    state = app.state.ctx.live.directory.get("https://youtube.com/@livechan")
    assert state is not None and state.broadcast == broadcast


@pytest.mark.parametrize(
    "value",
    ["https://vimeo.com/@someone", "https://example.com/c/x", "http://localhost/x"],
)
def test_non_youtube_or_unsafe_urls_are_rejected(client, fetched, value):
    resp = client.put("/api/follows", json={"channel_url": value})
    assert resp.status_code == 400
    assert resp.json()["code"] == "not_followable"
    assert client.get("/api/follows").json()["items"] == []
    assert fetched == []  # no page of another site is ever requested


def test_unfollow_and_refollow(client, fetched, init_db):
    url = "https://youtube.com/@tomjerry"
    client.put("/api/follows", json={"channel_url": "@tomjerry"})
    resp = client.delete(
        "/api/follows", params={"channel_url": "https://www.youtube.com/@TomJerry/"}
    )
    assert resp.status_code == 200
    assert resp.json() == {"channel_url": url, "following": False}
    assert client.get("/api/follows").json()["items"] == []
    [row] = _rows(init_db["engine"], channel_url=url)
    assert row.followed is False  # tombstone
    again = client.put("/api/follows", json={"channel_url": "@tomjerry"})
    assert again.status_code == 200
    assert len(client.get("/api/follows").json()["items"]) == 1
    assert len(_rows(init_db["engine"], channel_url=url)) == 1


def test_unfollow_of_unknown_channel_is_ok(client):
    resp = client.delete(
        "/api/follows", params={"channel_url": "https://youtube.com/@no"}
    )
    assert resp.status_code == 200
    assert resp.json()["following"] is False


def test_list_is_sorted_by_name(client, fetched):
    client.put("/api/follows", json={"channel_url": "@bbb", "channel_name": "zeta"})
    client.put("/api/follows", json={"channel_url": "@aaa", "channel_name": "Beta"})
    client.put("/api/follows", json={"channel_url": "@ccc", "channel_name": "alpha"})
    names = [i["channel_name"] for i in client.get("/api/follows").json()["items"]]
    assert names == ["alpha", "Beta", "zeta"]


def test_get_never_seeds(client, member_client, add_video):
    add_video(channel="One", channel_url="https://www.youtube.com/@one")
    assert client.get("/api/follows").json()["items"] == []
    assert member_client.get("/api/follows").json()["items"] == []


def test_seed_administrators_follows_library_channels_once(
    session, admin_user, add_video, init_db
):
    add_video(channel="One", channel_url="https://www.youtube.com/@one")
    add_video(channel="Two", channel_url="https://www.youtube.com/@two/videos")
    add_video(channel="NoUrl", channel_url=None)
    add_video(channel="Other Site", channel_url="https://vimeo.com/other")
    assert follows.seed_administrators() == 2
    items = follows.list_follows(session, admin_user.id)
    assert [(i.channel_url, i.channel_name, i.source) for i in items] == [
        ("https://youtube.com/@one", "One", "library"),
        ("https://youtube.com/@two", "Two", "library"),
    ]
    # A second call changes nothing, and unfollowing everything (tombstones) keeps
    # the list from coming back even with a new library channel.
    assert follows.seed_administrators() == 0
    for item in items:
        follows.unfollow(session, admin_user.id, item.channel_url)
    add_video(channel="Three", channel_url="https://www.youtube.com/@three")
    assert follows.seed_administrators() == 0
    assert follows.list_follows(session, admin_user.id) == []


def test_seed_administrators_skips_members_and_disabled_admins(
    session, admin_user, member_user, add_video, init_db
):
    from app.services.auth import accounts

    add_video(channel="One", channel_url="https://www.youtube.com/@one")
    second = accounts.create_user(session, "admin2", "admin-password", is_admin=True)
    second.disabled = True
    session.add(second)
    session.commit()
    assert follows.seed_administrators() == 1
    assert len(follows.list_follows(session, admin_user.id)) == 1
    assert follows.list_follows(session, member_user.id) == []
    assert follows.list_follows(session, second.id) == []


def test_follows_are_per_user(client, member_client, fetched, init_db):
    client.put("/api/follows", json={"channel_url": "@adminonly"})
    member_client.put("/api/follows", json={"channel_url": "@memberonly"})
    admin_urls = {i["channel_url"] for i in client.get("/api/follows").json()["items"]}
    member_urls = {
        i["channel_url"] for i in member_client.get("/api/follows").json()["items"]
    }
    assert admin_urls == {"https://youtube.com/@adminonly"}
    assert member_urls == {"https://youtube.com/@memberonly"}
    # One user unfollowing does not touch the other's row.
    member_client.put("/api/follows", json={"channel_url": "@adminonly"})
    client.delete(
        "/api/follows", params={"channel_url": "https://youtube.com/@adminonly"}
    )
    assert "https://youtube.com/@adminonly" in {
        i["channel_url"] for i in member_client.get("/api/follows").json()["items"]
    }


def test_anonymous_cannot_use_follows(anon_client):
    assert anon_client.get("/api/follows").status_code == 401
    assert (
        anon_client.put("/api/follows", json={"channel_url": "@x"}).status_code == 401
    )


# --- follow_from_download ---------------------------------------------------


def _job(session, url: str = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"):
    from app.models import DownloadJob

    job = DownloadJob(url=url, status=JobStatus.completed)
    session.add(job)
    session.commit()
    session.refresh(job)
    assert job.id is not None
    return job


def test_follow_from_download_follows_for_the_requester(
    session, admin_user, add_video, init_db
):
    video = add_video(channel="Dl Chan", channel_url="https://www.youtube.com/@dlchan")
    job = _job(session)
    assert job.id is not None and video.id is not None
    follows.record_requester(session, job.id, admin_user.id)
    session.commit()
    follows.follow_from_download(job.id, video.id)
    [row] = _rows(init_db["engine"], user_id=admin_user.id)
    assert row.channel_url == "https://youtube.com/@dlchan"
    assert row.channel_name == "Dl Chan"
    assert row.source == "download"
    assert row.followed is True


def test_follow_from_download_respects_an_explicit_unfollow(
    session, admin_user, add_video, init_db
):
    video = add_video(channel="Dl Chan", channel_url="https://www.youtube.com/@dlchan")
    follows.unfollow(session, admin_user.id, "https://www.youtube.com/@dlchan")
    job = _job(session)
    assert job.id is not None and video.id is not None
    follows.record_requester(session, job.id, admin_user.id)
    session.commit()
    follows.follow_from_download(job.id, video.id)
    [row] = _rows(init_db["engine"], user_id=admin_user.id)
    assert row.followed is False


def test_follow_from_download_without_requester_does_nothing(
    session, add_video, init_db
):
    video = add_video(channel="Dl Chan", channel_url="https://www.youtube.com/@dlchan")
    job = _job(session)
    assert job.id is not None and video.id is not None
    follows.follow_from_download(job.id, video.id)
    follows.follow_from_download(job.id, None)
    assert _rows(init_db["engine"]) == []


def test_follow_from_download_ignores_videos_without_a_channel_url(
    session, admin_user, add_video, init_db
):
    video = add_video(channel="No Url", channel_url=None)
    other = add_video(channel="Vimeo", channel_url="https://vimeo.com/x")
    job = _job(session)
    assert job.id is not None and video.id is not None and other.id is not None
    follows.record_requester(session, job.id, admin_user.id)
    session.commit()
    follows.follow_from_download(job.id, video.id)
    follows.follow_from_download(job.id, other.id)
    assert _rows(init_db["engine"]) == []


def test_follow_from_download_never_raises(session, admin_user):
    follows.follow_from_download(999999, 999999)


def test_followers_of_different_users_do_not_block_each_other(
    session, admin_user, member_user, add_video, init_db
):
    video = add_video(channel="Dl Chan", channel_url="https://www.youtube.com/@dlchan")
    follows.unfollow(session, admin_user.id, "https://youtube.com/@dlchan")
    job = _job(session)
    assert job.id is not None and video.id is not None
    follows.record_requester(session, job.id, member_user.id)
    session.commit()
    follows.follow_from_download(job.id, video.id)
    [row] = _rows(init_db["engine"], user_id=member_user.id)
    assert row.followed is True


# --- POST /api/downloads records the requester --------------------------------


@pytest.fixture
def no_runs(monkeypatch):
    """Creating a job must not start yt-dlp or queue work."""
    from app.services import job_metadata
    from app.services.downloads import jobs

    monkeypatch.setattr(jobs, "enqueue_download", lambda job_id: None)
    monkeypatch.setattr(job_metadata, "request_job_metadata", lambda job_id: None)


def test_create_download_by_member_records_the_member(
    member_client, member_user, no_runs, init_db
):
    resp = member_client.post(
        "/api/downloads", json={"url": "https://youtu.be/dQw4w9WgXcQ"}
    )
    assert resp.status_code == 200
    with Session(init_db["engine"]) as s:
        row = s.get(DownloadRequester, resp.json()["id"])
        assert row is not None and row.user_id == member_user.id


def test_bulk_download_records_the_requester(client, admin_user, no_runs, init_db):
    resp = client.post(
        "/api/downloads/bulk",
        json={
            "urls": [
                "https://youtu.be/dQw4w9WgXcQ",
                "https://youtu.be/abcdefghijk",
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    with Session(init_db["engine"]) as s:
        rows = list(s.exec(select(DownloadRequester)).all())
    assert len(rows) == 2
    assert {r.user_id for r in rows} == {admin_user.id}


# --- GET /api/follows/preview ----------------------------------------------------

PREVIEW_PAGE = (
    '<html><head><meta property="og:title" content="Tom &amp; Jerry">'
    '<meta property="og:image" content="https://yt3.googleusercontent.com/abc=s900-c-k">'
    "</head></html>"
)


def test_preview_reads_name_and_picture_from_the_channel_page(client, monkeypatch):
    seen: list[str] = []

    def page(url: str) -> str:
        seen.append(url)
        return PREVIEW_PAGE

    monkeypatch.setattr("app.services.channel_avatar.read_channel_page", page)
    resp = client.get("/api/follows/preview", params={"channel": "@TomAndJerry"})
    assert resp.status_code == 200
    assert resp.json() == {
        "channel_url": "https://youtube.com/@tomandjerry",
        "channel_name": "Tom & Jerry",
        "avatar_url": "https://yt3.googleusercontent.com/abc=s176-c-k",
    }
    assert seen == ["https://youtube.com/@tomandjerry"]
    # The picture is remembered for the card's avatar look-up.
    avatar = client.get(
        "/api/channels/avatar", params={"url": "https://youtube.com/@tomandjerry"}
    )
    assert avatar.json()["url"] == "https://yt3.googleusercontent.com/abc=s176-c-k"


def _page_answers(monkeypatch, status: int) -> None:
    from app.services import channel_avatar
    from app.services.url_safety import UrlFetchError

    def answer(url: str) -> str:
        try:
            raise UrlFetchError(f"Server answered {status}", status=status)
        except UrlFetchError as exc:
            raise channel_avatar.AvatarUnreadable(url) from exc

    monkeypatch.setattr(channel_avatar, "read_channel_page", answer)


def test_preview_of_a_missing_channel_is_404(client, monkeypatch):
    _page_answers(monkeypatch, 404)
    resp = client.get("/api/follows/preview", params={"channel": "@nobody-here"})
    assert resp.status_code == 404
    assert resp.json()["code"] == "channel_not_found"


@pytest.mark.parametrize("status", [429, 503])
def test_preview_when_youtube_is_throttling_is_not_a_missing_channel(
    client, monkeypatch, status
):
    _page_answers(monkeypatch, status)
    resp = client.get("/api/follows/preview", params={"channel": "@somebody"})
    assert resp.status_code == 502
    assert resp.json()["code"] == "youtube_unavailable"


def test_preview_waits_while_youtube_rate_limits_us(client, monkeypatch):
    import time

    from app.context import current

    def never(url: str) -> str:
        raise AssertionError("fetched")

    monkeypatch.setattr("app.services.channel_avatar.read_channel_page", never)
    monkeypatch.setattr(current().live.directory, "paused_until", time.time() + 60)
    resp = client.get("/api/follows/preview", params={"channel": "@somebody"})
    assert resp.status_code == 502
    assert resp.json()["code"] == "youtube_unavailable"


@pytest.mark.parametrize(
    "value",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/playlist?list=PL123",
    ],
)
def test_youtube_links_that_are_not_channels_are_refused_without_fetching(
    client, fetched, monkeypatch, value
):
    def never(url: str) -> str:
        raise AssertionError("fetched")

    monkeypatch.setattr("app.services.channel_avatar.read_channel_page", never)
    resp = client.get("/api/follows/preview", params={"channel": value})
    assert resp.status_code == 400 and resp.json()["code"] == "not_followable"
    resp = client.put("/api/follows", json={"channel_url": value})
    assert resp.status_code == 400 and resp.json()["code"] == "not_followable"
    assert client.get("/api/follows").json()["items"] == []
    assert fetched == []


def test_partial_hosts_are_refused_before_any_dns_lookup(client, monkeypatch):
    def resolve(url: str) -> None:
        raise AssertionError("looked up")

    monkeypatch.setattr("app.api.follows.validate_public_url", resolve)
    resp = client.get("/api/follows/preview", params={"channel": "https://www.yout"})
    assert resp.status_code == 400 and resp.json()["code"] == "not_followable"


def test_preview_refuses_other_sites_without_fetching(client, monkeypatch):
    def never(url: str) -> str:
        raise AssertionError("fetched")

    monkeypatch.setattr("app.services.channel_avatar.read_channel_page", never)
    resp = client.get("/api/follows/preview", params={"channel": "https://vimeo.com/x"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "not_followable"


# --- one channel, two URL forms (@handle and /channel/UC…) -------------------

CHANNEL_ID_URL = "https://www.youtube.com/channel/UCTomJerry0000000000000"


def test_follow_by_handle_then_channel_id_keeps_one_row(client, fetched, init_db):
    first = client.put("/api/follows", json={"channel_url": "@tomjerry"})
    handle_url = first.json()["channel_url"]
    assert handle_url == "https://youtube.com/@tomjerry"

    second = client.put(
        "/api/follows",
        json={"channel_url": CHANNEL_ID_URL, "channel_name": "Tom & Jerry"},
    )
    assert second.status_code == 200
    assert second.json()["channel_url"] == handle_url
    assert [i["channel_url"] for i in client.get("/api/follows").json()["items"]] == [
        handle_url
    ]
    assert len(_rows(init_db["engine"])) == 1


def test_follow_reuses_a_tombstone_in_the_other_url_form(client, fetched, init_db):
    client.put("/api/follows", json={"channel_url": "@tomjerry"})
    client.delete(
        "/api/follows", params={"channel_url": "https://youtube.com/@tomjerry"}
    )
    resp = client.put(
        "/api/follows",
        json={"channel_url": CHANNEL_ID_URL, "channel_name": "Tom & Jerry"},
    )
    assert resp.status_code == 200
    assert resp.json()["channel_url"] == "https://youtube.com/@tomjerry"
    assert resp.json()["source"] == "manual"
    assert [i["channel_url"] for i in client.get("/api/follows").json()["items"]] == [
        "https://youtube.com/@tomjerry"
    ]
    assert len(_rows(init_db["engine"])) == 1


def test_unfollow_by_channel_id_removes_the_handle_follow(
    client, fetched, add_video, init_db
):
    # The channel-id URL is known to the library, as a channel page's would be.
    add_video(channel="Tom & Jerry", channel_url=CHANNEL_ID_URL)
    client.put("/api/follows", json={"channel_url": "@tomjerry"})
    resp = client.delete("/api/follows", params={"channel_url": CHANNEL_ID_URL})
    assert resp.status_code == 200
    assert resp.json()["following"] is False
    assert client.get("/api/follows").json()["items"] == []
    [row] = _rows(init_db["engine"])
    assert row.channel_url == "https://youtube.com/@tomjerry"
    assert row.followed is False


def test_follow_from_download_does_not_duplicate_an_alias_follow(
    session, admin_user, add_video, init_db
):
    follows.follow(session, admin_user.id, "https://www.youtube.com/@dlchan", "Dl Chan")
    video = add_video(
        channel="Dl Chan", channel_url="https://www.youtube.com/channel/UCdlchan"
    )
    job = _job(session)
    assert job.id is not None and video.id is not None
    follows.record_requester(session, job.id, admin_user.id)
    session.commit()
    follows.follow_from_download(job.id, video.id)
    [row] = _rows(init_db["engine"], user_id=admin_user.id)
    assert row.channel_url == "https://youtube.com/@dlchan"
    assert row.followed is True


def _insert_follow(
    engine,
    user_id: int,
    url: str,
    name: str | None,
    *,
    followed: bool = True,
    hide_live: bool = False,
) -> None:
    with Session(engine) as s:
        s.add(
            ChannelFollow(
                user_id=user_id,
                channel_url=url,
                channel_name=name,
                followed=followed,
                hide_live=hide_live,
            )
        )
        s.commit()


def test_reconcile_duplicate_follows_merges_alias_rows(
    session, admin_user, member_user, init_db
):
    engine = init_db["engine"]
    _insert_follow(
        engine, admin_user.id, "https://youtube.com/@omni", "Omni", hide_live=True
    )
    _insert_follow(
        engine,
        admin_user.id,
        "https://youtube.com/channel/UComni",
        "Omni",
        followed=False,
    )
    # Another handle with the same name is a different channel.
    _insert_follow(engine, admin_user.id, "https://youtube.com/@other", "Omni")
    # Another user's row is theirs alone.
    _insert_follow(engine, member_user.id, "https://youtube.com/channel/UComni", "Omni")

    assert follows.reconcile_duplicate_follows(session) == 1

    remaining = _rows(engine, user_id=admin_user.id)
    assert sorted(r.channel_url for r in remaining) == [
        "https://youtube.com/@omni",
        "https://youtube.com/@other",
    ]
    keeper = next(r for r in remaining if r.channel_url == "https://youtube.com/@omni")
    assert keeper.followed is True
    assert keeper.hide_live is True
    assert keeper.channel_name == "Omni"
    assert len(_rows(engine, user_id=member_user.id)) == 1
    assert follows.reconcile_duplicate_follows(session) == 0


def test_reconcile_keeps_different_channel_ids_with_the_same_name(
    session, admin_user, init_db
):
    engine = init_db["engine"]
    _insert_follow(engine, admin_user.id, "https://youtube.com/channel/UCone", "Twin")
    _insert_follow(engine, admin_user.id, "https://youtube.com/channel/UCtwo", "Twin")

    assert follows.reconcile_duplicate_follows(session) == 0
    assert len(_rows(engine, user_id=admin_user.id)) == 2


def test_follow_collapses_alias_rows_into_one(session, admin_user, init_db):
    engine = init_db["engine"]
    _insert_follow(engine, admin_user.id, "https://youtube.com/@omni", "Omni")
    _insert_follow(
        engine,
        admin_user.id,
        "https://youtube.com/channel/UComni",
        "Omni",
        followed=False,
    )
    follows.follow(
        session, admin_user.id, "https://www.youtube.com/channel/UComni", "Omni"
    )
    [row] = _rows(engine, user_id=admin_user.id)
    assert row.channel_url == "https://youtube.com/@omni"
    assert row.followed is True


def test_unfollow_collapses_alias_rows_into_one_tombstone(session, admin_user, init_db):
    engine = init_db["engine"]
    _insert_follow(engine, admin_user.id, "https://youtube.com/@omni", "Omni")
    _insert_follow(engine, admin_user.id, "https://youtube.com/channel/UComni", "Omni")
    assert follows.unfollow(session, admin_user.id, "https://youtube.com/@omni") is True
    [row] = _rows(engine, user_id=admin_user.id)
    assert row.channel_url == "https://youtube.com/@omni"
    assert row.followed is False
    assert follows.list_follows(session, admin_user.id) == []


def test_set_hide_live_updates_and_collapses_alias_rows(
    session, admin_user, add_video, init_db
):
    engine = init_db["engine"]
    add_video(channel="Omni", channel_url="https://www.youtube.com/channel/UComni")
    _insert_follow(engine, admin_user.id, "https://youtube.com/@omni", "Omni")
    _insert_follow(engine, admin_user.id, "https://youtube.com/channel/UComni", "Omni")
    item = follows.set_hide_live(
        session, admin_user.id, "https://www.youtube.com/channel/UComni", True
    )
    assert item is not None and item.hide_live is True
    [row] = _rows(engine, user_id=admin_user.id)
    assert row.hide_live is True


def test_live_urls_keeps_every_url_form_of_a_followed_channel(
    session, admin_user, init_db
):
    engine = init_db["engine"]
    _insert_follow(engine, admin_user.id, "https://youtube.com/@omni", "Omni")
    _insert_follow(
        engine,
        admin_user.id,
        "https://youtube.com/channel/UComni",
        "Omni",
        hide_live=True,
    )
    # Hidden through either form hides the channel.
    assert follows.live_urls(session, admin_user.id) == set()

    with Session(engine) as s:
        for row in _rows(engine, user_id=admin_user.id):
            row.hide_live = False
            s.add(row)
        s.commit()
    assert follows.live_urls(session, admin_user.id) == {
        "https://youtube.com/@omni",
        "https://youtube.com/channel/UComni",
    }


def test_is_followed_and_is_known_match_the_other_url_form(
    session, admin_user, add_video, init_db
):
    add_video(channel="Omni", channel_url="https://www.youtube.com/channel/UComni")
    follows.follow(session, admin_user.id, "https://www.youtube.com/@omni", "Omni")
    id_url = "https://youtube.com/channel/UComni"
    assert follows.is_followed(session, admin_user.id, id_url) is True
    assert follows.is_known(session, admin_user.id, id_url) is True

    follows.unfollow(session, admin_user.id, id_url)
    assert (
        follows.is_followed(session, admin_user.id, "https://youtube.com/@omni")
        is False
    )
    assert follows.is_known(session, admin_user.id, "https://youtube.com/@omni") is True
