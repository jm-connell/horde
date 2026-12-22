"""What each of a user's categories shows on Recommended.

A category (``category_store``: one of the user's interests) is not a filter
over the ranked feed. Its list is drawn from every candidate the feed
considered (``Feed.pool``: the library, listed channels' uploads and videos
found on YouTube, after the feed's exclusions), measured against what the
category is called and the centre of its watches:

- **Subject.** Someone's watches can be alike because one person made them, and
  what is like them is then whatever else that person makes. So a video must
  first be about the category's subject, the chat model's name and searches
  for it (``_subject_of``), and loosely like the watches (``LOOSE``: any
  video can share a word with the searches), or it is not listed at all. How well
  it fits is how close it is to the subject, which counts ``SUBJECT_COUNTS``
  times, and to the watches: another creator's video on the subject can be
  close though it is little like them. When the text cannot be embedded, the
  watches are all there is to go by.
- **Fit.** Closeness is measured without what every video shares
  (``closeness``): 0 is an unrelated video on any embed model, so the cuts are
  plain numbers. A *close* match clears ``CLOSE`` (where a video is about the
  category's subject, not just near it), is ``NEAR`` of the way to the
  category's nearest videos, one a channel (a category of one league's
  broadcasts has very near videos, and another league's are not among its
  close ones; ``_nearest``) and has this category as its best, or nearly
  (``COMPETE``): a hardware video near "Programming" but nearer "PC hardware"
  is only in the latter. Anything else on the subject (without one, above
  ``LOOSE``) is a *loose* match,
  listed after the close ones ("Further afield"), so a category thins out
  instead of ending. A category that the pool has little about stays short:
  nothing is called close for being the nearest there is. Without a reference
  to measure against (``closeness.reference`` is None) there are no
  categories.
- **Age.** Where the user watches recent uploads (``RecCategory.half_life_days``)
  an old video's fit is cut down (never below ``AGE_FLOOR`` of it), which moves
  it from close to loose; where they watch old ones it is not.
- **Channels.** No channel twice within ``SPREAD`` places while others have
  something about as good to show (``_spread``).
- **Familiar and new.** Videos from the library, a listed channel, or a channel
  the user has watched or follows lead; channels new to them are woven in as
  related lists weave in other interests (``other_interests.weave``, ADR 0043):
  the share follows the user's algorithm (``Tuning.category_new_share``), grows
  when the category has little that is familiar, or has it from a channel or
  two (``PER_CHANNEL``), and rises down the list.

Design: ``docs/adr/0044-personal-categories.md`` and
``docs/adr/0061-a-category-is-about-what-it-is-called.md``.
"""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial

import numpy as np
from sqlmodel import Session

from ...models import RecCategory, as_utc, require_id
from . import category_store, closeness, scoring
from .candidates import Candidate
from .other_interests import _crowding, weave
from .picks import ChannelStat, Feed, FeedItem, Reason, name_key
from .relevance import centre_fits
from .runtime import DiscoveryRuntime
from .tuning import Tuning

#: Where a close match starts: closeness to the category's centre without the
#: shared direction (``closeness.centred_sims``; unrelated videos are around
#: 0 and seldom reach 0.2, videos on the subject are 0.35 and up).
CLOSE = 0.35
#: ... and at least this share of how close the category's nearest videos are
#: (the mean of the best of its ``_NEAREST`` nearest channels, after age as
#: below), which is more than
#: ``CLOSE`` in a category about one narrow thing.
NEAR = 0.7
_NEAREST = 10
#: ... and how far below its best category a candidate may be and still count.
COMPETE = 0.1
LOOSE = 0.2
#: ``CLOSE`` and ``NEAR`` where the subject is known. Its scale is lower
#: (``category_store.ON_SUBJECT``), and it has already left out what is about
#: something else: at 0.7, a category made of one tournament's matches showed
#: little but that tournament.
CLOSE_TO_SUBJECT = 0.25
NEAR_ON_SUBJECT = 0.6
#: What closeness to the subject counts for next to closeness to the watches.
#: Measured on a real library: at 1, one place in six of a category still went
#: to what else its watches' streamer does, at 2 one in twelve or fewer.
SUBJECT_COUNTS = 2.0
#: Watches less close to their category's name than this are not what it says,
#: and it is not gone by.
SAYS_LITTLE = 0.1
#: The fit of a video that is not about the subject.
_OFF_SUBJECT = -1.0
#: Age never takes more than this off a video's fit (as a factor).
AGE_FLOOR = 0.25
#: A channel shows once in any run of this many places ...
SPREAD = 4
#: ... unless what would take its place scores less than this share of it.
ABOUT_AS_GOOD = 0.75
#: Videos of one channel that count when telling how much of a category is
#: familiar: plenty from one channel is still only that channel.
PER_CHANNEL = 6
#: Close matches a category needs before it is offered as a chip.
MIN_CATEGORY_PICKS = 12
MAX_CHIPS = 8
QUALITY_WEIGHT = 0.05
SHUFFLE_WEIGHT = 0.03
#: Opening a category again within this does not write its row again.
_WANTED_STAMP_EVERY = timedelta(minutes=10)


@dataclass(frozen=True)
class Chip:
    """A category as the feed keeps it (the feed outlives the request's rows)."""

    id: int
    name: str
    half_life_days: float | None


def _age_factor(c: Candidate, half_life_days: float | None, now: datetime) -> float:
    if half_life_days is None or c.published is None:
        return 1.0
    age = max(0.0, (now - c.published).total_seconds() / 86400)
    return max(AGE_FLOOR, float(0.5 ** (age / half_life_days)))


def _spread(
    items: list[tuple[str, int]], score: np.ndarray, window: int = SPREAD
) -> list[int]:
    """``items`` are (channel, index into ``score``) in ranked order; returns the
    indexes with no channel twice in any ``window`` places while another
    channel has one ``ABOUT_AS_GOOD`` to show. Nothing is dropped: a held-back
    video takes the next place it may.
    """
    queues: dict[str, deque[tuple[int, int]]] = defaultdict(deque)
    for rank, (name, index) in enumerate(items):
        queues[name].append((rank, index))
    heap = [(queue[0][0], name) for name, queue in queues.items()]
    heapq.heapify(heap)
    lately: deque[str] = deque(maxlen=max(0, window - 1))
    out: list[int] = []
    while heap:
        held: list[tuple[int, str]] = []
        while heap and heap[0][1] in lately:
            held.append(heapq.heappop(heap))
        # The best of the channels just shown all the same, when only those are
        # left, or the rest have nothing near as good.
        if not heap or (
            held
            and score[queues[heap[0][1]][0][1]]
            < ABOUT_AS_GOOD * score[queues[held[0][1]][0][1]]
        ):
            _rank, name = held.pop(0)
        else:
            _rank, name = heapq.heappop(heap)
        for entry in held:
            heapq.heappush(heap, entry)
        _r, index = queues[name].popleft()
        out.append(index)
        lately.append(name)
        if queues[name]:
            heapq.heappush(heap, (queues[name][0][0], name))
    return out


def _turns(items: list[tuple[str, int]]) -> list[int]:
    """(channel, index) in ranked order, each channel taking a turn: no channel
    a second place before every other has had one."""
    queues: dict[str, deque[int]] = defaultdict(deque)
    for name, index in items:
        queues[name].append(index)
    out: list[int] = []
    while queues:
        for name in list(queues):
            out.append(queues[name].popleft())
            if not queues[name]:
                del queues[name]
    return out


@dataclass
class Listing:
    """One category's list, in order. Only ever added to at the end, so a
    visit's offsets stay good."""

    items: list[FeedItem]
    #: Channels new to the user among the close matches (for suggestions).
    channels: dict[str, ChannelStat]
    keys: set[str]


@dataclass(frozen=True)
class _Subject:
    """What a category is called."""

    #: The unit vector of the text.
    vector: np.ndarray
    #: How close to it a video on the subject is.
    cut: float


@dataclass
class _Measured:
    row: Chip
    #: The centre at unit length, and how long it is (``closeness``).
    centre: np.ndarray
    length: float
    #: Aged fit of every pool candidate (NaN without a vector).
    aged: np.ndarray
    fit: np.ndarray
    close: np.ndarray
    loose: np.ndarray
    #: Where this category's close matches start (``CLOSE`` and ``NEAR``).
    cut: float = CLOSE
    #: What it is about; None when there is only what its watches are like.
    subject: _Subject | None = None

    @property
    def loose_from(self) -> float:
        return LOOSE if self.subject is None else 0.0


@dataclass
class Browse:
    """The user's categories measured against one ranked feed's pool."""

    version: object
    feed: Feed
    user_id: int
    seed: int
    tuning: Tuning
    now: datetime
    #: What every vector shares (``closeness.reference``), as the pool was
    #: measured with: later arrivals are measured the same way. None: nothing
    #: to measure against, so no categories.
    mean: np.ndarray | None = None
    measured: dict[int, _Measured] = field(default_factory=dict)
    #: The categories whose subject's vector was known: one that comes later
    #: is worth measuring again for.
    subjects: frozenset[int] = frozenset()
    #: The categories offered as chips, in order.
    listed: list[Chip] = field(default_factory=list)
    _lists: dict[int, Listing] = field(default_factory=dict)

    def _familiar(self, c: Candidate) -> bool:
        return (
            c.pool in ("library", "catalog")
            or name_key(c.channel) in self.feed.known_channels
            or bool(c.channel_url and c.channel_url in self.feed.followed_urls)
        )

    def _item(
        self,
        m: _Measured,
        c: Candidate,
        fit: float,
        aged: float,
        extra: float,
        *,
        loose: bool,
    ) -> FeedItem:
        familiar = self._familiar(c)
        parts = [
            (f"Match to “{m.row.name}”", fit),
            ("Older than what you watch here", aged - fit),
            ("Popularity and shuffle", extra),
        ]
        parts = [(label, float(value)) for label, value in parts if value]
        return FeedItem(
            c,
            "similar" if familiar else "new",
            float(sum(value for _label, value in parts)),
            Reason(
                "category",
                f"In {m.row.name}",
                f"Loosely related to {m.row.name}"
                if loose
                else f"Close to what you watch in {m.row.name}",
            ),
            followed=bool(c.channel_url and c.channel_url in self.feed.followed_urls),
            parts=parts,
            loose=loose,
        )

    def listing(self, category_id: int) -> Listing | None:
        """The category's list, built the first time it is asked for."""
        with self.feed.lock:
            if category_id not in self._lists:
                m = self.measured.get(category_id)
                if m is None:
                    return None
                self._lists[category_id] = self._build(category_id, m)
            return self._lists[category_id]

    def _build(self, category_id: int, m: _Measured) -> Listing:
        pool = self.feed.pool
        rng = np.random.default_rng([self.user_id, self.seed, category_id])
        jitter = rng.normal(0.0, 1.0, size=len(pool))
        extra = np.asarray(
            [QUALITY_WEIGHT * scoring.quality(c.view_count) for c in pool],
            dtype=np.float32,
        ) + SHUFFLE_WEIGHT * jitter.astype(np.float32)
        score = m.aged + extra
        familiar = np.asarray([self._familiar(c) for c in pool], dtype=bool)
        new_share = self.tuning.category_new_share
        # Little that is familiar: more of the list goes to channels new to them.
        known_here = Counter(
            name_key(pool[i].channel) for i in np.flatnonzero(m.close & familiar)
        )
        depth = sum(min(n, PER_CHANNEL) for n in known_here.values())
        share = new_share + (1 - new_share) * (1 - _crowding(depth))
        items: list[FeedItem] = []
        channels: dict[str, ChannelStat] = {}

        def add(i: int, *, loose: bool) -> bool:
            items.append(
                self._item(
                    m,
                    pool[i],
                    float(m.fit[i]),
                    float(m.aged[i]),
                    float(extra[i]),
                    loose=loose,
                )
            )
            return True

        for tier, loose in ((m.close, False), (m.loose, True)):
            ranked = sorted(np.flatnonzero(tier).tolist(), key=lambda i: -score[i])
            known = _spread(
                [(name_key(pool[i].channel), i) for i in ranked if familiar[i]], score
            )
            fresh = iter(
                _turns(
                    [(name_key(pool[i].channel), i) for i in ranked if not familiar[i]]
                )
            )
            weave(known, fresh, partial(add, loose=loose), share)
            # No familiar video left to follow: the rest of the new ones.
            for i in fresh:
                add(i, loose=loose)
            if not loose:
                for i in ranked:
                    c = pool[i]
                    if familiar[i]:
                        continue
                    stat = channels.setdefault(
                        c.channel_url or name_key(c.channel),
                        ChannelStat(c.channel, c.channel_url),
                    )
                    stat.scores.append(float(m.aged[i]))
                    stat.items.append(c)
        return Listing(items, channels, {item.candidate.key for item in items})

    def append(
        self,
        session: Session,
        runtime: DiscoveryRuntime,
        category_id: int,
        candidates: list[Candidate],
    ) -> int:
        """Add later arrivals (a top-up's finds) that fit the category to the
        end of its list, closest first; returns how many."""
        made = self.listing(category_id)
        m = self.measured.get(category_id)
        if made is None or m is None:
            return 0
        with self.feed.lock:
            return self._append(session, runtime, m, made, candidates)

    def _append(
        self,
        session: Session,
        runtime: DiscoveryRuntime,
        m: _Measured,
        made: Listing,
        candidates: list[Candidate],
    ) -> int:
        # What the feed itself would not show (watched, too short, a source
        # turned off, ...) is not added here either.
        fresh = [
            c for c in candidates if c.key not in made.keys and self.feed.admits(c)
        ]
        if not fresh or self.mean is None:
            return 0
        subjects = {} if m.subject is None else {0: m.subject}
        fits = _fits(
            session,
            runtime,
            fresh,
            m.centre[None, :],
            np.asarray([m.length]),
            subjects,
            self.mean,
        )[:, 0]
        placed: list[tuple[float, float, Candidate]] = []
        for c, value in zip(fresh, fits, strict=True):
            if not np.isfinite(value):
                continue
            fit = float(value)
            aged = (
                fit * _age_factor(c, m.row.half_life_days, self.now) if fit > 0 else fit
            )
            if aged >= m.loose_from:
                placed.append((aged, fit, c))
        placed.sort(key=lambda entry: -entry[0])
        # Past the divider everything is "further afield", however close.
        past = any(item.loose for item in made.items)
        for aged, fit, c in placed:
            made.items.append(
                self._item(m, c, fit, aged, 0.0, loose=past or aged < m.cut)
            )
            made.keys.add(c.key)
        return len(placed)


def _nearest(aged: np.ndarray, channels: np.ndarray) -> float:
    """How close the category's nearest videos are, each channel's best only:
    a category's searches are written anew every few hours, and when they name
    one tournament, its channel's videos are the nearest ten and nobody else's
    are close to them. ``channels``: a number for each video's channel."""
    on = aged > _OFF_SUBJECT
    if not on.any():
        return 0.0
    best = np.full(int(channels.max()) + 1, -np.inf)
    np.maximum.at(best, channels[on], aged[on])
    return float(np.sort(best[np.isfinite(best)])[-_NEAREST:].mean())


def _version(rows: list[RecCategory]) -> object:
    """What a visit sees of the categories: which there are, their names and
    how age counts. Not their centres, which move a little with every watch:
    the lists made for a feed stay as they are for as long as it is kept."""
    return tuple((r.id, r.name, r.half_life_days) for r in rows)


def _subjects(
    runtime: DiscoveryRuntime, rows: list[RecCategory]
) -> dict[int, np.ndarray]:
    """The unit vector of what each category is called, by row id, for those
    that have one."""
    vectors = category_store.subject_vectors(
        runtime, [(r.name, category_store.queries(r)) for r in rows]
    )
    return {
        require_id(r): vector
        for r, vector in zip(rows, vectors, strict=True)
        if vector is not None and len(vector) == r.dim
    }


def _subject_of(
    vector: np.ndarray, centre: np.ndarray, mean: np.ndarray
) -> _Subject | None:
    """The subject of a category whose text has ``vector``; None when its
    watches (their ``centre``: at 0.4 to 0.7 on a real library) are not about
    what it says."""
    told = float(closeness.centred(centre, mean) @ closeness.centred(vector, mean))
    if told < SAYS_LITTLE:
        return None
    return _Subject(
        vector, min(category_store.ON_SUBJECT, category_store.OF_THE_WATCHES * told)
    )


def _fits(
    session: Session,
    runtime: DiscoveryRuntime,
    cands: list[Candidate],
    centres: np.ndarray,
    lengths: np.ndarray,
    subjects: dict[int, _Subject],
    mean: np.ndarray,
) -> np.ndarray:
    """(candidates, categories) how well each fits, before age; NaN without a
    vector. ``subjects`` by the category's place among ``centres``."""
    order = list(subjects)
    against = np.vstack([centres, *(subjects[j].vector[None, :] for j in order)])
    reach = np.concatenate([lengths, np.ones(len(order))])
    sims = centre_fits(session, runtime, cands, against, reach, mean)
    fits = sims[:, : len(centres)].copy()
    for n, j in enumerate(order):
        to_watches, to_subject = fits[:, j], sims[:, len(centres) + n]
        # On the subject, and not only by a word of its searches ("greatest of
        # all time"): a video must be loosely like the watches too.
        off = (to_subject < subjects[j].cut) | (to_watches < LOOSE)
        both = (to_watches + SUBJECT_COUNTS * to_subject) / (1 + SUBJECT_COUNTS)
        fits[:, j] = np.where(off, _OFF_SUBJECT, both)
    return fits


def prepare(
    session: Session,
    runtime: DiscoveryRuntime,
    feed: Feed,
    user_id: int,
    seed: int,
    tuning: Tuning,
    now: datetime,
    *,
    paging: bool = False,
) -> Browse:
    """The user's categories measured against ``feed``; kept on the feed until
    the categories change, or until the vector of what one is called has come,
    which waits for a first page: with ``paging``, someone's place in a list is
    a place in the one that is kept."""
    rows = category_store.rows(session, user_id)
    version = _version(rows)
    kept = feed.browse
    if paging and isinstance(kept, Browse) and kept.version == version:
        return kept
    subjects = _subjects(runtime, rows)
    # One at a time: the first page and the channel suggestions ask together.
    with feed.lock:
        kept = feed.browse
        if (
            isinstance(kept, Browse)
            and kept.version == version
            and subjects.keys() <= kept.subjects
        ):
            return kept
        browse = _measure(
            session, runtime, feed, user_id, seed, tuning, now, rows, subjects
        )
        browse.version = version
        feed.browse = browse
        return browse


def _measure(
    session: Session,
    runtime: DiscoveryRuntime,
    feed: Feed,
    user_id: int,
    seed: int,
    tuning: Tuning,
    now: datetime,
    rows: list[RecCategory],
    subjects: dict[int, np.ndarray],
) -> Browse:
    browse = Browse(
        None, feed, user_id, seed, tuning, now, subjects=frozenset(subjects)
    )
    dims = [r.dim for r in rows if r.dim > 0]
    pool = feed.pool
    if not dims or not pool:
        return browse
    dim = max(set(dims), key=dims.count)
    rows = [r for r in rows if r.dim == dim]
    browse.mean = closeness.reference(session, runtime, dim)
    if browse.mean is None:
        return browse
    centres = np.asarray([category_store.centre(r) for r in rows], dtype=np.float32)
    norms = np.linalg.norm(centres, axis=1, keepdims=True)
    centres = (centres / np.maximum(norms, 1e-12)).astype(np.float32)
    lengths = norms[:, 0]
    named = {
        j: subject
        for j, r in enumerate(rows)
        if (vector := subjects.get(require_id(r))) is not None
        and (subject := _subject_of(vector, category_store.centre(r), browse.mean))
    }
    fits = _fits(session, runtime, pool, centres, lengths, named, browse.mean)
    aged = np.full(fits.shape, np.nan, dtype=np.float32)
    for j, row in enumerate(rows):
        factor = np.asarray(
            [_age_factor(c, row.half_life_days, now) for c in pool], dtype=np.float32
        )
        aged[:, j] = np.where(fits[:, j] > 0, fits[:, j] * factor, fits[:, j])
    _names, channels = np.unique(
        [name_key(c.channel) for c in pool], return_inverse=True
    )
    has = np.isfinite(aged).all(axis=1)
    best = np.where(has, np.nan_to_num(aged, nan=-np.inf).max(axis=1), np.inf)
    for j, stored in enumerate(rows):
        chip = Chip(require_id(stored), stored.name, stored.half_life_days)
        col = np.nan_to_num(aged[:, j], nan=-np.inf)
        nearest = _nearest(aged[:, j], channels)
        subject = named.get(j)
        cut = (
            max(CLOSE, NEAR * nearest)
            if subject is None
            else max(CLOSE_TO_SUBJECT, NEAR_ON_SUBJECT * nearest)
        )
        close = has & (col >= cut) & (col >= best - COMPETE)
        measured = browse.measured[chip.id] = _Measured(
            chip,
            centres[j],
            float(lengths[j]),
            aged[:, j],
            fits[:, j],
            close,
            np.zeros_like(close),
            cut,
            subject,
        )
        measured.loose = has & (col >= measured.loose_from) & ~close
        if int(close.sum()) >= MIN_CATEGORY_PICKS and len(browse.listed) < MAX_CHIPS:
            browse.listed.append(chip)
    return browse


def wanted(session: Session, row: RecCategory, now: datetime) -> None:
    """The user opened this category: its searches go first for a while."""
    if row.wanted_at is None or now - as_utc(row.wanted_at) > _WANTED_STAMP_EVERY:
        row.wanted_at = now
        session.add(row)
        session.commit()
