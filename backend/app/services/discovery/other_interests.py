"""Mixing something else into a list, and which of it comes first.

``weave`` puts some of a second list's items between the first's, more often
further down: how a category shows channels new to the user among the familiar
ones (``category_feed``). ``_order`` gives each of the viewer's interests a
turn. A related list lays out three parts instead of two
(``related_mix.arrange``), with the same rise down the list (``_rate``).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np

from ..parental import AllowList
from .candidates import Candidate
from .picks import FeedItem, name_key
from .runtime import DiscoveryRuntime

#: Places at the top of a list that are always on the video's topic.
LEAD = 3
#: Over this many places after ``LEAD`` the rate of other interests grows from
#: ``RAMP_FROM`` to ``RAMP_TO`` times the list's share (about the share overall).
RAMP_PLACES = 16
RAMP_FROM = 0.6
RAMP_TO = 1.4
#: An interest's best picks change places from video to video, this many at a
#: time: else the same few would be under every video.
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


def _interest(item: FeedItem) -> tuple[str, object]:
    """Which of the viewer's interests a pick belongs to: its recent interest
    when the feed knows it, else its channel."""
    if item.topic is not None:
        return ("topic", item.topic)
    return ("channel", name_key(item.candidate.channel))


def _order(items: list[FeedItem], nearby: list[bool], seed: int) -> list[Candidate]:
    """``items`` (feed order) taking turns by interest: each round gives every
    interest one place, nearby picks first (within an interest and across them),
    then the feed's order, in which an interest's picks change places by
    ``seed`` (the playing video), ``VARIED`` at a time."""
    chance = np.random.default_rng(seed).random(len(items)).tolist()
    #: By interest: (not nearby, which ``VARIED`` picks it is among, chance, rank).
    queues: dict[tuple[str, object], list[tuple[bool, int, float, int]]]
    queues = defaultdict(list)
    count: Counter[tuple[tuple[str, object], bool]] = Counter()
    for rank, (item, near) in enumerate(zip(items, nearby, strict=True)):
        key = _interest(item)
        queues[key].append((not near, count[key, near] // VARIED, chance[rank], rank))
        count[key, near] += 1
    for queue in queues.values():
        queue.sort()
    ordered: list[Candidate] = []
    while queues:
        heads = sorted(queues, key=lambda key: (queues[key][0][0], queues[key][0][3]))
        for key in heads:
            *_order_by, rank = queues[key].pop(0)
            ordered.append(items[rank].candidate)
            if not queues[key]:
                del queues[key]
    return ordered
