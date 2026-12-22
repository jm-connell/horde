"""Recommended's personal categories: stored interests and what each shows.

Vectors are tiny and hand made (``_vec(a)`` is a unit vector at angle ``a`` in
the plane of two axes), so closeness is plain from the angles.
"""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.context import get_engine
from app.models import RecCategory
from app.services import app_settings
from app.services.ai import embeddings
from app.services.discovery import (
    category_feed,
    category_store,
    closeness,
    interests,
    relevance,
    topics,
)
from app.services.discovery.candidates import Candidate
from app.services.discovery.history import Watch
from app.services.discovery.interests import Interest
from app.services.discovery.picks import Feed
from app.services.discovery.runtime import DiscoveryRuntime
from app.services.discovery.tuning import DEFAULTS, PRESETS

NOW = datetime(2026, 11, 26, tzinfo=UTC)

# Hand-made vectors: closeness is their plain cosine (see the fixture).
pytestmark = pytest.mark.usefixtures("plain_vectors")


def _vec(angle: float, axis: int = 0) -> list[float]:
    out = [0.0] * 6
    out[axis] = math.cos(angle)
    out[axis + 1] = math.sin(angle)
    return out


def _group(angle: float, axis: int = 0, *, name=None, era="recent", known_as=None):
    """A group at ``angle``; ``name`` is the chat model's for it (None: it gave
    none), ``known_as`` the name of the category it was shown as."""
    watch = Watch(
        key="w",
        yt_id="seedvideo01",
        video_id=None,
        title="Seed",
        channel="Ch",
        channel_url="",
        watched_at=NOW,
        engagement=1.0,
        finished=True,
    )
    return Interest(
        era=era,
        watches=[watch],
        weights=[1.0],
        centroid=np.asarray(_vec(angle, axis), dtype=np.float32),
        queries=["a search"],
        name=name,
        known_as=known_as,
    )


@pytest.fixture
def sync(session, admin_user):
    """``sync(*groups)`` -> the user's categories after that pass."""

    def run(*groups, now=NOW):
        return category_store.sync(session, admin_user.id, list(groups), now)

    return run


def test_a_category_keeps_its_id_and_name_as_the_history_moves(sync):
    [first] = sync(_group(0.0, name="Home servers"))
    # The same interest, re-clustered: a slightly different centre, and the
    # chat model, not shown the chip's name, has another wording for it.
    [again] = sync(_group(0.2, name="Server racks"))
    assert (again.id, again.name) == (first.id, "Home servers")
    assert category_store.centre(again)[1] == pytest.approx(math.sin(0.2), abs=1e-5)
    # It did not answer this time: the chip stays, and still follows the history.
    [kept] = sync(_group(0.3))
    assert (kept.id, kept.name) == (first.id, "Home servers")
    assert category_store.centre(kept)[1] == pytest.approx(math.sin(0.3), abs=1e-5)
    # Shown the name with the group's titles, it gives another: the name no
    # longer fits.
    [renamed] = sync(_group(0.3, name="Homelab", known_as="Home servers"))
    assert (renamed.id, renamed.name) == (first.id, "Homelab")


def test_a_category_begins_with_a_chat_models_name(sync):
    """A group the chat model has not named is no chip, whatever its titles
    say: their words cannot tell how broad the subject is ("Champs Scrims" for
    Apex Legends), nor which groups matter (only those whose titles happen to
    share a word got a name)."""
    assert sync(_group(0.0)) == []
    [row] = sync(_group(0.0, name="Home servers"))
    assert (row.name, row.named_by) == ("Home servers", "llm")


def test_a_category_the_chat_model_finds_no_topic_in_goes(sync):
    [row] = sync(_group(0.0, name="Funniest moments"))
    again = _group(0.1, known_as=row.name)
    again.no_topic = True
    assert sync(again) == []


def test_an_interest_that_left_is_forgotten_after_a_while(session, admin_user):
    category_store.sync(session, admin_user.id, [_group(0.0, name="Old")], NOW)
    other = [_group(0.0, axis=2, name="New")]
    soon = NOW + timedelta(days=3)
    assert {
        r.name for r in category_store.sync(session, admin_user.id, other, soon)
    } == {
        "Old",
        "New",
    }
    later = NOW + timedelta(days=20)
    assert [
        r.name for r in category_store.sync(session, admin_user.id, other, later)
    ] == ["New"]


def test_a_category_of_another_vector_size_does_not_stop_naming(
    session, admin_user, monkeypatch
):
    """After the embed model changed, a stored row has the old model's size:
    the groups are told nothing about it, the pass goes on, and ``sync``
    replaces it."""
    session.add(
        RecCategory(
            user_id=admin_user.id,
            name="Stale",
            centroid=embeddings.pack_vector([1.0, 0.0]),
            dim=2,
        )
    )
    session.commit()
    monkeypatch.setattr(
        category_store, "interests", lambda *_args, **_kwargs: ([_group(0.0)], [])
    )
    _chat_model(
        monkeypatch,
        '{"groups": [{"group": 1, "name": "Now", "queries": ["a search"]}]}',
    )
    recent, dormant, _answered = category_store.named_groups(
        session, DiscoveryRuntime(), admin_user.id, [], NOW, interests.DEFAULT_WINDOW
    )
    assert (recent[0].row, recent[0].known_as) == (None, None)
    rows = category_store.sync(session, admin_user.id, recent + dormant, NOW)
    assert [r.name for r in rows] == ["Now"]


def test_a_group_without_a_name_or_a_centre_is_no_category(session, admin_user):
    nameless = _group(0.0)
    flat = _group(0.0, name="Channel")
    flat.centroid = None
    assert category_store.sync(session, admin_user.id, [nameless, flat], NOW) == []


def test_half_life_follows_how_old_the_watched_videos_were():
    assert category_store.half_life([10.0] * 8) == 90.0  # this month's uploads
    assert category_store.half_life([400.0] * 8) == 800.0
    assert category_store.half_life([1200.0] * 8) is None  # old videos: age is moot
    assert category_store.half_life([10.0] * 4) is None  # too little to tell


# --- what a category shows -----------------------------------------------------


def _cand(key, channel, vec, *, pool="discovery", days_old=30, views=10_000):
    c = Candidate(
        key=key,
        pool=pool,
        title=key,
        channel=channel,
        channel_url=f"https://www.youtube.com/@{channel.lower()}",
        yt_id=key,
        published=NOW - timedelta(days=days_old),
        view_count=views,
    )
    c.vec = vec  # type: ignore[attr-defined]  # test-only: read by the fake sims
    return c


@pytest.fixture
def measure(monkeypatch, session, admin_user):
    """``measure(pool, categories, ...)`` -> the Browse for that pool.
    ``subjects``: the vectors of what the categories are called (by name);
    without one, its text could not be embedded."""

    def sims(_session, _runtime, cands, seeds):
        out = np.full((len(cands), len(seeds)), np.nan, dtype=np.float32)
        for i, c in enumerate(cands):
            vec = getattr(c, "vec", None)
            if vec is not None:
                out[i] = np.asarray(vec, dtype=np.float32) @ seeds.T
        return out

    monkeypatch.setattr(relevance, "candidate_sims", sims)
    monkeypatch.setattr(category_feed, "MIN_CATEGORY_PICKS", 1)

    embedded: dict[str, np.ndarray] = {}
    monkeypatch.setattr(
        topics,
        "vectors_within",
        lambda _runtime, texts, _wait: [embedded.get(text) for text in texts],
    )

    def run(
        pool, categories, *, known=(), tuning=DEFAULTS, half_life=None, subjects=None
    ):
        embedded.clear()
        embedded.update(
            (name, np.asarray(vec, dtype=np.float32))
            for name, vec in (subjects or {}).items()
        )
        for row in session.exec(select(RecCategory)).all():
            session.delete(row)
        session.commit()
        ids = {}
        for n, (name, vec) in enumerate(categories):
            row = RecCategory(
                user_id=admin_user.id,
                name=name,
                dim=len(vec),
                centroid=embeddings.pack_vector(vec),
                weight=10 - n,
                half_life_days=(half_life or {}).get(name),
            )
            session.add(row)
            session.commit()
            ids[name] = row.id
        feed = Feed([], {}, False, pool=pool, known_channels=set(known))
        browse = category_feed.prepare(
            session, None, feed, admin_user.id, 1, tuning, NOW
        )
        return browse, ids

    return run


CATS = [("Code", _vec(0.0)), ("Hardware", _vec(0.0, 2)), ("Wood", _vec(0.0, 4))]


def _keys(browse, cat_id, *, loose=None):
    return [
        i.candidate.key
        for i in browse.listing(cat_id).items
        if loose is None or i.loose == loose
    ]


def test_a_video_is_in_its_nearest_category_only(measure):
    pool = (
        [_cand(f"code{n}", f"C{n}", _vec(0.05 * n)) for n in range(6)]
        + [_cand(f"hard{n}", f"H{n}", _vec(0.05 * n, 2)) for n in range(6)]
        + [_cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)]
        # Between code and hardware, nearer hardware.
        + [_cand("review", "Mixed", [0.6, 0.0, 0.8, 0.0, 0.0, 0.0])]
        + [_cand("novector", "Plain", None)]
    )
    browse, ids = measure(pool, CATS)
    assert [c.name for c in browse.listed] == ["Code", "Hardware", "Wood"]
    assert set(_keys(browse, ids["Code"], loose=False)) == {
        f"code{n}" for n in range(6)
    }
    assert "review" in _keys(browse, ids["Hardware"], loose=False)
    # In Code it is only further afield, after every close match.
    assert "review" in _keys(browse, ids["Code"], loose=True)
    assert _keys(browse, ids["Code"])[:6] == _keys(browse, ids["Code"], loose=False)
    assert all("novector" not in _keys(browse, i) for i in ids.values())


def test_old_videos_sink_only_where_the_user_watches_recent_ones(measure):
    pool = (
        [_cand(f"new{n}", f"C{n}", _vec(0.02 * n), days_old=20) for n in range(6)]
        + [_cand("ipad2022", "Old", _vec(0.01), days_old=4 * 365)]
        + [_cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)]
    )
    browse, ids = measure(pool, CATS, half_life={"Code": 90.0})
    assert "ipad2022" in _keys(browse, ids["Code"], loose=True)
    # No half-life (they watch old videos here): it is as close as it looks.
    browse, ids = measure(pool, CATS)
    assert "ipad2022" in _keys(browse, ids["Code"], loose=False)


def test_no_channel_fills_a_category(measure):
    pool = (
        [_cand(f"big{n}", "Big", _vec(0.001 * n), pool="catalog") for n in range(30)]
        + [
            _cand(f"a{n}", "Aa", _vec(0.1 + 0.001 * n), pool="catalog")
            for n in range(6)
        ]
        + [
            _cand(f"b{n}", "Bb", _vec(0.12 + 0.001 * n), pool="catalog")
            for n in range(6)
        ]
        + [
            _cand(f"c{n}", "Cc", _vec(0.14 + 0.001 * n), pool="catalog")
            for n in range(6)
        ]
        + [_cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)]
    )
    browse, ids = measure(pool, CATS)
    channels = [i.candidate.channel for i in browse.listing(ids["Code"]).items]
    # While the others have something to show, Big is at most one in four.
    for start in range(20):
        assert channels[start : start + 4].count("Big") <= 1
    assert channels.count("Big") == 30  # nothing dropped, only spaced out


def _new_in_first(browse, cat_id, places=24):
    return sum(1 for i in browse.listing(cat_id).items[:places] if i.bucket == "new")


def test_new_channels_follow_the_lead_and_never_sit_together(measure):
    pool = (
        [
            _cand(f"lib{n}", f"L{n % 9}", _vec(0.001 * n), pool="library")
            for n in range(60)
        ]
        + [_cand(f"new{n}", f"N{n}", _vec(0.001 * n)) for n in range(30)]
        + [_cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)]
    )
    browse, ids = measure(pool, CATS)
    kinds = [i.bucket for i in browse.listing(ids["Code"]).items if not i.loose]
    assert kinds[:3] == ["similar"] * 3
    woven = kinds[: kinds.index("new") + 40]
    assert all(pair != ("new", "new") for pair in zip(woven, woven[1:], strict=False))
    assert kinds.count("new") == 30  # all of them, the leftovers at the end


def test_the_algorithm_and_the_supply_set_how_much_is_new(measure):
    def pool(familiar):
        return (
            [
                _cand(f"lib{n}", f"L{n % 9}", _vec(0.001 * n), pool="library")
                for n in range(familiar)
            ]
            + [_cand(f"new{n}", f"N{n}", _vec(0.001 * n)) for n in range(60)]
            + [_cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)]
        )

    by_id = {p.id: p.tuning for p in PRESETS}
    plenty, ids = measure(pool(60), CATS, tuning=by_id["explorer"])
    explorer = _new_in_first(plenty, ids["Code"])
    plenty, ids = measure(pool(60), CATS, tuning=by_id["familiar"])
    familiar = _new_in_first(plenty, ids["Code"])
    assert explorer > familiar > 0
    # Little that is familiar: more of the top goes to new channels.
    thin, ids = measure(pool(12), CATS, tuning=by_id["familiar"])
    assert _new_in_first(thin, ids["Code"]) > familiar


def test_a_channel_the_user_watches_is_familiar(measure):
    pool = [_cand(f"v{n}", "Known", _vec(0.01 * n)) for n in range(4)] + [
        _cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)
    ]
    browse, ids = measure(pool, CATS, known={"known"})
    assert {i.bucket for i in browse.listing(ids["Code"]).items if not i.loose} == {
        "similar"
    }
    assert browse.listing(ids["Code"]).channels == {}


def test_later_finds_join_the_end_of_a_list(measure):
    pool = [_cand(f"code{n}", f"C{n}", _vec(0.05 * n)) for n in range(6)] + [
        _cand(f"wood{n}", f"W{n}", _vec(0.05 * n, 4)) for n in range(6)
    ]
    browse, ids = measure(pool, CATS)
    before = _keys(browse, ids["Code"])
    added = browse.append(
        None,
        None,
        ids["Code"],
        [
            _cand("found1", "F", _vec(0.02)),
            _cand("code1", "C1", _vec(0.05)),  # already listed
            _cand("offtopic", "F", _vec(0.0, 2)),
            _cand("blank", "F", None),
        ],
    )
    assert added == 1
    assert _keys(browse, ids["Code"]) == [*before, "found1"]


def test_without_vectors_there_are_no_categories(measure):
    browse, ids = measure([_cand("plain", "P", None)], CATS)
    assert browse.listed == []
    assert _keys(browse, ids["Code"]) == []


def test_a_later_find_off_the_topic_stays_out_of_a_one_topic_pool(measure):
    """Everything known is about as near to the category (no scale to place a
    newcomer on): a find joins only when it is as near too."""
    pool = [_cand(f"code{n}", f"C{n}", _vec(0.001 * n)) for n in range(6)]
    browse, ids = measure(pool, [("Code", _vec(0.0))])
    added = browse.append(
        None,
        None,
        ids["Code"],
        [_cand("near", "F", _vec(0.002)), _cand("far", "F", _vec(0.0, 2))],
    )
    assert added == 1
    assert _keys(browse, ids["Code"])[-1] == "near"


def test_a_second_row_for_the_same_interest_is_dropped(session, admin_user):
    for _ in range(2):  # two refreshes at once each made the row
        session.add(
            RecCategory(
                user_id=admin_user.id,
                name="Twin",
                dim=6,
                centroid=embeddings.pack_vector(_vec(0.0)),
            )
        )
    session.commit()
    rows = category_store.sync(session, admin_user.id, [_group(0.0, name="Twin")], NOW)
    assert [r.name for r in rows] == ["Twin"]


def test_the_chat_models_searches_stay_when_it_does_not_answer(sync):
    """Searches come with the name. A pass without the model has only the
    titles' words to search for, and the category keeps the model's."""
    named = _group(0.0, name="Homelab")
    named.queries = ["rack mount home server build"]
    sync(named)
    words = _group(0.0)
    words.queries = ["server words"]
    [row] = sync(words)
    assert category_store.queries(row) == ["rack mount home server build"]
    again = _group(0.0, name="Homelab")
    again.queries = ["homelab rack tour"]
    [row] = sync(again)
    assert category_store.queries(row) == ["homelab rack tour"]


# --- names and searches -------------------------------------------------------


def _watch(title, channel="Octagon Archive", video=None):
    return Watch(
        key=title,
        yt_id=None,
        video_id=video.id if video else None,
        title=title,
        channel=channel,
        channel_url="",
        watched_at=NOW,
        engagement=1.0,
        finished=True,
    )


def test_a_group_is_told_which_category_it_is(session, admin_user, sync):
    [row] = sync(_group(0.0, name="Home servers"))
    same, other = _group(0.2), _group(0.0, axis=2)
    category_store.note_rows(session, None, admin_user.id, [same, other])
    assert (same.row, same.known_as) == (row.id, "Home servers")
    assert (other.row, other.known_as) == (None, None)
    prompt = interests._query_prompt([same, other])
    # ... and which name it may not have: that of the channel it is.
    assert 'Group 1 (named "Home servers"; not "Ch", its channel):' in prompt
    assert 'Group 2 (not "Ch", its channel):' in prompt


def test_the_chat_model_names_the_topic_from_across_the_group():
    his = [_watch(f"Alexander Volkanovski vs Max Holloway {n}") for n in range(6)]
    group = Interest(
        era="recent",
        watches=his + [_watch(f"Jon Jones vs Stipe Miocic {n}") for n in range(6)],
        weights=[1.0] * 6 + [0.3] * 6,
    )
    prompt = interests._query_prompt([group])
    # Not only the strongest six, all of them his.
    assert "Jon Jones vs Stipe Miocic 5" in prompt


def test_a_tag_in_a_channels_name_is_searched_when_other_channels_use_it(
    session, add_video
):
    """Searches leave channels' names out (they are for finding other
    creators). UFC and MMA on both channels' videos are the subject."""

    def group(channels, tags):
        watches = []
        for n, channel in enumerate(channels):
            video = add_video(title=f"Main event {n}", channel=channel, tags=tags)
            watches.append(_watch(video.title, channel, video))
        g = Interest(era="recent", watches=watches, weights=[1.0] * len(watches))
        interests.keyword_queries(session, [g], watches)
        return g

    shared = group(["UFC", "UFC", "ESPN MMA", "ESPN MMA"], ["UFC", "MMA"])
    assert shared.queries[0] == "main event"
    assert sorted(shared.queries[1].split()) == ["mma", "ufc"]
    own = group(["Octagon Archive"] * 4, ["Octagon Archive", "Cage"])
    assert own.queries == ["main event"]


def test_chat_commands_in_a_streams_title_are_not_searched(session):
    watches = [
        _watch(f"ALGS Scrims Day {n} | B Stream !youtube !cheeky", "Wigg")
        for n in range(4)
    ]
    g = Interest(era="recent", watches=watches, weights=[1.0] * 4)
    interests.keyword_queries(session, [g], watches)
    assert g.queries == ["algs scrims"]


# --- one name per chip ----------------------------------------------------------


def test_a_chip_never_takes_another_chips_name(sync):
    first, other = sync(
        _group(0.0, name="Alexander Volkanovski"), _group(0.0, axis=2, name="UFC")
    )
    # Shown his chip's name, the chat model now calls that group "UFC" too. Had
    # it meant one interest the two would have been made one before this
    # (``merge_same``): here "UFC" is another chip's, and stays that chip's.
    rows = sync(
        _group(0.1, name="UFC", known_as="Alexander Volkanovski"),
        _group(0.1, axis=2, name="UFC", known_as="UFC"),
    )
    assert {r.id: r.name for r in rows} == {
        first.id: "Alexander Volkanovski",
        other.id: "UFC",
    }
    # A new group given a name a chip has is not a second chip of that name.
    rows = sync(_group(0.1), _group(0.1, axis=2), _group(0.0, axis=4, name="UFC"))
    assert sorted(r.name for r in rows) == ["Alexander Volkanovski", "UFC"]


def test_chips_stored_under_one_name_keep_only_one(session, admin_user):
    for angle in (0.0, 1.5):  # two interests, saved before names were unique
        session.add(
            RecCategory(
                user_id=admin_user.id,
                name="UFC",
                dim=6,
                centroid=embeddings.pack_vector(_vec(angle)),
                seen_at=NOW,
            )
        )
    session.commit()
    rows = category_store.sync(session, admin_user.id, [_group(0.0, name="UFC")], NOW)
    assert [r.name for r in rows] == ["UFC"]


# --- which watches are an interest ----------------------------------------------

DIM = 12
#: The tests' vectors share nothing: what is taken off them is nothing.
PLAIN = np.zeros(DIM, dtype=np.float32)


def _spot(a: int, b: int | None = None, angle: float = 0.0) -> np.ndarray:
    """A unit vector on axis ``a``, turned ``angle`` toward axis ``b``."""
    out = np.zeros(DIM, dtype=np.float32)
    out[a] = math.cos(angle)
    if b is not None:
        out[b] = math.sin(angle)
    return out


def _history(*parts):
    """Watches and their vectors: ``parts`` are (prefix, channel, vectors)."""
    watches, vectors = [], {}
    for prefix, channel, vecs in parts:
        for n, vec in enumerate(vecs):
            watch = _watch(f"{prefix}{n}", channel if channel else f"{prefix} {n}")
            watches.append(watch)
            vectors[watch.key] = vec
    return watches, vectors


def _keys_of(group):
    return sorted(w.key for w in group.watches)


def test_watches_on_no_shared_subject_are_in_no_interest():
    """A person watches plenty that is no interest of theirs: here one video
    each on five things. They are not handed out among the interests (that
    made a group of leftovers, named for one of them, listing everything)."""
    watches, vectors = _history(
        ("server", "Lab", [_spot(0, 1, 0.05 * n) for n in range(5)]),
        ("fight", "Cage", [_spot(2, 3, 0.05 * n) for n in range(4)]),
        ("other", None, [_spot(4 + n) for n in range(5)]),
    )
    groups = interests.group(
        watches,
        [1.0] * len(watches),
        vectors,
        era="recent",
        cap=8,
        mean=PLAIN,
        keep_rest=True,
    )
    servers, fights, rest = groups
    assert _keys_of(servers) == [f"server{n}" for n in range(5)]
    assert _keys_of(fights) == [f"fight{n}" for n in range(4)]
    assert rest.rest and _keys_of(rest) == [f"other{n}" for n in range(5)]
    # The rest has no centre: it is no topic of the feed and no category.
    assert rest.centroid is None
    # Without ``keep_rest`` (older watches) they are simply left out.
    older = interests.group(
        watches, [1.0] * 14, vectors, era="throwback", cap=8, mean=PLAIN
    )
    assert len(older) == 2


def test_two_watches_are_not_an_interest():
    watches, vectors = _history(
        ("server", "Lab", [_spot(0, 1, 0.05 * n) for n in range(3)]),
        ("pair", "Duo", [_spot(2), _spot(2, 3, 0.05)]),
    )
    groups = interests.group(
        watches, [1.0] * 5, vectors, era="recent", cap=8, mean=PLAIN
    )
    assert [_keys_of(g) for g in groups] == [["server0", "server1", "server2"]]


def test_a_watch_joins_a_group_it_is_close_to_as_a_whole():
    """Each new watch is compared with the group's centre, not with every
    member: a run of episodes that drift a little stays one interest."""
    watches, vectors = _history(
        ("ep", "Series", [_spot(0, 1, 0.3 * n) for n in range(5)]),
    )
    [series] = interests.group(
        watches, [1.0] * 5, vectors, era="recent", cap=8, mean=PLAIN
    )
    assert len(series.watches) == 5
    # Its centre is the mean of the five, at the mean's own length.
    assert series.centre is not None
    assert np.allclose(
        series.centre, np.mean([vectors[f"ep{n}"] for n in range(5)], axis=0), atol=1e-5
    )
    assert 0.5 < series.length < 1.0
    # ... though the first and last are far apart on their own.
    assert float(vectors["ep0"] @ vectors["ep4"]) < interests.MERGE_SIMILARITY


def _with_shared(topic: np.ndarray) -> np.ndarray:
    """``topic`` as an embed model would give it: mostly what all text shares
    (the last axis), so unrelated videos have a cosine of 0.81."""
    out = 0.436 * topic
    out[DIM - 1] = 0.9
    return closeness.unit(out)


SHARED = np.zeros(DIM, dtype=np.float32)
SHARED[DIM - 1] = 0.9


def test_grouping_ignores_what_every_video_shares():
    watches, vectors = _history(
        ("server", "Lab", [_with_shared(_spot(0, 1, 0.05 * n)) for n in range(4)]),
        ("fight", "Cage", [_with_shared(_spot(2, 3, 0.05 * n)) for n in range(4)]),
    )
    assert float(vectors["server0"] @ vectors["fight0"]) > 0.8
    # Read as they are, the eight are all "close": one group of everything.
    as_given = interests.group(
        watches, [1.0] * 8, vectors, era="recent", cap=8, mean=PLAIN
    )
    assert [len(g.watches) for g in as_given] == [8]
    apart = interests.group(
        watches, [1.0] * 8, vectors, era="recent", cap=8, mean=SHARED
    )
    assert sorted(_keys_of(g)[0] for g in apart) == ["fight0", "server0"]
    assert [len(g.watches) for g in apart] == [4, 4]


def test_without_a_reference_nothing_is_grouped_by_vector():
    """Too few vectors to tell what all of them share (a new install): the
    cut-offs would be read on plain cosines, where everything is "close". A
    channel is an interest then, as without embeddings, and no category."""
    watches, vectors = _history(
        ("server", "Lab", [_with_shared(_spot(0, 1, 0.05 * n)) for n in range(4)]),
        ("fight", "Cage", [_with_shared(_spot(2, 3, 0.05 * n)) for n in range(4)]),
    )
    groups = interests.group(
        watches, [1.0] * 8, vectors, era="recent", cap=8, mean=None, keep_rest=True
    )
    assert sorted(g.channels for g in groups) == [["Cage"], ["Lab"]]
    assert all(g.centroid is None and not g.rest for g in groups)


def _interest(centre: np.ndarray, name: str, **fields) -> Interest:
    return Interest(
        era="recent",
        watches=[_watch(f"{name} seed")],
        weights=[1.0],
        centroid=centre,
        queries=["a search"],
        name=name,
        **fields,
    )


def test_a_new_interest_does_not_take_another_ones_category(
    session, admin_user, monkeypatch
):
    """Centres of unrelated interests have a cosine of 0.85 on a real embed
    model. Read as it is, a new interest "was" some stored category and kept
    its name over videos of another kind: "YouTube Shorts" on a list of long
    videos about anything."""
    monkeypatch.setattr(closeness, "reference", lambda *_args: SHARED)
    servers, fights = _with_shared(_spot(0)), _with_shared(_spot(2))
    assert float(servers @ fights) > 0.8
    [first] = category_store.sync(
        session, admin_user.id, [_interest(servers, "Home servers")], NOW
    )
    rows = category_store.sync(
        session,
        admin_user.id,
        [_interest(fights, "Cage fights"), _interest(servers, "Servers again")],
        NOW,
    )
    assert {r.name for r in rows} == {"Home servers", "Cage fights"}
    assert next(r for r in rows if r.name == "Home servers").id == first.id
    # The same interest a little moved is still its category.
    moved = _with_shared(_spot(0, 1, 0.3))
    [kept, _fights] = sorted(
        category_store.sync(
            session,
            admin_user.id,
            [_interest(moved, "Rack builds"), _interest(fights, "Cage fights")],
            NOW,
        ),
        key=lambda r: r.id,
    )
    assert (kept.id, kept.name) == (first.id, "Home servers")


def test_the_rest_is_never_a_category(session, admin_user):
    rest = _group(0.0, name="Leftovers")
    rest.rest = True
    assert category_store.sync(session, admin_user.id, [rest], NOW) == []


# --- names say what the group is about -------------------------------------------


def _chat_model(monkeypatch, reply: str) -> list[str]:
    """A chat model that answers ``reply``; returns the prompts it was sent."""
    prompts: list[str] = []

    class Fake:
        def chat(self, prompt, *_args, **_kwargs):
            prompts.append(prompt)
            return reply

    monkeypatch.setattr(interests, "llm_features_allowed", lambda: (True, None))
    monkeypatch.setattr(interests, "get_llm_provider", lambda: Fake())
    monkeypatch.setattr(interests, "resolve_llm_model", lambda _llm: "m")
    monkeypatch.setattr(interests, "require_llm_chat_model", lambda _llm, _m: None)
    return prompts


def _plain(name: str, n: int = 3) -> Interest:
    return Interest(
        era="recent",
        watches=[_watch(f"{name} video {i}", f"{name} channel") for i in range(n)],
        weights=[1.0] * n,
        centroid=np.asarray(_vec(0.0), dtype=np.float32),
    )


def test_a_kind_of_video_is_not_a_topic(monkeypatch):
    """Made to name a group that has no topic, a chat model says what kind of
    videos they are ("Mixed shorts"). It may say null instead; either way the
    group has no name."""
    prompts = _chat_model(
        monkeypatch,
        '{"groups": ['
        '{"group": 1, "name": "Mixed shorts", "queries": ["quick tech shorts", "short facts"]},'
        '{"group": 2, "name": null, "queries": ["weird food tested", "health myths"]},'
        '{"group": 3, "name": "YouTube Live Streams", "queries": ["a b c", "d e f"]},'
        '{"group": 4, "name": "Home servers", "queries": ["homelab rack tour", "proxmox setup"]}'
        "]}",
    )
    groups = [_plain(n) for n in ("one", "two", "three", "four")]
    assert interests.llm_queries(groups) is interests.Naming.ANSWERED
    assert [g.name for g in groups] == [None, None, None, "Home servers"]
    assert [g.no_topic for g in groups] == [True, True, True, False]
    assert "its name is null" in prompts[0]
    assert "never the kind of video" in prompts[0]


def test_a_word_for_a_kind_of_video_may_be_part_of_a_topic():
    """Only a name of nothing else is refused: "Live music" and "New Year"
    are topics."""
    for name in ("Live music", "New Year", "Tech reviews", "Party games"):
        assert interests.clean_name(name, []) == name
    for name in ("Live", "Shorts", "Mixed content", "Highlights 2024", "Podcasts"):
        assert interests.clean_name(name, []) is None


def test_the_rest_is_not_shown_to_the_chat_model(monkeypatch):
    prompts = _chat_model(
        monkeypatch,
        '{"groups": [{"group": 1, "name": "Home servers", "queries": ["homelab rack tour", "x y z"]}]}',
    )
    rest, group = _plain("leftover"), _plain("server")
    rest.rest = True
    assert interests.llm_queries([rest, group]) is interests.Naming.ANSWERED
    assert "leftover" not in prompts[0]
    assert (rest.name, rest.queries, group.name) == (None, [], "Home servers")
    # ... and gets no name or searches from its words either.
    interests.keyword_queries(None, [rest], rest.watches)  # type: ignore[arg-type]  # the rest is skipped before the session is read
    assert (rest.name, rest.queries) == (None, [])


def test_groups_named_alike_are_one_interest():
    """The same subject on two channels: titles with little in common, so the
    vectors kept them apart, and one name from the chat model."""
    a = Interest(
        era="recent",
        watches=[_watch(f"Stumpy {n}", "Stumpy Nubs") for n in range(3)],
        weights=[1.0, 0.9, 0.8],
        centroid=np.asarray(_vec(0.0), dtype=np.float32),
        length=0.9,
        queries=["table saw safety", "shop tricks"],
        name="Woodworking",
        known_as="Woodworking",
        row=4,
    )
    b = Interest(
        era="recent",
        watches=[_watch(f"Foureyes {n}", "Foureyes") for n in range(3)],
        weights=[0.95, 0.5, 0.4],
        centroid=np.asarray(_vec(0.0, 2), dtype=np.float32),
        length=0.8,
        queries=["furniture build"],
        name="woodworking",
    )
    other = _plain("server")
    other.name = "Home servers"
    unnamed, rest = _plain("nameless", 2), _plain("leftover")
    rest.rest = True
    wood, servers, nameless, last = interests.merge_same([other, a, rest, b, unnamed])
    assert (wood.name, wood.known_as, wood.row) == ("Woodworking", "Woodworking", 4)
    assert [w.title for w in wood.watches][:3] == ["Stumpy 0", "Foureyes 0", "Stumpy 1"]
    assert wood.weights == sorted(wood.weights, reverse=True)
    assert wood.queries == ["table saw safety", "furniture build", "shop tricks"]
    # Its centre is the mean of all six watches' vectors: each part's own
    # mean, by its weight.
    assert wood.centre is not None and a.centre is not None and b.centre is not None
    assert np.allclose(
        wood.centre, (a.centre * 2.7 + b.centre * 1.85) / 4.55, atol=1e-5
    )
    assert np.linalg.norm(wood.centroid) == pytest.approx(1.0, abs=1e-5)
    assert (servers.name, nameless.name, last.rest) == ("Home servers", None, True)


def _half(title: str, axis: int, **fields) -> Interest:
    return Interest(
        era="recent",
        watches=[_watch(f"{title} {n}", f"{title} channel") for n in range(3)],
        weights=[1.0] * 3,
        centroid=np.asarray(_vec(0.0, axis), dtype=np.float32),
        **fields,
    )


def test_two_groups_that_are_one_category_are_one_interest():
    """A chat model made one category of two groups the vectors keep apart.
    On a pass in which it does not answer the two have no names to say so:
    they are the same stored row, so one."""
    a, b, c = _half("Stumpy", 0, row=4), _half("Foureyes", 2, row=4), _half("Pit", 4)
    c.row = 5
    [wood, racing] = interests.merge_same([a, c, b])
    assert (len(wood.watches), wood.row) == (6, 4)
    assert (len(racing.watches), racing.row) == (3, 5)
    # The chat model has just named them apart: its word stands.
    a = _half("Stumpy", 0, row=4, name="Woodworking")
    b = _half("Foureyes", 2, row=4, name="Furniture making")
    assert [len(g.watches) for g in interests.merge_same([a, b])] == [3, 3]
    # ... and a group it found no topic in is not made part of another.
    a, b = _half("Stumpy", 0, row=4, name="Woodworking"), _half("Odd", 2, row=4)
    b.no_topic = True
    assert [len(g.watches) for g in interests.merge_same([a, b])] == [3, 3]


def test_a_category_of_two_groups_stays_one_when_the_chat_model_is_silent(
    session, admin_user
):
    """One pass names, the next gets no answer, the third names again: the
    chip must not split or come and go between them."""

    def look(*names):
        groups = [_half("Stumpy", 0), _half("Foureyes", 2)]
        for g, name in zip(groups, names, strict=True):
            g.name = name
        category_store.note_rows(session, None, admin_user.id, groups)
        merged = interests.merge_same(groups)
        return category_store.sync(session, admin_user.id, merged, NOW)

    [made] = look("Woodworking", "Woodworking")
    [again] = look(None, None)
    assert (again.id, again.name) == (made.id, "Woodworking")
    [third] = look("Woodworking", "Woodworking")
    assert (third.id, third.name) == (made.id, "Woodworking")


def test_a_name_like_one_of_several_channels_may_be_the_subject(monkeypatch):
    """UFC is a channel and the league. Among fights from three channels it
    is the league; a group that is mostly the UFC channel is that channel,
    and never named for it."""
    _chat_model(
        monkeypatch,
        '{"groups": ['
        '{"group": 1, "name": "UFC", "queries": ["ufc full fight", "mma knockouts"]},'
        '{"group": 2, "name": "UFC", "queries": ["ufc press conference", "weigh in"]}'
        "]}",
    )
    spread = Interest(
        era="recent",
        watches=[
            _watch(f"Fight {n}", channel)
            for n, channel in enumerate(["UFC", "UFC", "ESPN MMA", "ESPN MMA", "SBN"])
        ],
        weights=[1.0] * 5,
    )
    theirs = Interest(
        era="recent",
        watches=[_watch(f"Embedded {n}", "UFC") for n in range(4)],
        weights=[1.0] * 4,
    )
    assert interests.llm_queries([spread, theirs]) is interests.Naming.ANSWERED
    assert (spread.name, theirs.name) == ("UFC", None)
    prompt = interests._query_prompt([spread, theirs])
    assert "Group 1:" in prompt
    assert 'Group 2 (not "UFC", its channel):' in prompt
    # An unusable name is not the model saying there is no topic.
    assert not theirs.no_topic


def test_a_reply_without_a_name_is_not_a_verdict(monkeypatch):
    """Only null (or a kind of video) says "no topic"; a reply that leaves
    the name out says nothing about the category the group has."""
    _chat_model(
        monkeypatch,
        '{"groups": [{"group": 1, "queries": ["homelab rack tour", "proxmox setup"]}]}',
    )
    group = _plain("server")
    assert interests.llm_queries([group]) is interests.Naming.ANSWERED
    assert (group.no_topic, group.name) == (False, None)


def test_asking_for_names_answers_fails_or_cannot_be_done(monkeypatch):
    """A name alone is an answer (the model is not asked again within
    minutes because none of its searches could be used); a reply that does
    not parse is a failure; with AI off nothing is asked."""
    prompts = _chat_model(
        monkeypatch, '{"groups": [{"group": 1, "name": "Home servers", "queries": []}]}'
    )
    group = _plain("server")
    assert interests.llm_queries([group]) is interests.Naming.ANSWERED
    assert group.name == "Home servers"
    _chat_model(monkeypatch, "Sorry, I can't help with that.")
    assert interests.llm_queries([_plain("server")]) is interests.Naming.FAILED
    monkeypatch.setattr(interests, "llm_features_allowed", lambda: (False, "paused"))
    asked = len(prompts)
    assert interests.llm_queries([_plain("server")]) is interests.Naming.UNAVAILABLE
    assert len(prompts) == asked


def test_a_group_is_the_category_nearest_to_it(session, admin_user):
    """Two groups are both near one stored category. It is the nearer one's,
    however heavy the other."""
    category_store.sync(session, admin_user.id, [_group(0.0, name="Home servers")], NOW)
    [row] = category_store.rows(session, admin_user.id)
    heavy = _group(0.9, name="Rack builds")  # cos 0.62: the same interest, barely
    heavy.weights = [5.0]
    near = _group(0.1, name="Servers")
    rows = category_store.sync(session, admin_user.id, [heavy, near], NOW)
    assert {r.name: r.id == row.id for r in rows} == {
        "Home servers": True,
        "Rack builds": False,
    }
    assert category_store.centre(
        next(r for r in rows if r.id == row.id)
    ) == pytest.approx(_vec(0.1), abs=1e-5)


# --- a category shows what is about it -------------------------------------------


def test_a_category_the_pool_has_nothing_about_stays_empty(measure):
    """Nothing is close for being the nearest there is: a category used to
    fill with whatever the pool held, however far from its subject."""
    pool = [_cand(f"code{n}", f"C{n}", _vec(0.05 * n)) for n in range(6)]
    browse, ids = measure(pool, CATS)
    assert [c.name for c in browse.listed] == ["Code"]
    assert _keys(browse, ids["Hardware"]) == []
    assert _keys(browse, ids["Wood"]) == []


def test_a_narrow_category_keeps_to_videos_like_its_nearest(measure):
    """A category of one league's broadcasts has very near videos. Another
    league's are well past unrelated, and still not among its close ones."""
    pool = [_cand(f"algs{n}", f"A{n}", _vec(0.02 * n)) for n in range(12)] + [
        _cand(f"worlds{n}", f"W{n}", _vec(1.0 + 0.01 * n)) for n in range(4)
    ]
    browse, ids = measure(pool, [("ALGS", _vec(0.0))])
    assert math.cos(1.03) > category_feed.CLOSE
    assert set(_keys(browse, ids["ALGS"], loose=False)) == {
        f"algs{n}" for n in range(12)
    }
    assert set(_keys(browse, ids["ALGS"], loose=True)) == {
        f"worlds{n}" for n in range(4)
    }


def test_a_category_is_measured_without_what_every_video_shares(measure, monkeypatch):
    """With a real embed model every video is "near" every category (0.81
    here). Only what is left without the shared direction says what a video
    is about."""
    monkeypatch.setattr(closeness, "reference", lambda *_args: SHARED)
    pool = [
        _cand(f"code{n}", f"C{n}", _with_shared(_spot(0, 1, 0.05 * n)))
        for n in range(6)
    ] + [
        _cand(f"wood{n}", f"W{n}", _with_shared(_spot(4, 5, 0.05 * n)))
        for n in range(6)
    ]
    code = _with_shared(_spot(0))
    assert min(float(c.vec @ code) for c in pool) > 0.8
    browse, ids = measure(pool, [("Code", code.tolist())])
    assert set(_keys(browse, ids["Code"])) == {f"code{n}" for n in range(6)}
    # A later find is measured the same way.
    late = [
        _cand("latecode", "LC", _with_shared(_spot(0, 1, 0.1))),
        _cand("latewood", "LW", _with_shared(_spot(4, 5, 0.1))),
    ]
    assert browse.append(None, None, ids["Code"], late) == 1
    assert _keys(browse, ids["Code"])[-1] == "latecode"


# --- A category is about what it is called ---------------------------------------
#
# The watches of someone who follows one streamer are alike because of the
# streamer: axis 0 is that streamer's style, axis 1 is chess, axis 2 the other
# things they do.

CHESS = np.asarray([0, 1, 0, 0, 0, 0], np.float32)
#: Their watches: the streamer's, half of them chess.
STREAMER = closeness.unit(np.asarray([0.8, 0.45, 0.4, 0, 0, 0], np.float32))


def _style(streamer: float, chess: float, other: float = 0.0) -> np.ndarray:
    return closeness.unit(np.asarray([streamer, chess, other, 0, 0, 0], np.float32))


def _streamers_pool():
    """The streamer's chess and everything else they do, and others' chess."""
    return (
        [
            _cand(f"cooking{n}", "Streamer", _style(0.8, 0.0, 0.5), pool="catalog")
            for n in range(20)
        ]
        + [
            _cand(f"chess{n}", "Streamer", _style(0.8, 0.5), pool="catalog")
            for n in range(8)
        ]
        # On the subject, and little like the streamer (0.27).
        + [_cand(f"other{n}", f"Club{n}", _style(-0.2, 0.9)) for n in range(8)]
    )


def test_a_category_is_about_what_it_is_called(measure):
    """Not about whatever is like its watches, which may all be alike for
    being one streamer's."""
    browse, ids = measure(
        _streamers_pool(), [("Chess", STREAMER.tolist())], subjects={"Chess": CHESS}
    )
    close = _keys(browse, ids["Chess"], loose=False)
    assert {k for k in close if k.startswith("chess")} == {
        f"chess{n}" for n in range(8)
    }
    assert {k for k in close if k.startswith("other")} == {
        f"other{n}" for n in range(8)
    }
    # What else the streamer does is not "further afield" either.
    assert not [k for k in _keys(browse, ids["Chess"]) if k.startswith("cooking")]
    [chip] = browse.listed
    assert chip.name == "Chess"


def test_a_name_that_cannot_be_embedded_leaves_the_watches_to_go_by(measure):
    browse, ids = measure(_streamers_pool(), [("Chess", STREAMER.tolist())])
    assert "cooking0" in _keys(browse, ids["Chess"], loose=False)


def test_a_category_is_measured_again_once_its_name_is_embedded(
    measure, session, admin_user, monkeypatch
):
    browse, ids = measure(_streamers_pool(), [("Chess", STREAMER.tolist())])
    feed = browse.feed

    def prepare(**paging):
        return category_feed.prepare(
            session, None, feed, admin_user.id, 1, DEFAULTS, NOW, **paging
        )

    assert prepare() is browse
    late = {"Chess": CHESS}
    monkeypatch.setattr(
        topics, "vectors_within", lambda _r, texts, _w: [late.get(t) for t in texts]
    )
    # Not under someone who is scrolling: their place is one in that list.
    assert prepare(paging=True) is browse
    again = prepare()
    assert again is not browse
    assert "cooking0" not in _keys(again, ids["Chess"])
    # One that is gone again changes nothing under the visit.
    late.clear()
    assert prepare() is again


def test_the_watches_say_how_close_the_subject_gets(measure):
    """On an embed model on which a few words are far from every video, the
    videos on the subject are still the ones listed."""
    far = closeness.unit(np.asarray([0, 0.3, 0, 0, 0, 0.95], np.float32))
    assert float(_style(0.8, 0.5) @ far) < category_store.ON_SUBJECT
    browse, ids = measure(
        _streamers_pool(), [("Chess", STREAMER.tolist())], subjects={"Chess": far}
    )
    listed = _keys(browse, ids["Chess"])
    assert {k for k in listed if k.startswith("chess")} == {
        f"chess{n}" for n in range(8)
    }
    assert not [k for k in listed if k.startswith("cooking")]


def test_a_name_that_is_not_about_the_watches_is_not_gone_by(measure):
    says = np.asarray([0, 0, 0, 0, 1, 0], np.float32)
    named = _cand("named", "Stage", closeness.unit(0.12 * STREAMER + says))
    browse, ids = measure(
        [*_streamers_pool(), named],
        [("Chess", STREAMER.tolist())],
        subjects={"Chess": says},
    )
    assert "cooking0" in _keys(browse, ids["Chess"], loose=False)
    assert "named" not in _keys(browse, ids["Chess"])


def test_what_is_off_the_subject_does_not_say_how_close_the_nearest_are(measure):
    """A category with a handful of videos: one that only touches on the
    subject is not a close match because the rest of the pool is off it."""
    pool = [c for c in _streamers_pool() if c.key.startswith(("cooking", "other"))][:25]
    pool.append(_cand("touches", "Club", _style(0.1, 0.25, 0.9)))
    browse, ids = measure(
        pool, [("Chess", STREAMER.tolist())], subjects={"Chess": CHESS}
    )
    assert _keys(browse, ids["Chess"], loose=True) == ["touches"]


def test_a_word_of_the_searches_is_not_the_subject(measure):
    """A category's searches can say "greatest of all time", and so does
    everyone about their own sport. Its watches are hardly like those."""
    says_so = closeness.unit(np.asarray([0, 0.35, 0, 0.95, 0, 0], np.float32))
    assert float(says_so @ CHESS) > category_store.ON_SUBJECT
    assert 0.1 < float(says_so @ STREAMER) < category_feed.LOOSE
    pool = [*_streamers_pool(), _cand("greatest", "Fights", says_so, pool="catalog")]
    browse, ids = measure(
        pool, [("Chess", STREAMER.tolist())], subjects={"Chess": CHESS}
    )
    assert "greatest" not in _keys(browse, ids["Chess"])
    assert "other0" in _keys(browse, ids["Chess"])
    late = [_cand("later", "Fights", says_so)]
    assert browse.append(None, None, ids["Chess"], late) == 0


def test_a_weak_match_does_not_jump_ahead_for_variety(measure):
    """Channels are spaced with videos that are about as good. The only other
    channel the user knows had the second place with its one weak match."""

    def places(angle):
        pool = [
            _cand(f"known{n}", "Streamer", _vec(0.01 * n), pool="catalog")
            for n in range(12)
        ] + [_cand("rare", "Fights", _vec(angle), pool="catalog")]
        browse, ids = measure(pool, [("Code", _vec(0.0))])
        return _keys(browse, ids["Code"]).index("rare")

    assert places(0.4) == 1
    assert places(0.78) == 12


def test_one_channel_does_not_say_how_close_the_nearest_are(measure):
    """The searches of a category may name one tournament. That channel's
    videos are then very close, and the subject on every other channel was
    "further afield" for not being that tournament."""
    elsewhere = closeness.unit(np.asarray([0, 0.45, 0, 0.9, 0, 0], np.float32))
    pool = [_cand(f"open{n}", "Tournament", _style(0.55, 0.84)) for n in range(12)] + [
        _cand(f"club{n}", f"Club{n}", elsewhere) for n in range(12)
    ]
    browse, ids = measure(
        pool, [("Chess", STREAMER.tolist())], subjects={"Chess": CHESS}
    )
    fits = {i.candidate.key: i.parts[0][1] for i in browse.listing(ids["Chess"]).items}
    assert fits["club0"] < category_feed.NEAR_ON_SUBJECT * fits["open0"]
    assert _keys(browse, ids["Chess"], loose=True) == []


def test_a_later_find_joins_by_its_subject(measure):
    browse, ids = measure(
        _streamers_pool(), [("Chess", STREAMER.tolist())], subjects={"Chess": CHESS}
    )
    late = [
        _cand("late-cooking", "Streamer", _style(0.8, 0.0, 0.5)),
        _cand("late-chess", "Another club", _style(0.1, 0.9)),
    ]
    assert browse.append(None, None, ids["Chess"], late) == 1
    assert _keys(browse, ids["Chess"])[-1] == "late-chess"


def test_a_category_known_from_one_channel_shows_more_new_ones(measure):
    """Plenty of videos from one channel is not plenty that is familiar."""

    def new_in_first(channels):
        pool = [
            _cand(f"v{n}", f"K{n % channels}", _vec(0.001 * n), pool="catalog")
            for n in range(60)
        ] + [_cand(f"new{n}", f"N{n}", _vec(0.001 * n)) for n in range(60)]
        browse, ids = measure(pool, [("Code", _vec(0.0))])
        return _new_in_first(browse, ids["Code"])

    assert new_in_first(1) >= new_in_first(12) + 4


@pytest.fixture
def named_sync(session, admin_user, monkeypatch):
    """``named_sync(vectors, name)`` -> the category made of a group of one
    watch per vector (the newest first), named by the chat model."""

    def run(vectors, name="Chess", subject=CHESS, while_embedding=None, **fields):
        watches = [
            replace(_watch(f"video {n}", channel="Streamer"), yt_id=f"video{n}")
            for n in range(len(vectors))
        ]
        rows = {
            w.key: np.asarray(v, np.float32)
            for w, v in zip(watches, vectors, strict=True)
        }
        monkeypatch.setattr(
            category_store,
            "watch_vectors",
            lambda _s, _r, some: {w.key: rows[w.key] for w in some},
        )

        def embed(_runtime, named, _wait):
            if while_embedding is not None:
                while_embedding()
            return [subject for _ in named]

        monkeypatch.setattr(category_store, "subject_vectors", embed)
        monkeypatch.setattr(
            closeness, "reference", lambda *_args: np.zeros(6, np.float32)
        )
        centre = np.mean([rows[w.key] for w in watches], axis=0)
        length = float(np.linalg.norm(centre))
        group = Interest(
            era="recent",
            watches=watches,
            weights=[1.0] * len(watches),
            centroid=centre / length,
            length=length,
            name=name,
            **fields,
        )
        rows = category_store.sync(
            session, admin_user.id, [group], NOW, runtime=DiscoveryRuntime()
        )
        return next(r for r in rows if r.name == name), group

    return run


def test_watches_that_are_not_about_a_categorys_name_do_not_count(named_sync):
    chess, cooking = _style(0.8, 0.5), _style(0.8, 0.0, 0.5)
    row, group = named_sync([cooking] * 4 + [chess] * 3)
    assert category_store.centre(row) == pytest.approx(chess, abs=1e-5)
    assert row.weight == 3.0
    assert [title for _yt, title in category_store.seeds(row)] == [
        "video 4",
        "video 5",
        "video 6",
    ]
    # The group itself is left alone: its other watches are taste as well.
    assert len(group.watches) == 7


def test_a_name_few_of_the_watches_are_about_leaves_the_category_whole(named_sync):
    chess, cooking = _style(0.8, 0.5), _style(0.8, 0.0, 0.5)
    row, group = named_sync([cooking] * 5 + [chess] * 2)
    assert category_store.centre(row) == pytest.approx(group.centre, abs=1e-5)
    assert row.weight == 7.0


def test_the_watches_most_about_the_name_say_which_others_are(named_sync, monkeypatch):
    """On an embed model on which a few words are far from every video."""
    chess, cooking = _style(0.8, 0.5), _style(0.8, 0.0, 0.5)
    far = closeness.unit(np.asarray([0, 0.3, 0, 0, 0, 0.95], np.float32))
    assert float(chess @ far) < category_store.ON_SUBJECT
    row, _group = named_sync([cooking] * 4 + [chess] * 4, subject=far)
    assert row.weight == 4.0


def test_naming_holds_up_no_one_who_writes(named_sync, session, admin_user):
    """Rows of another embed model are deleted in the same pass that asks the
    provider, which can take seconds: not with the database locked."""
    session.add(
        RecCategory(
            user_id=admin_user.id,
            name="Old model",
            dim=2,
            centroid=embeddings.pack_vector([1.0, 0.0]),
            weight=1.0,
        )
    )
    session.commit()

    def write():
        with Session(get_engine()) as other:
            other.exec(text("PRAGMA busy_timeout = 200"))
            other.add(
                RecCategory(
                    user_id=admin_user.id,
                    name="Written meanwhile",
                    dim=6,
                    centroid=embeddings.pack_vector([0.0] * 5 + [1.0]),
                    weight=0.1,
                )
            )
            other.commit()
            other.exec(text("PRAGMA busy_timeout = 15000"))

    chess, cooking = _style(0.8, 0.5), _style(0.8, 0.0, 0.5)
    named_sync([cooking] * 4 + [chess] * 3, while_embedding=write)
    names = {r.name for r in category_store.rows(session, admin_user.id)}
    assert names == {"Chess", "Written meanwhile"}


def test_nothing_is_embedded_for_categories_while_ai_is_paused(
    session, admin_user, monkeypatch
):
    asked: list[str] = []
    monkeypatch.setattr(topics, "get_embed_provider", lambda: object())
    monkeypatch.setattr(topics, "resolve_embed_model", lambda _provider: "m")
    monkeypatch.setattr(
        topics, "embed_query", lambda text: asked.append(text) or [0.0, 1.0, 0, 0, 0, 0]
    )
    row = RecCategory(
        id=1,
        user_id=admin_user.id,
        name="Chess",
        dim=6,
        centroid=embeddings.pack_vector(STREAMER.tolist()),
        weight=1.0,
    )
    runtime = DiscoveryRuntime()
    app_settings.save({"ai": {"paused": True}})
    assert category_store.subject_vectors(runtime, [("Chess", [])]) == [None]
    assert category_feed._subjects(runtime, [row]) == {}
    assert asked == []
    app_settings.save({"ai": {"paused": False}})
    assert list(category_feed._subjects(runtime, [row])) == [1]
    assert asked == ["Chess"]
