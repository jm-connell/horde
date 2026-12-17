"""Parental controls on Recommended, its live cards and channel suggestions, and
on the search of every channel's video list."""

from __future__ import annotations

from app.models import ChannelCatalog, ChannelCatalogStatus, ChannelCatalogVideo
from tests.test_discovery import _catalog, _discovered, _go_live

KIDS_URL = "https://www.youtube.com/@kidscraft"
NIGHT_URL = "https://www.youtube.com/@nightfrights"
ALLOWED = [{"url": KIDS_URL, "name": "Kids Craft"}]


def _restrict(client, member_user) -> None:
    resp = client.put(
        f"/api/users/{member_user.id}/allowed-channels", json={"channels": ALLOWED}
    )
    assert resp.status_code == 200, resp.text


def _feed_keys(member_client) -> set[str]:
    resp = member_client.get("/api/discover/feed", params={"limit": 60})
    assert resp.status_code == 200, resp.text
    return {i["key"] for i in resp.json()["items"]}


def test_recommended_shows_a_restricted_member_only_allowed_channels(
    client, member_client, member_user, session
):
    _discovered(session, member_user, "kidsfound01", "Paper planes", "Kids Craft")
    _discovered(session, member_user, "nightfound1", "Late horror", "Night Frights")
    _catalog(session, "NightOwls", [("nightlisted", "Owl hour", 2, None)])
    assert {"kidsfound01", "nightfound1", "nightlisted"} <= _feed_keys(member_client)

    _restrict(client, member_user)

    assert _feed_keys(member_client) == {"kidsfound01"}


def test_live_cards_of_other_channels_are_not_shown_to_a_restricted_member(
    app, client, member_client, member_user, session
):
    _discovered(session, member_user, "kidsfound01", "Paper planes", "Kids Craft")
    _go_live(app, session, member_user, "KidsCraft", "kidslive001")
    _go_live(app, session, member_user, "NightFrights", "nightlive01")
    assert {"kidslive001", "nightlive01"} <= _feed_keys(member_client)

    _restrict(client, member_user)

    assert _feed_keys(member_client) == {"kidsfound01", "kidslive001"}


def test_a_restricted_member_is_suggested_no_new_channels(
    client, member_client, member_user, session
):
    for n in range(3):
        _discovered(
            session, member_user, f"nightfnd{n:03d}", f"Horror {n}", "Night Frights"
        )

    def suggested() -> list[str]:
        resp = member_client.get("/api/discover/channels")
        assert resp.status_code == 200, resp.text
        return [c["name"] for c in resp.json()["items"]]

    assert suggested() == ["Night Frights"]

    _restrict(client, member_user)

    assert suggested() == []


def _listed(session, url: str, name: str, yt_id: str, title: str) -> None:
    """A channel's video list holding one video."""
    catalog = ChannelCatalog(
        channel_url=url, channel_name=name, status=ChannelCatalogStatus.ready
    )
    session.add(catalog)
    session.commit()
    session.add(
        ChannelCatalogVideo(
            catalog_id=catalog.id,
            yt_id=yt_id,
            url=f"https://www.youtube.com/watch?v={yt_id}",
            title=title,
            duration=600.0,
            position=0,
        )
    )
    session.commit()


def test_searching_every_video_list_finds_only_allowed_channels(
    client, member_client, member_user, session
):
    _listed(session, KIDS_URL, "Kids Craft", "kidslantern", "Paper lanterns")
    _listed(session, NIGHT_URL, "Night Frights", "nightlanter", "Haunted lanterns")

    def found(**params) -> set[str]:
        resp = member_client.get(
            "/api/channels/catalog/search", params={"q": "lanterns", **params}
        )
        assert resp.status_code == 200, resp.text
        return {e["id"] for e in resp.json()["entries"]}

    assert found() == {"kidslantern", "nightlanter"}

    _restrict(client, member_user)

    assert found() == {"kidslantern"}
    # Asking for the other channel's own list by its address finds nothing either.
    assert found(url=NIGHT_URL) == set()
    assert found(url=KIDS_URL) == {"kidslantern"}
