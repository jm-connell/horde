"""A user's interests, kept as the category chips of Recommended.

``interests.interests`` groups a person's watches afresh each time, so its
groups have no identity: the same interest comes back with a slightly different
centre and, from a chat model, maybe another name. ``sync`` files the groups
under stored rows (``rec_categories``) instead: a group whose centre is a row's
(``SAME_INTEREST``, measured without what all videos share, ``closeness``) is
that row, which keeps its id and its name (``_renames``), and takes the
group's new centre, weight, searches and seeds. A chip therefore stays put
while the history moves.

A group can be one person's videos about many things: they are alike because
of who made them. The name the chat model gives it is then about some of them,
and only those make the category (``_about_its_name``): its centre, weight,
age and seeds.

A row is made when a chat model names a group, never before: every chip's
name is a chat model's (``interests``). ``name`` is that pass, run in the
background for the people who use Recommended (``gather.name_due``), whether
or not Horde may look on YouTube. A pass in which the model does not answer
still brings the rows it named before up to date.

Each row also learns how much a video's age counts in it (``half_life``), from
how old the videos in the group were when the user watched them.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta

import numpy as np
from sqlmodel import Session, col, select

from ...models import (
    ChannelCatalogVideo,
    DiscoveryVideo,
    RecCategory,
    Video,
    as_utc,
    utcnow,
)
from .. import app_settings
from ..ai import embeddings
from ..ai.provider import llm_features_allowed
from . import closeness, topics, tuning
from .candidates import parse_published
from .feedback import exclusions
from .history import Watch, counts_as_taste, watches
from .interests import (
    MIN_GROUP_WATCHES,
    SAME_INTEREST,
    Interest,
    Naming,
    TasteWindow,
    interests,
    keyword_queries,
    llm_queries,
    merge_same,
    watch_vectors,
)
from .runtime import DiscoveryRuntime

logger = logging.getLogger(__name__)

#: A row no group has matched for this long is deleted.
FORGET_AFTER = timedelta(days=14)
#: Watches with a known upload date a category needs before age counts in it.
MIN_AGES = 5
MIN_HALF_LIFE_DAYS = 90.0
#: A half-life longer than this says age does not matter here.
MAX_HALF_LIFE_DAYS = 5 * 365.0
#: Watches kept per category whose up next lists a top-up may read.
MAX_SEEDS = 10
#: A video this close to what a category is called is about it. A few words are
#: further from any video than videos are from each other: ones on the subject
#: are at 0.2 to 0.5, and 95 in 100 others under 0.13.
ON_SUBJECT = 0.2
#: ... and so is one at this share of how close the category's own watches are
#: to it: on some embed models a few words may be further from every video.
OF_THE_WATCHES = 0.5
#: How long a page waits for the vector of what a category is called (it is
#: kept in memory), and how long the naming pass does, for which no one waits.
EMBED_WAIT_SEC = 3.0
_NAMING_WAIT_SEC = 60.0


def half_life(ages_days: list[float]) -> float | None:
    """How many days halve a video's standing in a category, from how old its
    watched videos were when watched; None when age should not count.

    Twice the 75th percentile: someone who watches this month's uploads gets a
    short one (old videos sink), someone who has been watching years-old videos
    a long one or none (they stay).
    """
    if len(ages_days) < MIN_AGES:
        return None
    value = 2.0 * float(np.percentile(np.asarray(ages_days, dtype=np.float64), 75))
    if value > MAX_HALF_LIFE_DAYS:
        return None
    return max(MIN_HALF_LIFE_DAYS, value)


def _published(session: Session, group: list[Watch]) -> dict[str, datetime]:
    """When each watch's video was uploaded, where Horde knows (by watch key)."""
    out: dict[str, datetime] = {}
    by_video = {w.video_id: w.key for w in group if w.video_id is not None}
    if by_video:
        for vid, published in session.exec(
            select(Video.id, Video.published_at).where(
                col(Video.id).in_(list(by_video))
            )
        ).all():
            uploaded = parse_published(published)
            if vid is not None and uploaded is not None:
                out[by_video[vid]] = uploaded
    by_yt = {w.yt_id: w.key for w in group if w.yt_id and w.key not in out}
    if by_yt:
        for model in (DiscoveryVideo, ChannelCatalogVideo):
            for yt_id, raw in session.exec(
                select(model.yt_id, model.published_at).where(
                    col(model.yt_id).in_(list(by_yt))
                )
            ).all():
                when = parse_published(raw)
                if when is not None:
                    out.setdefault(by_yt[yt_id], when)
    return out


def _half_life_of(session: Session, group: Interest) -> float | None:
    published = _published(session, group.watches)
    ages = [
        max(0.0, (w.watched_at - published[w.key]).total_seconds() / 86400)
        for w in group.watches
        if w.key in published
    ]
    return half_life(ages)


def centre(row: RecCategory) -> np.ndarray:
    return np.asarray(embeddings.unpack_vector(row.centroid, row.dim), dtype=np.float32)


def queries(row: RecCategory) -> list[str]:
    try:
        data = json.loads(row.queries_json or "[]")
    except ValueError:
        return []
    return [str(q) for q in data] if isinstance(data, list) else []


def subject_text(name: str, searches: list[str]) -> str:
    """What a category is about, in the chat model's words: a name alone can
    be two things ("Chess" the game and the musical), its searches say which."""
    return f"{name}: {', '.join(searches)}" if searches else name


def seeds(row: RecCategory) -> list[tuple[str, str]]:
    """(YouTube id, title) of the watches whose up next lists a top-up reads."""
    try:
        data = json.loads(row.seeds_json or "[]")
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [
        (str(pair[0]), str(pair[1]))
        for pair in data
        if isinstance(pair, list) and len(pair) == 2
    ]


def _renames(row: RecCategory, group: Interest) -> bool:
    """Whether the group's name replaces the row's.

    The chat model was shown the row's name with the group's titles
    (``note_rows``) and gave another: it has said the name no longer fits
    ("Alexander Volkanovski" on what became fights of all kinds). A name it
    gave without having seen the row's is only another wording.
    """
    return (
        bool(group.name)
        and (group.name or "").casefold() != row.name.casefold()
        and (group.known_as or "").casefold() == row.name.casefold()
    )


def rows(session: Session, user_id: int) -> list[RecCategory]:
    """The user's categories: what they are into now first, heaviest first."""
    found = session.exec(
        select(RecCategory).where(RecCategory.user_id == user_id)
    ).all()
    return sorted(found, key=lambda r: (r.era != "recent", -r.weight, r.id or 0))


def _reference(
    session: Session, runtime: DiscoveryRuntime | None, groups: list[Interest]
) -> np.ndarray | None:
    """What all vectors share (``closeness.reference``), for the groups' size."""
    dims = [int(g.centroid.shape[0]) for g in groups if g.centroid is not None]
    return closeness.reference(session, runtime, dims[0]) if dims else None


def note_rows(
    session: Session,
    runtime: DiscoveryRuntime | None,
    user_id: int,
    groups: list[Interest],
) -> None:
    """Tell each group which stored row it is (``row``) and what that row is
    called (``known_as``), before it is named: the chat model keeps the name
    or, when it no longer fits, replaces it, and two groups that are one row
    are one interest (``interests.merge_same``)."""
    mean = _reference(session, runtime, groups)
    if mean is None:
        return
    # A row of another embed model's size cannot be compared (``sync``
    # replaces it): centring it against this reference would raise.
    stored = [
        (r, closeness.centred(centre(r), mean))
        for r in rows(session, user_id)
        if r.dim == len(mean)
    ]
    for g in groups:
        if g.centre is None or g.rest:
            continue
        flat = closeness.centred(g.centre, mean)
        best = SAME_INTEREST
        for row, row_centre in stored:
            sim = float(row_centre @ flat)
            if sim >= best:
                best, g.row, g.known_as = sim, row.id, row.name


def _same_rows(
    flats: list[np.ndarray], flat_of: dict[int | None, np.ndarray]
) -> dict[int, int | None]:
    """Which stored row each group is (group number: row id). The closest
    pairs first, each group and each row once, at ``SAME_INTEREST`` or more:
    a heavier group does not take the row of the one that is nearer to it."""
    near = sorted(
        (
            (float(row_flat @ flat), n, row_id)
            for n, flat in enumerate(flats)
            for row_id, row_flat in flat_of.items()
            if row_id is not None and len(row_flat) == len(flat)
        ),
        key=lambda pair: (-pair[0], pair[1], pair[2]),
    )
    out: dict[int, int | None] = {}
    taken: set[int] = set()
    for sim, n, row_id in near:
        if sim < SAME_INTEREST:
            break
        if n not in out and row_id not in taken:
            out[n] = row_id
            taken.add(row_id)
    return out


def subject_vectors(
    runtime: DiscoveryRuntime,
    named: list[tuple[str, list[str]]],
    wait_sec: float = EMBED_WAIT_SEC,
) -> list[np.ndarray | None]:
    """The unit vector of what each category (its name and searches) is about,
    waited for ``wait_sec`` at most; only what is known while AI is paused."""
    texts = [subject_text(name, searches) for name, searches in named]
    if app_settings.ai_settings().get("paused"):
        return [topics.topic_vector(runtime, t, may_embed=False) for t in texts]
    return topics.vectors_within(runtime, texts, wait_sec)


def _about_its_name(
    session: Session,
    runtime: DiscoveryRuntime,
    group: Interest,
    subject: np.ndarray | None,
    mean: np.ndarray,
) -> Interest:
    """``group`` without the watches that are not about what it is called
    (``subject``); as it is when they all are, when too few are to be an
    interest (the name says little about it), or when there is no telling."""
    if subject is None or len(subject) != len(mean):
        return group
    vectors = {
        key: vector
        for key, vector in watch_vectors(session, runtime, group.watches).items()
        if len(vector) == len(mean)
    }
    flat = closeness.centred(subject, mean)
    told = {k: float(closeness.centred(v, mean) @ flat) for k, v in vectors.items()}
    # The ones most about it say how close that is (their centre does not: the
    # others are in it).
    best = sorted(told.values())[-MIN_GROUP_WATCHES:]
    if not best:
        return group
    cut = min(ON_SUBJECT, OF_THE_WATCHES * sum(best) / len(best))
    about = [
        (watch, weight, vectors[watch.key])
        for watch, weight in zip(group.watches, group.weights, strict=True)
        if watch.key in vectors and told[watch.key] >= cut
    ]
    if cut <= 0 or not MIN_GROUP_WATCHES <= len(about) < len(vectors):
        return group
    total = sum((v * weight for _w, weight, v in about), np.zeros_like(mean))
    length = float(np.linalg.norm(total))
    return replace(
        group,
        watches=[watch for watch, _weight, _v in about],
        weights=[weight for _watch, weight, _v in about],
        centroid=total / length,
        length=length / sum(weight for _watch, weight, _v in about),
    )


def sync(
    session: Session,
    user_id: int,
    groups: list[Interest],
    now: datetime,
    *,
    runtime: DiscoveryRuntime | None = None,
) -> list[RecCategory]:
    """Bring the user's rows in step with ``groups``; returns their rows."""
    named = [g for g in groups if g.centre is not None and not g.rest]
    dims = {int(g.centre.shape[0]) for g in named if g.centre is not None}
    mean = _reference(session, runtime, named)
    if mean is not None and runtime is not None:
        # Before anything is written: this may ask the provider, and the
        # database must not be locked for as long as that takes.
        called = {
            n: (name, g.queries)
            for n, g in enumerate(named)
            if (name := g.name or g.known_as)
        }
        subjects = subject_vectors(runtime, list(called.values()), _NAMING_WAIT_SEC)
        for n, subject in zip(called, subjects, strict=True):
            named[n] = _about_its_name(session, runtime, named[n], subject, mean)
    stored = rows(session, user_id)
    for row in stored:
        # Another embed model's vectors cannot be compared with these.
        if dims and row.dim not in dims:
            session.delete(row)
    stored = [r for r in stored if not dims or r.dim in dims]
    if mean is None:
        # Nothing to measure against (the vectors went since the groups were
        # made): the rows stay as they are, and age.
        named = []
    flats = [
        closeness.centred(g.centre, mean)
        for g in named
        if g.centre is not None and mean is not None
    ]
    flat_of: dict[int | None, np.ndarray] = (
        {r.id: closeness.centred(centre(r), mean) for r in stored}
        if mean is not None
        else {}
    )
    by_id = {r.id: r for r in stored}
    row_of = _same_rows(flats, flat_of)
    free = {r.id: r for r in stored if r.id not in set(row_of.values())}
    taken: list[np.ndarray] = []
    # Names of the chips filed so far, folded: no two chips share one.
    used: set[str] = set()
    for n, g in enumerate(named):
        assert g.centre is not None  # noqa: S101 - filtered above
        match = by_id[row_of[n]] if n in row_of else None
        if match is None and g.name:
            # The same name is the same chip, however far the centre moved.
            match = next(
                (r for r in free.values() if r.name.casefold() == g.name.casefold()),
                None,
            )
            if match is not None:
                free.pop(match.id, None)
        # Names of other chips: filed in this pass, or still listed.
        waiting = [by_id[row_id] for m, row_id in row_of.items() if m > n]
        others = used | {r.name.casefold() for r in [*free.values(), *waiting]}
        if match is None:
            # A category begins with a chat model's name for the group.
            if not g.name or g.name.casefold() in others:
                continue
            match = RecCategory(user_id=user_id, name=g.name, named_by="llm")
        elif g.no_topic:
            # Shown its videos again, the chat model finds no topic in them.
            session.delete(match)
            continue
        elif g.name and g.name.casefold() not in others and _renames(match, g):
            match.name = g.name
        elif match.name.casefold() in used:
            # A second row under a name (two passes at once each made one).
            session.delete(match)
            continue
        used.add(match.name.casefold())
        match.era = g.era
        match.centroid = embeddings.pack_vector(g.centre.tolist())
        match.dim = int(g.centre.shape[0])
        match.weight = g.weight
        match.half_life_days = _half_life_of(session, g)
        # Searches come with the name: a group the chat model did not name
        # this time has only its title words, and the row keeps the model's.
        if g.queries and (g.name or not queries(match)):
            match.queries_json = json.dumps(g.queries)
        match.seeds_json = json.dumps(
            [[w.yt_id, w.title] for w in g.watches if w.yt_id and w.engagement >= 0.7][
                :MAX_SEEDS
            ]
        )
        match.seen_at = now
        match.updated_at = now
        session.add(match)
        taken.append(flats[n])
    for row in free.values():
        # A second row for an interest that has one (two passes at once each
        # made it), an interest long gone, or a name another chip has.
        twin = any(float(flat_of[row.id] @ c) >= SAME_INTEREST for c in taken)
        old = now - as_utc(row.seen_at) > FORGET_AFTER
        if twin or old or row.name.casefold() in used:
            session.delete(row)
        else:
            # Still listed, and not looked at again until the next pass.
            used.add(row.name.casefold())
            row.updated_at = now
            session.add(row)
    session.commit()
    return rows(session, user_id)


def can_name() -> bool:
    """Whether a chat model may be asked to name interests at all: AI is on
    and not paused, and one is set up. Without one no pass is made."""
    allowed, _reason = llm_features_allowed()
    return allowed


def _row_queries(session: Session, user_id: int, groups: list[Interest]) -> None:
    """A group that is a stored category (``note_rows``) and has no searches
    from the chat model this time takes the category's, which are the
    model's from when it last wrote some."""
    stored = {r.id: r for r in rows(session, user_id)}
    for g in groups:
        row = stored.get(g.row) if g.row is not None else None
        if row is not None and not g.queries:
            g.queries = queries(row)[:3]


def named_groups(
    session: Session,
    runtime: DiscoveryRuntime,
    user_id: int,
    history: list[Watch],
    now: datetime,
    window: TasteWindow,
    *,
    ask: bool = True,
) -> tuple[list[Interest], list[Interest], Naming]:
    """(recent, dormant) interest groups of ``history`` with the chat model's
    names and searches, those that are one interest made one, and what came
    of asking the model. ``ask=False``: the model is not asked (naming is not
    due) and the result is ``Naming.UNAVAILABLE``. It can take a minute:
    never on a request."""
    recent, dormant = interests(session, runtime, history, now, window)
    groups = recent + dormant
    note_rows(session, runtime, user_id, groups)
    asked = llm_queries(groups) if ask else Naming.UNAVAILABLE
    _row_queries(session, user_id, groups)
    # Searches no one wrote (all of them, without a chat model).
    keyword_queries(session, groups, history)
    return merge_same(recent), merge_same(dormant), asked


def name(
    session: Session,
    runtime: DiscoveryRuntime,
    user_id: int,
    now: datetime | None = None,
) -> Naming:
    """Have the chat model name the user's interests, and bring their
    categories in step; returns what came of asking (when it did not answer,
    the categories it named before are brought up to date all the same).
    Background only."""
    now = now or utcnow()
    tuned = tuning.for_user(session, user_id)
    left_out = exclusions(session, user_id).taste
    history = [
        w
        for w in watches(
            session,
            user_id,
            older_than=now - timedelta(days=tuned.window.throwback_after_days),
        )
        if counts_as_taste(w, tuned.min_watched_pct) and w.key not in left_out
    ]
    recent, dormant, asked = named_groups(
        session, runtime, user_id, history, now, tuned.window
    )
    sync(session, user_id, recent + dormant, now, runtime=runtime)
    return asked
