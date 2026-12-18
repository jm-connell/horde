"""The eval tooling itself (``evals/``): the golden set, the scoring maths, the
recordings and the rule that guards a baseline update. The quality gate that
uses them is ``test_ai_quality.py``."""

from __future__ import annotations

import json

import httpx
import numpy as np
import pytest

from app.models import Video, require_id
from app.services import app_settings
from app.services.ai import embeddings, provider, tasks
from app.services.ai.search import hybrid_search
from evals import __main__ as cli
from evals import dataset, harness, metrics, report
from evals.cassette import Cassette, Deck, StaleRecording, _slim_reply
from evals.dataset import GoldenQuery, SummaryKey

BASE_URL = "http://provider.test/v1"


# -- the golden set ------------------------------------------------------------


def test_query_kinds_say_what_keyword_search_can_do(session):
    """A "keyword" query is one plain search answers; "paraphrase" and
    "caption" queries are the ones only the embedding model can answer. The
    report's by-kind rows mean nothing if the labels drift from that."""
    golden = dataset.load()
    ids = harness.seed(session, golden.videos)
    gold_id = {row_id: gold for gold, row_id in ids.items()}
    wrong = []
    for query in golden.queries:
        videos, _chunks = hybrid_search(session, query.q, semantic=False)
        found = {gold_id[require_id(video)] for video in videos[: metrics.TOP]}
        hit = bool(found & set(query.expect))
        if (query.kind == "keyword") != hit and query.kind in (
            "keyword",
            "paraphrase",
            "caption",
        ):
            wrong.append(f"{query.kind}: {query.q}")
    assert not wrong


def _write_set(tmp_path, videos: str, queries: str):
    (tmp_path / "corpus").mkdir()
    (tmp_path / "corpus" / "a.toml").write_text(videos)
    (tmp_path / "queries.toml").write_text(queries)
    return tmp_path


_VIDEO = '[[video]]\nid = "bread"\ntitle = "Bread"\nchannel = "Oven"\n'


@pytest.mark.parametrize(
    ("videos", "queries", "problem"),
    [
        (_VIDEO + _VIDEO, "query = []", "bread"),
        (_VIDEO, 'query = [{ q = "x", kind = "fuzzy", expect = ["bread"] }]', "fuzzy"),
        (_VIDEO, 'query = [{ q = "x", kind = "keyword", expect = ["cake"] }]', "cake"),
        (_VIDEO, 'query = [{ q = "x", kind = "keyword" }]', "x"),
        (_VIDEO, 'query = [{ q = "x", kind = "none", expect = ["bread"] }]', "x"),
        (
            _VIDEO + '[video.summary]\nfacts = [["flour"]]\n',
            "query = []",
            "bread",
        ),
    ],
    ids=[
        "duplicate id",
        "unknown kind",
        "unknown expected video",
        "no expected video",
        "none with an expected video",
        "summary key without captions",
    ],
)
def test_a_broken_golden_set_does_not_load(tmp_path, videos, queries, problem):
    with pytest.raises(ValueError, match=problem):
        dataset.load(_write_set(tmp_path, videos, queries))


# -- scoring --------------------------------------------------------------------


def test_query_record_ranks_within_the_first_page():
    ranked = [f"v{n}" for n in range(1, 31)]
    assert metrics.query_record(ranked, ["v1", "v10", "v11"]) == {
        "ranks": [1, 10, None],
        "returned": 30,
        "first": ["v1", "v2", "v3", "v4", "v5"],
    }


def test_search_metrics_by_kind_and_overall():
    queries = [
        GoldenQuery("first", "keyword", ("a",)),
        GoldenQuery("third", "keyword", ("a",)),
        GoldenQuery("missed", "caption", ("a",)),
        GoldenQuery("half", "topic", ("a", "b")),
        GoldenQuery("nothing", "none", ()),
    ]
    ranks = {
        "first": [1],
        "third": [3],
        "missed": [None],
        "half": [None, 2],
        "nothing": [],
    }
    records = {q: {"hybrid": {"ranks": r, "returned": 4}} for q, r in ranks.items()}

    scores = metrics.search_metrics(queries, records)["hybrid"]

    assert scores["keyword"] == {
        "n": 2,
        "top1": 0.5,
        "top3": 1.0,
        "top10": 1.0,
        "mrr": round((1 + 1 / 3) / 2, 4),
        "recall10": 1.0,
    }
    assert scores["caption"]["top10"] == 0.0
    # A topic query counts as found by its best-placed video; recall says how
    # many of its videos made the first page.
    assert scores["topic"] == {
        "n": 1,
        "top1": 0.0,
        "top3": 1.0,
        "top10": 1.0,
        "mrr": 0.5,
        "recall10": 0.5,
    }
    # ``all`` leaves out the queries that have no answer.
    assert scores["all"]["n"] == 4
    assert scores["all"]["top10"] == 0.75
    assert scores["none"] == {"n": 1, "returned": 4.0}


@pytest.mark.parametrize(
    ("wording", "text", "said"),
    [
        ("boil* hard", "the bones are boiled hard—not simmered", True),
        ("rolling boil", "kept at a Rolling\nBoil", True),
        ("emulsif*", "the fat emulsifies into the broth", True),
        # A whole word, so a short one is not found inside another.
        ("ER", "the kickback was an error", False),
        ("ER", "a night in the ER.", True),
        ("tare", "he stared at the pot", False),
    ],
)
def test_a_wording_is_matched_as_whole_words(wording, text, said):
    assert metrics.stated(wording, text) is said


def test_summary_record_scores_facts_rules_and_length():
    key = SummaryKey(
        facts=(("twelve hours", "12 hours"), ("rolling boil",), ("pork bones",)),
        avoid=("Brightloop",),
    )
    text = "In this video the broth simmers for 12 HOURS, thanks to brightloop."

    assert metrics.summary_record(text, key, words=12, min_words=70, max_words=125) == {
        "coverage": round(1 / 3, 4),
        "missing": ["rolling boil", "pork bones"],
        "avoid": ["Brightloop"],
        "words": 12,
        "length_ok": False,
        "opening_ok": False,
        "text": text,
    }
    empty = metrics.summary_record("", key, words=0, min_words=70, max_words=125)
    assert (empty["coverage"], empty["opening_ok"]) == (0.0, False)


def _search_result(top1: float, returned: float, semantic_top1: float = 1.0) -> dict:
    hybrid = {"all": {"n": 10, "top1": top1}, "none": {"n": 2, "returned": returned}}
    return {
        "kind": "search",
        "model": "m",
        "metrics": {"hybrid": hybrid, "semantic": {"all": {"top1": semantic_top1}}},
    }


def test_regressions_names_every_score_that_got_worse():
    old = _search_result(0.9, 0.5)
    assert metrics.regressions(old, _search_result(0.95, 0.2)) == []
    assert metrics.regressions(old, _search_result(0.8, 0.5)) == [
        "hybrid / all / top1: 0.9 → 0.8"
    ]
    # More results for a query nothing answers is worse, not better.
    assert metrics.regressions(old, _search_result(0.9, 1.5)) == [
        "hybrid / none / returned: 0.5 → 1.5"
    ]
    # Not only what a user sees: the model's own ranking counts too.
    assert metrics.regressions(old, _search_result(0.9, 0.5, semantic_top1=0.7)) == [
        "semantic / all / top1: 1.0 → 0.7"
    ]
    # A count is not a score, and a score that is gone is not a pass.
    fewer = _search_result(0.9, 0.5)
    fewer["metrics"]["hybrid"]["all"]["n"] = 5
    del fewer["metrics"]["hybrid"]["none"]
    assert metrics.regressions(old, fewer) == ["hybrid / none / returned: 0.5 → gone"]


def test_a_lower_score_replaces_a_baseline_only_when_accepted(capsys):
    old, worse = _search_result(0.9, 0.5), _search_result(0.8, 0.5)
    assert cli._may_replace(None, worse, accept=False)
    assert cli._may_replace(old, _search_result(0.9, 0.5), accept=False)
    assert not cli._may_replace(old, worse, accept=False)
    assert "hybrid / all / top1: 0.9 → 0.8" in capsys.readouterr().err
    assert cli._may_replace(old, worse, accept=True)


def test_a_key_goes_only_to_the_endpoint_it_is_for(monkeypatch):
    monkeypatch.setattr(provider, "OPENROUTER_API_KEY", "sk-or-secret")
    monkeypatch.delenv(cli.KEY_ENV, raising=False)
    with cli._live("https://openrouter.ai/api/v1") as client:
        assert client.headers["authorization"] == "Bearer sk-or-secret"
    # OpenRouter's key never goes to another server.
    with cli._live("http://ollama.test:11434/v1") as client:
        assert "authorization" not in client.headers
    # The eval key is the one for the endpoint that was named.
    monkeypatch.setenv(cli.KEY_ENV, "local-key")
    with cli._live("http://ollama.test:11434/v1") as client:
        assert client.headers["authorization"] == "Bearer local-key"


def test_differences_lists_every_changed_value():
    old = {"metrics": {"top1": 0.9}, "queries": {"a": [1], "b": [2]}}
    new = {"metrics": {"top1": 0.8}, "queries": {"a": [1], "c": [3]}}
    assert report.differences(old, new) == [
        "metrics / top1: 0.9 → 0.8",
        "queries / b: gone",
        "queries / c: new",
    ]
    assert report.differences(old, json.loads(json.dumps(old))) == []


# -- recordings -----------------------------------------------------------------


class _Provider:
    """A stand-in for the live endpoint that counts what it is asked."""

    def __init__(self) -> None:
        self.embedded: list[str] = []
        self.payloads: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.payloads.append(payload)
        if request.url.path.endswith("/embeddings"):
            self.embedded += payload["input"]
            data = [
                # Not representable in float16, to show what a replay returns.
                {"index": i, "embedding": [len(text) + 0.1234567, 1.0]}
                for i, text in enumerate(payload["input"])
            ]
            return httpx.Response(
                200, json={"data": data, "usage": {"total_tokens": 7, "cost": 0.5}}
            )
        body = {
            "id": "gen-123",
            "user_id": "account-9",
            "usage": {"total_tokens": 40, "cost": 0.002},
            "choices": [
                {
                    "message": {
                        "content": '{"summary": "A summary."}',
                        "role": "assistant",
                    }
                }
            ],
        }
        return httpx.Response(200, json=body)

    def client(self) -> httpx.Client:
        return httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(self))


@pytest.fixture
def embed_model(init_db):
    app_settings.save(
        {
            "ai": {
                "enabled": True,
                "base_url": BASE_URL,
                "api_key": "k",
                "embed_model": "m",
            }
        }
    )


def _record(tmp_path, texts: list[str]) -> tuple[_Provider, list[list[float] | None]]:
    upstream = _Provider()
    with upstream.client() as live:
        cassette = Cassette(tmp_path, "m", live=live)
        with cassette.serving():
            vectors = [embeddings.embed_query(text) for text in texts]
        cassette.save()
    return upstream, vectors


def test_a_recording_replays_what_the_live_run_saw(tmp_path, embed_model):
    upstream, live_vectors = _record(tmp_path, ["sourdough starter", "zfs pool"])
    assert upstream.embedded == ["sourdough starter", "zfs pool"]

    cassette = Cassette(tmp_path, "m")
    with cassette.serving():
        replayed = [
            embeddings.embed_query(t) for t in ("zfs pool", "sourdough starter")
        ]

    # Exactly equal, though the provider's numbers do not fit float16: the live
    # run is answered with the stored values, so it scores what a replay will.
    assert replayed == live_vectors[::-1]
    assert replayed[0] is not None
    assert replayed[0][0] == float(np.float16(len("zfs pool") + 0.1234567))


def test_a_request_the_recording_lacks_fails_the_run(tmp_path, embed_model):
    _record(tmp_path, ["sourdough starter"])

    cassette = Cassette(tmp_path, "m")
    # Search swallows the failure and falls back to keywords, which would
    # otherwise pass as a model that found nothing.
    with (
        pytest.raises(StaleRecording, match="python -m evals record"),
        cassette.serving(),
    ):
        assert embeddings.embed_query("a reworded query") is None


def test_recording_again_asks_only_for_what_is_new_and_drops_the_rest(
    tmp_path, embed_model
):
    _record(tmp_path, ["kept", "dropped"])
    before = (tmp_path / "m.embed.npy").read_bytes()

    upstream, _vectors = _record(tmp_path, ["kept", "added"])

    assert upstream.embedded == ["added"]
    keys = set(np.load(tmp_path / "m.embed.npy")["key"])
    assert len(keys) == 2
    assert (tmp_path / "m.embed.npy").read_bytes() != before

    # The same texts again write the same bytes: no churn in git.
    again = (tmp_path / "m.embed.npy").read_bytes()
    upstream, _vectors = _record(tmp_path, ["added", "kept"])
    assert upstream.embedded == []
    assert (tmp_path / "m.embed.npy").read_bytes() == again


def test_a_live_provider_error_fails_the_run(tmp_path, embed_model):
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(refuse)) as live:
        cassette = Cassette(tmp_path, "m", live=live)
        with pytest.raises(RuntimeError, match="401"), cassette.serving():
            embeddings.embed_query("anything")


def _post(cassette: Cassette, path: str, payload: dict) -> httpx.Response:
    return cassette._handle(httpx.Request("POST", BASE_URL + path, json=payload))


def test_a_vector_is_keyed_by_the_whole_request(tmp_path, embed_model):
    upstream, _vectors = _record(tmp_path, ["sourdough starter"])
    sent = upstream.payloads[-1]

    cassette = Cassette(tmp_path, "m")
    with cassette.serving():
        assert _post(cassette, "/embeddings", sent).status_code == 200

    # The same text asked for in another way is not what was recorded.
    cassette = Cassette(tmp_path, "m")
    with pytest.raises(StaleRecording), cassette.serving():
        _post(cassette, "/embeddings", {**sent, "dimensions": 256})


def test_a_request_the_cassette_cannot_answer_fails_the_run(tmp_path):
    cassette = Cassette(tmp_path, "m")
    with pytest.raises(StaleRecording, match="/v1/responses"), cassette.serving():
        assert _post(cassette, "/responses", {"model": "m"}).status_code == 404


def test_expected_texts_are_fetched_in_one_request(tmp_path, embed_model):
    upstream = _Provider()
    with upstream.client() as live:
        cassette = Cassette(tmp_path, "m", live=live)
        cassette.expect(["one", "two", "never asked"])
        with cassette.serving():
            embeddings.embed_query("one")
            embeddings.embed_query("two")
        cassette.save()

    assert len(upstream.payloads) == 1
    # Fetched the way the run asks, and only what it asked for is kept.
    assert upstream.payloads[0]["encoding_format"] == "float"
    assert len(np.load(tmp_path / "m.embed.npy")) == 2


def test_a_chat_recording_is_keyed_by_the_whole_request(tmp_path, session):
    app_settings.save(
        {
            "ai": {
                "enabled": True,
                "base_url": BASE_URL,
                "api_key": "k",
                "chat_model": "m",
            }
        }
    )
    gold = next(v for v in dataset.load().videos if v.summary)
    video = session.get(Video, harness.seed(session, [gold])[gold.id])

    upstream = _Provider()
    with upstream.client() as live:
        cassette = Cassette(tmp_path, "m", live=live)
        with cassette.serving():
            first = tasks.generate_summary(video).text
        cassette.save()
    assert first == "A summary."
    # Ids and account data in the provider's reply are not committed.
    stored = (tmp_path / "m.chat.json").read_text()
    assert "account-9" not in stored
    assert "gen-123" not in stored

    replay = Cassette(tmp_path, "m")
    with replay.serving():
        assert tasks.generate_summary(video).text == first
    # What the replies cost and how long they took is replayed with them.
    assert replay.chat_log == cassette.chat_log
    assert {reply["cost"] for reply in replay.chat_log} == {0.002}

    # Another summary length is another prompt, which the recording lacks.
    app_settings.save({"ai": {"summary_length": "long"}})
    with pytest.raises(StaleRecording), Cassette(tmp_path, "m").serving():
        tasks.generate_summary(video)


def test_slim_reply_keeps_only_what_horde_reads():
    body = {
        "id": "gen-1",
        "provider": "Acme",
        "usage": {"cost": 1},
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": "hi", "refusal": None},
            }
        ],
    }
    assert _slim_reply(200, body) == {
        "status": 200,
        "body": {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]},
    }
    error = {
        "error": {"message": "no", "code": 429, "metadata": {"user": "u"}},
        "user_id": "u",
    }
    assert _slim_reply(429, error) == {
        "status": 429,
        "body": {"error": {"message": "no", "code": 429}},
    }


# -- endpoints -----------------------------------------------------------------


def _endpoint(base: str, calls: list[str], reply: httpx.Response) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return reply

    return httpx.Client(base_url=base, transport=httpx.MockTransport(handle))


def test_embeddings_go_to_their_own_endpoint(tmp_path):
    """A server may embed on one provider (Ollama) and chat on another."""
    chat_calls: list[str] = []
    embed_calls: list[str] = []
    vectors = {"data": [{"index": 0, "embedding": [0.1, 0.2]}], "usage": {}}
    chat = _endpoint("https://chat.test/v1", chat_calls, httpx.Response(500))
    embed = _endpoint(
        "https://embed.test/v1", embed_calls, httpx.Response(200, json=vectors)
    )
    deck = Deck(tmp_path, "m", live=chat, embed_live=embed)
    resp = deck.of("e").answer("/embeddings", {"model": "e", "input": ["hi"]})
    assert resp.status_code == 200
    assert embed_calls == ["/v1/embeddings"]
    assert chat_calls == []


def test_an_embedding_endpoint_alone_is_live_for_embeddings(tmp_path):
    embed_calls: list[str] = []
    vectors = {"data": [{"index": 0, "embedding": [0.1, 0.2]}], "usage": {}}
    embed = _endpoint(
        "https://embed.test/v1", embed_calls, httpx.Response(200, json=vectors)
    )
    deck = Deck(tmp_path, "e", embed_live=embed)
    resp = deck.of("e").answer("/embeddings", {"model": "e", "input": ["hi"]})
    assert resp.status_code == 200
    assert embed_calls == ["/v1/embeddings"]


def test_use_models_saves_a_separate_embedding_endpoint(session):
    harness.use_models(
        BASE_URL, embed_base_url="http://ollama.test/v1", embed_model="nomic"
    )
    ai = app_settings.load()["ai"]
    assert ai["base_url"] == BASE_URL
    assert ai["embed_base_url"] == "http://ollama.test/v1"


def test_a_search_record_keeps_the_first_five_results():
    record = metrics.query_record(list("abcdefg"), ["c"])
    assert record["first"] == list("abcde")
    assert record["ranks"] == [3]


def test_word_at_needs_the_words_exactly_once():
    captions = "so the poke test comes first and the poke test again"
    assert dataset.word_at(captions, "comes first") == 4
    assert dataset.word_at(captions, "the poke test") is None
    assert dataset.word_at(captions, "purple dragon") is None
