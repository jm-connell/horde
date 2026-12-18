"""Channel catalog keyword search: multi-term AND and semantic scoping."""

from sqlmodel import Session, select

from app.models import (
    ChannelCatalog,
    ChannelCatalogEmbedding,
    ChannelCatalogStatus,
    ChannelCatalogVideo,
)
from app.services.ai.embeddings import pack_vector
from app.services.channel_catalog.query import (
    search_catalog,
    update_catalog_video_fields,
)

LTT = "https://youtube.com/@linustechtips"
OTHER = "https://youtube.com/@otherchannel"
LINUS_TITLE = "I painted his House to Fix his WiFi"


def _add_catalog(session: Session, *, url: str, name: str) -> ChannelCatalog:
    catalog = ChannelCatalog(
        channel_url=url,
        channel_name=name,
        status=ChannelCatalogStatus.ready,
        indexed_count=0,
        complete=True,
    )
    session.add(catalog)
    session.commit()
    session.refresh(catalog)
    return catalog


def _add_video(
    session: Session,
    catalog: ChannelCatalog,
    *,
    yt_id: str,
    title: str,
    position: int,
    description: str | None = None,
) -> ChannelCatalogVideo:
    row = ChannelCatalogVideo(
        catalog_id=catalog.id,
        yt_id=yt_id,
        url=f"https://www.youtube.com/watch?v={yt_id}",
        title=title,
        description=description,
        position=position,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    catalog.indexed_count = (catalog.indexed_count or 0) + 1
    session.add(catalog)
    session.commit()
    return row


def _titles(rows: list[dict]) -> set[str]:
    return {str(r.get("title") or "") for r in rows}


def _search(client, q: str, **params) -> dict:
    """The keyword search of one channel's video list (``url``) or of them all."""
    resp = client.get(
        "/api/channels/catalog/search", params={"q": q, "semantic": False, **params}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _found(client, q: str, **params) -> set[str]:
    return _titles(_search(client, q, **params)["entries"])


def test_paint_and_paint_fix_match_linus_title(client, session):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    _add_video(session, catalog, yt_id="paintfix11", title=LINUS_TITLE, position=0)
    _add_video(
        session,
        catalog,
        yt_id="paintonly11",
        title="I painted a giant mural",
        position=1,
    )
    _add_video(
        session,
        catalog,
        yt_id="fixonly111",
        title="How to fix a broken router",
        position=2,
    )

    page = _search(client, "paint", url=LTT)
    assert _titles(page["entries"]) == {LINUS_TITLE, "I painted a giant mural"}
    assert page["from_catalog"] is True and page["catalog_indexed"] == 3

    assert _found(client, "paint fix", url=LTT) == {LINUS_TITLE}
    assert _found(client, "painted house wifi", url=LTT) == {LINUS_TITLE}
    # Every word must match: one of two is no hit.
    assert _found(client, "paint router", url=LTT) == set()


def test_a_keyword_only_search_never_asks_the_embedder(client, session, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        "app.services.ai.embeddings.embed_query",
        lambda q, *a, **k: calls.append(q) or None,
    )
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    _add_video(session, catalog, yt_id="paintfix11", title=LINUS_TITLE, position=0)

    # A sentence-like question: a semantic query if semantic search were on.
    question = "how do you paint the whole house"
    assert _found(client, question, url=LTT) == set()
    assert _found(client, question) == set()

    assert calls == []


def test_car_does_not_match_card_or_carriers(session):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    _add_video(
        session,
        catalog,
        yt_id="usedcar1111",
        title="I bought a cheap used car",
        position=0,
    )
    _add_video(
        session,
        catalog,
        yt_id="gpucard1111",
        title="The RTX 4090 graphics card",
        position=1,
    )
    _add_video(
        session,
        catalog,
        yt_id="carrier1111",
        title="Upgrade your home WiFi",
        position=2,
        description="Switch carriers and save on your phone plan.",
    )
    hits = search_catalog(session, LTT, "car", semantic=False)
    assert _titles(hits) == {"I bought a cheap used car"}


def test_match_reason_title_and_description(client, session):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    _add_video(session, catalog, yt_id="paintfix11", title=LINUS_TITLE, position=0)
    _add_video(
        session,
        catalog,
        yt_id="firetruck11",
        title="We built the ultimate gaming fire truck",
        position=1,
        description="We installed a wifi hotspot in the cab.",
    )
    paint = _search(client, "paint", url=LTT)["entries"]
    linus = next(r for r in paint if r["title"] == LINUS_TITLE)
    assert linus["match_reason"]["source"] == "title"

    wifi = _search(client, "wifi", url=LTT)["entries"]
    truck = next(r for r in wifi if "fire truck" in (r["title"] or "").lower())
    assert truck["match_reason"]["source"] == "description"
    assert "wifi" in (truck["match_reason"].get("snippet") or "").lower()


def test_search_all_catalogs_uses_token_and(client, session, add_video):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    other = _add_catalog(session, url=OTHER, name="Other")
    _add_video(session, catalog, yt_id="paintfix11", title=LINUS_TITLE, position=0)
    _add_video(session, catalog, yt_id="paintonly11", title="Just paint", position=1)
    _add_video(session, other, yt_id="otherfix111", title="Paint to fix", position=0)
    _add_video(session, other, yt_id="paintlib111", title="Fix paint", position=1)
    add_video(yt_id="paintlib111", title="Fix paint", channel="Other")

    page = _search(client, "paint fix")

    # Every channel's list, without what is downloaded already (the library
    # search shows that).
    assert {e["id"]: e["channel"] for e in page["entries"]} == {
        "paintfix11": "Linus Tech Tips",
        "otherfix111": "Other",
    }
    # The channel's own list keeps it, marked as downloaded.
    own = _search(client, "paint fix", url=OTHER, channel="Other")["entries"]
    assert {e["id"]: e["in_library"] for e in own} == {
        "otherfix111": False,
        "paintlib111": True,
    }


def test_short_query_skips_semantic_even_when_enabled(session, monkeypatch):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    _add_video(
        session,
        catalog,
        yt_id="usedcar1111",
        title="I bought a cheap used car",
        position=0,
    )
    calls = {"n": 0}

    def fake_embed(query: str):
        calls["n"] += 1
        return [1.0, 0.0]

    monkeypatch.setattr("app.services.ai.embeddings.embed_query", fake_embed)
    search_catalog(session, LTT, "car", semantic=True)
    assert calls["n"] == 0
    search_catalog(session, LTT, "hyprland", semantic=True)
    assert calls["n"] == 0
    search_catalog(session, LTT, "hyprland install guide", semantic=True)
    assert calls["n"] == 0


def test_semantic_hits_are_scoped_to_catalog(session, monkeypatch):
    ltt = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    other = _add_catalog(session, url=OTHER, name="Other")
    target = _add_video(
        session,
        ltt,
        yt_id="semltt11111",
        title="Unrelated LTT title",
        position=0,
    )
    outsider = _add_video(
        session,
        other,
        yt_id="semother111",
        title="Unrelated other title",
        position=0,
    )
    session.add(
        ChannelCatalogEmbedding(
            catalog_video_id=target.id,
            model="test",
            dim=2,
            vector=pack_vector([1.0, 0.0]),
            content_hash="a",
        )
    )
    session.add(
        ChannelCatalogEmbedding(
            catalog_video_id=outsider.id,
            model="test",
            dim=2,
            vector=pack_vector([1.0, 0.0]),
            content_hash="b",
        )
    )
    session.commit()

    monkeypatch.setattr(
        "app.services.ai.embeddings.embed_query",
        lambda query: [1.0, 0.0],
    )
    hits = search_catalog(session, LTT, "that episode about house wifi", semantic=True)
    ids = {r["id"] for r in hits}
    assert "semltt11111" in ids
    assert "semother111" not in ids
    reason = next(r["match_reason"] for r in hits if r["id"] == "semltt11111")
    assert reason["source"] == "related"


def test_update_catalog_video_fields_fills_dates_without_insert(session):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    row = _add_video(
        session, catalog, yt_id="paintfix11", title=LINUS_TITLE, position=0
    )
    assert row.published_at is None

    update_catalog_video_fields(
        LTT,
        [
            {
                "id": "paintfix11",
                "published_at": "20240901",
                "view_count": 123,
            },
            {
                "id": "notindexed1",
                "published_at": "20140101",
                "view_count": 9,
            },
        ],
    )
    session.refresh(row)
    assert row.published_at.startswith("2024-09-01")
    assert row.view_count == 123
    leftover = session.exec(
        select(ChannelCatalogVideo).where(ChannelCatalogVideo.yt_id == "notindexed1")
    ).all()
    assert leftover == []

    update_catalog_video_fields(
        LTT,
        [{"id": "paintfix11", "published_at": "20140101", "view_count": 50}],
    )
    session.refresh(row)
    assert row.published_at.startswith("2024-09-01")
    assert row.view_count == 50


def test_update_catalog_video_fields_skips_approximate_dates(session):
    catalog = _add_catalog(session, url=LTT, name="Linus Tech Tips")
    row = _add_video(
        session, catalog, yt_id="oldpaint111", title=LINUS_TITLE, position=0
    )
    assert row.published_at is None

    update_catalog_video_fields(
        LTT,
        [
            {
                "id": "oldpaint111",
                "published_at": "2014-01-01T00:00:00+00:00",
                "published_label": "12 years ago",
                "view_count": 100,
            }
        ],
    )
    session.refresh(row)
    assert row.published_at is None
    assert row.view_count == 100
