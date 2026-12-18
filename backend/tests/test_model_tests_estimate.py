"""The cost estimate of a model test: what each job sends and gets back, priced
from the provider's catalog, and the token numbers checked against the evals'
own recordings."""

from __future__ import annotations

import json
import statistics
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.services import app_settings
from app.services.model_tests import estimate
from app.services.model_tests.estimate import Counts, Price, Pricing
from evals import dataset
from evals.library import writer
from evals.library.spec import SampleVideo

CASSETTES = Path(__file__).resolve().parents[1] / "evals" / "cassettes"

COUNTS = Counts(
    videos=30,
    summary=28,
    tags=30,
    chapters=12,
    search=45,
    ask=40,
    caption_chars=30 * 12_000,
)
PRICED = Pricing(
    book={
        "a": Price(0.1, 0.4),
        "b": Price(0.1, 0.4),
        "judge": Price(0.1, 0.5),
        "embed": Price(0.02, 0.0),
    },
    free=False,
    reason=None,
)


def _line(result: estimate.RunEstimate, model: str) -> estimate.EstimateLine:
    (line,) = [line for line in result.lines if line.model == model]
    return line


def test_two_models_cost_twice_one() -> None:
    one = estimate.estimate_run("background", ["a"], COUNTS, PRICED, judge=None)
    two = estimate.estimate_run("background", ["a", "b"], COUNTS, PRICED, judge=None)
    assert one.low_usd > 0
    assert two.low_usd == pytest.approx(2 * one.low_usd)
    assert two.high_usd == pytest.approx(2 * one.high_usd)
    assert [line.role for line in two.lines] == ["tested", "tested"]


def test_judge_is_counted_once_for_assistant_runs() -> None:
    one = estimate.estimate_run("assistant", ["a"], COUNTS, PRICED, judge="judge")
    two = estimate.estimate_run("assistant", ["a", "b"], COUNTS, PRICED, judge="judge")
    judges = [line for line in two.lines if line.role == "judge"]
    assert len(judges) == 1 and judges[0].model == "judge"
    # It grades every tested model's answers.
    assert judges[0].low_usd == pytest.approx(2 * (_line(one, "judge").low_usd or 0))
    assert two.low_usd == pytest.approx(sum(line.low_usd or 0 for line in two.lines))


def test_without_embeddings_the_assistant_costs_its_horde_questions_only() -> None:
    # Ask and categories are skipped without an embedding model: the judge
    # grades the answers about Horde alone.
    full = estimate.estimate_run("assistant", ["a"], COUNTS, PRICED, judge="judge")
    bare = estimate.estimate_run(
        "assistant", ["a"], COUNTS, PRICED, judge="judge", embeddings=False
    )
    assert [line.role for line in bare.lines] == ["tested", "judge"]
    assert 0 < (_line(bare, "a").low_usd or 0) < (_line(full, "a").low_usd or 0)
    graded = _line(bare, "judge").low_usd or 0
    assert 0 < graded < (_line(full, "judge").low_usd or 0)


def test_the_judge_grades_every_answer_about_horde() -> None:
    # A test set with no Ask questions still has the built-in ones about Horde.
    none_asked = replace(COUNTS, ask=0)
    one = estimate.estimate_run("assistant", ["a"], none_asked, PRICED, judge="judge")
    two = estimate.estimate_run(
        "assistant", ["a", "b"], none_asked, PRICED, judge="judge"
    )
    each = estimate.HORDE_QUESTIONS * (
        estimate.PROMPT_TOKENS["judge_horde"] * 0.1
        + estimate.REPLY_TOKENS["judge_horde"] * 0.5
    )
    assert _line(one, "judge").low_usd == pytest.approx(each / 1_000_000)
    assert _line(two, "judge").low_usd == pytest.approx(2 * each / 1_000_000)


def test_the_horde_questions_are_the_built_in_sets() -> None:
    golden = dataset.load()
    built_in = len(golden.help_questions) + len(golden.data_questions)
    assert built_in == estimate.HORDE_QUESTIONS


def test_a_judge_is_only_for_assistant_runs() -> None:
    run = estimate.estimate_run("background", ["a"], COUNTS, PRICED, judge="judge")
    assert [line.role for line in run.lines] == ["tested"]


def test_unknown_price_is_left_out_with_a_reason() -> None:
    run = estimate.estimate_run("background", ["a", "x"], COUNTS, PRICED, judge=None)
    missing = _line(run, "x")
    assert missing.low_usd is None and missing.high_usd is None
    assert missing.reason == "no price from this provider for this model"
    assert run.low_usd == pytest.approx(_line(run, "a").low_usd or 0)
    unpriced = Pricing(book={"a": None}, free=False, reason=None)
    run = estimate.estimate_run("background", ["a"], COUNTS, unpriced, judge=None)
    assert _line(run, "a").reason == "no price from this provider for this model"
    assert run.low_usd == 0


def test_a_model_the_catalog_does_not_list_is_named() -> None:
    listed = Pricing(
        book={"a": Price(0.1, 0.4), "b": None},
        free=False,
        reason=None,
        lists_every_model=True,
    )
    run = estimate.estimate_run(
        "background", ["a", "b", "x", "a:nitro"], COUNTS, listed, judge=None
    )
    assert _line(run, "x").reason == estimate.UNKNOWN_MODEL
    assert _line(run, "x").low_usd is None
    assert _line(run, "b").reason == estimate.NO_PRICE
    # OpenRouter's variants (":nitro", ":floor") are the listed model.
    assert _line(run, "a:nitro").low_usd == _line(run, "a").low_usd
    assert estimate.unknown_models(run) == ["x"]


def test_a_provider_without_prices_says_why() -> None:
    none = Pricing(
        book=None, free=False, reason="this provider does not publish prices"
    )
    run = estimate.estimate_run("assistant", ["a"], COUNTS, none, judge="judge")
    assert all(line.low_usd is None for line in run.lines)
    assert {line.reason for line in run.lines} == {
        "this provider does not publish prices"
    }
    assert run.low_usd == run.high_usd == 0


def test_ollama_is_free() -> None:
    free = Pricing(book={}, free=True, reason=None)
    run = estimate.estimate_run("assistant", ["a", "b"], COUNTS, free, judge="j")
    assert run.low_usd == run.high_usd == 0
    for line in run.lines:
        assert line.low_usd == line.high_usd == 0
        assert line.reason == "free: runs on your server"


@pytest.mark.parametrize("setting", ["embedding", "background", "assistant"])
def test_high_is_at_least_low(setting: str) -> None:
    model = "embed" if setting == "embedding" else "a"
    run = estimate.estimate_run(setting, [model], COUNTS, PRICED, judge="judge")
    assert 0 < run.low_usd <= run.high_usd
    for line in run.lines:
        assert line.low_usd is not None and line.high_usd is not None
        assert 0 < line.low_usd <= line.high_usd


def test_longer_summaries_read_more_captions() -> None:
    short = estimate.estimate_run(
        "background", ["a"], COUNTS, PRICED, judge=None, summary_length="short"
    )
    long = estimate.estimate_run(
        "background", ["a"], COUNTS, PRICED, judge=None, summary_length="long"
    )
    assert long.low_usd > short.low_usd


def test_writing_costs_by_the_captions_read() -> None:
    small = estimate.estimate_write("a", 10 * 5_000, 10, PRICED)
    large = estimate.estimate_write("a", 30 * 20_000, 30, PRICED)
    assert [line.role for line in small.lines] == ["writer"]
    assert 0 < small.low_usd < large.low_usd <= large.high_usd
    free = estimate.estimate_write("a", 50_000, 10, Pricing({}, True, None))
    assert free.low_usd == 0 and free.lines[0].reason == "free: runs on your server"


def test_a_sample_is_counted_as_if_every_key_passed() -> None:
    sample = [
        {"channel": "Bakes", "captions": "x" * 1_000, "duration_sec": 600.0},
        {"channel": "", "captions": "y" * 500, "duration_sec": 100.0},
        {"channel": "Bakes", "captions": "z" * 30_000, "duration_sec": 900.0},
    ]
    assert Counts.planned(sample) == Counts(
        videos=3,
        summary=3,
        tags=3,
        chapters=2,
        search=6,
        # Each question is asked from its video's page and over its channel,
        # when it has one.
        ask=2 * 2 + 2 + 2 * 2,
        # The writer reads at most 24,000 characters of a video.
        caption_chars=1_000 + 500 + 24_000,
    )


def test_the_planned_counts_are_what_a_full_set_holds() -> None:
    def sample_video(n: int, channel: str, words: int) -> SampleVideo:
        return SampleVideo(
            id=f"v{n}",
            title=f"Video {n}",
            channel=channel,
            description="",
            tags=(),
            captions=" ".join(["word"] * words),
            duration_sec=600.0 * n,
            published="2026-01-01",
        )

    videos = [sample_video(1, "Bakes", 200), sample_video(2, "", 30_000)]
    full = writer.VideoKeys(
        facts=[["a"]],
        subjects=[["b"]],
        parts=[("c", ["d"])],
        searches=[("e", "paraphrase"), ("f", "caption")],
        questions=[writer.WrittenQuestion("q?", "r", [("s", ["t"])])] * 2,
    )
    kept = [(replace(v, captions=writer.capped(v.captions)), full) for v in videos]
    tables = writer.tables_for(kept)
    planned = Counts.planned(
        [
            {
                "channel": v.channel,
                "captions": v.captions,
                "duration_sec": v.duration_sec,
            }
            for v in videos
        ]
    )
    assert planned.ask == len(tables["ask/questions.toml"]["question"])
    assert planned.caption_chars >= sum(len(v.captions) for v, _ in kept)
    assert planned.caption_chars - sum(len(v.captions) for v, _ in kept) < 10


def test_the_planned_counts_follow_the_writer() -> None:
    assert estimate.CHAPTER_MIN_SEC == writer.CHAPTER_MIN_SEC
    assert estimate.QUESTIONS_PER_VIDEO == writer.QUESTIONS
    assert estimate.WRITER_CAPTION_CHARS == writer.CAPTION_CAP_CHARS
    # One search of each kind the writer is asked for.
    kinds = writer.WRITER_SYSTEM.split('"searches": {')[1].split("}")[0].split(",")
    assert len(kinds) == estimate.SEARCHES_PER_VIDEO


# -- the token numbers against the recordings -----------------------------------


def _usage(path: Path) -> list[dict[str, Any]]:
    return [
        entry
        for entry in json.loads(path.read_text()).values()
        if isinstance(entry, dict) and entry.get("usage")
    ]


def _tested(kind: str) -> list[dict[str, Any]]:
    """The tested model's calls in the committed recording of ``kind``."""
    (path,) = [
        p
        for p in CASSETTES.glob(f"{kind}/*/*.chat.json")
        if p.parent.name == p.name.removesuffix(".chat.json")
    ]
    return _usage(path)


def _horde_gradings() -> list[dict[str, Any]]:
    """The judge's gradings of the marked answers about Horde: the only ones
    that give a reason."""
    path = CASSETTES / "judge" / "openai-gpt-6-luna" / "openai-gpt-6-luna.chat.json"
    graded = [e for e in _usage(path) if '\\"why\\"' in json.dumps(e["body"])]
    assert len(graded) == len(dataset.load().horde_judge_cases)
    return graded


def _within(measured: float, constant: float) -> bool:
    return abs(constant - measured) <= 0.3 * measured


def test_reply_lengths_match_the_recordings() -> None:
    ask = _tested("ask")
    replies = {
        "summary": _tested("summary"),
        "tags": _tested("tags"),
        "chapters": _tested("chapters"),
        # Answers stream (they have a first word); the routing calls do not.
        "ask_route": [e for e in ask if "first_seconds" not in e],
        "ask_answer": [e for e in ask if "first_seconds" in e],
        "judge": _usage(next(CASSETTES.glob("ask/*/openai-gpt-6-luna.chat.json"))),
        "judge_horde": _horde_gradings(),
    }
    for job, calls in replies.items():
        median = statistics.median(e["usage"]["completion_tokens"] for e in calls)
        assert _within(median, estimate.REPLY_TOKENS[job]), (job, median)


def test_prompt_overheads_match_the_recordings() -> None:
    golden = dataset.load()
    by_id = {v.id: v for v in golden.videos}
    read = {
        "summary": [len(v.captions) for v in golden.videos if v.summary],
        "tags": [min(len(by_id[k.video].captions), 1500) for k in golden.tags],
        "chapters": [len(k.captions) for k in golden.chapters],
    }
    for job, chars in read.items():
        prompts = statistics.mean(e["usage"]["prompt_tokens"] for e in _tested(job))
        overhead = prompts - statistics.mean(chars) / estimate.CHARS_PER_TOKEN
        assert _within(overhead, estimate.PROMPT_TOKENS[job]), (job, overhead)
    ask = _tested("ask")
    for job, calls in {
        "ask_route": [e for e in ask if "first_seconds" not in e],
        "ask_answer": [e for e in ask if "first_seconds" in e],
        # Marked answers. 937 gradings of real answers on 7 December sent a
        # median of 754 tokens, so these stand in for them.
        "judge_horde": _horde_gradings(),
    }.items():
        median = statistics.median(e["usage"]["prompt_tokens"] for e in calls)
        assert _within(median, estimate.PROMPT_TOKENS[job]), (job, median)


def test_builtin_totals_match_the_recordings() -> None:
    for job in ("duplicates", "discovery"):
        calls = _tested(job)
        sent = sum(e["usage"]["prompt_tokens"] for e in calls)
        got = sum(e["usage"]["completion_tokens"] for e in calls)
        assert _within(sent, estimate.BUILTIN_TOKENS[job][0]), job
        assert _within(got, estimate.BUILTIN_TOKENS[job][1]), job


def test_writer_prompt_tokens_match_the_writer() -> None:
    video = SampleVideo(
        id="v1",
        title="A title of usual length here",
        channel="A Channel",
        description="A description of a few lines. " * 10,
        tags=("one", "two", "three"),
        captions="",
        duration_sec=900.0,
        published="2025-01-01",
    )
    fixed = (len(writer.WRITER_SYSTEM) + len(writer.writer_prompt(video))) / (
        estimate.CHARS_PER_TOKEN
    )
    assert _within(fixed, estimate.PROMPT_TOKENS["writer"])


# -- prices from the provider -----------------------------------------------------


def _catalog(calls: list[str]) -> Any:
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if not request.url.path.endswith("/models"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "z-ai/glm-5.3-flash",
                        "name": "GLM",
                        "architecture": {"output_modalities": ["text"]},
                        "pricing": {"prompt": "0.00000022", "completion": "0.00000075"},
                    },
                    {
                        "id": "no/price",
                        "name": "No price",
                        "architecture": {"output_modalities": ["text"]},
                    },
                ]
            },
        )

    return handle


def test_prices_come_from_the_catalog_and_are_kept_a_while(
    tmp_dirs: dict[str, Any], init_db: Any, serve_ai: Any
) -> None:
    app_settings.save(
        {"ai": {"base_url": "https://openrouter.ai/api/v1", "api_key": "sk-x"}}
    )
    calls: list[str] = []
    serve_ai(_catalog(calls))
    pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert pricing.free is False and pricing.reason is None
    assert pricing.book is not None
    assert pricing.book["z-ai/glm-5.3-flash"] == Price(0.22, 0.75)
    assert pricing.book["no/price"] is None
    again = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert again.book == pricing.book
    assert calls.count("/api/v1/models") == 1


def test_a_provider_that_publishes_no_prices_is_named(
    tmp_dirs: dict[str, Any], init_db: Any, serve_ai: Any
) -> None:
    app_settings.save({"ai": {"base_url": "http://llm.lan:8000/v1"}})
    serve_ai(_catalog([]))
    pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert pricing.book is None
    assert pricing.reason == "this provider does not publish prices"


def test_an_unreachable_catalog_is_a_reason_not_an_error(
    tmp_dirs: dict[str, Any], init_db: Any
) -> None:
    app_settings.save({"ai": {"base_url": "https://openrouter.ai/api/v1"}})
    pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert pricing.book is None
    assert pricing.reason == "the provider's prices could not be read just now"


def test_a_failed_catalog_read_is_not_retried_at_once(
    tmp_dirs: dict[str, Any],
    init_db: Any,
    serve_ai: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A slow or failing provider: each setting of one start would wait for
    # it again, so the start route could take a minute and more.
    app_settings.save(
        {"ai": {"base_url": "https://openrouter.ai/api/v1", "api_key": "sk-x"}}
    )
    calls: list[str] = []

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503, json={"error": {"message": "overloaded"}})

    serve_ai(down)
    now = [1_000.0]
    monkeypatch.setattr(estimate.time, "monotonic", lambda: now[0])
    for _ in range(3):
        pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
        assert pricing.reason == estimate.UNREADABLE
    assert len(calls) == 1
    # A minute on, it is read again (and found this time).
    now[0] += estimate.PRICE_RETRY_SEC
    serve_ai(_catalog(calls))
    pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert pricing.book is not None and "z-ai/glm-5.3-flash" in pricing.book


def test_an_ollama_connection_is_free(
    tmp_dirs: dict[str, Any], init_db: Any, serve_ai: Any
) -> None:
    app_settings.save({"ai": {"base_url": "http://ollama.lan:11434/v1"}})
    serve_ai(lambda request: httpx.Response(200, json={"version": "0.9.0"}))
    pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert pricing.free is True and pricing.reason is None


# -- what OpenRouter's routing charges ----------------------------------------------


def _endpoint(prompt: str, completion: str, status: int = 0) -> dict[str, Any]:
    return {"status": status, "pricing": {"prompt": prompt, "completion": completion}}


def test_routing_weighs_each_provider_by_one_over_its_price_squared() -> None:
    # OpenRouter sends a request to a provider that is up, the cheap ones more
    # often: twice the price, a quarter of the requests.
    rows = [
        _endpoint("0.000001", "0.000002"),
        _endpoint("0.000002", "0.000004"),
        _endpoint("0.0000001", "0.0000001", status=-2),  # down: not routed to
    ]
    assert estimate.routed_price(rows) == Price(1.2, 2.4)


@pytest.mark.parametrize(
    "rows",
    [[], [_endpoint("0", "0")], [{"status": 0, "pricing": {"prompt": "n/a"}}]],
)
def test_no_routed_price_without_a_priced_provider(rows: list[dict[str, Any]]) -> None:
    assert estimate.routed_price(rows) is None


def _routed(calls: list[str], *, endpoints_up: bool = True) -> Any:
    listed = _catalog(calls)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/models/z-ai/glm-5.3-flash/endpoints":
            calls.append(request.url.path)
            if not endpoints_up:
                return httpx.Response(503)
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "z-ai/glm-5.3-flash",
                        "endpoints": [
                            _endpoint("0.00000022", "0.00000075"),
                            _endpoint("0.00000044", "0.0000015"),
                        ],
                    }
                },
            )
        return listed(request)

    return handle


def test_openrouter_models_are_priced_as_its_routing_charges(
    tmp_dirs: dict[str, Any], init_db: Any, serve_ai: Any
) -> None:
    # A live Assistant test cost 40% over its high estimate: the catalog lists
    # the cheapest provider, and most requests went to dearer ones.
    app_settings.save(
        {"ai": {"base_url": "https://openrouter.ai/api/v1", "api_key": "sk-x"}}
    )
    calls: list[str] = []
    serve_ai(_routed(calls))
    models = ["z-ai/glm-5.3-flash", "no/price"]
    pricing = estimate.prices_for(tmp_dirs["ctx"], embedding=False, models=models)
    assert pricing.book is not None
    assert pricing.book["z-ai/glm-5.3-flash"] == Price(0.264, 0.9)
    assert pricing.book["no/price"] is None
    again = estimate.prices_for(tmp_dirs["ctx"], embedding=False, models=models)
    assert again.book == pricing.book
    endpoints = "/api/v1/models/z-ai/glm-5.3-flash/endpoints"
    assert calls.count(endpoints) == 1
    # Only the models asked about are routed; the catalog itself is unchanged.
    plain = estimate.prices_for(tmp_dirs["ctx"], embedding=False)
    assert plain.book is not None
    assert plain.book["z-ai/glm-5.3-flash"] == Price(0.22, 0.75)


def test_an_unreadable_route_keeps_the_catalog_price(
    tmp_dirs: dict[str, Any], init_db: Any, serve_ai: Any
) -> None:
    app_settings.save(
        {"ai": {"base_url": "https://openrouter.ai/api/v1", "api_key": "sk-x"}}
    )
    calls: list[str] = []
    serve_ai(_routed(calls, endpoints_up=False))
    for _ in range(2):
        pricing = estimate.prices_for(
            tmp_dirs["ctx"], embedding=False, models=["z-ai/glm-5.3-flash"]
        )
        assert pricing.book is not None
        assert pricing.book["z-ai/glm-5.3-flash"] == Price(0.22, 0.75)
    # A failed read stands for a while, like the catalog's.
    assert calls.count("/api/v1/models/z-ai/glm-5.3-flash/endpoints") == 1
