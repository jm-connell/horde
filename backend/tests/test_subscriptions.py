"""The Subscriptions list: follows, automatic downloads and cleanup rules in one place."""

from datetime import UTC, datetime

import pytest
from sqlmodel import Session

from app.models import (
    ChannelAutodownload,
    ChannelCatalog,
    ChannelRetention,
    KbChannel,
    KbChannelStatus,
)
from app.services import follows


def test_lists_follows_autodownloads_and_rules_by_channel(
    client, init_db, admin_user, member_user, add_video
):
    add_video(
        channel="Veritasium",
        channel_url="https://www.youtube.com/@veritasium",
        title="One",
    )
    add_video(
        channel="Veritasium",
        channel_url="https://www.youtube.com/@veritasium",
        title="Two",
        channel_subscriber_count=19_500_000,
    )
    with Session(init_db["engine"]) as s:
        follows.follow(s, admin_user.id, "https://www.youtube.com/@Veritasium", "Veri")
        follows.follow(s, admin_user.id, "https://www.youtube.com/@nobodyhere", None)
        # Someone else's follow is theirs alone.
        follows.follow(s, member_user.id, "https://www.youtube.com/@member", "Mem")
        s.add(
            ChannelAutodownload(
                channel_url="https://www.youtube.com/@veritasium/videos",
                channel_name="Veritasium",
                enabled=True,
                quality_preset="720p",
            )
        )
        s.add(
            ChannelAutodownload(
                channel_url="https://www.youtube.com/@off", enabled=False
            )
        )
        s.add(ChannelRetention(channel="Veritasium", enabled=True, keep_latest=20))
        s.add(
            ChannelCatalog(
                channel_url="https://www.youtube.com/@veritasium",
                finished_at=datetime(2026, 1, 2, tzinfo=UTC),
            )
        )
        s.commit()

    resp = client.get("/api/channels/subscriptions")

    assert resp.status_code == 200
    items = resp.json()["items"]
    # URLs come back in follows' canonical form (no www., handle lower-cased).
    assert [i["channel_url"] for i in items] == [
        "https://youtube.com/@nobodyhere",
        "https://youtube.com/@veritasium",
    ]
    nobody, veri = items
    assert nobody["following"] is True
    assert nobody["autodownload"] is False
    assert nobody["video_count"] == 0
    assert nobody["subscriber_count"] is None
    assert veri["channel_name"] == "Veritasium"  # the library's name wins
    assert veri["following"] is True
    assert veri["autodownload"] is True
    assert veri["quality_preset"] == "720p"
    assert veri["retention"]["keep_latest"] == 20
    assert veri["video_count"] == 2
    assert veri["subscriber_count"] == 19_500_000
    assert veri["checked_at"].startswith("2026-01-02")


def test_autodownload_shows_up_for_someone_who_does_not_follow(member_client, init_db):
    with Session(init_db["engine"]) as s:
        s.add(
            ChannelAutodownload(
                channel_url="https://www.youtube.com/@shared",
                channel_name="Shared",
                enabled=True,
            )
        )
        s.commit()

    items = member_client.get("/api/channels/subscriptions").json()["items"]

    assert [(i["channel_name"], i["following"], i["autodownload"]) for i in items] == [
        ("Shared", False, True)
    ]


# One channel by its two URL forms (issue #280).
HANDLE_URL = "https://youtube.com/@veritasium"
ID_URL = "https://youtube.com/channel/UCVeritasium0000000000"


def _follow_and_download(engine, user_id: int, *policy_urls: str) -> None:
    with Session(engine) as s:
        follows.follow(s, user_id, HANDLE_URL, "Veritasium")
        for url in policy_urls:
            s.add(
                ChannelAutodownload(
                    channel_url=url,
                    channel_name="Veritasium",
                    enabled=True,
                    quality_preset="720p",
                )
            )
        s.commit()


def test_handle_and_channel_id_forms_are_one_subscription(
    client, init_db, admin_user, add_video
):
    # Another site's channel with the same handle has nothing to do with it.
    add_video(channel="Not Tube", channel_url="https://www.tiktok.com/@veritasium")
    add_video(channel="Veritasium", channel_url=ID_URL)
    _follow_and_download(init_db["engine"], admin_user.id, ID_URL)
    with Session(init_db["engine"]) as s:
        s.add(ChannelRetention(channel="Veritasium", enabled=True, keep_latest=5))
        s.add(
            ChannelCatalog(
                channel_url=ID_URL,
                channel_name="Veritasium",
                finished_at=datetime(2026, 1, 3, tzinfo=UTC),
            )
        )
        s.commit()

    [item] = client.get("/api/channels/subscriptions").json()["items"]
    assert (item["channel_name"], item["following"]) == ("Veritasium", True)
    assert (item["autodownload"], item["quality_preset"]) == (True, "720p")
    assert item["retention"]["keep_latest"] == 5
    assert item["checked_at"].startswith("2026-01-03")
    assert item["video_count"] == 1


@pytest.mark.parametrize("policy_urls", [(ID_URL,), (ID_URL, HANDLE_URL)])
def test_automatic_downloads_can_be_turned_off_from_their_card(
    client, init_db, admin_user, policy_urls
):
    """A card's settings read and save the entry its "Auto" chip stands for."""
    _follow_and_download(init_db["engine"], admin_user.id, *policy_urls)

    def cards():
        return client.get("/api/channels/subscriptions").json()["items"]

    for card in [c for c in cards() if c["autodownload"]]:
        channel = {"url": card["channel_url"], "channel": card["channel_name"]}
        shown = client.get("/api/channels/autodownload", params=channel).json()
        assert shown["enabled"] is True
        client.put("/api/channels/autodownload", json={**channel, "enabled": False})

    [card] = cards()
    assert (card["following"], card["autodownload"]) == (True, False)


def test_what_ask_does_with_a_channel_comes_with_it(client, init_db, admin_user):
    with Session(init_db["engine"]) as s:
        for handle, name in (("@asked", "Asked"), ("@quiet", "Quiet")):
            follows.follow(s, admin_user.id, f"https://youtube.com/{handle}", name)
        # Known to Ask by its other address.
        s.add(
            KbChannel(
                channel_url="https://youtube.com/channel/UC" + "a" * 22,
                channel_name="Asked",
                status=KbChannelStatus.indexing,
            )
        )
        s.commit()

    items = client.get("/api/channels/subscriptions").json()["items"]

    assert [(i["channel_name"], i["ask_status"]) for i in items] == [
        ("Asked", "indexing"),
        ("Quiet", None),
    ]
