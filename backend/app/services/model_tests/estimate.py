"""What a model test will cost before it runs: the tokens each job sends and
gets back, counted from what the test set holds, priced from the provider's
catalog when it publishes one.

The token numbers are measured on the evals' own recordings (``backend/evals/
cassettes``), and ``tests/test_model_tests_estimate.py`` checks them against
the recordings, so a prompt that grows shows up there. The app never imports
the eval engine: the numbers live here.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from ..ai import provider
from ..ai import text as ai_text

if TYPE_CHECKING:
    from ...context import AppContext
    from ..ai.provider import Connection

logger = logging.getLogger(__name__)

CHARS_PER_TOKEN = 4
#: The high end of a range: a model may read a little more than counted, and
#: one that reasons writes more than it shows.
HIGH_SENT = 1.2
HIGH_RECEIVED = 3.0
#: How long a provider's prices are kept before they are read again.
PRICE_TTL_SEC = 600.0
#: How long a failed read stands before the prices are read again: a slow
#: provider would otherwise hold each setting's estimate for its timeout.
PRICE_RETRY_SEC = 60.0

FREE = "free: runs on your server"
NO_PRICE = "no price from this provider for this model"
NOT_PUBLISHED = "this provider does not publish prices"
UNREADABLE = "the provider's prices could not be read just now"
UNKNOWN_MODEL = "not a model this provider lists"

#: Tokens one request sends besides the captions it reads (the instructions,
#: the video's title and description; for Ask, the passages it found).
PROMPT_TOKENS: Mapping[str, int] = MappingProxyType(
    {
        "summary": 470,
        "tags": 410,
        "chapters": 600,
        "ask_route": 390,
        "ask_answer": 3000,
        "judge": 2760,
        # Grading an answer about Horde: the question, its key and the answer.
        "judge_horde": 770,
        "writer": 560,
    }
)
#: Tokens one reply usually holds (a summary at the default, short length).
REPLY_TOKENS: Mapping[str, int] = MappingProxyType(
    {
        "summary": 148,
        "tags": 46,
        "chapters": 149,
        "ask_route": 94,
        "ask_answer": 175,
        "judge": 339,
        "judge_horde": 41,
        # Not recorded yet: the JSON the writer asks for runs about 500 to 900.
        "writer": 700,
    }
)
#: The jobs on the built-in set, whole: (sent, received). Duplicates and
#: Recommended's searches are recorded; questions about Horde and categories
#: are not (the docs are sent with each question), so theirs come from the
#: usage the comparison in ``docs/development/ai-evals.md`` recorded: about
#: 9,300 tokens sent and 300 back for each of the 20 questions about Horde
#: and the asker's own things, and one categories request.
BUILTIN_TOKENS: Mapping[str, tuple[int, int]] = MappingProxyType(
    {
        "duplicates": (2_500, 540),
        "discovery": (800, 340),
        "help": (186_000, 6_000),
        "categories": (6_900, 700),
    }
)
#: The built-in questions about Horde and the asker's own things, which the
#: judge grades too (a test keeps this equal to the engine's).
HORDE_QUESTIONS = 20
#: Captions a tags request reads (``ai_text.subtitle_excerpt``).
TAG_CAPTION_CHARS = 1_500
#: What a video's embedding documents hold besides its captions.
EMBED_VIDEO_TOKENS = 300
EMBED_QUERY_TOKENS = 10
#: Captions the test writer reads from one video (the engine's
#: ``CAPTION_CAP_CHARS``; a test keeps the two equal).
WRITER_CAPTION_CHARS = 24_000
#: What the writer is asked for (the engine's ``CHAPTER_MIN_SEC`` and
#: ``QUESTIONS``, and its two kinds of search; a test keeps them equal).
CHAPTER_MIN_SEC = 480
QUESTIONS_PER_VIDEO = 2
SEARCHES_PER_VIDEO = 2

Role = Literal["tested", "judge", "writer"]


@dataclass(frozen=True)
class Price:
    prompt_per_million: float
    completion_per_million: float


#: Prices by model id; ``None``: listed without a price.
PriceBook = dict[str, Price | None]


@dataclass(frozen=True)
class Pricing:
    """A provider's prices: ``book`` None when it has none (``reason`` says
    why), ``free`` for a server that runs the models itself.
    ``lists_every_model``: the book is the provider's whole catalog, so a
    model it lacks does not exist there."""

    book: PriceBook | None
    free: bool
    reason: str | None
    lists_every_model: bool = False


@dataclass(frozen=True)
class Counts:
    """What a test set holds (``about.json``)."""

    videos: int
    summary: int
    tags: int
    chapters: int
    search: int
    ask: int
    caption_chars: int

    @classmethod
    def of(cls, about: Mapping[str, Any]) -> Counts:
        counts = about.get("counts") or {}
        return cls(
            videos=len(about.get("videos") or ()),
            caption_chars=int(about.get("caption_chars") or 0),
            **{
                name: int(counts.get(name) or 0)
                for name in ("summary", "tags", "chapters", "search", "ask")
            },
        )

    @classmethod
    def planned(cls, sample: Sequence[Mapping[str, Any]]) -> Counts:
        """What a test set written from ``sample`` holds if every key the
        writer is asked for passes its check: the most it can hold."""
        videos = len(sample)
        return cls(
            videos=videos,
            summary=videos,
            tags=videos,
            chapters=sum(
                1
                for video in sample
                if float(video.get("duration_sec") or 0.0) >= CHAPTER_MIN_SEC
            ),
            search=SEARCHES_PER_VIDEO * videos,
            # Each question is asked from its video's page and over its
            # channel, when it has one.
            ask=QUESTIONS_PER_VIDEO
            * sum(
                2 if str(video.get("channel") or "").strip() else 1 for video in sample
            ),
            caption_chars=sum(
                min(len(video["captions"]), WRITER_CAPTION_CHARS) for video in sample
            ),
        )


@dataclass(frozen=True)
class EstimateLine:
    model: str
    role: Role
    low_usd: float | None
    high_usd: float | None
    reason: str | None


@dataclass(frozen=True)
class RunEstimate:
    low_usd: float
    high_usd: float
    lines: list[EstimateLine]


@dataclass(frozen=True)
class _Tokens:
    sent: float = 0.0
    received: float = 0.0

    def __add__(self, other: _Tokens) -> _Tokens:
        return _Tokens(self.sent + other.sent, self.received + other.received)

    def times(self, n: float) -> _Tokens:
        return _Tokens(self.sent * n, self.received * n)


def _request(job: str, caption_chars: float = 0.0, reply_scale: float = 1.0) -> _Tokens:
    return _Tokens(
        PROMPT_TOKENS[job] + caption_chars / CHARS_PER_TOKEN,
        REPLY_TOKENS[job] * reply_scale,
    )


def _builtin(job: str) -> _Tokens:
    sent, received = BUILTIN_TOKENS[job]
    return _Tokens(sent, received)


def _tested(
    setting: str, counts: Counts, summary_length: str | None, embeddings: bool
) -> _Tokens:
    """What testing one model for ``setting`` sends and gets back. Without
    ``embeddings`` (no embedding model), Ask and categories are skipped."""
    each = counts.caption_chars / max(1, counts.videos)
    if setting == "embedding":
        return _Tokens(
            counts.caption_chars / CHARS_PER_TOKEN
            + counts.videos * EMBED_VIDEO_TOKENS
            + counts.search * EMBED_QUERY_TOKENS
        )
    if setting == "background":
        longer = ai_text.summary_max_chars(summary_length) / ai_text.summary_max_chars(
            "short"
        )
        read = min(each, ai_text.summary_caption_chars(summary_length))
        return (
            _request("summary", read, longer).times(counts.summary)
            + _request("tags", min(each, TAG_CAPTION_CHARS)).times(counts.tags)
            + _request("chapters", each).times(counts.chapters)
            + _builtin("duplicates")
            + _builtin("discovery")
        )
    if setting == "assistant":
        if not embeddings:
            return _builtin("help")
        # Ask also embeds the test set with the embedding model: cents at most.
        return (
            (_request("ask_route") + _request("ask_answer")).times(counts.ask)
            + _builtin("help")
            + _builtin("categories")
        )
    raise ValueError(f"unknown setting {setting!r}")


def _line(model: str, role: Role, tokens: _Tokens, pricing: Pricing) -> EstimateLine:
    if pricing.free:
        return EstimateLine(model, role, 0.0, 0.0, FREE)
    if pricing.book is None:
        return EstimateLine(model, role, None, None, pricing.reason or NOT_PUBLISHED)
    # OpenRouter's variants (":nitro", ":floor") route the listed model.
    listed = next(
        (name for name in (model, model.split(":")[0]) if name in pricing.book), None
    )
    if listed is None and pricing.lists_every_model:
        return EstimateLine(model, role, None, None, UNKNOWN_MODEL)
    price = pricing.book.get(listed) if listed is not None else None
    if price is None:
        return EstimateLine(model, role, None, None, NO_PRICE)

    def usd(sent: float, received: float) -> float:
        return round(
            (sent * price.prompt_per_million + received * price.completion_per_million)
            / 1_000_000,
            6,
        )

    return EstimateLine(
        model,
        role,
        usd(tokens.sent, tokens.received),
        usd(tokens.sent * HIGH_SENT, tokens.received * HIGH_RECEIVED),
        None,
    )


def _estimate(lines: list[EstimateLine]) -> RunEstimate:
    return RunEstimate(
        low_usd=round(sum(line.low_usd or 0.0 for line in lines), 6),
        high_usd=round(sum(line.high_usd or 0.0 for line in lines), 6),
        lines=lines,
    )


def unknown_models(result: RunEstimate) -> list[str]:
    """The models of ``result`` that its provider does not list."""
    return [line.model for line in result.lines if line.reason == UNKNOWN_MODEL]


def estimate_run(
    setting: str,
    models: Sequence[str],
    counts: Counts,
    pricing: Pricing,
    *,
    judge: str | None,
    summary_length: str | None = None,
    embeddings: bool = True,
) -> RunEstimate:
    """A line per tested model and, for the Assistant, one for the judge (it
    grades every tested model's answers: Ask's, and those about Horde). The
    totals add the priced lines. ``embeddings``: whether an embedding model
    is set; without one Ask is skipped."""
    tokens = _tested(setting, counts, summary_length, embeddings)
    lines = [_line(model, "tested", tokens, pricing) for model in models]
    if setting == "assistant" and judge:
        grading = _request("judge_horde").times(HORDE_QUESTIONS * len(models))
        if embeddings:
            grading += _request("judge").times(counts.ask * len(models))
        lines.append(_line(judge, "judge", grading, pricing))
    return _estimate(lines)


def estimate_write(
    writer: str, sample_chars: int, videos: int, pricing: Pricing
) -> RunEstimate:
    """Writing a test set: one request per video in the sample, its captions
    (``sample_chars``, as the writer cuts them) and the instructions."""
    tokens = _Tokens(
        videos * PROMPT_TOKENS["writer"] + sample_chars / CHARS_PER_TOKEN,
        videos * REPLY_TOKENS["writer"],
    )
    return _estimate([_line(writer, "writer", tokens, pricing)])


def _price(row: Mapping[str, Any]) -> Price | None:
    prompt = row.get("prompt_per_million")
    if prompt is None:
        return None
    return Price(float(prompt), float(row.get("completion_per_million") or 0.0))


def routed_price(endpoints: Sequence[Mapping[str, Any]]) -> Price | None:
    """What OpenRouter is expected to charge for a model, per million tokens.
    Its catalog lists the cheapest provider, but it sends each request to one
    of the providers that are up, the cheaper ones more often (in proportion
    to 1/price²): a live test was billed 3 times the listed price. None
    without a priced provider."""
    routes: list[tuple[float, float]] = []
    for row in endpoints:
        if int(row.get("status") or 0) < 0:
            continue
        pricing = row.get("pricing")
        if not isinstance(pricing, Mapping):
            continue
        try:
            prompt = float(pricing.get("prompt") or 0) * 1_000_000
            completion = float(pricing.get("completion") or 0) * 1_000_000
        except TypeError, ValueError:
            continue
        if prompt > 0:
            routes.append((prompt, completion))
    if not routes:
        return None
    weights = [1 / prompt**2 for prompt, _ in routes]
    total = sum(weights)
    return Price(
        round(sum(w * p for w, (p, _) in zip(weights, routes, strict=True)) / total, 6),
        round(sum(w * c for w, (_, c) in zip(weights, routes, strict=True)) / total, 6),
    )


def _route(ctx: AppContext, conn: Connection, model: str) -> Price | None:
    """``model``'s routed price, kept like the catalog's; None when it cannot
    be read (the catalog price stands then)."""
    runtime = ctx.model_tests
    with runtime.lock:
        cached = runtime.routes.get(model)
    if cached is not None:
        read_at, kept = cached
        if time.monotonic() - read_at < (
            PRICE_RETRY_SEC if kept is None else PRICE_TTL_SEC
        ):
            return kept
    try:
        rows = provider.OpenAICompatProvider(conn, timeout=10.0).model_endpoints(model)
        price = routed_price(rows)
    except Exception:
        logger.warning("Could not read %s's providers", model, exc_info=True)
        price = None
    with runtime.lock:
        runtime.routes[model] = (time.monotonic(), price)
    return price


def prices_for(
    ctx: AppContext, *, embedding: bool, models: Sequence[str] = ()
) -> Pricing:
    """The prices of the chat (or embedding) endpoint's models: OpenRouter's
    catalog, kept ``PRICE_TTL_SEC``, with each of ``models`` (chat only) at
    the price its routing is expected to charge; free on Ollama; none
    elsewhere."""
    conn = provider.embed_endpoint() if embedding else provider.chat_connection()
    if conn is None:
        return Pricing(None, False, NOT_PUBLISHED)
    kind = provider.connection_kind(conn)
    if kind == "ollama":
        return Pricing({}, True, None)
    if kind != "openrouter":
        return Pricing(None, False, NOT_PUBLISHED)
    key = f"{'embed' if embedding else 'chat'} {conn.base_url}"
    runtime = ctx.model_tests
    with runtime.lock:
        cached = runtime.prices.get(key)
    # The chat catalog lists every model; the embedding one can be a guess
    # from the ids (``list_embedding_models``).
    whole = not embedding
    if cached is not None:
        read_at, kept = cached
        age = time.monotonic() - read_at
        if kept is None and age < PRICE_RETRY_SEC:
            return Pricing(None, False, UNREADABLE)
        if kept is not None and age < PRICE_TTL_SEC:
            return _routed(ctx, conn, kept, () if embedding else models, whole=whole)
    api = provider.OpenAICompatProvider(conn, timeout=10.0)
    try:
        rows = api.list_embedding_models() if embedding else api.list_models()
    except Exception:
        logger.warning("Could not read the provider's prices", exc_info=True)
        with runtime.lock:
            runtime.prices[key] = (time.monotonic(), None)
        return Pricing(None, False, UNREADABLE)
    book: PriceBook = {str(row["id"]): _price(row) for row in rows}
    with runtime.lock:
        runtime.prices[key] = (time.monotonic(), book)
    return _routed(ctx, conn, book, () if embedding else models, whole=whole)


def _routed(
    ctx: AppContext,
    conn: Connection,
    book: PriceBook,
    models: Sequence[str],
    *,
    whole: bool,
) -> Pricing:
    """``book`` with each priced model of ``models`` at its routed price. A
    variant (``:nitro``, ``:floor``) picks its own provider and keeps its
    listed price."""
    routed = dict(book)
    for model in models:
        listed = routed.get(model)
        if ":" not in model and listed is not None:
            routed[model] = _route(ctx, conn, model) or listed
    return Pricing(routed, False, None, lists_every_model=whole)
