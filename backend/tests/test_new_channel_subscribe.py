"""Subscribing to new channels from downloads, the download card's prompt, the
manage_subscriptions permission and turning Ask on when subscribing."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models import ChannelFollow, DownloadJob, JobStatus, KbChannel, User
from app.services import app_settings, follows
from app.services.auth import accounts
from app.services.knowledge import channels as kb_channels
from app.services.knowledge import listing

CHANNEL = "https://www.youtube.com/@dlchan"
NORMAL = "https://youtube.com/@dlchan"


def _setting(mode: str, members: bool = True) -> None:
    app_settings.save(
        {"new_channel_subscribe": mode, "new_channel_subscribe_members": members}
    )


def _finished_download(session: Session, user_id: int, add_video) -> int:
    video = add_video(channel="Dl Chan", channel_url=CHANNEL)
    job = DownloadJob(
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        status=JobStatus.completed,
        video_id=video.id,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    assert job.id is not None and video.id is not None
    follows.record_requester(session, job.id, user_id)
    session.commit()
    follows.follow_from_download(job.id, video.id)
    return job.id


def _followed(engine, user_id: int) -> list[ChannelFollow]:
    with Session(engine) as s:
        return list(
            s.exec(select(ChannelFollow).where(ChannelFollow.user_id == user_id)).all()
        )


def _prompt(c, job_id: int):
    [job] = [j for j in c.get("/api/downloads").json() if j["id"] == job_id]
    return job["subscribe_prompt"]


# --- the setting ---------------------------------------------------------------


def test_setting_defaults_and_round_trips(client, member_client):
    body = client.get("/api/settings").json()
    assert body["new_channel_subscribe"] == "ask"
    assert body["new_channel_subscribe_members"] is True
    resp = client.patch(
        "/api/settings",
        json={"new_channel_subscribe": "never", "new_channel_subscribe_members": False},
    )
    assert resp.status_code == 200
    # Members read it (the download card depends on it) but may not change it.
    body = member_client.get("/api/settings").json()
    assert body["new_channel_subscribe"] == "never"
    assert body["new_channel_subscribe_members"] is False
    assert (
        member_client.patch(
            "/api/settings", json={"new_channel_subscribe": "always"}
        ).status_code
        == 403
    )
    assert (
        client.patch("/api/settings", json={"new_channel_subscribe": "maybe"})
    ).status_code == 422


# --- what a finished download does ---------------------------------------------


def test_a_download_subscribes_nobody_by_itself(
    client, session, admin_user, add_video, init_db
):
    job_id = _finished_download(session, admin_user.id, add_video)
    assert _followed(init_db["engine"], admin_user.id) == []
    assert _prompt(client, job_id) == {"channel_url": NORMAL, "channel_name": "Dl Chan"}
    # Nor does a restart, for somebody with a library and no subscriptions.
    assert follows.seed_administrators() == 0
    assert _followed(init_db["engine"], admin_user.id) == []


def test_a_channel_is_offered_once_however_many_of_its_videos_finish(
    client, session, admin_user, add_video
):
    jobs = [_finished_download(session, admin_user.id, add_video) for _ in range(3)]
    offered = [job_id for job_id in jobs if _prompt(client, job_id)]
    assert offered == [jobs[-1]]  # the newest: it is at the top of the page


def test_a_channel_that_cannot_be_subscribed_to_is_never_offered(
    client, session, admin_user, add_video
):
    video = add_video(channel="Someone", channel_url="https://x.com/someone")
    job = DownloadJob(
        url="https://x.com/someone/status/1",
        status=JobStatus.completed,
        video_id=video.id,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    follows.record_requester(session, job.id, admin_user.id)
    session.commit()
    assert _prompt(client, job.id) is None


def test_always_subscribes_without_a_prompt(
    client, session, admin_user, add_video, init_db
):
    _setting("always")
    job_id = _finished_download(session, admin_user.id, add_video)
    [row] = _followed(init_db["engine"], admin_user.id)
    assert row.followed and row.channel_url == NORMAL
    assert _prompt(client, job_id) is None


def test_ask_prompts_the_requester_until_they_answer(
    client, member_client, session, admin_user, add_video, init_db
):
    _setting("ask")
    job_id = _finished_download(session, admin_user.id, add_video)
    assert _followed(init_db["engine"], admin_user.id) == []
    assert _prompt(client, job_id) == {"channel_url": NORMAL, "channel_name": "Dl Chan"}
    # Only the one who queued it is asked.
    assert _prompt(member_client, job_id) is None
    # Subscribing answers it...
    follows.follow(session, admin_user.id, NORMAL, "Dl Chan")
    assert _prompt(client, job_id) is None
    # ... and so does saying no (a tombstone).
    follows.unfollow(session, admin_user.id, NORMAL)
    assert _prompt(client, job_id) is None


def test_never_neither_subscribes_nor_prompts(
    client, session, admin_user, add_video, init_db
):
    _setting("never")
    job_id = _finished_download(session, admin_user.id, add_video)
    assert _followed(init_db["engine"], admin_user.id) == []
    assert _prompt(client, job_id) is None


@pytest.mark.parametrize("mode", ["always", "ask"])
def test_members_left_out_get_neither(
    mode, member_client, session, member_user, add_video, init_db
):
    _setting(mode, members=False)
    job_id = _finished_download(session, member_user.id, add_video)
    assert _followed(init_db["engine"], member_user.id) == []
    assert _prompt(member_client, job_id) is None


def test_members_included_are_treated_like_the_admin(
    member_client, session, member_user, add_video
):
    _setting("ask", members=True)
    job_id = _finished_download(session, member_user.id, add_video)
    assert _prompt(member_client, job_id)["channel_url"] == NORMAL


def _revoke(engine, user, permission: str) -> None:
    with Session(engine) as s:
        row = s.get(User, user.id)
        assert row is not None
        granted = accounts.effective_permissions(row) - {permission}
        accounts.update_user(s, user.id, granted=granted)


def test_without_manage_subscriptions_nothing_subscribes(
    member_client, session, member_user, add_video, init_db
):
    _revoke(init_db["engine"], member_user, "manage_subscriptions")
    job_id = _finished_download(session, member_user.id, add_video)
    assert _followed(init_db["engine"], member_user.id) == []
    _setting("ask")
    assert _prompt(member_client, job_id) is None
    assert (
        member_client.put("/api/follows", json={"channel_url": CHANNEL}).status_code
        == 403
    )
    assert (
        member_client.delete("/api/follows", params={"channel_url": CHANNEL})
    ).status_code == 403
    # Takeout may still make playlists, but not subscribe.
    resp = member_client.post(
        "/api/takeout/apply",
        json={
            "subscriptions": [{"channel_url": CHANNEL, "channel_name": "Dl Chan"}],
            "playlists": [],
        },
    )
    assert resp.status_code == 403
    assert _followed(init_db["engine"], member_user.id) == []


# --- turning Ask on when subscribing --------------------------------------------


@pytest.fixture
def channel_size(monkeypatch):
    """The upload count the YouTube lookup reports; no network."""
    size = {"count": 120}
    seen: list[str] = []

    def fake(url: str) -> listing.Preview:
        seen.append(url)
        return listing.Preview(
            channel_name="Dl Chan",
            channel_url=url,
            video_count=size["count"],
            has_streams=False,
        )

    monkeypatch.setattr(listing, "preview", fake)
    monkeypatch.setattr("app.api.follows.fetch_live_page", lambda *a, **k: "")
    size["seen"] = seen  # type: ignore[assignment]  # test bookkeeping
    return size


def _kb(engine) -> list[KbChannel]:
    with Session(engine) as s:
        return list(s.exec(select(KbChannel)).all())


def _subscribe(c) -> None:
    assert c.put("/api/follows", json={"channel_url": CHANNEL}).status_code == 200


def test_subscribing_indexes_the_channel_whatever_its_size(
    client, channel_size, init_db
):
    channel_size["count"] = 2400
    _subscribe(client)
    body = client.post("/api/follows/ask-index", json={"channel_url": CHANNEL}).json()
    assert body == {
        "channel_url": NORMAL,
        "channel_name": "Dl Chan",
        "video_count": 2400,
        "indexed": True,
        "already": False,
    }
    [kb] = _kb(init_db["engine"])
    assert kb.channel_url == NORMAL and kb.include_streams is False
    # It follows the app-wide limit rather than taking all 2,400.
    assert kb.max_videos is None
    # Asking again changes nothing and says it was on already.
    again = client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert again.json()["already"] is True
    assert len(_kb(init_db["engine"])) == 1


def test_turned_on_meanwhile_counts_as_already(client, monkeypatch, init_db):
    """Two subscribers at once: the second finds it on, not an error."""
    monkeypatch.setattr("app.api.follows.fetch_live_page", lambda *a, **k: "")

    def racing_preview(url: str) -> listing.Preview:
        with Session(init_db["engine"]) as s:
            s.add(KbChannel(channel_url=NORMAL, channel_name="Dl Chan"))
            s.commit()
        return listing.Preview(
            channel_name="Dl Chan", channel_url=url, video_count=10, has_streams=False
        )

    monkeypatch.setattr(listing, "preview", racing_preview)
    # Both look-ups before the insert miss it, as in a real race; add() then
    # finds it.
    real_find = kb_channels._find
    calls = {"n": 0}

    def late_find(session, url):
        calls["n"] += 1
        return None if calls["n"] <= 2 else real_find(session, url)

    monkeypatch.setattr(kb_channels, "_find", late_find)
    _subscribe(client)
    resp = client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert resp.status_code == 200
    assert resp.json()["already"] is True and resp.json()["indexed"] is True
    assert len(_kb(init_db["engine"])) == 1


def _status(engine) -> str:
    [kb] = _kb(engine)
    return kb.status.value


def test_captions_stop_with_the_last_subscriber(
    client, member_client, channel_size, init_db
):
    engine = init_db["engine"]
    for who in (client, member_client):
        _subscribe(who)
        who.post("/api/follows/ask-index", json={"channel_url": CHANNEL})

    client.delete("/api/follows", params={"channel_url": CHANNEL})
    assert _status(engine) == "queued"  # the member still subscribes
    member_client.delete("/api/follows", params={"channel_url": CHANNEL})
    assert _status(engine) == "paused"

    # Two subscribe again, before either asks for the captions: it goes on.
    _subscribe(client)
    _subscribe(member_client)
    client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert _status(engine) == "queued"

    # What an administrator paused stays paused.
    [kb] = _kb(engine)
    client.post(f"/api/ask/channels/{kb.id}/pause")
    member_client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert _status(engine) == "paused"


def test_captions_go_on_where_ask_was_turned_on_by_hand(client, channel_size, init_db):
    _subscribe(client)  # and Ask was left off, until:
    added = client.post("/api/ask/channels", json={"url": CHANNEL})
    assert added.status_code == 201
    client.delete("/api/follows", params={"channel_url": CHANNEL})
    assert _status(init_db["engine"]) == "queued"

    # Turned off, that choice is gone: by subscribing it is on for as long as
    # somebody subscribes.
    client.delete(f"/api/ask/channels/{added.json()['id']}")
    _subscribe(client)
    client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    client.delete("/api/follows", params={"channel_url": CHANNEL})
    assert _status(init_db["engine"]) == "paused"


def test_only_subscribers_index(client, channel_size, init_db):
    resp = client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert resp.status_code == 409
    assert resp.json()["code"] == "not_followed"
    assert channel_size["seen"] == []


def test_member_indexes_channels_while_included(member_client, channel_size, init_db):
    channel_size["count"] = 5000
    _subscribe(member_client)
    resp = member_client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert resp.status_code == 200 and resp.json()["indexed"] is True


@pytest.mark.parametrize(("mode", "members"), [("never", True), ("ask", False)])
def test_member_left_out_may_not_index(
    mode, members, member_client, channel_size, init_db
):
    _subscribe(member_client)
    _setting(mode, members)
    resp = member_client.post("/api/follows/ask-index", json={"channel_url": CHANNEL})
    assert resp.status_code == 403
    assert channel_size["seen"] == []


def test_only_always_seeds_the_administrator_from_the_library(
    session, admin_user, add_video
):
    add_video(channel="One", channel_url="https://www.youtube.com/@one")
    for mode in ("never", "ask"):
        _setting(mode)
        assert follows.seed_administrators() == 0
        assert follows.list_follows(session, admin_user.id) == []
    _setting("always")
    assert follows.seed_administrators() == 1


def test_the_list_says_which_channels_were_declined(client, session, admin_user):
    follows.follow(session, admin_user.id, NORMAL, "Dl Chan")
    assert client.get("/api/follows").json()["declined"] == []
    client.delete("/api/follows", params={"channel_url": CHANNEL})
    body = client.get("/api/follows").json()
    assert (body["items"], body["declined"]) == ([], [NORMAL])


# --- a download that subscribes also turns Ask on ------------------------------


def test_auto_subscribe_indexes_the_channel(
    session, admin_user, add_video, channel_size, init_db
):
    _setting("always")
    channel_size["count"] = 2400
    _finished_download(session, admin_user.id, add_video)
    [kb] = _kb(init_db["engine"])
    assert kb.channel_url == NORMAL and kb.added_by == admin_user.id


@pytest.mark.parametrize("mode", ["ask", "never"])
def test_no_auto_subscribe_no_index(
    mode, session, admin_user, add_video, channel_size, init_db
):
    _setting(mode)
    _finished_download(session, admin_user.id, add_video)
    assert _kb(init_db["engine"]) == []
    assert channel_size["seen"] == []


def test_included_member_auto_subscribe_indexes_too(
    session, member_user, add_video, channel_size, init_db
):
    _setting("always")
    _finished_download(session, member_user.id, add_video)
    assert len(_kb(init_db["engine"])) == 1


def test_a_failed_lookup_keeps_the_subscription(
    session, admin_user, add_video, monkeypatch, init_db
):
    _setting("always")

    def broken(url: str) -> listing.Preview:
        raise RuntimeError("YouTube is down")

    monkeypatch.setattr(listing, "preview", broken)
    _finished_download(session, admin_user.id, add_video)
    assert _followed(init_db["engine"], admin_user.id)[0].followed
    assert _kb(init_db["engine"]) == []
