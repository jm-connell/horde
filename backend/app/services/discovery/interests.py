"""A user's interests (groups of their watches) and the YouTube searches they make.

The history splits in two: **recent** watches (the last ``RECENT_DAYS``, widened
to ``THROWBACK_AFTER_DAYS`` in a quiet month) and **older** ones (``THROWBACK_AFTER_DAYS`` to three
years back). In each part the watches that are about one thing are found by
their embeddings (``group``; by channel without AI, or while Horde holds too
few vectors to tell what they all share, ``closeness``): a group is at least
``MIN_GROUP_WATCHES`` watches close to each other, never a share of the
history handed out. What fits no group stays out of all of them (one "rest"
of the recent part is kept, for the feed only): a person watches plenty that
is no interest of theirs. An older group that is the same interest as a recent
one, or that a recent watch would join, is not dormant and is dropped, so
"throwback" means something the user has not been watching lately.

Searches come from the chat model when one is set up (two per group, aimed at
other creators), else from the words that set each group's titles apart from
the rest of the history, else from its tags.

Names (category chips) come from the chat model alone. A name says a group's
broad topic, the sport, game or field, not one person or event in it, and
never the kind of video: the model is told so, is shown titles from across
the group and the name the group has, and may say that a group has no topic.
A group it has not named is no category. The words of titles cannot say how
broad a subject is (nothing in "ALGS Champs Scrims" says Apex Legends), and
which groups' titles happen to share a word says nothing about what the user
watches most. Groups given the same name, or that are one stored category,
are one interest (``merge_same``): the same subject on two channels.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

import numpy as np
from sqlmodel import Session, col, select

from ...models import VideoTag
from ..ai import tasks as ai_tasks
from ..ai import vector_index
from ..ai.provider import (
    get_llm_provider,
    llm_features_allowed,
    require_llm_chat_model,
    resolve_llm_model,
)
from . import closeness
from .history import Watch
from .runtime import DiscoveryRuntime

logger = logging.getLogger(__name__)

RECENT_DAYS = 30
#: Fewer recent watches than this widens "recent" (see ``split_history``).
RECENT_MIN = 8
RECENT_MAX = 80
THROWBACK_AFTER_DAYS = 60
THROWBACK_MAX_DAYS = 3 * 365
THROWBACK_MAX = 150
#: A recent watch counts half as much after this many days.
RECENT_HALF_LIFE_DAYS = 10.0
#: Closeness below is ``closeness.centred``: 0 for unrelated videos.
#: Two groups of watches whose centres are at least this close are about one
#: thing, and are merged (centres of unrelated groups stay under 0.37).
MERGE_SIMILARITY = 0.4
#: Two centres at least this close are the same interest: an older group and
#: a recent one, or a group and a stored category (``category_store``).
SAME_INTEREST = 0.5
#: Fewer watches than this are not an interest (two episodes of one series).
MIN_GROUP_WATCHES = 3
MAX_RECENT_INTERESTS = 8
MAX_THROWBACK_INTERESTS = 3
#: Watches that barely say anything (opened, left) do not seed a group alone.
MIN_GROUP_WEIGHT = 0.3
#: Titles of each group the chat model sees.
PROMPT_TITLES = 8


@dataclass(frozen=True)
class TasteWindow:
    """Which watches are recent taste and how far back throwbacks reach.

    A user's Recommended settings choose it (``tuning.Tuning.window``); the
    defaults are the constants above.
    """

    recent_days: int = RECENT_DAYS
    throwback_max_days: int = THROWBACK_MAX_DAYS

    @property
    def throwback_after_days(self) -> int:
        """Older than this is "back then" (never closer than the default 60 days)."""
        return max(THROWBACK_AFTER_DAYS, 2 * self.recent_days)


DEFAULT_WINDOW = TasteWindow()

_WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
#: A chat command in a stream's title ("!youtube !merch"): not what it is about.
_COMMAND_RE = re.compile(r"(?<!\S)!\w+")
#: Every word and number, for telling whether a watch mentions a phrase.
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset(
    """
    the and for with you your this that from into about what why how when who
    are was were has have had not but all any can will just more most best new
    out our its it's his her their them they then than too very part full video
    videos official episode ep vs live stream streams shorts short day days week
    year years one two three first last get got make made using use way time
    review reaction reacts react trailer highlights compilation update tutorial
    guide tips tricks top ultimate complete everything ever really
    youtube watch party podcast podcasts clip clips vlog vlogs livestream
    livestreams streaming reviews reactions trailers tutorials episodes
    """.split()  # noqa: SIM905 - a word list reads better as text
)
#: Words for a kind of video, or for a mix of them: a name made of nothing
#: else ("Mixed shorts", "Live streams", "Highlights 2024") is not a topic.
_KINDS = frozenset(
    """
    video videos clip clips short shorts youtube vlog vlogs stream streams
    streaming livestream livestreams live podcast podcasts episode episodes
    highlight highlights compilation compilations review reviews reaction
    reactions trailer trailers tutorial tutorials content mixed mix misc
    miscellaneous various variety random general assorted other
    """.split()  # noqa: SIM905 - a word list reads better as text
)


@dataclass
class Interest:
    era: str
    #: Members, strongest first, with their weights.
    watches: list[Watch]
    weights: list[float]
    #: The mean of the watches' vectors at unit length, and how long it was
    #: before that: ``centre`` (the two multiplied) is what closeness is
    #: measured from (``closeness``).
    centroid: np.ndarray | None = None
    length: float = 1.0
    queries: list[str] = field(default_factory=list)
    #: A word or three on what it is about (a category chip), from the chat
    #: model (``llm_queries``); None until it gives one.
    name: str | None = None
    #: Each watch's words (title and tags), for telling a subject from a
    #: channel's name (``_subject``); ``keyword_queries`` fills it.
    vocab: list[frozenset[str]] = field(default_factory=list)
    #: The recent watches that fit no group: they still say what the user
    #: watches (the feed reads them), but are no interest, so they have no
    #: centre, name or searches.
    rest: bool = False
    #: The stored category this group is, when it is one, and that
    #: category's name: the chat model is shown it, to keep or replace
    #: (``category_store.note_rows``).
    row: int | None = None
    known_as: str | None = None
    #: The chat model was shown these watches and said they share no topic:
    #: a category they had is one no longer.
    no_topic: bool = False

    @property
    def weight(self) -> float:
        return float(sum(self.weights))

    @property
    def centre(self) -> np.ndarray | None:
        return None if self.centroid is None else self.centroid * self.length

    @property
    def channels(self) -> list[str]:
        counts: dict[str, float] = defaultdict(float)
        for w, weight in zip(self.watches, self.weights, strict=True):
            if w.channel:
                counts[w.channel] += weight
        return _top(counts)

    @property
    def own_channels(self) -> list[str]:
        """The channels that are at least half of the group, by weight: such a
        group is that channel, and is never named for it. A channel that is
        less of it may share its name with the subject ("UFC" among fights
        from three channels)."""
        counts: dict[str, float] = defaultdict(float)
        for w, weight in zip(self.watches, self.weights, strict=True):
            if w.channel:
                counts[w.channel] += weight
        half = self.weight / 2
        return [name for name in _top(counts) if counts[name] >= half]


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _said(title: str) -> str:
    """A title without its chat commands."""
    return _COMMAND_RE.sub(" ", title or "")


def _mentions(vocab: frozenset[str], words: list[str]) -> bool:
    """Whether every word, or its plural or singular, is in ``vocab``."""
    for word in words:
        forms = {word, word + "s", word + "es"}
        if word.endswith("s"):
            forms.add(word[:-1])
        if word.endswith("es"):
            forms.add(word[:-2])
        if not forms & vocab:
            return False
    return True


def _top(weights: dict[str, float], n: int | None = None) -> list[str]:
    """Keys by weight, heaviest first (ties keep insertion order)."""
    return sorted(weights, key=lambda k: -weights[k])[:n]


def watch_weight(watch: Watch, now: datetime, half_life_days: float) -> float:
    age = max(0.0, (now - watch.watched_at).total_seconds() / 86400)
    return float(0.5 ** (age / half_life_days)) * watch.engagement


def split_history(
    watches: list[Watch], now: datetime, window: TasteWindow = DEFAULT_WINDOW
) -> tuple[list[Watch], list[Watch]]:
    """(recent, older) watches, newest first, as described in the module docstring."""
    recent_cut = now - timedelta(days=window.recent_days)
    recent = [w for w in watches if w.watched_at >= recent_cut][:RECENT_MAX]
    if len(recent) < RECENT_MIN:
        # A quiet month: look back as far as the throwback line, never past it,
        # or old interests would pass for current ones.
        wider = now - timedelta(days=window.throwback_after_days)
        recent = [w for w in watches if w.watched_at >= wider][:RECENT_MAX]
    if not recent:
        # Nothing for months: the last watches are what the user is "into".
        recent = watches[:RECENT_MIN]
    taken = {w.key for w in recent}
    old_cut = now - timedelta(days=window.throwback_after_days)
    oldest = now - timedelta(days=window.throwback_max_days)
    older = [
        w for w in watches if w.key not in taken and oldest <= w.watched_at <= old_cut
    ][:THROWBACK_MAX]
    return recent, older


def watch_vectors(
    session: Session, runtime: DiscoveryRuntime, watches: list[Watch]
) -> dict[str, np.ndarray]:
    """Unit vectors of the watches that have one, all of one size."""
    raw: dict[str, np.ndarray] = {}
    library_ids = [w.video_id for w in watches if w.video_id is not None]
    profiles = vector_index.profile_vectors(session, library_ids) if library_ids else {}
    for w in watches:
        if w.video_id is not None and w.video_id in profiles:
            raw[w.key] = np.asarray(profiles[w.video_id], dtype=np.float32)
    streamed = [w.yt_id for w in watches if w.yt_id and w.key not in raw]
    found = runtime.vectors.vectors(session, streamed) if streamed else {}
    for w in watches:
        if w.key not in raw and w.yt_id and w.yt_id in found:
            raw[w.key] = found[w.yt_id]
    if not raw:
        return {}
    dim = Counter(len(v) for v in raw.values()).most_common(1)[0][0]
    out: dict[str, np.ndarray] = {}
    for key, vec in raw.items():
        if len(vec) != dim:
            continue
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            out[key] = vec / norm
    return out


def _merge(rows: np.ndarray, weights: np.ndarray, threshold: float) -> list[list[int]]:
    """Rows (unit vectors) in groups: the two groups with the closest centres
    are joined, again and again, until no two centres are ``threshold`` close.

    A centre is its rows' weighted mean, so a group steadies as it grows and a
    watch that is close to the group joins it though it is not close to each
    of its members. Deterministic: ties go to the earlier rows.
    """
    n = len(rows)
    members: list[list[int]] = [[i] for i in range(n)]
    sums = rows.astype(np.float64) * weights.astype(np.float64)[:, None]
    centres = closeness.unit(sums)
    sims = centres @ centres.T
    np.fill_diagonal(sims, -np.inf)
    alive = np.ones(n, dtype=bool)
    while n > 1:
        a, b = divmod(int(np.argmax(sims)), n)
        if not sims[a, b] >= threshold:
            break
        a, b = min(a, b), max(a, b)
        members[a].extend(members[b])
        sums[a] += sums[b]
        alive[b] = False
        sims[b, :] = sims[:, b] = -np.inf
        centres[a] = closeness.unit(sums[a])
        row = np.where(alive, centres @ centres[a], -np.inf)
        row[a] = -np.inf
        sims[a, :] = sims[:, a] = row
    return [members[i] for i in range(n) if alive[i]]


def group(
    watches: list[Watch],
    weights: list[float],
    vectors: dict[str, np.ndarray],
    *,
    era: str,
    cap: int,
    mean: np.ndarray | None = None,
    keep_rest: bool = False,
) -> list[Interest]:
    """The interests among ``watches``, at most ``cap``, heaviest first.

    ``mean`` is what every vector shares (``closeness.reference``); closeness
    is measured without it. Without one (None) the vectors cannot say which
    watches belong together, and a channel is an interest, as without
    embeddings. ``keep_rest`` adds the watches that are in no group as one
    last ``Interest`` marked ``rest``.
    """
    if not watches:
        return []
    with_vec = [i for i, w in enumerate(watches) if w.key in vectors]
    by_vector = mean is not None and len(with_vec) >= 2
    buckets: list[list[int]] = []
    centroids: list[tuple[np.ndarray, float] | None] = []
    if mean is not None and by_vector:
        matrix = np.asarray([vectors[watches[i].key] for i in with_vec])
        w = np.asarray([max(weights[i], 1e-6) for i in with_vec], dtype=np.float32)
        merged = _merge(closeness.centred(matrix, mean), w, MERGE_SIMILARITY)
        cores = [
            [with_vec[row] for row in rows]
            for rows in merged
            if len(rows) >= MIN_GROUP_WATCHES
        ]
        cores = [
            rows for rows in cores if sum(weights[i] for i in rows) >= MIN_GROUP_WEIGHT
        ]
        cores.sort(key=lambda rows: -sum(weights[i] for i in rows))
        buckets = cores[:cap]
        # Watches without a vector join the group most of their channel is in.
        channel_group: dict[str, Counter[int]] = defaultdict(Counter)
        for label, rows in enumerate(buckets):
            for i in rows:
                channel_group[watches[i].channel][label] += 1
        for i, watch in enumerate(watches):
            if watch.key in vectors:
                continue
            votes = channel_group.get(watch.channel)
            if votes:
                buckets[votes.most_common(1)[0][0]].append(i)
        for rows in buckets:
            seen = [i for i in rows if watches[i].key in vectors]
            total = sum(
                (vectors[watches[i].key] * weights[i] for i in seen),
                np.zeros(matrix.shape[1], dtype=np.float32),
            )
            norm = float(np.linalg.norm(total))
            weight = sum(weights[i] for i in seen)
            centroids.append(
                (total / norm, norm / weight) if norm > 0 and weight > 0 else None
            )
    else:
        # No embeddings, or nothing to measure them against: a channel is an
        # interest.
        by_channel: dict[str, int] = {}
        for i, watch in enumerate(watches):
            name = watch.channel or watch.title
            label = by_channel.setdefault(name, len(by_channel))
            if label == len(buckets):
                buckets.append([])
                centroids.append(None)
            buckets[label].append(i)

    def made(
        rows: list[int], centre: tuple[np.ndarray, float] | None, rest: bool
    ) -> Interest:
        rows = sorted(rows, key=lambda i: -weights[i])
        return Interest(
            era=era,
            watches=[watches[i] for i in rows],
            weights=[weights[i] for i in rows],
            centroid=centre[0] if centre else None,
            length=centre[1] if centre else 1.0,
            rest=rest,
        )

    out = [
        made(rows, centre, False)
        for rows, centre in zip(buckets, centroids, strict=True)
    ]
    out = [it for it in out if it.weight >= MIN_GROUP_WEIGHT]
    out.sort(key=lambda it: -it.weight)
    out = out[:cap]
    if keep_rest and by_vector:
        taken = {w.key for it in out for w in it.watches}
        left = [i for i, w in enumerate(watches) if w.key not in taken]
        if left:
            out.append(made(left, None, True))
    return out


def interests(
    session: Session,
    runtime: DiscoveryRuntime,
    history: list[Watch],
    now: datetime,
    window: TasteWindow = DEFAULT_WINDOW,
) -> tuple[list[Interest], list[Interest]]:
    """(recent, dormant older) interests, heaviest first; the recent watches
    in no interest come last, as one group marked ``rest``."""
    recent, older = split_history(history, now, window)
    vectors = watch_vectors(session, runtime, recent + older)
    dim = len(next(iter(vectors.values()))) if vectors else 0
    mean = closeness.reference(session, runtime, dim)
    recent_groups = group(
        recent,
        [watch_weight(w, now, RECENT_HALF_LIFE_DAYS) for w in recent],
        vectors,
        era="recent",
        cap=MAX_RECENT_INTERESTS,
        mean=mean,
        keep_rest=True,
    )
    # Older watches all count alike (they are equally "back then").
    old_groups = group(
        older,
        [w.engagement for w in older],
        vectors,
        era="throwback",
        cap=MAX_THROWBACK_INTERESTS * 2,
        mean=mean,
    )
    recent_channels = {w.channel for w in recent if w.channel}
    recent_centres = np.zeros((0, dim), dtype=np.float32)
    recent_watches = np.zeros((0, dim), dtype=np.float32)
    if mean is not None:
        centres = [g.centre for g in recent_groups if g.centre is not None]
        seen = [vectors[w.key] for w in recent if w.key in vectors]
        if centres:
            recent_centres = closeness.centred(np.asarray(centres), mean)
        if seen:
            recent_watches = closeness.centred(np.asarray(seen), mean)
    dormant: list[Interest] = []
    for g in old_groups:
        if g.centre is not None and mean is not None:
            centre = closeness.centred(g.centre, mean)
            if (
                len(recent_centres)
                and float((recent_centres @ centre).max()) >= SAME_INTEREST
            ):
                continue
            # A recent watch that would join it: still watched now and then,
            # though too little lately to be a group of its own.
            if (
                len(recent_watches)
                and float((recent_watches @ centre).max()) >= MERGE_SIMILARITY
            ):
                continue
        elif g.centroid is None and set(g.channels[:1]) & recent_channels:
            continue
        dormant.append(g)
    return recent_groups, dormant[:MAX_THROWBACK_INTERESTS]


# --- searches ------------------------------------------------------------------


class Naming(Enum):
    """What came of asking the chat model to name groups (``llm_queries``)."""

    #: It could not be asked: AI is off or paused, none is set up, or there
    #: was nothing to show it.
    UNAVAILABLE = "unavailable"
    #: It was asked and gave nothing usable: unreachable, an error or a
    #: timeout, or a reply that says nothing about any group.
    FAILED = "failed"
    #: It named a group, said one has no topic, or wrote a search for one.
    ANSWERED = "answered"


_QUERY_SYSTEM = (
    "You help a home video app find new videos on YouTube for one viewer. "
    "Reply with JSON only."
)


def _query_prompt(groups: list[Interest]) -> str:
    lines = [
        "Below are groups of videos one person watched. For each group, write 2 "
        "YouTube search queries that would find more videos on the same specific "
        "topic, preferably from other creators.",
        "Rules: 2 to 6 words each; specific to the group's topic, never generic "
        '(not "funny videos" or "tutorial"); no channel names; in the language '
        "of the titles.",
        "Also give each group a name of 1 to 3 words for the general topic "
        'its videos share, as a browse category would be called ("Home '
        'servers", "Formula 1"): the sport, league, game, field or hobby, not '
        "a person, team or single event within it unless every video is about "
        "that one. Never the name of a channel (they are in brackets after "
        "the titles), and never the kind of video "
        '("Podcasts", "Live streams", "Shorts", "Highlights", "Mixed"). Groups '
        "about the same topic get the same name. A group that has a name "
        "keeps it, unless it does not say what the group's videos are about "
        "or is narrower than them. When the videos of a group share no topic, "
        "its name is null.",
        'Return {"groups": [{"group": 1, "name": "...", "queries": ["...", '
        '"..."]}]} with one entry per group.',
        "",
    ]
    for n, g in enumerate(groups, start=1):
        known = " ".join((g.known_as or "").replace('"', " ").split())
        notes = [f'named "{known}"'] if known else []
        # The one name that will be refused (``clean_name``), so that it
        # words the topic another way instead of leaving the group nameless.
        notes += [
            f'not "{" ".join(channel.replace(chr(34), " ").split())}", its channel'
            for channel in g.own_channels
        ]
        lines.append(f"Group {n} ({'; '.join(notes)}):" if notes else f"Group {n}:")
        for w in _spread(g.watches, PROMPT_TITLES):
            title = " ".join(w.title.split())[:120]
            lines.append(f"- {title} ({w.channel})" if w.channel else f"- {title}")
        lines.append("")
    return "\n".join(lines)


def _spread(watches: list[Watch], n: int) -> list[Watch]:
    """``n`` watches from the strongest to the weakest, so a name sees the whole
    group (its strongest few may all be one person's videos)."""
    if len(watches) <= n:
        return watches
    step = (len(watches) - 1) / (n - 1)
    return [watches[round(i * step)] for i in range(n)]


def clean_query(text: str, channels: list[str]) -> str | None:
    """A usable search, or None (too short or long, or just a channel's name)."""
    q = " ".join(str(text or "").replace('"', " ").split()).strip(" -.,:;")
    if not (3 <= len(q) <= 80) or len(q.split()) > 8:
        return None
    lowered = q.lower()
    if any(name and name.lower() == lowered for name in channels):
        return None
    return q


def clean_name(text: object, channels: list[str]) -> str | None:
    """A usable category name, or None: empty, long, a channel's name, or only
    a kind of video or a year ("Mixed shorts", "Highlights 2024"), which is
    not a topic."""
    name = " ".join(str(text or "").replace('"', " ").split()).strip(" -.,:;")
    if not (2 <= len(name) <= 40) or len(name.split()) > 4:
        return None
    lowered = name.lower()
    if any(ch and ch.lower() == lowered for ch in channels):
        return None
    if _only_a_kind(name):
        return None
    return name


def _only_a_kind(name: str) -> bool:
    """Whether ``name`` says only what kind of videos they are, or a year."""
    return all(t.isdigit() or t in _KINDS for t in _tokens(name))


def llm_queries(groups: list[Interest]) -> Naming:
    """Fill each group's ``queries`` (and ``name``) from the chat model, and
    say what came of asking (``Naming``). The watches in no group (``rest``)
    are not shown to it."""
    groups = [g for g in groups if not g.rest]
    allowed, _reason = llm_features_allowed()
    if not allowed or not groups:
        return Naming.UNAVAILABLE
    llm = get_llm_provider()
    if llm is None:
        # Set up, but not reachable now.
        return Naming.FAILED
    model = resolve_llm_model(llm)
    if require_llm_chat_model(llm, model):
        # Not on the Ollama server (yet: it may be downloading).
        return Naming.FAILED
    try:
        raw = llm.chat(
            _query_prompt(groups),
            model,
            system=_QUERY_SYSTEM,
            temperature=0.4,
            timeout=90.0,
            usage_kind="discovery",
            think=False,
        )
    except Exception:
        logger.warning("could not ask the chat model for searches", exc_info=True)
        return Naming.FAILED
    data = ai_tasks._parse_json_object(raw)
    items = data.get("groups")
    if not isinstance(items, list):
        return Naming.FAILED
    answered = False
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            n = int(item.get("group", 0))
        except TypeError, ValueError:
            continue
        if not 1 <= n <= len(groups):
            continue
        queries = item.get("queries")
        if not isinstance(queries, list):
            continue
        g = groups[n - 1]
        named = clean_name(item.get("name"), g.own_channels)
        if named:
            g.name = named
            answered = True
        elif "name" in item and _only_a_kind(str(item["name"] or "")):
            # null, or a kind of video where it had no topic to name.
            g.no_topic = True
            answered = True
        for q in queries[:6]:
            if len(g.queries) >= 3:
                break
            cleaned = clean_query(str(q), g.channels)
            if cleaned and cleaned.lower() not in {x.lower() for x in g.queries}:
                g.queries.append(cleaned)
                answered = True
    return Naming.ANSWERED if answered else Naming.FAILED


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text or "")]


def _joined(parts: list[Interest]) -> Interest:
    """``parts`` (heaviest first) as one interest: all their watches, and the
    mean of all their vectors as its centre."""
    first = parts[0]
    rows = sorted(
        (
            (weight, n, watch)
            for n, g in enumerate(parts)
            for watch, weight in zip(g.watches, g.weights, strict=True)
        ),
        key=lambda row: (-row[0], row[1]),
    )
    total = sum(g.weight for g in parts) or 1.0
    centre = sum(
        (g.centre * (g.weight / total) for g in parts if g.centre is not None),
        np.zeros_like(first.centroid),
    )
    length = float(np.linalg.norm(centre))
    queries: list[str] = []
    for n in range(max(len(g.queries) for g in parts)):
        for g in parts:
            if n < len(g.queries) and g.queries[n].lower() not in {
                q.lower() for q in queries
            }:
                queries.append(g.queries[n])
    return Interest(
        era=first.era,
        watches=[row[2] for row in rows],
        weights=[row[0] for row in rows],
        centroid=closeness.unit(centre) if length > 0 else first.centroid,
        length=length if length > 0 else first.length,
        queries=queries[:3],
        name=next((g.name for g in parts if g.name), None),
        row=next((g.row for g in parts if g.row is not None), None),
        known_as=next((g.known_as for g in parts if g.known_as), None),
    )


def merge_same(groups: list[Interest]) -> list[Interest]:
    """``groups`` with those that are one interest made one, heaviest first.

    Two groups are one interest that the vectors kept apart (the same subject
    on two channels, whose titles have little else in common) when they have
    the same name, which the chat model is asked to give them, or when they
    are the same stored category (``row``) and the chat model has not just
    named them apart: when it did not answer, the two halves of a category it
    once made one stay one. Groups without a centre, those the chat model
    found no topic in, and the rest stay as they are (the rest last).
    """
    able = [
        g for g in groups if not g.rest and not g.no_topic and g.centroid is not None
    ]
    leader = list(range(len(able)))

    def find(i: int) -> int:
        while leader[i] != i:
            i = leader[i]
        return i

    by_name: dict[str, int] = {}
    by_row: dict[int, int] = {}
    for i, g in enumerate(able):
        if g.name:
            leader[find(i)] = find(by_name.setdefault(g.name.casefold(), i))
    for i, g in enumerate(able):
        if g.row is None:
            continue
        other = able[by_row.setdefault(g.row, i)]
        apart = g.name and other.name and g.name.casefold() != other.name.casefold()
        if not apart:
            leader[find(i)] = find(by_row[g.row])
    parts_of: dict[int, list[Interest]] = defaultdict(list)
    for i, g in enumerate(able):
        parts_of[find(i)].append(g)
    out = [g for g in groups if g not in able and not g.rest]
    for parts in parts_of.values():
        parts.sort(key=lambda g: -g.weight)
        out.append(parts[0] if len(parts) == 1 else _joined(parts))
    out.sort(key=lambda g: -g.weight)
    return out + [g for g in groups if g.rest]


def _subject(g: Interest, tag: str) -> bool:
    """Whether watches of two or more channels mention ``tag``: a word of a
    channel's name that other creators use too ("UFC", "MMA") is the subject."""
    words = _tokens(tag)
    channels = {
        w.channel
        for w, vocab in zip(g.watches, g.vocab, strict=True)
        if w.channel and _mentions(vocab, words)
    }
    return len(channels) >= 2


def keyword_queries(
    session: Session, groups: list[Interest], history: list[Watch]
) -> None:
    """Searches for the groups the chat model wrote none for (all of them,
    without one): each group's distinctive title words, and its tags."""
    df: Counter[str] = Counter()
    for w in history:
        df.update(set(_words(_said(w.title))))
    total = max(1, len(history))
    library_ids = [w.video_id for g in groups for w in g.watches if w.video_id]
    # Each video's tags by lower case: once each, so the uploader's "UFC" and
    # tag enrichment's "ufc" count as one tag.
    tags_of: dict[int, dict[str, None]] = defaultdict(dict)
    if library_ids:
        for vid, tag in session.exec(
            select(VideoTag.video_id, VideoTag.tag).where(
                col(VideoTag.video_id).in_(library_ids)
            )
        ).all():
            spelled = " ".join(tag.split())
            if spelled:
                tags_of[vid].setdefault(spelled.lower())

    def tags(w: Watch) -> dict[str, None]:
        return tags_of.get(w.video_id, {}) if w.video_id is not None else {}

    for g in groups:
        if g.rest or g.queries:
            continue
        g.vocab = [
            frozenset(_tokens(_said(w.title))).union(*(_tokens(t) for t in tags(w)))
            for w in g.watches
        ]
        # No channel's name in a search: it is for finding other creators.
        banned = {part for name in g.channels for part in _words(name)}
        scores: dict[str, float] = defaultdict(float)
        for w, weight in zip(g.watches, g.weights, strict=True):
            # In title order, so equally distinctive words rank the same way
            # every time (a set's order changes between runs).
            for word in dict.fromkeys(_words(_said(w.title))):
                if word in _STOPWORDS or word in banned:
                    continue
                scores[word] += weight * math.log(1 + total / df[word])
        top = _top(scores, 3)
        tag_weight: dict[str, float] = defaultdict(float)
        for w, weight in zip(g.watches, g.weights, strict=True):
            for key in tags(w):
                tag_weight[key] += weight
        # A tag in a channel's name is that channel, unless it is the subject.
        for key in [k for k in tag_weight if set(_words(k)) & banned]:
            if not _subject(g, key):
                del tag_weight[key]
        heaviest = _top(tag_weight, 2)
        if len(top) >= 2:
            g.queries.append(" ".join(top))
        if len(heaviest) == 2:
            q = clean_query(" ".join(heaviest), g.channels)
            if q and q.lower() not in {x.lower() for x in g.queries}:
                g.queries.append(q)
