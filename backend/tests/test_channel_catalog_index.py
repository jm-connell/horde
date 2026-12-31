"""index_catalog: the flat listing pass, its totals and completeness."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from typing import Any

import pytest
from sqlmodel import col, select

from app.context import current
from app.models import (
    ChannelAutodownload,
    ChannelCatalog,
    ChannelCatalogStatus,
    ChannelCatalogVideo,
    utcnow,
)
from app.services import channel_autodownload as ad
from app.services import follows
from app.services.channel_catalog import index as idx
from app.services.channel_catalog import runtime
from app.services.channel_catalog.pause import CatalogPause
from app.services.channel_catalog.query import catalog_feed_page
from app.services.extract_failure import youtube_resume_at

# Bound before the fixtures stub it.
_REAL_AFTER_CATALOG_UPDATE = ad.after_catalog_update
_REAL_DESCRIPTION_PASS = idx._run_description_pass

URL = "https://www.youtube.com/@alpha"


def _entries(n: int) -> list[dict[str, Any]]:
    return [
        {
            "id": f"v{i:010d}",
            "url": f"https://www.youtube.com/watch?v=v{i:010d}",
            "title": f"Video {i}",
        }
        for i in range(n)
    ]


def _catalog(session, **kwargs: Any) -> ChannelCatalog:
    catalog = ChannelCatalog(
        channel_url=URL,
        channel_name="Alpha",
        status=ChannelCatalogStatus.queued,
        **kwargs,
    )
    session.add(catalog)
    session.commit()
    session.refresh(catalog)
    return catalog


@pytest.fixture
def channel(monkeypatch):
    """A channel with ``uploads`` videos, served a page at a time."""
    state: dict[str, Any] = {"uploads": [], "pages": 0}

    def fake_page(_url: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        state["pages"] += 1
        page = state["uploads"][offset : offset + limit]
        return {
            "channel": "Alpha",
            "entries": page,
            "fetched": len(page),
            "has_more": len(page) == limit,
            "playlist_count": None,  # yt-dlp reports none for a paged listing
        }

    monkeypatch.setattr(
        idx,
        "_flat_pages",
        lambda url: nullcontext(lambda offset, limit: fake_page(url, offset, limit)),
    )
    monkeypatch.setattr(idx, "_fetch_flat_page", fake_page)
    monkeypatch.setattr(idx, "_run_description_pass", lambda *_a, **_k: None)
    monkeypatch.setattr(idx, "_enqueue_catalog_embeds", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "app.services.channel_autodownload.after_catalog_update",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(idx, "_max_videos", lambda: 100)
    monkeypatch.setattr(idx.time, "sleep", lambda _s: None)
    return state


def test_listing_end_replaces_a_stale_total(session, channel):
    # An earlier run stopped after 33 videos; the channel has 60.
    catalog = _catalog(session, channel_total=33, indexed_count=33, complete=True)
    channel["uploads"] = _entries(60)

    idx.index_catalog(catalog.id)
    session.refresh(catalog)

    assert catalog.indexed_count == 60
    assert catalog.channel_total == 60
    assert catalog.complete is True


def test_an_indexed_page_queues_the_channels_autodownload(
    session, channel, monkeypatch
):
    # The real hook, not the fixture's stub: autodownload of the two newest.
    monkeypatch.setattr(ad, "after_catalog_update", _REAL_AFTER_CATALOG_UPDATE)
    session.add(
        ChannelAutodownload(
            channel_url=URL,
            channel_name="Alpha",
            enabled=True,
            previous_mode="count",
            previous_count=2,
            quality_preset="1080p",
            anchor_ready=True,
        )
    )
    session.commit()
    queued: list[str] = []
    monkeypatch.setattr(
        ad, "enqueue_catalog_row", lambda _s, row, _p: queued.append(row.yt_id) or 1
    )
    catalog = _catalog(session)
    # Ten-minute uploads: not shorts, not live.
    channel["uploads"] = [
        {**e, "duration": 600, "live_status": "not_live"} for e in _entries(5)
    ]

    idx.index_catalog(catalog.id)

    assert queued == ["v0000000000", "v0000000001"]


def test_cap_reached_is_not_complete_even_with_a_stale_total(session, channel):
    # Prod: Linus Tech Tips had channel_total 33 and 1000 indexed, so the cap
    # looked like the whole channel.
    catalog = _catalog(session, channel_total=33, indexed_count=33, complete=True)
    channel["uploads"] = _entries(250)

    idx.index_catalog(catalog.id)
    session.refresh(catalog)

    assert catalog.indexed_count == 100
    assert catalog.channel_total is None
    assert catalog.complete is False
    assert catalog.status == ChannelCatalogStatus.ready


@pytest.fixture
def listing(monkeypatch):
    """A fake streamed listing that counts how often it is opened."""
    state: dict[str, Any] = {"uploads": [], "opens": 0, "fail_at": None}

    @contextmanager
    def fake_open(_url: str, *, tab: str = "videos") -> Iterator[dict[str, Any]]:
        state["opens"] += 1

        def entries() -> Iterator[dict[str, Any]]:
            for i, entry in enumerate(state["uploads"]):
                if i == state["fail_at"]:
                    state["fail_at"] = None
                    raise RuntimeError("Login required / age-restricted")
                yield entry

        yield {"channel": "Alpha", "playlist_count": None, "entries": entries()}

    monkeypatch.setattr("app.services.ytdlp_extract.open_channel_listing", fake_open)
    return state


def test_pages_in_order_come_from_one_listing(listing):
    listing["uploads"] = _entries(120)
    with idx._flat_pages(URL) as fetch:
        pages = [fetch(0, 50), fetch(50, 50), fetch(100, 50)]
    assert listing["opens"] == 1
    assert [p["fetched"] for p in pages] == [50, 50, 20]
    assert [p["has_more"] for p in pages] == [True, True, False]
    assert pages[2]["entries"][0]["id"] == "v0000000100"


def test_a_page_after_a_failed_one_reopens_at_its_offset(listing):
    listing["uploads"] = _entries(120)
    listing["fail_at"] = 10
    with idx._flat_pages(URL) as fetch:
        with pytest.raises(RuntimeError):
            fetch(0, 50)
        page = fetch(50, 50)
    assert listing["opens"] == 2
    assert page["entries"][0]["id"] == "v0000000050"


def test_listing_skips_entries_the_feed_drops(listing):
    # open_channel_listing yields None for shorts and the like: they count
    # towards the page size but are not indexed.
    listing["uploads"] = [None, *_entries(2)]
    with idx._flat_pages(URL) as fetch:
        page = fetch(0, 50)
    assert page["fetched"] == 3
    assert [e["id"] for e in page["entries"]] == ["v0000000000", "v0000000001"]


def test_an_empty_description_is_fetched_once(session, monkeypatch):
    from app.models import ChannelCatalogVideo

    catalog = _catalog(session)
    row = ChannelCatalogVideo(
        catalog_id=catalog.id,
        yt_id="v0000000000",
        url="https://www.youtube.com/watch?v=v0000000000",
        title="No words",
        position=0,
    )
    session.add(row)
    session.commit()
    calls: list[str] = []

    def fake_extract(url: str, opts: dict, **_kwargs: Any) -> dict[str, Any]:
        calls.append(url)
        return {"id": "v0000000000", "description": ""}

    monkeypatch.setattr(idx, "extract_info_gated", fake_extract)

    idx._run_description_pass(session, catalog)
    idx._run_description_pass(session, catalog)

    session.refresh(row)
    assert row.description == ""
    assert len(calls) == 1


def test_giving_up_on_failing_pages_leaves_the_total_unknown(session, monkeypatch):
    catalog = _catalog(session)

    def fake_page(_url: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        if offset == 0:
            return {
                "channel": "Alpha",
                "entries": _entries(50),
                "fetched": 50,
                "has_more": True,
                "playlist_count": None,
            }
        raise RuntimeError("Login required / age-restricted")

    monkeypatch.setattr(
        idx,
        "_flat_pages",
        lambda url: nullcontext(lambda offset, limit: fake_page(url, offset, limit)),
    )
    monkeypatch.setattr(idx, "_run_description_pass", lambda *_a, **_k: None)
    monkeypatch.setattr(idx, "_enqueue_catalog_embeds", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "app.services.channel_autodownload.after_catalog_update",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(idx.time, "sleep", lambda _s: None)

    idx.index_catalog(catalog.id)
    session.refresh(catalog)

    assert catalog.status == ChannelCatalogStatus.ready
    assert catalog.indexed_count == 50
    assert catalog.channel_total is None
    assert catalog.complete is False


def test_never_indexed_channels_go_before_refreshes(session):
    from datetime import timedelta

    from app.models import utcnow
    from app.services.channel_catalog.runtime import _next_queued

    now = utcnow()
    refresh = _catalog(session, finished_at=now - timedelta(days=1))
    refresh.updated_at = now - timedelta(hours=2)
    session.add(refresh)
    new = ChannelCatalog(
        channel_url="https://youtube.com/@beta",
        channel_name="Beta",
        status=ChannelCatalogStatus.queued,
        updated_at=now,
    )
    session.add(new)
    session.commit()

    job = _next_queued(session)
    assert job is not None
    assert job.id == new.id


# --- asking for a list: POST /api/channels/catalog/index and the queue -----------


def _ask(client, **body: Any):
    return client.post("/api/channels/catalog/index", json=body)


def _status(client, url: str = URL) -> dict[str, Any] | None:
    body = client.get(
        "/api/channels/catalog/status", params={"channel_url": url}
    ).json()
    return body["channel_catalog"]


def test_asking_for_a_channels_list_queues_it_and_the_indexer_fills_it(client, channel):
    channel["uploads"] = _entries(3)

    asked = _ask(client, url=URL, channel="Alpha")

    assert asked.status_code == 200, asked.text
    body = asked.json()
    assert (body["queued"], body["skipped"]) == (1, 0)
    assert body["detail"] == "Queued listing for Alpha"
    queued = _status(client)
    assert queued is not None and queued["id"] == body["catalog_id"]
    assert (queued["status"], queued["indexed_count"]) == ("queued", 0)

    idx.index_catalog(body["catalog_id"])  # the indexer's turn
    listed = _status(client)
    assert listed is not None
    assert (listed["status"], listed["indexed_count"]) == ("ready", 3)

    # A list that is there is left alone, unless a new listing is forced.
    assert _ask(client, url=URL).status_code == 200
    again = _status(client)
    assert again is not None and again["status"] == "ready"
    assert _ask(client, url=URL, force=True).json()["catalog_id"] == body["catalog_id"]
    forced = _status(client)
    assert forced is not None and forced["status"] == "queued"


def test_a_list_is_asked_for_by_the_library_channels_name(client, add_video):
    add_video(channel="Alpha", channel_url=URL)

    assert _ask(client, channel="Alpha").json()["queued"] == 1
    queued = _status(client)
    assert queued is not None and queued["status"] == "queued"
    # A channel Horde has no address for cannot be listed.
    unknown = _ask(client, channel="Nobody")
    assert unknown.status_code == 400
    assert "No YouTube channel URL" in unknown.json()["detail"]


def test_a_list_of_another_site_or_with_lists_turned_off_is_not_queued(client):
    other = _ask(client, url="https://vimeo.com/channels/staffpicks")
    assert other.status_code == 200
    assert (other.json()["queued"], other.json()["skipped"]) == (0, 1)

    from app.services import app_settings

    app_settings.save({"channel_catalog_enabled": False})
    off = _ask(client, url=URL)
    assert off.status_code == 400
    assert off.json()["detail"] == "Channel video lists are turned off"
    assert _status(client) is None


def test_relisting_everything_queues_each_library_channel_that_has_an_address(
    client, session, add_video
):
    add_video(channel="Alpha", channel_url=URL)
    add_video(channel="Beta", channel_url="https://www.youtube.com/@beta")
    add_video(channel="Local files", channel_url=None)
    # Alpha has its list already: a full relisting reads it again all the same.
    listed = _catalog(session, indexed_count=5)
    listed.status = ChannelCatalogStatus.ready
    session.add(listed)
    session.commit()

    body = _ask(client, mode="full").json()

    assert (body["queued"], body["skipped"], body["refreshed"]) == (2, 0, 0)
    for url in (URL, "https://www.youtube.com/@beta"):
        queued = _status(client, url)
        assert queued is not None and queued["status"] == "queued"


def test_refreshing_everything_reads_the_newest_uploads_of_a_listed_channel(
    client, session, add_video, monkeypatch
):
    """Without ``mode`` a channel that has its list only gets the new uploads
    added; one that has none is queued for a whole listing."""
    add_video(channel="Alpha", channel_url=URL)
    add_video(channel="Beta", channel_url="https://www.youtube.com/@beta")
    catalog = _catalog(session, indexed_count=1)
    catalog.status = ChannelCatalogStatus.ready
    session.add(catalog)
    session.add(
        ChannelCatalogVideo(
            catalog_id=catalog.id,
            yt_id="v0000000001",
            url="https://www.youtube.com/watch?v=v0000000001",
            title="Video 1",
            position=0,
        )
    )
    session.commit()

    def newest(channel_url: str, offset: int = 0, limit: int = 30, **_kw: Any):
        # ``_entries(2)``: video 0 is the new one, above the one listed.
        return {"channel": "Alpha", "entries": _entries(2), "has_more": False}

    monkeypatch.setattr("app.services.ytdlp_extract.fetch_channel_feed", newest)

    body = _ask(client).json()

    assert (body["queued"], body["refreshed"], body["skipped"]) == (1, 1, 0)
    alpha = _status(client)
    assert alpha is not None
    assert (alpha["status"], alpha["indexed_count"]) == ("ready", 2)
    beta = _status(client, "https://www.youtube.com/@beta")
    assert beta is not None and beta["status"] == "queued"


def test_a_listing_cut_short_by_a_restart_is_queued_again(client, session):
    from app.services.channel_catalog.runtime import recover_catalog_jobs

    catalog = _catalog(session)
    catalog.status = ChannelCatalogStatus.indexing
    session.add(catalog)
    session.commit()

    assert recover_catalog_jobs() == 1

    stuck = _status(client)
    assert stuck is not None and stuck["status"] == "queued"
    assert recover_catalog_jobs() == 0


# --- backing off when YouTube refuses (bot check, rate limit) --------------------

BOT = "ERROR: [youtube] v: Sign in to confirm you're not a bot"


@pytest.fixture
def refusing(channel, monkeypatch):
    """The real description pass over a channel whose videos YouTube may refuse."""
    monkeypatch.setattr(idx, "_run_description_pass", _REAL_DESCRIPTION_PASS)
    state: dict[str, Any] = {"asked": [], "refuse": lambda _url: True}

    def fake_extract(url: str, _opts: dict, **_kwargs: Any) -> dict[str, Any]:
        state["asked"].append(url)
        if state["refuse"](url):
            raise RuntimeError(BOT)
        return {"description": "words"}

    monkeypatch.setattr(idx, "extract_info_gated", fake_extract)
    channel["uploads"] = _entries(5)
    return state


def test_a_bot_check_ends_the_description_pass_and_pauses_it(
    session, refusing, init_db
):
    catalog = _catalog(session)
    idx.index_catalog(catalog.id)

    session.refresh(catalog)
    assert len(refusing["asked"]) == 1
    assert (catalog.status, catalog.indexed_count) == (ChannelCatalogStatus.ready, 5)
    ctx = init_db["ctx"]
    assert 1700 < ctx.catalog_pause.seconds_paused() <= 1800
    assert youtube_resume_at(ctx) is not None

    # A channel followed meanwhile is listed, without asking about its videos.
    other = ChannelCatalog(
        channel_url="https://www.youtube.com/@beta",
        status=ChannelCatalogStatus.queued,
    )
    session.add(other)
    session.commit()
    idx.index_catalog(other.id)
    session.refresh(other)
    assert (other.status, other.indexed_count) == (ChannelCatalogStatus.ready, 5)
    assert len(refusing["asked"]) == 1


def test_details_cut_short_are_fetched_once_the_pause_is_over(
    session, refusing, init_db
):
    first = _entries(1)[0]["url"]
    refusing["refuse"] = lambda url: url == first
    catalog = _catalog(session)
    idx.index_catalog(catalog.id)
    refresh = ChannelCatalog(
        channel_url="https://www.youtube.com/@beta",
        status=ChannelCatalogStatus.queued,
        finished_at=utcnow(),
        indexed_count=3,
    )
    session.add(refresh)
    session.commit()

    # A refresh is put aside, listed as before, so its feed keeps working.
    assert runtime.next_job(session) is None
    session.refresh(refresh)
    assert refresh.status == ChannelCatalogStatus.ready

    init_db["ctx"].catalog_pause.end()
    picked = {runtime.next_job(session)}
    session.refresh(refresh)
    session.refresh(catalog)
    assert picked <= {catalog.id, refresh.id}
    assert catalog.status == refresh.status == ChannelCatalogStatus.queued

    # The refused video is not asked again: it must not hold up the others.
    idx.index_catalog(catalog.id)
    assert refusing["asked"].count(first) == 1
    assert len(refusing["asked"]) == 5
    assert init_db["ctx"].catalog_pause.seconds_paused() == 0


def test_a_refused_listing_pauses_too_and_is_tried_again(session, channel, monkeypatch):
    def refused(_url: str):
        raise RuntimeError(BOT)

    monkeypatch.setattr(idx, "_flat_pages", refused)
    catalog = _catalog(session)
    idx.index_catalog(catalog.id)
    session.refresh(catalog)
    pause = current().catalog_pause
    assert catalog.status == ChannelCatalogStatus.error
    assert pause.seconds_paused() > 0

    pause.end()
    assert runtime.next_job(session) == catalog.id


def test_the_pause_doubles_until_a_request_works():
    pause = CatalogPause()
    lengths = []
    for _ in range(7):
        assert pause.push_back()
        assert not pause.push_back()  # still the same pause
        lengths.append(round(pause.seconds_paused() / 60))
        pause.end()
    assert lengths == [30, 60, 120, 240, 480, 720, 720]
    pause.succeeded()
    pause.push_back()
    assert round(pause.seconds_paused() / 60) == 30


def test_a_new_channel_does_not_wait_for_anothers_older_videos(
    session, channel, refusing, admin_user
):
    refusing["refuse"] = lambda _url: False
    channel["uploads"] = _entries(15)
    waiting = [
        ChannelCatalog(
            channel_url=f"https://www.youtube.com/@{name}",
            channel_name=name,
            status=ChannelCatalogStatus.queued,
            updated_at=utcnow() - timedelta(minutes=5 - n),
        )
        for n, name in enumerate(("nobodys", "first", "second"))
    ]
    session.add_all(waiting)
    session.commit()
    for name in ("first", "second"):
        follows.follow(session, admin_user.id, f"https://www.youtube.com/@{name}", name)

    def turns(n: int) -> list[str | None]:
        done = []
        for _ in range(n):
            session.expire_all()
            catalog = session.get(ChannelCatalog, runtime.next_job(session))
            assert catalog is not None
            idx.index_catalog(catalog.id)
            session.expire_all()
            done.append(catalog.channel_name)
        return done

    # Every list and the details of its ten newest come first (the last one has
    # nobody to make way for), ...
    assert turns(3) == ["nobodys", "first", "second"]
    assert len(refusing["asked"]) == 10 + 10 + 15
    assert {c.indexed_count for c in waiting} == {15}
    # One that waits shows what is listed, and is left alone while YouTube refuses.
    page = catalog_feed_page(session, waiting[1].channel_url)
    assert page is not None and len(page["entries"]) == 15
    current().catalog_pause.push_back()
    assert runtime.next_job(session) is None
    current().catalog_pause.end()
    # ... then the older ones, those of a channel nobody subscribes to last.
    assert turns(2) == ["first", "nobodys"]
    assert len(refusing["asked"]) == 45
    assert {c.status for c in waiting} == {ChannelCatalogStatus.ready}
    assert all(c.complete for c in waiting)


@pytest.mark.parametrize("opened", ["queued", "indexing"])
def test_a_new_subscription_opened_before_it_is_read_is_read_in_full(
    session, channel, refusing, init_db, opened
):
    channel["uploads"] = _entries(30)
    runtime.list_subscribed(URL, "Alpha")

    def open_it(_url: str = "") -> bool:
        runtime.maybe_enqueue_for_feed(URL)
        return False

    refusing["refuse"] = open_it if opened == "indexing" else lambda _url: False
    if opened == "queued":
        open_it()
    while (job := runtime.next_job(session)) is not None:
        idx.index_catalog(job)
        session.expire_all()
    assert len(set(refusing["asked"])) == len(refusing["asked"]) == 30
    catalog = session.exec(select(ChannelCatalog)).one()
    assert (catalog.status, catalog.phase) == (ChannelCatalogStatus.ready, None)


def test_a_subscription_alone_reads_only_the_newest_details(
    session, channel, refusing, init_db
):
    refusing["refuse"] = lambda _url: False
    channel["uploads"] = _entries(30)

    def work() -> int:
        """Whatever is queued; how many videos YouTube was asked about."""
        before = len(refusing["asked"])
        while (job := runtime.next_job(session)) is not None:
            idx.index_catalog(job)
            session.expire_all()
        return len(refusing["asked"]) - before

    runtime.list_subscribed(URL, "Alpha")
    assert work() == 10
    catalog = session.exec(select(ChannelCatalog)).one()
    assert (catalog.status, catalog.indexed_count) == (ChannelCatalogStatus.ready, 30)

    # The daily refresh asks about new uploads, not about the older ones.
    channel["uploads"] = [
        {**e, "id": f"n{i:010d}", "url": f"https://www.youtube.com/watch?v=n{i:010d}"}
        for i, e in enumerate(_entries(2))
    ] + _entries(30)
    catalog.updated_at = utcnow() - timedelta(days=2)
    session.add(catalog)
    session.commit()
    runtime.refresh_stale_catalogs()
    assert work() == 2

    # Somebody opens the channel: now the rest, without listing it anew.
    runtime.maybe_enqueue_for_feed(URL)
    assert work() == 20
    runtime.maybe_enqueue_for_feed(URL)
    assert work() == 0


def test_the_daily_refresh_of_a_subscription_reads_one_page(
    session, channel, monkeypatch
):
    def work() -> list[str]:
        channel["pages"] = 0
        idx.index_catalog(runtime.next_job(session))
        session.expire_all()
        rows = session.exec(
            select(ChannelCatalogVideo).order_by(col(ChannelCatalogVideo.position))
        ).all()
        return [r.yt_id for r in rows]

    def next_day() -> list[str]:
        catalog = session.exec(select(ChannelCatalog)).one()
        catalog.updated_at = utcnow() - timedelta(days=2)
        session.add(catalog)
        session.commit()
        runtime.refresh_stale_catalogs()
        return work()

    ids = [e["id"] for e in _entries(300)]
    channel["uploads"] = _entries(300)[60:]
    runtime.list_subscribed(URL, "Alpha")
    assert work() == ids[60:160]  # all a list holds here

    channel["uploads"] = _entries(300)[58:]
    assert next_day() == ids[58:158]
    assert channel["pages"] == 1

    # Nothing but new videos on the page: there may be more behind it.
    channel["uploads"] = _entries(300)
    assert next_day() == ids[:100]
    assert channel["pages"] == 3

    # A list may hold more now: read in full.
    monkeypatch.setattr(idx, "_max_videos", lambda: 150)
    assert next_day() == ids[:150]


@pytest.mark.parametrize("cut", ["refused", "shutdown", "autodownload"])
def test_a_read_that_broke_off_leaves_no_gap_in_a_subscriptions_list(
    session, channel, monkeypatch, cut
):
    def next_day() -> list[str]:
        catalog = session.exec(select(ChannelCatalog)).one()
        catalog.updated_at = utcnow() - timedelta(days=2)
        session.commit()
        runtime.refresh_stale_catalogs()
        idx.index_catalog(runtime.next_job(session))
        session.expire_all()
        rows = session.exec(
            select(ChannelCatalogVideo).order_by(col(ChannelCatalogVideo.position))
        ).all()
        return [r.yt_id for r in rows]

    ids = [e["id"] for e in _entries(300)]
    channel["uploads"] = _entries(300)[80:]
    runtime.list_subscribed(URL, "Alpha")
    idx.index_catalog(runtime.next_job(session))

    # 80 new videos, more than a page, and only the newest page gets saved.
    channel["uploads"] = _entries(300)
    with monkeypatch.context() as broken:
        if cut == "autodownload":
            for _ in range(2):  # it looks every hour
                idx.sync_feed_head(URL, limit=50)
        else:
            if cut == "refused":

                def refuse(_offset: int, _limit: int) -> dict[str, Any]:
                    raise RuntimeError("Sign in to confirm you're not a bot")

                broken.setattr(idx, "_flat_pages", lambda _url: nullcontext(refuse))
            else:
                stops = iter([False])
                broken.setattr(idx, "should_stop", lambda: next(stops, True))
            next_day()
    current().catalog_pause = CatalogPause()

    assert next_day() == ids[:100]


def test_a_list_that_failed_offline_is_tried_again_the_next_day(
    session, channel, monkeypatch
):
    def offline(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise RuntimeError("Failed to resolve 'www.youtube.com' (Name or service)")

    channel["uploads"] = _entries(30)
    runtime.list_subscribed(URL, "Alpha")
    idx.index_catalog(runtime.next_job(session))
    page = idx._fetch_flat_page
    for fetch, expected in (
        (offline, ChannelCatalogStatus.error),
        (page, ChannelCatalogStatus.ready),
    ):
        monkeypatch.setattr(idx, "_fetch_flat_page", fetch)
        session.expire_all()
        catalog = session.exec(select(ChannelCatalog)).one()
        catalog.updated_at = utcnow() - timedelta(days=2)
        session.commit()
        runtime.refresh_stale_catalogs()
        job = runtime.next_job(session)
        assert job is not None
        idx.index_catalog(job)
        session.refresh(catalog)
        assert (catalog.status, catalog.indexed_count) == (expected, 30)
