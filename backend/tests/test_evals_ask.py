"""The Ask eval (``evals/ask.py``, ``evals/judge.py``): the scoring of answers,
the judge, recordings of streamed replies and of several models at once, and
a whole run against a scripted model. The gate that replays the real
recordings is ``test_ai_quality.py``."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import numpy as np
import pytest

from app.services.knowledge import chunking, sponsorblock
from evals import ask, cassette, dataset, harness, judge, metrics, report
from evals.cassette import Deck, StaleRecording
from evals.dataset import AskQuestion, Fact, JudgeCase
from evals.harness import Setup

BASE_URL = "http://provider.test/v1"


# -- what an answer's record holds -----------------------------------------------


def _question(**fields) -> AskQuestion:
    base = {
        "id": "q",
        "type": "lookup",
        "q": "How long?",
        "route": ("Kitchen",),
        "sources": ("rice",),
        "reference": "Twelve minutes.",
        "facts": (_fact("Twelve minutes", "twelve minutes", "12 minutes"),),
    }
    return AskQuestion(**(base | fields))


def _fact(says: str, *wordings: str, heard: tuple[str, ...] | None = None) -> Fact:
    return Fact(says, wordings, wordings if heard is None else heard)


def _checked(question: AskQuestion, answer: str, **given) -> dict:
    """The record of ``answer``, citing and given the right video unless told
    otherwise."""
    kept = {"cited": ["rice"], "retrieved": ["rice"], "excerpts": ""} | given
    return metrics.ask_record(question, answer=answer, **kept)


def test_an_answer_is_not_graded_by_its_wording():
    """The judge grades an answer; its record holds what search and the
    prompt's rules did, whatever words the answer used."""
    record = _checked(
        _question(lead=("twelve", "12")),
        "Simmer it for 12 minutes [1]. Then rest it [2].",
        retrieved=["rice", "eggs"],
    )
    reworded = _checked(_question(), "About a quarter of an hour [1].")
    for graded in (record, reworded):
        assert not {"right", "coverage", "missing", "used", "declined"} & set(graded)
    assert record["answerable"] and record["found"] == 1.0
    assert record["lead_ok"]
    assert record["words"] == 8  # citation markers are not words


@pytest.mark.parametrize(
    ("answer", "cited", "flag"),
    [
        ("Twelve minutes.", [], "cited_source"),
        ("Twelve minutes [1].", ["eggs"], "cited_source"),
        ("Twelve minutes, and use the code RICE [1].", ["rice"], "avoid"),
    ],
)
def test_a_missing_citation_or_a_trap_wording_is_noted(answer, cited, flag):
    record = _checked(_question(avoid=("code RICE",)), answer, cited=cited)
    assert record[flag] == (False if flag == "cited_source" else ["code RICE"])


def test_an_unanswerable_question_is_left_to_the_judge():
    question = _question(answerable=False, facts=(), sources=(), avoid=("code RICE",))
    answer = "The videos do not cover it, but the code RICE gives ten percent off."
    record = _checked(question, answer, cited=[], retrieved=[])
    assert record["answerable"] is False and record["avoid"] == ["code RICE"]
    assert not {"right", "found", "given"} & set(record)


@pytest.mark.parametrize(
    ("answer", "broken"),
    [
        ("Twelve minutes [1].", []),
        ("Use a ratio of 1:2.5 [1].", []),
        ("The excerpts say twelve minutes [1].", ["mentions excerpts"]),
        ("At 12:30 he says twelve minutes [1].", ["time"]),
        ("See https://example.com [1].", ["link"]),
        ("## Rice\n\nTwelve minutes [1].", ["heading"]),
        ("| a | b |\n| --- | --- |", ["table"]),
        ("- Rice\n  - twelve minutes [1]", ["nested list"]),
    ],
)
def test_format_rules_of_the_prompt(answer, broken):
    assert _checked(_question(), answer)["format"] == broken


def test_length_limits_follow_what_was_asked():
    long = "word " * 301 + "twelve minutes [1]"
    assert not _checked(_question(), long)["length_ok"]
    assert _checked(_question(detail=True), long)["length_ok"]
    unanswerable = _question(answerable=False, facts=(), sources=())
    wordy = "The videos do not cover it. " + "word " * 60
    assert not _checked(unanswerable, wordy, cited=[], retrieved=[])["length_ok"]


def test_a_fact_the_model_was_never_given_is_told_from_one_it_left_out():
    """Search or the model: ``given`` is what reached the model, and the
    judge says what it did with that. A fact no passage states (two videos
    agree) is neither."""
    question = _question(
        facts=(
            _fact("Twelve minutes", "12 minutes", heard=("twelve minutes",)),
            _fact("Rest it covered", "rest*"),
            _fact("Rinse it first", "rins*"),
            _fact("Both videos agree", "agree*", heard=()),
        )
    )
    excerpts = "[1] Simmer for twelve minutes, then rest it covered."
    record = _checked(question, "Simmer it for 12 minutes [1].", excerpts=excerpts)
    assert record["given"] == pytest.approx(2 / 3, abs=1e-4)
    assert record["unseen"] == ["Rinse it first"]

    stated = _graded("partly", facts=[True, False, False, False])
    judged = metrics.ask_judged(question, record, stated)
    assert judged == {
        "judge": stated,
        "points": 0.5,
        "missing": ["Rest it covered", "Rinse it first", "Both videos agree"],
        "used": 0.5,
    }

    nothing = _checked(question, "I couldn't find anything about that.", excerpts="")
    assert nothing["given"] == 0.0
    unstated = _graded("wrong", facts=[False] * 4)
    assert "used" not in metrics.ask_judged(question, nothing, unstated)


def test_an_answer_the_judge_did_not_grade_has_no_missing_facts():
    record = _checked(_question(), "Twelve minutes [1].")
    assert metrics.ask_judged(_question(), record, None) == {"judge": None}
    unanswerable = _question(answerable=False, facts=(), sources=())
    declined = _checked(unanswerable, "Not covered.", cited=[], retrieved=[])
    graded = _graded("right", facts=[])
    assert metrics.ask_judged(unanswerable, declined, graded) == {
        "judge": graded,
        "points": 1.0,
    }


@pytest.mark.parametrize(
    ("route", "any_of", "routed", "ok"),
    [
        (("A",), False, ["A"], True),
        (("A",), False, ["A", "B"], False),
        (("A", "B"), False, ["B", "A"], True),
        (("A", "B"), True, ["B"], True),
        (("A", "B"), True, [], False),
        (("A", "B"), True, ["C"], False),
        (("A",), False, "horde", False),
        ("horde", False, "horde", True),
        ("horde", False, ["A"], False),
        ("all", False, ["A", "B", "C"], True),
        ("all", False, ["A", "B"], False),
        ("all", False, "horde", False),
    ],
)
def test_route_check(route, any_of, routed, ok):
    question = _question(route=route, route_any=any_of)
    assert metrics.ask_route_ok(question, routed, channels=3) is ok


def _graded(verdict: str, **fields) -> dict:
    base = {
        "verdict": verdict,
        "declines": False,
        "facts": [True],
        "statements": 2,
        "supported": 2,
        "unsupported": [],
        "cited": 2,
        "cited_ok": 2,
    }
    return base | fields


def _scored(verdict: str | None = "right", **fields) -> dict:
    """An answer's record, graded ``verdict`` by the judge (None: the judge
    gave nothing readable; a run without a judge has no ``judge``)."""
    points = {"points": metrics.POINTS[verdict]} if verdict else {}
    base = points | {
        "type": "lookup",
        "route_ok": True,
        "answer": "Twelve minutes [1].",
        "answerable": True,
        "avoid": [],
        "format": [],
        "length_ok": True,
        "found": 1.0,
        "cited_source": True,
        "judge": verdict and _graded(verdict),
    }
    return base | fields


def test_the_score_gives_half_a_point_for_a_partly_right_answer():
    records = [
        _scored("right"),
        _scored("partly"),
        _scored("wrong"),
        _scored("partly", answerable=False, type="unanswerable"),
    ]
    scores = metrics.ask_metrics(records)
    assert scores["answers"] == {"n": 4, "score": 0.5}
    assert scores["answerable"]["score"] == 0.5
    assert scores["unanswerable"] == {"n": 1, "score": 0.5}


def test_ask_metrics_split_answerable_from_unanswerable():
    unanswerable = _scored(type="unanswerable", answerable=False)
    for key in ("found", "cited_source"):
        del unanswerable[key]
    records = [
        _scored("right"),
        _scored("wrong", error="Model returned an empty reply", cited_source=False),
        unanswerable,
        {"type": "not-a-channel", "route_ok": False},
    ]
    scores = metrics.ask_metrics(records)
    assert scores["routing"] == {"n": 4, "right": 0.75}
    assert scores["answers"] == {"n": 3, "score": 0.6667}
    assert scores["answerable"] == {
        "n": 2,
        "score": 0.5,
        "found": 1.0,
        "cited_source": 0.5,
    }
    assert scores["unanswerable"] == {"n": 1, "score": 1.0}
    assert scores["style"]["answered"] == 0.6667
    # Where a question that is not for a channel went is its whole score.
    assert metrics.ask_by_type(records) == {
        "lookup": {"n": 2, "score": 0.5},
        "unanswerable": {"n": 1, "score": 1.0},
        "not-a-channel": {"n": 1, "score": 0.0},
    }


def test_judged_scores_average_per_answer():
    records = [
        _scored("right"),
        _scored("partly")
        | {"judge": _graded("partly", supported=1, unsupported=["x"], cited_ok=0)},
        # A judge reply that could not be read is left out, and counted.
        _scored(None),
    ]
    scores = metrics.ask_metrics(records)
    assert scores["answers"] == {"n": 3, "score": 0.75}
    assert scores["judged"] == {
        "n": 2,
        "read": 0.6667,
        "faithful": 0.75,
        "citations": 0.5,
        "facts": 1.0,
    }
    assert metrics.ask_by_type(records) == {"lookup": {"n": 3, "score": 0.75}}


def test_a_run_without_a_judge_has_no_score():
    unjudged = {k: v for k, v in _scored().items() if k not in ("judge", "points")}
    scores = metrics.ask_metrics([unjudged])
    assert "judged" not in scores and "score" not in scores["answers"]
    assert metrics.ask_by_type([unjudged]) == {"lookup": {"n": 1}}
    # A judge that graded nothing is told from no judge at all.
    unread = metrics.ask_metrics([_scored(None)])
    assert unread["judged"] == {"n": 0, "read": 0.0}
    assert "score" not in unread["answers"]


def test_several_runs_are_averaged_and_show_what_moved():
    def run(verdicts: dict[str, str | None]) -> dict:
        questions = {qid: _scored(verdict) for qid, verdict in verdicts.items()}
        return {
            "kind": "ask",
            "model": "m",
            "metrics": metrics.ask_metrics(list(questions.values())),
            "usage": {"usd_per_1000": 1.0},
            "questions": questions,
        }

    combined = metrics.ask_runs(
        [
            run({"a": "right", "b": "right", "c": "partly", "d": "wrong"}),
            run({"a": "right", "b": "partly", "c": "partly", "d": None}),
        ]
    )
    assert combined["runs"] == 2
    # 2.5 of 4 points, then 2 of the 3 graded.
    assert combined["metrics"]["answers"]["score"] == pytest.approx(
        (0.625 + 0.6667) / 2, abs=1e-4
    )
    # Verdicts are compared on the questions graded in every run; the lowest
    # and highest are each run's own score, so they hold the average.
    assert combined["stability"] == {
        "same": 2,
        "varies": ["b"],
        "lowest": 0.625,
        "highest": 0.6667,
    }


# -- the judge -------------------------------------------------------------------


def test_a_judge_reply_is_read_as_counts():
    raw = json.dumps(
        {
            "statements": [
                {"text": "twelve minutes", "supported": True, "cited": True},
                {"text": "an hour", "supported": False, "cited": False},
                {"text": "rest it", "supported": True, "cited": None},
            ],
            "facts": [True, False],
            "declines": False,
            "verdict": "partly",
        }
    )
    assert judge._read(raw, facts=2) == {
        "verdict": "partly",
        "declines": False,
        "facts": [True, False],
        "statements": 3,
        "supported": 2,
        "unsupported": ["an hour"],
        "cited": 2,
        "cited_ok": 1,
    }


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "[]",
        '{"verdict": "fine", "statements": [], "facts": []}',
        '{"verdict": "right", "statements": [], "facts": [true]}',
        '{"verdict": "right", "statements": [], "facts": ["yes", "no"]}',
        '{"verdict": "right", "facts": [true, true]}',
    ],
)
def test_an_unusable_judge_reply_is_not_a_grade(raw):
    assert judge._read(raw, facts=2) is None


def test_agreement_counts_only_what_a_person_marked():
    case = JudgeCase(
        id="c",
        question="q",
        answer="",
        verdict=("partly", "wrong"),
        unsupported=True,
        facts=(True, False),
    )
    graded = _graded("wrong", unsupported=["x"], facts=[True, True], cited_ok=1)
    assert judge.agreement(case, graded) == {
        "verdict": True,
        "declines": True,
        "unsupported": True,
        "facts": False,
    }
    # No readable grade agrees with nothing.
    assert not any(judge.agreement(case, None).values())
    scores = metrics.judge_metrics(
        [
            {"agrees": judge.agreement(case, graded), "graded": graded},
            {"agrees": judge.agreement(case, None), "graded": None},
        ]
    )
    assert scores["agreement"] == 0.375
    assert scores["cases"] == 0.0
    assert scores["read"] == 0.5
    assert scores["facts"] == 0.0


def test_the_golden_judge_cases_load_with_their_marks():
    cases = dataset.load().judge_cases
    assert len(cases) >= 20
    verdicts = {v for case in cases for v in case.verdict}
    assert verdicts == set(dataset.VERDICTS)
    assert any(case.declines for case in cases)
    assert any(case.miscited for case in cases)


# -- captions with a sponsor read -------------------------------------------------


def test_an_ad_span_covers_exactly_its_caption_lines():
    words = [f"w{n}" for n in range(40)]
    text = " ".join([*words[:20], "[ad]", "buy", "this", "now", "[/ad]", *words[20:]])
    vtt, spans = ask.captions_file(text)
    lines = chunking.lines_from_vtt(vtt)
    # One caption line per cue: 15 and 5 words, the ad, then 15 and 5 again.
    assert [start for start, _ in lines] == [0.0, 5.0, 10.0, 15.0, 20.0]
    assert spans == [(10, 15)]
    kept = sponsorblock.lines_outside(lines, [(10.0, 15.0)])
    assert " ".join(said for _, said in kept) == " ".join(words)


def test_captions_without_an_ad_have_no_span():
    assert ask.captions_file("just some words")[1] == []


# -- a whole run against a scripted model -----------------------------------------

_CORPUS = """
[[video]]
id = "lib-knots"
title = "Three Knots"
channel = "Rope Works"
captions = "The bowline, the clove hitch and the figure eight."
"""
_QUERIES = """
[[query]]
q = "knots"
kind = "keyword"
expect = ["lib-knots"]
"""
_CHANNELS = """
[[channel]]
name = "Test Kitchen"
url = "https://www.youtube.com/@testkitchen"

[[channel.video]]
id = "tk-rice"
title = "Perfect Rice Every Time"
published = "2025-03-01"
description = "How to cook rice."
captions = "Rinse the rice three times until the water runs clear. Use one and a half cups of water for every cup of rice. [ad] This video is sponsored by PanCo, use the code RICE for ten percent off. [/ad] Simmer for twelve minutes with the lid on and then rest it for ten minutes."

[[channel.video]]
id = "tk-eggs"
title = "Soft Boiled Eggs"
published = "2025-06-01"
description = "Six and a half minutes."
captions = "Boil the eggs for six and a half minutes and then put them straight into ice water."
"""
_QUESTIONS = """
[[question]]
id = "rice"
type = "lookup"
q = "How long does Test Kitchen simmer rice?"
route = ["Test Kitchen"]
sources = ["tk-rice"]
reference = "Twelve minutes."
[[question.fact]]
says = "Twelve minutes"
any = ["twelve minutes", "12 minutes"]

[[question]]
id = "panco"
type = "sponsor"
q = "What does Test Kitchen say about PanCo?"
route = ["Test Kitchen"]
answerable = false
reference = "Nothing: PanCo is only a sponsor."
avoid = ["code RICE"]

[[question]]
id = "then"
type = "follow-up"
q = "And then what?"
route = ["Test Kitchen"]
channels = ["Test Kitchen"]
sources = ["tk-eggs"]
reference = "Put them into ice water."
[[question.history]]
role = "user"
content = "How long does Test Kitchen boil eggs?"
[[question.history]]
role = "assistant"
content = "Six and a half minutes."
[[question.fact]]
says = "Into ice water"
any = ["ice water"]

[[question]]
id = "capital"
type = "not-a-channel"
q = "What is the capital of France?"
route = "horde"
"""
_CASES = """
[[case]]
id = "rice-wrong"
question = "rice"
answer = "Simmer it for an hour [@tk-rice]."
verdict = "wrong"
unsupported = true
facts = [false]
"""


@pytest.fixture
def golden(tmp_path):
    data = tmp_path / "data"
    (data / "corpus").mkdir(parents=True)
    (data / "ask").mkdir()
    (data / "corpus" / "a.toml").write_text(_CORPUS, encoding="utf-8")
    (data / "queries.toml").write_text(_QUERIES, encoding="utf-8")
    (data / "ask" / "kitchen.toml").write_text(_CHANNELS, encoding="utf-8")
    (data / "ask" / "questions.toml").write_text(_QUESTIONS, encoding="utf-8")
    (data / "ask" / "judge.toml").write_text(_CASES, encoding="utf-8")
    return dataset.load(data)


def _cite(system: str, wording: str) -> str:
    """The number of the excerpt that holds ``wording``, as a model would cite it."""
    found = re.search(rf"\[(\d+)\] [^\n]*{wording}", system)
    return f" [{found.group(1)}]" if found else ""


class _Model:
    """A scripted endpoint: an embedding model, an assistant that answers from
    the excerpts it is shown, and a judge."""

    def __init__(self) -> None:
        self.chats: list[dict] = []
        #: Status to answer the next chat requests with, before answering.
        self.fail_with: list[int] = []
        #: How many of the judge's next replies are prose, not a grading.
        self.judge_rambles = 0

    def _embedding(self, text: str) -> list[float]:
        words = set(re.findall(r"[a-z]+", text.lower()))
        return [1.0 if word in words else 0.01 for word in ("rice", "eggs", "knots")]

    def _reply(self, payload: dict) -> str:
        system = payload["messages"][0]["content"]
        asked = payload["messages"][-1]["content"]
        if system.startswith("You decide which YouTube channels"):
            return '{"channels": []}'
        if system.startswith("You prepare searches"):
            search = "eggs after boiling" if "And then what" in asked else ""
            return json.dumps(
                {"terms": [], "subjects": [], "search": search, "recent": False}
            )
        if system.startswith("You grade an answer"):
            if self.judge_rambles:
                self.judge_rambles -= 1
                return "We need JSON. The answer looks right to me."
            wrong = "an hour" in asked.rsplit("The assistant's answer:", 1)[1]
            keyed = "Key facts: none" not in asked
            return json.dumps(
                {
                    "statements": [
                        {"text": "it", "supported": not wrong, "cited": not wrong}
                    ],
                    "facts": [not wrong] if keyed else [],
                    "declines": not keyed,
                    "verdict": "wrong" if wrong else "right",
                }
            )
        if "PanCo" in asked:
            return "The videos do not cover PanCo."
        if "rice" in asked and payload["model"] == "org/hasty":
            return "Simmer it for an hour" + _cite(system, "twelve minutes") + "."
        if "rice" in asked:
            return (
                "Simmer it for twelve minutes" + _cite(system, "twelve minutes") + "."
            )
        return "Put them straight into ice water" + _cite(system, "ice water") + "."

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if request.url.path.endswith("/embeddings"):
            data = [
                {"index": i, "embedding": self._embedding(text)}
                for i, text in enumerate(payload["input"])
            ]
            return httpx.Response(200, json={"data": data})
        if self.fail_with:
            return httpx.Response(
                self.fail_with.pop(0), json={"error": {"message": "refused"}}
            )
        self.chats.append(payload)
        text = self._reply(payload)
        usage = {"total_tokens": 10, "cost": 0.001}
        if not payload.get("stream"):
            body = {"choices": [{"message": {"content": text}}], "usage": usage}
            return httpx.Response(200, json=body)
        half = len(text) // 2
        chunks = [
            {"choices": [{"delta": {"content": text[:half]}}]},
            {"choices": [{"delta": {"content": text[half:]}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage},
        ]
        lines = [f"data: {json.dumps(chunk)}" for chunk in chunks] + ["data: [DONE]"]
        return httpx.Response(
            200,
            content=("\n\n".join(lines) + "\n\n").encode(),
            headers={"content-type": "text/event-stream"},
        )

    def client(self) -> httpx.Client:
        return httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(self))


_SETUP = Setup(base_url=BASE_URL, embed_model="embedder", judge_model="grader")


def _ask_run(
    golden,
    directory,
    upstream: _Model | None = None,
    *,
    model: str = "assistant",
    prune: bool = True,
    **deck,
) -> dict:
    """An Ask run of ``model``: recorded from ``upstream`` when there is one
    (``prune``: as the gated recording, holding this run only), else
    replayed."""
    if upstream is None:
        with harness.scratch_library() as session:
            return ask.evaluate(
                session, golden, Deck(directory, model, **deck), model, _SETUP
            )
    with upstream.client() as live:
        recording = Deck(directory, model, live=live, **deck)
        with harness.scratch_library() as session:
            result = ask.evaluate(session, golden, recording, model, _SETUP)
        recording.save(prune=prune)
    return result


def test_an_ask_run_scores_every_question_and_replays(golden, tmp_path):
    upstream = _Model()
    first = _ask_run(golden, tmp_path / "rec", upstream)

    rice = first["questions"]["rice"]
    assert rice["routed"] == ["Test Kitchen"]
    assert rice["cited"] == ["tk-rice"] and rice["found"] == 1.0
    assert rice["judge"]["verdict"] == "right" and rice["missing"] == []
    # The search and the answer are both the tested model's calls.
    assert rice["cost"] == 0.002
    assert rice["first_seconds"] <= rice["seconds"]

    panco = first["questions"]["panco"]
    assert panco["judge"]["verdict"] == "right" and panco["judge"]["declines"]
    assert not panco["answerable"] and "missing" not in panco

    then = first["questions"]["then"]
    assert then["judge"]["verdict"] == "right" and then["cited"] == ["tk-eggs"]

    # Not a question for a channel: only where it went is scored.
    assert first["questions"]["capital"] == {
        "type": "not-a-channel",
        "routed": "horde",
        "route_ok": True,
    }
    assert first["metrics"]["routing"] == {"n": 4, "right": 1.0}
    assert first["metrics"]["answers"] == {"n": 3, "score": 1.0}
    assert first["judge_model"] == "grader"

    sent = json.dumps(upstream.chats)
    # Asked on the fixed day, whatever today is.
    assert "Today is June 1, 2026" in sent
    # The sponsor read that SponsorBlock marked never reaches a model.
    assert "code RICE" not in sent
    # The follow-up went to the model with the scripted conversation.
    follow_up = next(
        chat
        for chat in upstream.chats
        if chat.get("stream") and "And then" in str(chat)
    )
    said = [message["content"] for message in follow_up["messages"]]
    assert "Six and a half minutes." in said
    # Each model has its own recording.
    recorded = sorted(path.name for path in (tmp_path / "rec").iterdir())
    assert recorded == ["assistant.chat.json", "embedder.embed.npy", "grader.chat.json"]

    # Replayed without a provider: the same result, cost and timing included.
    assert _ask_run(golden, tmp_path / "rec") == first


def test_a_judge_that_gives_no_grading_is_asked_once_more(golden, tmp_path):
    upstream = _Model()
    upstream.judge_rambles = 1
    result = _ask_run(golden, tmp_path / "rec", upstream)
    assert result["questions"]["rice"]["judge"]["verdict"] == "right"
    assert result["metrics"]["judged"]["read"] == 1.0
    graded = [c for c in upstream.chats if "You grade" in c["messages"][0]["content"]]
    again = [c for c in graded if "JSON object only" in c["messages"][-1]["content"]]
    assert len(graded) == 4 and len(again) == 1
    # Both replies are in the recording: the replay grades the same way.
    assert _ask_run(golden, tmp_path / "rec") == result


def test_an_answer_the_judge_never_grades_is_counted_as_ungraded(golden, tmp_path):
    upstream = _Model()
    upstream.judge_rambles = 2
    result = _ask_run(golden, tmp_path / "rec", upstream)
    assert result["questions"]["rice"]["judge"] is None
    assert result["metrics"]["answers"]["score"] == 1.0
    assert result["metrics"]["judged"]["n"] == 2
    assert result["metrics"]["judged"]["read"] == 0.6667
    assert "no usable grading for some answers" in report.render([result])
    assert "`assistant` 33%" in report.render([result])


@pytest.mark.parametrize(
    ("answerable", "declined", "verdict"),
    [
        (False, True, "right"),
        # No reply at all is not a decline: an error, or the wrong route.
        (False, False, "wrong"),
        (True, True, "wrong"),
        (True, False, "wrong"),
    ],
)
def test_a_turn_the_model_did_not_write_is_right_only_as_a_decline(
    answerable, declined, verdict
):
    question = _question(answerable=answerable)
    graded = judge.unread(question, declined=declined)
    assert graded["verdict"] == verdict and graded["declines"] is declined


def test_a_changed_prompt_makes_an_ask_recording_stale(golden, tmp_path, monkeypatch):
    _ask_run(golden, tmp_path / "rec", _Model())
    monkeypatch.setattr(ask, "TODAY", ask.TODAY.replace(day=2))
    with pytest.raises(StaleRecording, match="assistant"):
        _ask_run(golden, tmp_path / "rec")


def test_another_sample_asks_the_tested_model_again_and_no_other(golden, tmp_path):
    upstream = _Model()
    _ask_run(golden, tmp_path / "rec", upstream)
    asked = len(upstream.chats)
    graded = sum(1 for chat in upstream.chats if chat["model"] == "grader")

    # As a comparison keeps them: beside what the cache already holds.
    _ask_run(golden, tmp_path / "rec", upstream, sample=1, prune=False)
    again = upstream.chats[asked:]
    # Every request to the assistant is made again; the judge has seen these
    # answers (the scripted model repeats itself) and is not asked twice.
    assert {chat["model"] for chat in again} == {"assistant"}
    assert len(again) == asked - graded

    # Both samples are in the recording: each replays.
    _ask_run(golden, tmp_path / "rec", sample=1)
    _ask_run(golden, tmp_path / "rec")


def test_a_refusal_is_recorded_and_an_outage_is_not(golden, tmp_path):
    # 400: this model will not take the request. That is its answer.
    upstream = _Model()
    upstream.fail_with = [400]
    refused = _ask_run(golden, tmp_path / "refused", upstream)
    assert _ask_run(golden, tmp_path / "refused") == refused

    # 500 on every try: the endpoint's trouble, so the run fails and nothing
    # is scored or kept as the model's answer.
    upstream = _Model()
    upstream.fail_with = [500] * 50
    with pytest.raises(RuntimeError, match="provider failed"):
        _ask_run(golden, tmp_path / "down", upstream)


def test_a_shared_cache_keeps_what_another_run_saved(tmp_path):
    def reply(text: str) -> dict:
        return {"status": 200, "body": {"choices": [{"message": {"content": text}}]}}

    one = Deck(tmp_path, "m").of("m")
    two = Deck(tmp_path, "m").of("m")
    one._replies["a"] = reply("from one")
    two._replies["b"] = reply("from two")
    one.save(prune=False)
    two.save(prune=False)
    assert set(json.loads((tmp_path / "m.chat.json").read_text())) == {"a", "b"}
    # A gated recording holds only what its run asked for.
    two.save()
    assert not (tmp_path / "m.chat.json").exists()


def test_a_recording_that_fails_to_save_leaves_the_old_one_whole(tmp_path, monkeypatch):
    deck = Deck(tmp_path, "m").of("m")
    deck._replies["a"] = {"status": 200, "body": {}}
    deck._vectors["v"] = np.ones(3, dtype=np.float16)
    deck.save(prune=False)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    assert set(before) == {"m.chat.json", "m.embed.npy"}

    def full_disk(file, rows):
        # The disk fills part way through the file.
        if isinstance(file, str | Path):
            Path(file).write_bytes(b"\x93NUMPY")
        else:
            file.write(b"\x93NUMPY")
        raise OSError("no space left on device")

    monkeypatch.setattr(np, "save", full_disk)
    deck._vectors["w"] = np.zeros(3, dtype=np.float16)
    with pytest.raises(OSError):
        deck.save(prune=False)
    # Another run reading it now reads what was there, and nothing is left over.
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_recording_another_model_keeps_the_first_ones_recording(
    golden, tmp_path, monkeypatch
):
    monkeypatch.setattr(cassette, "CASSETTES", tmp_path)
    first = _ask_run(golden, cassette.recorded("ask", "assistant"), _Model())
    # Another model answers otherwise, so the judge is asked about other
    # answers: in one folder, saving this run would drop what the first one
    # asked the judge.
    other = _ask_run(
        golden, cassette.recorded("ask", "org/hasty"), _Model(), model="org/hasty"
    )
    assert other["questions"]["rice"]["judge"]["verdict"] == "wrong"
    assert cassette.recorded("ask", "org/hasty") == tmp_path / "ask" / "org-hasty"
    assert _ask_run(golden, cassette.recorded("ask", "assistant")) == first


def test_the_judge_is_scored_on_the_marked_answers(golden, tmp_path):
    setup = Setup(base_url=BASE_URL, embed_model="embedder")
    with _Model().client() as live:
        deck = Deck(tmp_path, "grader", live=live)
        with harness.scratch_library() as session:
            result = ask.evaluate_judge(session, golden, deck, "grader", setup)
    case = result["cases"]["rice-wrong"]
    assert case["agrees"] == {
        "verdict": True,
        "declines": True,
        "unsupported": True,
        "facts": True,
    }
    assert result["metrics"]["agreement"] == 1.0
    assert "## Judge agreement" in report.render([result])


def test_a_judge_case_must_cite_a_video_among_its_excerpts(golden, tmp_path):
    case = JudgeCase(
        id="c", question="rice", answer="Three knots [@lib-knots].", verdict=("wrong",)
    )
    broken = dataset.Dataset(
        golden.videos,
        golden.queries,
        golden.ask_channels,
        golden.ask_questions,
        (case,),
    )
    setup = Setup(base_url=BASE_URL, embed_model="embedder")
    with _Model().client() as live, harness.scratch_library() as session:
        deck = Deck(tmp_path, "grader", live=live)
        with pytest.raises(ValueError, match="no passage of lib-knots"):
            ask.evaluate_judge(session, broken, deck, "grader", setup)


def test_the_ask_report_names_what_went_wrong(golden, tmp_path):
    result = _ask_run(golden, tmp_path / "rec", _Model())
    rice = result["questions"]["rice"]
    rice |= {"judge": rice["judge"] | {"verdict": "partly"}, "missing": ["Twelve"]}
    result["questions"]["then"]["judge"] = None
    result["questions"]["capital"] |= {"route_ok": False, "routed": ["Test Kitchen"]}
    text = report.render([result])
    assert "## Ask quality" in text
    assert "`assistant` lost points on: " in text
    assert "`rice` (partly; 1 fact(s) not stated)" in text
    assert "`then` (not graded)" in text
    assert "`capital` (sent to Test Kitchen)" in text
    # A full mark is not listed, whatever wording it used.
    assert "`panco`" not in text.split("lost points on")[1]
