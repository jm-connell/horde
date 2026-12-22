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
  others' (``channel_turns``).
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
from .picks import name_key
from .relevance import centre_fits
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
#: From here a video is nearby: close to the topic, but not on it.
NEARBY = 0.08
#: Where unrelated videos are (the bottom tenth) when Horde knows many subjects.
#: When it knows few, the topic is itself a good part of what every video shares
#: and is taken off with it: videos on the topic are then less close, unrelated
#: ones further down, and the cuts above move down as far as those have. (On the
#: same recorded vectors, a library of two subjects keeps half of a video's
#: subject this way, as one of seven does; a cut that stays keeps a seventh.)
UNRELATED = -0.12
#: What each turn a channel has had takes off its next video's closeness.
TURN_COST = 0.03
#: Of the places about the video, the part its own channel gets: for a channel
#: the viewer hardly watches, and for the one they watch most.
OWN_LEAST = 0.25
OWN_MOST = 0.75
#: Videos of each part handed to a list: more than the longest one has places.
MAX_PICKS = 48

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
    def _elsewhere(self) -> tuple[list[Candidate], np.ndarray]:
        """Every video Horde knows of from other channels, and its ``_fits``:
        first those Recommended may show the viewer, then those it leaves out
        because they are watched, or by their algorithm (``Feed.rest``)."""
        cands = [c for c in (*self._feed.pool, *self._feed.rest) if not self._is_own(c)]
        return cands, self._fits(cands)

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

    def _on_topic(self, fits: np.ndarray) -> np.ndarray:
        if self.about is None or self.about.mean is None:
            # Nothing tells one subject from another: the closest come first.
            return np.isfinite(fits[:, 0])
        cuts = np.full(fits.shape[1], AGREES)
        cuts[0] = ON_TOPIC
        on: np.ndarray = (fits >= cuts + self._shift).all(axis=1)
        return on  # NaN (no vector) is not.

    def on_topic(self, cands: list[Candidate]) -> list[bool]:
        """Which of these are on the video's topic."""
        return [bool(on) for on in self._on_topic(self._fits(cands))]

    def _closest(
        self, cands: list[Candidate], close: np.ndarray, keep: np.ndarray
    ) -> Iterator[Candidate]:
        """The kept ones the viewer may see, closest first with the channels
        taking turns; all that Recommended may show before any it left out."""
        shown = {c.key for c in self._feed.pool}
        tiers: tuple[list[int], list[int]] = ([], [])
        for i in np.flatnonzero(keep).tolist():
            if self._may_see(cands[i]):
                tiers[cands[i].key not in shown].append(i)
        for tier in tiers:
            yield from channel_turns(
                (float(close[i]), name_key(cands[i].channel), cands[i]) for i in tier
            )

    def own(self) -> list[Candidate]:
        """The channel's other videos, closest first. Empty without vectors."""
        cands = [c for c in (*self._feed.pool, *self._feed.rest) if self._is_own(c)]
        close = self._fits(cands)[:, 0]
        return list(islice(self._closest(cands, close, np.isfinite(close)), MAX_PICKS))

    def topic(self) -> list[Candidate]:
        """Other channels' videos on the topic, closest first."""
        cands, fits = self._elsewhere
        found = self._closest(cands, fits[:, 0], self._on_topic(fits))
        return list(islice(found, MAX_PICKS))

    def loose(self) -> Iterator[Candidate]:
        """Other channels' videos that are not on the topic, nearest first."""
        cands, fits = self._elsewhere
        close = fits[:, 0]
        yield from self._closest(
            cands, close, np.isfinite(close) & ~self._on_topic(fits)
        )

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
        if self.about is not None:
            fits = self._fits([item.candidate for item in items])
            close = fits[:, 0]
            elsewhere = np.flatnonzero(np.isfinite(close) & ~self._on_topic(fits))
            items = [items[i] for i in elsewhere]
            nearby = [bool(close[i] >= NEARBY + self._shift[0]) for i in elsewhere]
        seed = zlib.crc32(self._key.encode())
        return _order(items, nearby, seed, self._feed.found_for)[:MAX_PICKS]


def channel_turns[T](scored: Iterable[tuple[float, str, T]]) -> Iterator[T]:
    """``(closeness, channel, item)`` as items, closest first, but every turn a
    channel has had costs its next video ``TURN_COST``: a channel with many
    close videos leads the topic without being all of it. Videos without a
    channel name are not one channel."""
    queues: dict[str | int, deque[tuple[float, T]]] = defaultdict(deque)
    ranked = sorted(scored, key=lambda entry: -entry[0])
    for n, (score, channel, item) in enumerate(ranked):
        queues[channel or n].append((score, item))
    # Ties go to the channel whose closest video came first.
    heap = [(-queue[0][0], n, name) for n, (name, queue) in enumerate(queues.items())]
    heapq.heapify(heap)
    turns: Counter[str | int] = Counter()
    while heap:
        _cost, n, name = heapq.heappop(heap)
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
