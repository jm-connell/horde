"""What a related list is made of, and how much of each.

Ranked by closeness alone a related list is one channel deep. A channel puts
the same links and thanks under every upload, and to an embed model that is
most of a video's text. On a real library 157 uploads of a Counter-Strike
streamer were closer to their video than the first one from another channel,
and a channel about scams, with similar links, had more videos close to it
than a tournament's highlights had. So a list has three parts, which do not
compete on closeness:

- **own**: the video's channel. A handful of places when the viewer hardly
  watches it, most of those about the video when they watch nothing more
  (``Shares.own``).
- **topic**: other channels' videos on the same topic. What the topic is comes
  from two of the video's texts, such as its title and its whole text, and a
  video must fit both (``About``); a channel's videos take turns with the
  others' (``channel_turns``). What was found for another interest of the
  viewer's is not on the topic for a title that reads like it
  (``RelatedMix._not_about``).
- **others**: the viewer's Recommended picks about something else, as many as
  their algorithm asks for (``Tuning.related_other_share``). Picks close to the
  video without being on its topic (another shooter under Counter-Strike) come
  before unrelated ones, and every interest gets a turn.

``arrange`` lays the parts out. The top is about the video (what autoplay plays
next) and other interests come more often further down. A part that runs out
leaves its places to the others: nobody else covering a topic means more of
what the viewer watches, not a list of one channel. When the topic and the
other interests have both run out (a new user, a small library), the nearest of
the other channels' videos stand in for them.

Design: ``docs/adr/0060-related-lists-are-not-one-channel-deep.md``.
"""

from __future__ import annotations

import heapq
import math
import zlib
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property
from itertools import islice

import numpy as np
from sqlmodel import Session

from ..follows import normalize_channel_url
from . import closeness
from .candidates import Candidate
from .feed import ranked_feed, today_seed
from .other_interests import Viewer, _order, _rate
from .picks import Feed, FoundFor, name_key
from .relevance import Vectors, centre_fits
from .runtime import DiscoveryRuntime
from .tuning import for_user as load_tuning

#: Closeness (``closeness``: 0 is an unrelated video on any embed model) from
#: which a video is on the playing one's topic. Lower than for a category
#: (``category_feed.CLOSE``): one video says less about a topic than the
#: centre of several watches. On recorded ``text-embedding-3-small`` vectors
#: 98 in 100 short texts are this close to the video they describe, and 1 in
#: 100 videos on another subject is.
ON_TOPIC = 0.15
#: ... and at least this close to each of its texts: one is not enough. A whole
#: text is close to any with similar links, and a title that only says "It's
#: finally happening" to any other that does.
AGREES = 0.05
#: ... and this much as close as the closest are (the mean of ``CLOSEST``), up to
#: ``SURELY``. The last places of a topic that few channels cover are not filled
#: up with what is only a bit like it. On a real library, one place in ten was.
OF_THE_CLOSEST = 0.6
CLOSEST = 3
SURELY = 0.35
#: From here a video is nearby: close to the topic, but not on it.
NEARBY = 0.08
#: Where unrelated videos are (the bottom tenth) when Horde knows many subjects.
#: When it knows few, the topic is itself a good part of what every video shares
#: and is taken off with it: videos on the topic are then less close, unrelated
#: ones further down, and the cuts above move down as far as those have. (On the
#: same recorded vectors, a library of two subjects keeps half of a video's
#: subject this way, as one of seven does; a cut that stays keeps a seventh.)
UNRELATED = -0.12
#: The video is about what a set of picks was found for (an older interest of
#: the viewer's) when it is at least this much as close to them, on average, as
#: they are to each other. One pick says too little: to an embed model a clip of
#: a game titled "CHECKMATE! One last move" is as close to chess as to the game.
BELONGS = 0.7
#: ... and even when it is not, one that is this many times as close to the video
#: as to those others is on its topic (a broad interest that was typed in finds
#: videos on the topic too). On the same recorded vectors, 94 in 100 videos on a
#: video's topic stay by these two rules, and 6 in 10 that stray into it do not.
CLEARLY = 3.0
#: What each turn a channel has had takes off its next video's closeness.
TURN_COST = 0.03
#: Of the places about the video, the part its own channel gets: for a channel
#: the viewer hardly watches, and for the one they watch most.
OWN_LEAST = 0.25
OWN_MOST = 0.75
#: Where a list ends, however far someone scrolls: each page is laid out from
#: the first place on.
MOST_PLACES = 480

type Vector = Sequence[float] | np.ndarray


@dataclass(frozen=True)
class Shares:
    """How often each part of a related list has a place."""

    #: Of the places about the video, the part that is its own channel's (the
    #: rest is its topic on other channels).
    own: float
    #: Of the whole list, the part that is about something else.
    others: float


@dataclass(frozen=True)
class About:
    """What the playing video is about, as other videos are measured from it."""

    #: The centre of its texts' vectors, then each of them when there are
    #: several (its whole text and its title), at unit length ...
    rows: np.ndarray
    #: ... and how long each was before that (``closeness``).
    lengths: np.ndarray
    #: What every video shares, taken off before measuring. None: Horde holds
    #: too few vectors to tell, so the closest videos come first and none can
    #: be called something else.
    mean: np.ndarray | None

    @classmethod
    def of(
        cls, session: Session, runtime: DiscoveryRuntime, vectors: Sequence[Vector]
    ) -> About | None:
        """From the vectors of the video's texts, each counting alike; None
        without one that can be compared."""
        texts = [np.asarray(v, dtype=np.float32) for v in vectors]
        texts = [v for v in texts if np.isfinite(v).all() and np.linalg.norm(v) > 0]
        # One made by another embed model than the first says nothing here.
        texts = [closeness.unit(v) for v in texts if len(v) == len(texts[0])]
        if not texts:
            return None
        centre = np.mean(texts, axis=0)
        rows = np.asarray([centre, *texts] if len(texts) > 1 else [centre])
        lengths = np.linalg.norm(rows, axis=1)
        if not lengths[0] > 0:
            return None
        return cls(
            closeness.unit(rows),
            lengths,
            closeness.reference(session, runtime, rows.shape[1]),
        )


class RelatedMix:
    """The parts of one video's related list, for one viewer.

    Reads the day's Recommended ranking as it is kept: a related list does not
    rank the feed again for every video opened.
    """

    def __init__(
        self,
        session: Session,
        viewer: Viewer,
        *,
        key: str,
        channel: str | None,
        channel_url: str | None,
        vectors: Sequence[Vector],
    ) -> None:
        """``key`` tells the playing video from others, the same on every page
        (its YouTube id)."""
        tuning = load_tuning(session, viewer.user_id)
        self._session = session
        self._viewer = viewer
        self._feed = ranked_feed(
            session,
            viewer.runtime,
            viewer.user_id,
            today_seed(),
            fresh=False,
            tuning=tuning,
        )
        self._key = key
        self._name = name_key(channel or "")
        self._url = normalize_channel_url(channel_url or "")
        #: None without a vector (no AI): nothing tells what the video is about.
        self.about = About.of(session, viewer.runtime, vectors)
        others, fits = self._elsewhere
        if others and not np.isfinite(fits).any():
            # Nor can it be told from vectors no other video can be compared
            # with (the embed model was changed, and only this one is new).
            self.about = None
        habit = self._feed.habits.get(self._name, 0.0)
        self.shares = Shares(
            own=OWN_LEAST + (OWN_MOST - OWN_LEAST) * habit,
            others=tuning.related_other_share,
        )

    def _is_own(self, c: Candidate) -> bool:
        return (bool(self._name) and name_key(c.channel) == self._name) or (
            bool(self._url) and c.channel_url == self._url
        )

    def _may_see(self, c: Candidate) -> bool:
        """Parental controls, as the related endpoints apply them. A found video
        whose channel is not known is left out for everyone: it may be another
        of the playing video's channel, or of one the viewer blocked."""
        if c.pool == "discovery" and not c.channel:
            return False
        allowed = self._viewer.allowed
        if allowed is None:
            return True
        if c.video_id is not None:
            return allowed.allows_library(c.channel_url, c.channel)
        return allowed.allows(c.source_channel_url, c.channel)

    def _fits(self, cands: list[Candidate]) -> np.ndarray:
        """How close each is to the video, then to each of its texts (a row a
        candidate); NaN for one without a vector."""
        about = self.about
        if about is None or not cands:
            return np.full((len(cands), 1), np.nan)
        mean = about.mean if about.mean is not None else np.zeros(about.rows.shape[1])
        fits: np.ndarray = centre_fits(
            self._session, self._viewer.runtime, cands, about.rows, about.lengths, mean
        )
        return fits

    @cached_property
    def _sides(self) -> tuple[list[Candidate], list[Candidate]]:
        """Every video Horde knows of: the channel's, and the others'. First
        those Recommended may show the viewer, then those it leaves out because
        they are watched, or by their algorithm (``Feed.rest``)."""
        own: list[Candidate] = []
        others: list[Candidate] = []
        for c in (*self._feed.pool, *self._feed.rest):
            (own if self._is_own(c) else others).append(c)
        return own, others

    @cached_property
    def _elsewhere(self) -> tuple[list[Candidate], np.ndarray]:
        """The other channels' videos, and their ``_fits``."""
        _own, cands = self._sides
        return cands, self._fits(cands)

    @cached_property
    def _shown(self) -> set[str]:
        """The keys of the videos Recommended may show the viewer."""
        return {c.key for c in self._feed.pool}

    @cached_property
    def _unranked(self) -> set[str]:
        """The keys of the videos it leaves out. (It shows old favourites, which
        are watched.)"""
        ranked = {item.candidate.key for item in self._feed.items}
        return {c.key for c in self._feed.rest} - ranked

    @cached_property
    def _shift(self) -> np.ndarray:
        """How far the cuts move down, for each column of ``_fits`` (0 or less:
        see ``UNRELATED``)."""
        _cands, fits = self._elsewhere
        known = fits[np.isfinite(fits).all(axis=1)]
        if not len(known):
            return np.zeros(fits.shape[1])
        shift: np.ndarray = np.minimum(
            0.0, np.percentile(known, 10, axis=0) - UNRELATED
        )
        return shift

    @cached_property
    def _likeness(self) -> dict[str, float]:
        """``likeness`` of the feed's candidates, by key."""
        if self.about is None or self.about.mean is None:
            return {}
        if self._feed.likeness is None:
            self._feed.likeness = likeness(
                self._session, self._viewer.runtime, self._feed, self.about.mean
            )
        return self._feed.likeness

    @cached_property
    def _not_about(self) -> frozenset[FoundFor]:
        """What picks were found for (``Feed.found_for``) that the video is not
        about (``BELONGS``)."""
        cands, fits = self._elsewhere
        #: Of those found for one thing: (closeness to the video, to each other).
        close: dict[FoundFor, list[tuple[float, float]]] = defaultdict(list)
        for c, fit in zip(cands, fits[:, 0].tolist(), strict=True):
            alike = self._likeness.get(c.key)
            if alike is not None and math.isfinite(fit):
                close[self._feed.found_for[c.key]].append((fit, alike))
        return frozenset(
            found
            for found, each in close.items()
            if sum(fit for fit, _ in each)
            < BELONGS * max(sum(alike for _, alike in each), 0.0)
        )

    def _strays(self, c: Candidate, fit: float) -> bool:
        """Whether a video that fits both of the playing one's texts (``fit``:
        how close it is) is about something else all the same.

        It is when it was found for something the video is not about, and is not
        ``CLEARLY`` closer to the video than to what else was found for that.
        """
        if c.pool == "discovery" and c.key in self._unranked:
            return True  # Found for an interest, and nothing says which.
        found = self._feed.found_for.get(c.key)
        alike = self._likeness.get(c.key, 1.0)
        return found in self._not_about and fit < CLEARLY * alike

    @cached_property
    def _bar(self) -> float:
        """How close to the video its topic starts (``OF_THE_CLOSEST``), by the
        videos a list may show, and not only for want of others."""
        cands, fits = self._elsewhere
        closest = heapq.nlargest(
            CLOSEST,
            (
                float(fits[i, 0])
                for i in np.flatnonzero(self._fitting(cands, fits)).tolist()
                if cands[i].key in self._shown and self._may_see(cands[i])
            ),
        )
        if not closest:
            return -math.inf
        sure = SURELY + float(self._shift[0])
        return min(sure, OF_THE_CLOSEST * sum(closest) / len(closest))

    def _on_topic(self, cands: list[Candidate], fits: np.ndarray) -> np.ndarray:
        if self.about is None or self.about.mean is None:
            # Nothing tells one subject from another: the closest come first.
            return np.isfinite(fits[:, 0])
        on: np.ndarray = self._fitting(cands, fits) & (fits[:, 0] >= self._bar)
        return on

    def _fitting(self, cands: list[Candidate], fits: np.ndarray) -> np.ndarray:
        """Which of these fit the video's texts and are not ``_strays``."""
        cuts = np.full(fits.shape[1], AGREES)
        cuts[0] = ON_TOPIC
        on: np.ndarray = (fits >= cuts + self._shift).all(axis=1)
        # NaN (no vector) is not.
        for i in np.flatnonzero(on).tolist():
            on[i] = not self._strays(cands[i], float(fits[i, 0]))
        return on

    def on_topic(self, cands: list[Candidate]) -> list[bool]:
        """Which of these are on the video's topic."""
        return [bool(on) for on in self._on_topic(cands, self._fits(cands))]

    def _closest(
        self,
        cands: list[Candidate],
        close: np.ndarray,
        keep: np.ndarray,
        least: float = -math.inf,
    ) -> Iterator[Candidate]:
        """The kept ones the viewer may see, closest first with the channels
        taking turns (``least``: see ``channel_turns``); all that Recommended
        may show before any it left out."""
        tiers: tuple[list[int], list[int]] = ([], [])
        for i in np.flatnonzero(keep).tolist():
            if self._may_see(cands[i]):
                tiers[cands[i].key not in self._shown].append(i)
        for tier in tiers:
            yield from channel_turns(
                ((float(close[i]), name_key(cands[i].channel), cands[i]) for i in tier),
                least,
            )

    def own(self) -> list[Candidate]:
        """The channel's other videos, closest first. Empty without vectors."""
        cands, _others = self._sides
        close = self._fits(cands)[:, 0]
        return list(
            islice(self._closest(cands, close, np.isfinite(close)), MOST_PLACES)
        )

    def topic(self) -> list[Candidate]:
        """Other channels' videos on the topic, closest first. The only channel
        that covers it does not have all of its places."""
        cands, fits = self._elsewhere
        on = self._on_topic(cands, fits)
        return list(
            islice(self._closest(cands, fits[:, 0], on, self._bar), MOST_PLACES)
        )

    def loose(self) -> Iterator[Candidate]:
        """Other channels' videos, nearest first, for when the topic and the
        viewer's interests have run out: what is left on the topic, then what is
        not on it."""
        cands, fits = self._elsewhere
        close = fits[:, 0]
        on = self._on_topic(cands, fits)
        yield from self._closest(cands, close, on)
        yield from self._closest(cands, close, np.isfinite(close) & ~on)

    def others(self, *, library_only: bool = False) -> list[Candidate]:
        """The viewer's Recommended picks that are about something else, never
        from the video's channel (``library_only``: the downloaded ones), in
        another order for every video.

        A pick without a vector could be on the topic, and is left out. With
        nothing to tell the topic by, every other channel's pick counts.
        """
        items = [
            item
            for item in self._feed.items
            if item.eligible
            and not self._is_own(item.candidate)
            and (item.candidate.video_id is not None or not library_only)
            and self._may_see(item.candidate)
        ]
        nearby = [False] * len(items)
        found_for = self._feed.found_for
        if self.about is not None:
            cands = [item.candidate for item in items]
            fits = self._fits(cands)
            close = fits[:, 0]
            near = close >= NEARBY + self._shift[0]
            elsewhere = np.flatnonzero(
                np.isfinite(close) & ~self._on_topic(cands, fits)
            ).tolist()
            items = [items[i] for i in elsewhere]
            nearby = [
                bool(near[i]) and found_for.get(cands[i].key) not in self._not_about
                for i in elsewhere
            ]
        seed = zlib.crc32(self._key.encode())
        return _order(items, nearby, seed, found_for)[:MOST_PLACES]


def likeness(
    session: Session, runtime: DiscoveryRuntime, feed: Feed, mean: np.ndarray
) -> dict[str, float]:
    """How close each candidate in ``feed.found_for`` is, on average, to the
    others found for the same thing, by key. Those of its own channel do not
    count: their links alone would make them alike. One without a vector, or
    without others to compare it with, is left out."""
    cands = [c for c in feed.pool if c.key in feed.found_for]
    rows = closeness.centred(Vectors(session, runtime, cands).rows(len(mean)), mean)
    found: dict[FoundFor, list[int]] = defaultdict(list)
    for i in np.flatnonzero(np.isfinite(rows).all(axis=1)).tolist():
        found[feed.found_for[cands[i].key]].append(i)
    out: dict[str, float] = {}
    for at in found.values():
        _names, owner, count = np.unique(
            [name_key(cands[i].channel) for i in at],
            return_inverse=True,
            return_counts=True,
        )
        if len(count) < 2:
            continue
        # Compared with the sum of the others, not with each: a set can be large.
        order = np.argsort(owner, kind="stable")
        sums = np.add.reduceat(rows[at][order], np.cumsum(count) - count, axis=0)
        others = sums.sum(axis=0) - sums
        close = (rows[at] * others[owner]).sum(axis=1) / (len(at) - count[owner])
        out.update(zip((cands[i].key for i in at), close.tolist(), strict=True))
    return out


def channel_turns[T](
    scored: Iterable[tuple[float, str, T]], least: float = -math.inf
) -> Iterator[T]:
    """``(closeness, channel, item)`` as items, closest first, but every turn a
    channel has had costs its next video ``TURN_COST``: a channel with many
    close videos leads the topic without being all of it. Videos without a
    channel name are not one channel. It ends where none is ``least`` close
    after that."""
    queues: dict[str | int, deque[tuple[float, T]]] = defaultdict(deque)
    ranked = sorted(scored, key=lambda entry: -entry[0])
    for n, (score, channel, item) in enumerate(ranked):
        queues[channel or n].append((score, item))
    # Ties go to the channel whose closest video came first.
    heap = [(-queue[0][0], n, name) for n, (name, queue) in enumerate(queues.items())]
    heapq.heapify(heap)
    turns: Counter[str | int] = Counter()
    while heap:
        cost, n, name = heapq.heappop(heap)
        if -cost < least:
            return
        yield queues[name].popleft()[1]
        turns[name] += 1
        if queues[name]:
            cost = TURN_COST * turns[name] - queues[name][0][0]
            heapq.heappush(heap, (cost, n, name))


def arrange[T](
    own: Iterable[T],
    topic: Iterable[T],
    others: Iterable[T],
    add: Callable[[T], bool],
    shares: Shares,
    *,
    places: int,
    placed: int = 0,
    loose: Iterable[T] = (),
) -> None:
    """Fill a list of ``places`` from its three parts, as often as ``shares`` says.

    ``add`` returns False for an item it did not take (a duplicate, or one this
    member may not see), which is no place. ``placed``: places the channel's
    own videos have already (a live broadcast, the next part of a series).
    ``loose`` stands in for the topic once that and the other interests have
    both run out: without it the channel would have all that is left.

    Each place goes to the part that is owed most, so the parts are spread
    evenly, and it depends only on the places before it: every page of a list
    is a slice of one sequence. The channel's closest video is first, and other
    interests come in after ``other_interests.LEAD`` places, more often further
    down (``other_interests._rate``).
    """
    queues = {"own": iter(own), "topic": iter(topic), "others": iter(others)}
    credit = {"own": 0.0 if placed else 1.0, "topic": 0.0, "others": 0.0}
    spare: Iterable[T] | None = loose
    place = placed
    while queues and place < places:
        elsewhere = _rate(shares.others, place)
        due = {
            "own": (1 - elsewhere) * shares.own,
            "topic": (1 - elsewhere) * (1 - shares.own),
            "others": elsewhere,
        }
        owed = sum(due[name] for name in queues)
        for name in queues:
            # Nothing left about the video in the lead: whatever there is.
            credit[name] += due[name] / owed if owed > 0 else 1.0
        while queues:
            name = max(queues, key=credit.__getitem__)
            if any(add(item) for item in queues[name]):
                credit[name] -= 1
                place += 1
                break
            del queues[name]  # Run out: the place goes to the next one owed.
            if spare is not None and not queues.keys() - {"own"}:
                queues["topic"], spare = iter(spare), None
