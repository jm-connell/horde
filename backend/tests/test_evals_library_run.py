"""Testing models on a written test set: one result per model and job, the
keys kept with the report, a failing job that does not stop the others, and
the ``python -m evals library run`` entry point."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from evals import __main__ as cli
from evals import tomlw
from evals.library import run, writer
from evals.library import spec as spec_mod
from evals.library.spec import RunSpec, SampleVideo

CAPTIONS = (
    "So you cut into the loaf and it's gummy. Nine times out of ten that's an "
    "underproofed dough. Do the poke test: flour a finger and press in about a "
    "centimetre. Second cause is a weak starter that is not doubling within six "
    "hours. Third is hydration, going from sixty five to seventy five percent. "
    "Okay now let's talk about shaping the loaf with a bench scraper and tension. "
    "Finally the bake itself in a dutch oven at two hundred and fifty degrees. "
    + " ".join(f"Rest {n} keeps the dough covered on the counter." for n in range(60))
)

KEYS: dict[str, Any] = {
    "facts": [["poke test"], ["weak starter", "starter"], ["seventy five percent"]],
    "subjects": [["sourdough", "loaf"], ["hydration"]],
    "parts": [
        {"at": "Okay now let's talk about shaping", "about": ["shaping"]},
        {"at": "Finally the bake itself", "about": ["bake", "dutch oven"]},
    ],
    "searches": {
        "describes": "gummy bread crumb problems",
        "captions_only": "poke test with a floured finger",
    },
    "questions": [
        {
            "q": "How do you tell if the dough is proofed?",
            "reference": "Do the poke test: press a floured finger in about a centimetre.",
            "facts": [{"says": "The poke test", "any": ["poke test"]}],
        }
    ],
}


def _test_set(folder: Path) -> Path:
    """A written test set of two videos, as ``write_test_set`` leaves it."""
    videos = [
        SampleVideo(
            id="v1",
            title="Why Your Sourdough Is Dense",
            channel="Crumb Theory",
            description="Three fixes for a tight crumb.",
            tags=("baking", "bread"),
            captions=CAPTIONS,
            duration_sec=900.0,
            published="2025-03-01",
        ),
        SampleVideo(
            id="v2",
            title="Starter From Scratch",
            channel="Other Channel",
            description="Day one of a new starter.",
            tags=("baking",),
            captions=CAPTIONS,
            duration_sec=200.0,
            published="2025-04-01",
        ),
    ]
    kept = []
    for video in videos:
        keys, _ = writer.check_keys(video, KEYS)
        assert keys is not None
        kept.append((video, keys))
    tables = writer.tables_for(kept)
    for relative, doc in tables.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tomlw.dumps(doc), encoding="utf-8")
    about = {
        "writer_model": "writer/model",
        "counts": {
            "summary": 2,
            "tags": len(tables["tags.toml"]["video"]),
            "chapters": len(tables["chapters.toml"]["video"]),
            "search": len(tables["queries.toml"]["query"]),
            "ask": len(tables["ask/questions.toml"]["question"]),
        },
    }
    (folder / "about.json").write_text(json.dumps(about), encoding="utf-8")
    return folder


def _vector(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode()).digest()
    return [b / 255 for b in digest[:16]]


def _content(payload: dict[str, Any]) -> str:
    """A plausible reply to a chat request, by what it asks for."""
    asked = json.dumps(payload["messages"]).lower()
    if payload.get("response_format") or "json" in asked:
        if "chapter" in asked:
            return json.dumps({"chapters": [{"start": 0, "title": "Start"}]})
        if "search" in asked or "quer" in asked:
            return json.dumps({"queries": ["sourdough crumb"]})
        return json.dumps({"tags": ["sourdough", "baking"]})
    return "A dense loaf is usually underproofed: do the poke test."


def _provider(
    seen: list[dict[str, Any]],
    *,
    fail: str | None = None,
    fail_after: int | None = None,
    key: list[str] | None = None,
    cost: float | None = 0.001,
) -> httpx.Client:
    """An OpenAI-compatible endpoint with canned replies. ``fail``: a chat
    request whose messages hold this text gets a 500; ``fail_after``: every
    request after that many gets one. ``cost``: what each reply says it cost
    (None: it says nothing, as providers other than OpenRouter)."""

    def handle(request: httpx.Request) -> httpx.Response:
        if key is not None:
            key.append(request.headers.get("authorization", ""))
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        payload = json.loads(request.content)
        seen.append(payload)
        if fail_after is not None and len(seen) > fail_after:
            return httpx.Response(500, json={"error": {"message": "upstream broke"}})
        usage: dict[str, Any] = {"total_tokens": 50}
        if cost is not None:
            usage["cost"] = cost
        if request.url.path.endswith("/embeddings"):
            texts = payload["input"]
            texts = [texts] if isinstance(texts, str) else texts
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"index": n, "embedding": _vector(t)}
                        for n, t in enumerate(texts)
                    ],
                    "usage": usage,
                },
            )
        if fail and fail in json.dumps(payload["messages"]):
            return httpx.Response(500, json={"error": {"message": "upstream broke"}})
        if payload.get("stream"):
            chunks: list[dict[str, Any]] = [
                {"choices": [{"delta": {"content": _content(payload)}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage},
            ]
            lines = [f"data: {json.dumps(c)}" for c in chunks] + ["data: [DONE]"]
            return httpx.Response(
                200,
                content=("\n\n".join(lines) + "\n\n").encode(),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": _content(payload)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage,
            },
        )

    return httpx.Client(
        base_url="https://chat.test/v1", transport=httpx.MockTransport(handle)
    )


def _spec(tmp_path: Path, setting: str, models: tuple[str, ...]) -> RunSpec:
    return RunSpec(
        setting=setting,
        models=models,
        chat_base_url="https://chat.test/v1",
        embed_base_url="",
        embed_model="embed/model",
        judge_model=None,
        summary_length=None,
        test_set=_test_set(tmp_path / "test-set"),
        out=tmp_path / "report.json",
    )


def test_background_run_reports_every_task_per_model(tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    spec = _spec(tmp_path, "background", ("m1", "m2"))
    report = run.run_tests(spec, events.append, live=_provider(seen))
    jobs = {"summary", "tags", "chapters", "duplicates", "discovery"}
    assert set(report["results"]) == {"m1", "m2"}
    for model in ("m1", "m2"):
        assert set(report["results"][model]) == jobs
        assert report["results"][model]["summary"]["model"] == model
        for job in jobs:
            assert "metrics" in report["results"][model][job], job
        assert report["cost_usd"][model] > 0
        assert report["seconds"][model] >= 0
    assert {p["model"] for p in seen} >= {"m1", "m2"}
    assert json.loads(spec.out.read_text()) == report
    assert report["setting"] == "background"
    assert report["models"] == ["m1", "m2"]
    assert report["test_set"]["writer_model"] == "writer/model"
    steps = [e for e in events if e["event"] == "progress"]
    assert steps[-1]["done"] == steps[-1]["total"] == 10


def test_report_keeps_a_copy_of_the_keys(tmp_path: Path) -> None:
    spec = _spec(tmp_path, "embedding", ("embed/one",))
    written = (spec.test_set / "queries.toml").read_text()
    report = run.run_tests(spec, lambda _: None, live=_provider([]))
    shutil.rmtree(spec.test_set)
    kept = json.loads(spec.out.read_text())
    assert kept["keys"]["queries.toml"] == written
    assert "ask/questions.toml" in kept["keys"]
    assert "about.json" not in kept["keys"]
    assert set(report["results"]["embed/one"]) == {"search"}


def test_a_failing_task_does_not_stop_the_others(tmp_path: Path) -> None:
    spec = _spec(tmp_path, "background", ("m1",))
    # The summary prompt names the summary; no other job's prompt does.
    report = run.run_tests(spec, lambda _: None, live=_provider([], fail="ummar"))
    results = report["results"]["m1"]
    assert "upstream broke" in results["summary"]["error"]
    assert "error" not in results["tags"]
    assert "metrics" in results["tags"]


def test_a_test_set_job_with_no_keys_is_skipped(tmp_path: Path) -> None:
    spec = _spec(tmp_path, "background", ("m1",))
    about = json.loads((spec.test_set / "about.json").read_text())
    about["counts"]["chapters"] = 0
    (spec.test_set / "about.json").write_text(json.dumps(about))
    report = run.run_tests(spec, lambda _: None, live=_provider([]))
    assert report["results"]["m1"]["chapters"] == {
        "skipped": "The test set has no chapter keys."
    }


def test_a_run_where_every_job_fails_is_an_error(tmp_path: Path) -> None:
    spec = _spec(tmp_path, "background", ("m1",))
    with pytest.raises(RuntimeError, match="upstream broke"):
        run.run_tests(spec, lambda _: None, live=_provider([], fail_after=0))
    assert not spec.out.exists()


def test_cost_events_are_printed_even_when_a_model_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _spec(tmp_path, "background", ("m1",))
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(
        json.dumps(
            {
                "kind": "run",
                "setting": "background",
                "models": ["m1"],
                "chat_base_url": spec.chat_base_url,
                "embed_base_url": "",
                "embed_model": spec.embed_model,
                "judge_model": None,
                "summary_length": None,
                "test_set": str(spec.test_set),
                "out": str(spec.out),
            }
        )
    )
    # One answer, then nothing: every job fails after spending something.
    monkeypatch.setattr(
        spec_mod, "chat_client", lambda _url: _provider([], fail_after=1)
    )
    assert cli.main(["library", "run", "--spec", str(spec_file)]) == 1
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    costs = [e for e in events if e["event"] == "cost"]
    assert costs and all(e["model"] == "m1" for e in costs)
    assert sum(e["cost_usd"] for e in costs) > 0
    assert events[-1]["event"] == "error"
    assert "upstream broke" in events[-1]["detail"]


def test_cost_is_reported_as_each_reply_arrives(tmp_path: Path) -> None:
    # A cancel kills the run at once: what each reply cost must already be
    # reported, not added up when its job ends.
    spec = _spec(tmp_path, "background", ("m1",))
    events: list[dict[str, Any]] = []
    reported: list[float] = []
    inner = _provider([])

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            reported.append(sum(e["cost_usd"] for e in events if e["event"] == "cost"))
        return inner._transport.handle_request(request)

    live = httpx.Client(
        base_url="https://chat.test/v1", transport=httpx.MockTransport(handle)
    )
    report = run.run_tests(spec, events.append, live=live)
    # Every request costs 0.001 (``_provider``).
    assert len(reported) > 10
    assert reported == pytest.approx([0.001 * n for n in range(len(reported))])
    costs = [e for e in events if e["event"] == "cost"]
    assert sum(e["cost_usd"] for e in costs) == pytest.approx(report["cost_usd"]["m1"])


def test_a_models_cost_is_its_own_spend(tmp_path: Path) -> None:
    # Not the embedding model finding its passages, nor a judge grading its
    # answers: the recommendation picks the cheapest on this number.
    seen: list[dict[str, Any]] = []
    spec = _spec(tmp_path, "assistant", ("a1",))
    report = run.run_tests(spec, lambda _: None, live=_provider(seen))
    by_model = [p.get("model") for p in seen]
    assert "embed/model" in by_model
    assert report["cost_usd"]["a1"] == pytest.approx(0.001 * by_model.count("a1"))


def test_a_provider_that_reports_no_cost_leaves_it_unknown(tmp_path: Path) -> None:
    spec = _spec(tmp_path, "background", ("m1",))
    report = run.run_tests(spec, lambda _: None, live=_provider([], cost=None))
    assert report["cost_usd"] == {"m1": None}


def test_keys_come_from_the_environment_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _spec(tmp_path, "embedding", ("embed/one",))
    sent: list[str] = []
    real = spec_mod.live_client

    def client(base_url: str, key: str) -> httpx.Client:
        built = real(base_url, key)
        fake = _provider([], key=sent)
        return httpx.Client(
            base_url=built.base_url, headers=built.headers, transport=fake._transport
        )

    monkeypatch.setattr(spec_mod, "live_client", client)
    monkeypatch.setenv(spec_mod.KEY_ENV, "sk-from-env")
    run.run_tests(spec, lambda _: None)
    assert sent and set(sent) == {"Bearer sk-from-env"}
    assert "sk-from-env" not in spec.out.read_text()


def test_a_separate_embedding_endpoint_gets_its_own_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _spec(tmp_path, "embedding", ("embed/one",))
    spec = RunSpec(**(spec.__dict__ | {"embed_base_url": "https://embed.test/v1"}))
    sent: dict[str, list[str]] = {}
    real = spec_mod.live_client

    def client(base_url: str, key: str) -> httpx.Client:
        built = real(base_url, key)
        fake = _provider([], key=sent.setdefault(base_url, []))
        return httpx.Client(
            base_url=built.base_url, headers=built.headers, transport=fake._transport
        )

    monkeypatch.setattr(spec_mod, "live_client", client)
    monkeypatch.setenv(spec_mod.KEY_ENV, "sk-chat")
    monkeypatch.setenv(spec_mod.EMBED_KEY_ENV, "sk-embed")
    run.run_tests(spec, lambda _: None)
    assert set(sent["https://embed.test/v1"]) == {"Bearer sk-embed"}
    assert "Bearer sk-chat" not in sent.get("https://embed.test/v1", [])


def test_without_an_embedding_model_ask_and_categories_are_skipped(
    tmp_path: Path,
) -> None:
    # Ask finds its passages, and categories file videos, with the embedding
    # model: with none set, they would only fail.
    spec = replace(_spec(tmp_path, "assistant", ("a1",)), embed_model="")
    report = run.run_tests(spec, lambda _: None, live=_provider([]))
    results = report["results"]["a1"]
    skipped = {"skipped": "No embedding model is set (Settings → AI)."}
    assert results["ask"] == skipped
    assert results["categories"] == skipped
    assert "skipped" not in results["help"]


def test_without_an_embedding_model_the_judge_still_grades_answers_about_horde(
    tmp_path: Path,
) -> None:
    seen: list[dict[str, Any]] = []
    spec = replace(
        _spec(tmp_path, "assistant", ("a1",)), embed_model="", judge_model="j/udge"
    )
    report = run.run_tests(spec, lambda _: None, live=_provider(seen))
    graded = [p for p in seen if p.get("model") == "j/udge"]
    assert graded
    assert all("Answer key." in json.dumps(p["messages"]) for p in graded)
    assert report["results"]["a1"]["help"]["judge_model"] == "j/udge"


def test_a_help_job_the_provider_failed_pays_no_judge(tmp_path: Path) -> None:
    # The job fails whatever the judge says: grading what it got is money
    # spent on a result nobody sees.
    seen: list[dict[str, Any]] = []
    spec = replace(
        _spec(tmp_path, "assistant", ("a1",)), embed_model="", judge_model="j/udge"
    )
    with pytest.raises(RuntimeError, match="provider failed"):
        run.run_tests(
            spec, lambda _: None, live=_provider(seen, fail="make the subtitles bigger")
        )
    assert any(p.get("model") == "a1" for p in seen)
    assert not [p for p in seen if p.get("model") == "j/udge"]
