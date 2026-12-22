"""Mixing something else into a list, and which of it comes first.

``weave`` puts some of a second list's items between the first's, more often
further down: how a category shows channels new to the user among the familiar
ones (``category_feed``). ``_order`` gives each of the viewer's interests a
turn. A related list lays out three parts instead of two
(``related_mix.arrange``), with the same rise down the list (``_rate``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

import numpy as np

from ..parental import AllowList
from .candidates import Candidate
from .picks import FeedItem, FoundFor, name_key
from .runtime import DiscoveryRuntime

#: Places at the top of a list that are always on the video's topic.
LEAD = 3
#: Over this many places after ``LEAD`` the rate of other interests grows from
#: ``RAMP_FROM`` to ``RAMP_TO`` times the list's share (about the share overall).
RAMP_PLACES = 16
RAMP_FROM = 0.6
RAMP_TO = 1.4
#: An interest's best picks change places from video to video, this many at a
#: time, so that each is under about one in as many: else the same few would be
#: under every video.
VARIED = 6
#: Videos known on a topic at which it is thin, and at which it is crowded.
THIN_TOPIC = 6
CROWDED_TOPIC = 48


@dataclass(frozen=True)
class Viewer:
    """Whose related list it is."""

    user_id: int
    runtime: DiscoveryRuntime
    #: Parental controls: only these channels' picks (None: every channel).
    allowed: AllowList | None = None


def _rate(share: float, place: int) -> float:
    """How much of the place after the first ``place`` is owed to other
    interests (``weave`` adds them up and gives a place per whole one), so
    ``share`` is about the part of a long list they get."""
    if place < LEAD:
        return 0.0
    ramp = min(place - LEAD, RAMP_PLACES) / RAMP_PLACES
    return share * (RAMP_FROM + (RAMP_TO - RAMP_FROM) * ramp)


def weave[T](
    on_topic: Iterable[T],
    others: Iterable[T],
    add: Callable[[T], bool],
    share: float,
) -> None:
    """Hand ``add`` the on-topic items, with one of ``others`` after one
    whenever the places filled so far owe a whole place to other interests
    (``_rate``).

    ``add`` returns False for an item it did not take (a duplicate, or the list
    is full); that item does not count as a place. The places depend only on
    their position, so every page of a list is a slice of one sequence.
    """
    spare = iter(others)
    # Half a place up front: the first other interest comes soon after the
    # lead instead of waiting for a whole place to add up.
    owed = 0.5 if share > 0 else 0.0
    place = 0
    for item in on_topic:
        if not add(item):
            continue
        place += 1
        owed += _rate(share, place)
        # Never two in a row: what is still owed waits for the next on-topic one.
        if owed >= 1 and any(add(other) for other in spare):
            owed -= 1
            place += 1
            owed += _rate(share, place)


def _crowding(depth: int) -> float:
    """0 for a topic too thin to fill a list .. 1 for a crowded one."""
    return float(np.clip((depth - THIN_TOPIC) / (CROWDED_TOPIC - THIN_TOPIC), 0, 1))


def _interest(item: FeedItem, found_for: Mapping[str, FoundFor]) -> FoundFor:
    """Which of the viewer's interests a pick belongs to: what it was found for
    (``Feed.found_for``), else its recent interest when the feed knows it, else
    its channel.

    What it was found for comes first: every pick has a recent interest it
    fits best, however badly. And many channels can cover one older interest:
    as many turns as channels made that most of a list.
    """
    found = found_for.get(item.candidate.key)
    if found is not None:
        return found
    if item.topic is not None:
        return ("topic", item.topic)
    return ("channel", name_key(item.candidate.channel))


def _order(
    items: list[FeedItem],
    nearby: list[bool],
    seed: int,
    found_for: Mapping[str, FoundFor],
) -> list[Candidate]:
    """``items`` (feed order) taking turns by interest: each round gives every
    interest one place, nearby picks first (within an interest and across them),
    then the feed's order, in which an interest's picks change places by
    ``seed`` (the playing video), ``VARIED`` at a time.

    An interest with fewer picks than that sits out as many turns as it is
    short of, or its few would be under every video: often it is a channel with
    one new upload. A nearby pick does not wait.
    """
    rng = np.random.default_rng(seed)
    #: By interest: the places in the feed of its nearby picks, and of the others.
    picks: dict[FoundFor, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
    for rank, (item, near) in enumerate(zip(items, nearby, strict=True)):
        picks[_interest(item, found_for)][not near].append(rank)
    queues: list[list[int | None]] = []
    for close, rest in picks.values():
        turns: list[int | None] = []
        for ranks, short in ((close, 0), (rest, -len(rest) % VARIED)):
            seats: list[int | None] = [*ranks, *[None] * short]
            for start in range(0, len(seats), VARIED):
                some = seats[start : start + VARIED]
                turns += [some[i] for i in rng.permutation(len(some))]
        queues.append(turns)
    ordered: list[Candidate] = []
    while queues:
        heads = [head for queue in queues if (head := queue.pop(0)) is not None]
        heads.sort(key=lambda head: (not nearby[head], head))
        ordered += [items[head].candidate for head in heads]
        queues = [queue for queue in queues if queue]
    return ordered
