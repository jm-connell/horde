"""The model tests API: admin only; a test set or a run is refused before
anything is queued when it cannot start; the estimate changes nothing; a
run's report is served and deleting a run removes it."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlmodel import Session, select

from app.models import ModelTestKind, ModelTestRun, ModelTestStatus, Video
from app.services import app_settings
from app.services.model_tests import choices, estimate, store
from evals import judge as eval_judge
from evals.library import writer as eval_writer
from tests.sql_race import after_first_read

OPENROUTER = "https://openrouter.ai/api/v1"
BACKGROUND = {"setting": "background", "models": ["m/one"]}

ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("get", "/api/model-tests", None),
    ("get", "/api/model-tests/test-set", None),
    ("post", "/api/model-tests/test-set", {"writer_model": "w"}),
    ("post", "/api/model-tests/estimate", {"runs": [BACKGROUND]}),
    ("post", "/api/model-tests/runs", {"runs": [BACKGROUND]}),
    ("get", "/api/model-tests/runs/1", None),
    ("post", "/api/model-tests/runs/1/cancel", None),
    ("delete", "/api/model-tests/runs/1", None),
]


@pytest.fixture
def openrouter() -> None:
    app_settings.save({"ai": {"base_url": OPENROUTER, "api_key": "sk-chat"}})


def _about(**counts: int) -> dict[str, Any]:
    return {
        "writer_model": "openai/gpt-6.1-terra",
        "written_at": "2026-12-06T10:00:00+00:00",
        "sampled": 3,
        "videos": [{"id": "1", "title": "Bread", "channel": "Bakes"}],
        "dropped": [{"video": "2", "title": "Cake", "reason": "too short"}],
        "cost_usd": 0.21,
        "counts": {
            "summary": 1,
            "tags": 1,
            "chapters": 1,
            "search": 2,
            "ask": 2,
            **counts,
        },
        "caption_chars": 9000,
    }


def _test_set() -> None:
    folder = store.test_set_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "about.json").write_text(json.dumps(_about()))


def _runs(session: Session) -> list[ModelTestRun]:
    session.expire_all()
    return list(session.exec(select(ModelTestRun)).all())


def _done_run(session: Session, report: dict[str, Any] | None) -> int:
    row = ModelTestRun(
        kind=ModelTestKind.background,
        status=ModelTestStatus.done,
        models=json.dumps(["m/one", "m/two"]),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    assert row.id is not None
    if report is not None:
        path = store.report_path(row.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report))
    return row.id


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_member_gets_403_everywhere(
    member_client: Any, method: str, path: str, body: dict[str, Any] | None
) -> None:
    kwargs = {"json": body} if body is not None else {}
    response = getattr(member_client, method)(path, **kwargs)
    assert response.status_code == 403


def test_write_test_set_without_captions_is_refused(
    client: Any, session: Session, openrouter: None, add_video: Any
) -> None:
    add_video(title="no captions")
    response = client.post(
        "/api/model-tests/test-set", json={"writer_model": "openai/gpt-6.1-terra"}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "model_tests_no_captions"
    assert _runs(session) == []


def test_write_test_set_queues_a_job_with_its_estimate(
    client: Any, session: Session, openrouter: None, add_video: Any
) -> None:
    _captioned(add_video, words=400)
    response = client.post(
        "/api/model-tests/test-set",
        json={"writer_model": "w/riter", "sample_size": 10},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "test_set"
    assert body["status"] == "queued"
    assert body["models"] == ["w/riter"]
    assert body["sample_size"] == 10
    (row,) = _runs(session)
    assert row.writer_model == "w/riter"


def test_ai_off_is_refused(client: Any, session: Session) -> None:
    app_settings.save({"ai": {"enabled": False}})
    response = client.post("/api/model-tests/runs", json={"runs": [BACKGROUND]})
    assert response.status_code == 400
    assert response.json()["code"] == "model_tests_ai_off"
    assert _runs(session) == []


def test_run_before_a_test_set_is_refused(
    client: Any, session: Session, openrouter: None
) -> None:
    response = client.post("/api/model-tests/runs", json={"runs": [BACKGROUND]})
    assert response.status_code == 409
    assert response.json()["code"] == "model_tests_no_test_set"
    assert _runs(session) == []


def test_a_start_can_write_the_test_set_first(
    client: Any, session: Session, openrouter: None, add_video: Any
) -> None:
    _captioned(add_video, words=400)
    response = client.post(
        "/api/model-tests/runs",
        json={
            "write": {"writer_model": "w/riter", "sample_size": 30},
            "runs": [BACKGROUND],
        },
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["kind"] for item in items] == ["test_set", "background"]
    assert items[0]["models"] == ["w/riter"] and items[0]["sample_size"] == 30
    # Queued in that order: the worker takes the oldest first.
    assert [row.kind for row in sorted(_runs(session), key=lambda r: r.id or 0)] == [
        ModelTestKind.test_set,
        ModelTestKind.background,
    ]


def test_a_start_that_writes_needs_a_captioned_video(
    client: Any, session: Session, openrouter: None, add_video: Any
) -> None:
    add_video(title="no captions")
    response = client.post(
        "/api/model-tests/runs",
        json={"write": {"writer_model": "w/riter"}, "runs": [BACKGROUND]},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "model_tests_no_captions"
    assert _runs(session) == []


def test_runs_after_a_write_are_estimated_on_its_sample(
    client: Any, session: Session, openrouter: None, serve_ai: Any, add_video: Any
) -> None:
    serve_ai(_catalog)
    _captioned(add_video, words=4_000)
    write = {"writer_model": "w/riter", "sample_size": 30}

    def background(body: dict[str, Any]) -> float:
        response = client.post("/api/model-tests/estimate", json=body)
        assert response.status_code == 200, response.text
        (line,) = [
            line for line in response.json()["lines"] if line["setting"] == "background"
        ]
        return float(line["low_usd"])

    # With no test set, a run alone counts only the built-in jobs.
    alone = background({"runs": [BACKGROUND]})
    planned = background({"write": write, "runs": [BACKGROUND]})
    assert planned > alone
    started = client.post(
        "/api/model-tests/runs", json={"write": write, "runs": [BACKGROUND]}
    )
    assert started.status_code == 200, started.text
    (run,) = [row for row in _runs(session) if row.kind == ModelTestKind.background]
    assert run.estimate_low_usd == pytest.approx(planned)


def test_five_models_are_refused(client: Any, openrouter: None) -> None:
    runs = [{"setting": "background", "models": [f"m/{n}" for n in range(5)]}]
    response = client.post("/api/model-tests/runs", json={"runs": runs})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "models", [["m/one", "m/one"], ["m/one", " m/one "], ["m/one", "  "]]
)
def test_a_blank_or_repeated_model_is_refused(
    client: Any, session: Session, openrouter: None, models: list[str]
) -> None:
    # The run would fail at once in the engine, after the job was queued.
    _test_set()
    runs = [{"setting": "background", "models": models}]
    response = client.post("/api/model-tests/runs", json={"runs": runs})
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert _runs(session) == []


def test_a_blank_writer_is_refused(client: Any, openrouter: None) -> None:
    response = client.post(
        "/api/model-tests/test-set", json={"writer_model": "   ", "sample_size": 10}
    )
    assert response.status_code == 422


def test_runs_are_queued_one_per_setting_with_the_judge_on_the_assistant(
    client: Any, session: Session, openrouter: None
) -> None:
    _test_set()
    response = client.post(
        "/api/model-tests/runs",
        json={
            "runs": [BACKGROUND, {"setting": "assistant", "models": ["a/one"]}],
            "judge_model": "j/udge",
        },
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [(r["kind"], r["models"], r["judge_model"]) for r in items] == [
        ("background", ["m/one"], None),
        ("assistant", ["a/one"], "j/udge"),
    ]
    assert len(_runs(session)) == 2


def test_the_assistant_run_takes_the_default_judge(
    client: Any, session: Session, openrouter: None
) -> None:
    _test_set()
    response = client.post(
        "/api/model-tests/runs",
        json={"runs": [{"setting": "assistant", "models": ["a/one"]}]},
    )
    assert response.status_code == 200, response.text
    (run,) = response.json()["items"]
    assert run["judge_model"] == choices.JUDGE_ON_OPENROUTER == eval_judge.MODEL


def test_a_hard_budget_refuses_runs(
    client: Any, session: Session, openrouter: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _test_set()
    from app.services.ai import cost_ledger

    def blocked() -> None:
        raise cost_ledger.OpenRouterBudgetExceeded("AI weekly budget of $1 exceeded")

    monkeypatch.setattr(cost_ledger, "assert_budget_allows", blocked)
    response = client.post("/api/model-tests/runs", json={"runs": [BACKGROUND]})
    assert response.status_code == 409
    assert response.json()["code"] == "ai_budget_exceeded"
    assert "weekly budget" in response.json()["detail"]
    assert _runs(session) == []


def test_estimate_changes_nothing(
    client: Any, session: Session, openrouter: None, add_video: Any
) -> None:
    _test_set()
    _captioned(add_video, words=400)
    before = sorted(p.relative_to(store.root()) for p in store.root().rglob("*"))
    response = client.post(
        "/api/model-tests/estimate",
        json={
            "write": {"writer_model": "w/riter", "sample_size": 10},
            "runs": [BACKGROUND],
        },
    )
    assert response.status_code == 200, response.text
    assert _runs(session) == []
    assert sorted(p.relative_to(store.root()) for p in store.root().rglob("*")) == (
        before
    )


def _catalog(request: httpx.Request) -> httpx.Response:
    if not request.url.path.endswith("/models"):
        return httpx.Response(404)
    return httpx.Response(
        200,
        json={
            "data": [
                {
                    "id": "m/one",
                    "pricing": {"prompt": "0.000001", "completion": "0.000002"},
                },
                {
                    "id": "w/riter",
                    "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                },
            ]
        },
    )


def test_estimate_prices_from_the_catalog(
    client: Any, session: Session, openrouter: None, serve_ai: Any, add_video: Any
) -> None:
    serve_ai(_catalog)
    _test_set()
    _captioned(add_video, words=400)
    response = client.post(
        "/api/model-tests/estimate",
        json={
            "write": {"writer_model": "w/riter", "sample_size": 10},
            "runs": [
                {"setting": "background", "models": ["m/one", "not/listed"]},
            ],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    lines = {(line["setting"], line["model"]): line for line in body["lines"]}
    assert set(lines) == {
        ("test_set", "w/riter"),
        ("background", "m/one"),
        ("background", "not/listed"),
    }
    assert lines[("background", "m/one")]["low_usd"] > 0
    assert lines[("test_set", "w/riter")]["low_usd"] > 0
    unknown = lines[("background", "not/listed")]
    assert unknown["low_usd"] is None
    assert unknown["reason"] == estimate.UNKNOWN_MODEL
    priced = [line for line in body["lines"] if line["low_usd"] is not None]
    assert body["low_usd"] == pytest.approx(sum(line["low_usd"] for line in priced))
    assert body["high_usd"] >= body["low_usd"]


def test_estimate_prices_each_model_as_openrouter_routes_it(
    client: Any, session: Session, openrouter: None, serve_ai: Any, add_video: Any
) -> None:
    # m/one's providers charge 1 and 2 times its listed price; m/two's cannot
    # be read, so it stays at its listed price, the same as m/one's.
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/endpoints"):
            asked.append(path)
            if "m/two" in path:
                return httpx.Response(503)
            listed = 1 if "m/one" in path else 3
            rows = [
                {
                    "status": 0,
                    "pricing": {
                        "prompt": f"{n * listed / 1e6:.10f}",
                        "completion": f"{n * listed * 2 / 1e6:.10f}",
                    },
                }
                for n in (1, 2)
            ]
            return httpx.Response(200, json={"data": {"endpoints": rows}})
        if not path.endswith("/models"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": m,
                        "pricing": {"prompt": "0.000001", "completion": "0.000002"},
                    }
                    for m in ("m/one", "m/two")
                ]
                + [
                    {
                        "id": "w/riter",
                        "pricing": {"prompt": "0.000003", "completion": "0.000006"},
                    }
                ]
            },
        )

    serve_ai(handle)
    _test_set()
    _captioned(add_video, words=400)
    response = client.post(
        "/api/model-tests/estimate",
        json={
            "write": {"writer_model": "w/riter", "sample_size": 10},
            "runs": [{"setting": "background", "models": ["m/one", "m/two"]}],
        },
    )
    assert response.status_code == 200, response.text
    lines = {line["model"]: line for line in response.json()["lines"]}
    # Weighted by 1/price²: 1.2 times the listed price.
    assert lines["m/one"]["low_usd"] == pytest.approx(
        1.2 * lines["m/two"]["low_usd"], rel=1e-3
    )
    assert sorted(asked) == [
        "/api/v1/models/m/one/endpoints",
        "/api/v1/models/m/two/endpoints",
        "/api/v1/models/w/riter/endpoints",
    ]


def test_the_assistant_estimate_follows_the_embedding_model(
    client: Any, serve_ai: Any
) -> None:
    # Without an embedding model Ask is skipped, so the judge grades only the
    # answers about Horde and the asker's own things.
    serve_ai(_catalog)
    _test_set()
    judge: dict[str, float] = {}
    for embed_model in ("", "e/mbed"):
        app_settings.save(
            {
                "ai": {
                    "base_url": OPENROUTER,
                    "api_key": "sk-chat",
                    "embed_model": embed_model,
                }
            }
        )
        response = client.post(
            "/api/model-tests/estimate",
            json={
                "runs": [{"setting": "assistant", "models": ["m/one"]}],
                "judge_model": "m/one",
            },
        )
        assert response.status_code == 200, response.text
        lines = response.json()["lines"]
        assert [line["role"] for line in lines] == ["tested", "judge"]
        judge[embed_model] = lines[1]["low_usd"]
    assert 0 < judge[""] < judge["e/mbed"]


def test_a_model_the_provider_does_not_list_is_refused(
    client: Any, session: Session, openrouter: None, serve_ai: Any, add_video: Any
) -> None:
    # OpenRouter answers an unknown model with a 400, which reads as the
    # model's own refusal: the run would end "done" with every score at 0.
    serve_ai(_catalog)
    _test_set()
    _captioned(add_video, words=400)
    refused = [
        (
            "/api/model-tests/runs",
            {"runs": [{"setting": "background", "models": ["m/one", "not/listed"]}]},
            "not/listed",
        ),
        (
            "/api/model-tests/runs",
            {
                "runs": [{"setting": "assistant", "models": ["m/one"]}],
                "judge_model": "no/judge",
            },
            "no/judge",
        ),
        ("/api/model-tests/test-set", {"writer_model": "w/ritr"}, "w/ritr"),
    ]
    for path, body, model in refused:
        response = client.post(path, json=body)
        assert response.status_code == 409, response.text
        assert response.json()["code"] == "model_tests_unknown_model"
        assert model in response.json()["detail"]
    assert _runs(session) == []


def test_a_run_without_any_price_stores_no_estimate(
    client: Any, session: Session, serve_ai: Any
) -> None:
    # A provider that publishes no prices: a stored 0 would read as "free".
    app_settings.save({"ai": {"base_url": "http://llm.lan:8000/v1", "api_key": "k"}})
    serve_ai(lambda request: httpx.Response(404))
    _test_set()
    response = client.post("/api/model-tests/runs", json={"runs": [BACKGROUND]})
    assert response.status_code == 200, response.text
    (item,) = response.json()["items"]
    assert item["estimate_low_usd"] is None
    assert item["estimate_high_usd"] is None


def test_overview_has_the_test_set_the_defaults_and_the_runs(
    client: Any, session: Session, openrouter: None
) -> None:
    _test_set()
    first = _done_run(session, None)
    second = _done_run(session, None)
    response = client.get("/api/model-tests", params={"limit": 1})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["test_set"] == {
        "written_at": "2026-12-06T10:00:00+00:00",
        "writer_model": "openai/gpt-6.1-terra",
        "videos": 1,
        "cost_usd": 0.21,
        "dropped": 1,
    }
    assert body["defaults"]["writer"] == choices.WRITER_ON_OPENROUTER
    assert body["defaults"]["judge"] == choices.JUDGE_ON_OPENROUTER
    assert set(body["defaults"]["settings"]) == {"embedding", "background", "assistant"}
    assert [r["id"] for r in body["runs"]["items"]] == [second]
    cursor = body["runs"]["next_cursor"]
    assert cursor
    more = client.get("/api/model-tests", params={"limit": 1, "cursor": cursor}).json()
    assert [r["id"] for r in more["runs"]["items"]] == [first]
    assert more["runs"]["next_cursor"] is None


def test_test_set_reads_by_video(client: Any, openrouter: None) -> None:
    assert client.get("/api/model-tests/test-set").status_code == 404
    _test_set()
    (store.test_set_dir() / "corpus").mkdir()
    (store.test_set_dir() / "corpus" / "library.toml").write_text(
        '[[video]]\nid = "1"\ntitle = "Bread"\nchannel = "Bakes"\n'
        '[video.summary]\nfacts = [["rye"]]\n'
    )
    body = client.get("/api/model-tests/test-set").json()
    assert body["writer_model"] == "openai/gpt-6.1-terra"
    assert body["dropped_videos"] == [
        {"video": "2", "title": "Cake", "reason": "too short"}
    ]
    (video,) = body["items"]
    assert (video["id"], video["title"], video["facts"]) == ("1", "Bread", [["rye"]])


def test_delete_running_is_refused_and_done_is_removed_with_its_file(
    client: Any, session: Session, openrouter: None
) -> None:
    running = ModelTestRun(kind=ModelTestKind.embedding, status=ModelTestStatus.running)
    session.add(running)
    session.commit()
    session.refresh(running)
    response = client.delete(f"/api/model-tests/runs/{running.id}")
    assert response.status_code == 409
    assert response.json()["code"] == "model_tests_running"

    done = _done_run(session, {"results": {}})
    assert client.delete(f"/api/model-tests/runs/{done}").status_code == 204
    assert not store.report_path(done).exists()
    assert [r.id for r in _runs(session)] == [running.id]
    response = client.delete(f"/api/model-tests/runs/{done}")
    assert response.status_code == 404
    assert response.json()["code"] == "model_test_not_found"


def test_a_job_the_worker_takes_as_it_is_deleted_is_kept(
    client: Any, session: Session, openrouter: None, init_db: Any
) -> None:
    # The worker starts the job between the route's read and its delete: a
    # running job must not lose its row (nothing could cancel its child).
    row = ModelTestRun(kind=ModelTestKind.embedding, models='["e1"]')
    session.add(row)
    session.commit()
    run_id = row.id

    def started() -> None:
        with Session(init_db["engine"]) as other:
            taken = other.get(ModelTestRun, run_id)
            assert taken is not None
            taken.status = ModelTestStatus.running
            other.add(taken)
            other.commit()

    with after_first_read(init_db["engine"], "model_test_runs", started):
        response = client.delete(f"/api/model-tests/runs/{run_id}")
    assert response.status_code == 409
    assert response.json()["code"] == "model_tests_running"
    assert [r.id for r in _runs(session)] == [run_id]


def _write_and_run(
    session: Session, write_status: ModelTestStatus
) -> tuple[int, int]:
    """A test-set write with ``write_status`` and a run queued after it."""
    write = ModelTestRun(kind=ModelTestKind.test_set, status=write_status)
    session.add(write)
    session.commit()
    run = ModelTestRun(kind=ModelTestKind.background, models='["m/one"]')
    session.add(run)
    session.commit()
    assert write.id is not None and run.id is not None
    return write.id, run.id


def test_deleting_a_finished_write_leaves_later_runs_queued(
    client: Any, session: Session, openrouter: None
) -> None:
    # Tidying up an old "Writing test set" row: the runs queued since test
    # the test set it wrote, which stays.
    write, run = _write_and_run(session, ModelTestStatus.done)
    assert client.delete(f"/api/model-tests/runs/{write}").status_code == 204
    session.expire_all()
    assert [(r.id, r.status) for r in _runs(session)] == [
        (run, ModelTestStatus.queued)
    ]


def test_deleting_a_queued_write_cancels_the_runs_behind_it(
    client: Any, session: Session, openrouter: None
) -> None:
    write, run = _write_and_run(session, ModelTestStatus.queued)
    assert client.delete(f"/api/model-tests/runs/{write}").status_code == 204
    session.expire_all()
    assert [(r.id, r.status) for r in _runs(session)] == [
        (run, ModelTestStatus.cancelled)
    ]


def test_report_of_a_done_run(client: Any, session: Session, openrouter: None) -> None:
    report = {"setting": "background", "results": {"m/one": {"summary": {}}}}
    run_id = _done_run(session, report)
    body = client.get(f"/api/model-tests/runs/{run_id}").json()
    assert body["run"]["id"] == run_id
    assert body["run"]["models"] == ["m/one", "m/two"]
    assert body["report"] == report
    missing = client.get("/api/model-tests/runs/999")
    assert missing.status_code == 404
    assert missing.json()["code"] == "model_test_not_found"


def test_only_a_done_run_has_a_report(
    client: Any, session: Session, openrouter: None
) -> None:
    # Cancelled just after its child wrote the report: the run did not end
    # as done, so its report is not shown as if it had.
    run_id = _done_run(session, {"setting": "background", "results": {}})
    row = session.get(ModelTestRun, run_id)
    assert row is not None
    row.status = ModelTestStatus.cancelled
    session.add(row)
    session.commit()
    body = client.get(f"/api/model-tests/runs/{run_id}").json()
    assert body["run"]["status"] == "cancelled"
    assert body["report"] is None


KEPT_LIBRARY = """
[[video]]
id = "v1"
title = "Why Your Sourdough Is Dense"
channel = "Crumb Theory"
captions = "Do the poke test."

[video.summary]
facts = [["poke test"]]
"""

KEPT_QUESTIONS = """
[[question]]
id = "v1-q1-page"
type = "video"
q = "How do you tell the dough is proofed?"
route = "video"
video = "v1"
sources = ["v1"]
reference = "The poke test."

[[question.fact]]
says = "The poke test"
any = ["poke test"]

[[question]]
id = "v1-q1-channel"
type = "lookup"
q = "How do you tell the dough is proofed, according to Crumb Theory?"
route = ["Crumb Theory"]
sources = ["v1"]
reference = "The poke test."

[[question.fact]]
says = "The poke test"
any = ["poke test"]
"""


def test_report_reads_the_keys_it_kept(
    client: Any, session: Session, openrouter: None
) -> None:
    # The current test set says something else: the report keeps its own.
    folder = store.test_set_dir()
    (folder / "corpus").mkdir(parents=True)
    (folder / "corpus" / "library.toml").write_text(
        KEPT_LIBRARY.replace("Why Your Sourdough Is Dense", "A newer video")
    )
    (folder / "about.json").write_text(json.dumps({"writer_model": "w"}))
    report = {
        "setting": "assistant",
        "keys": {
            "corpus/library.toml": KEPT_LIBRARY,
            "ask/questions.toml": KEPT_QUESTIONS,
        },
        "results": {},
    }
    body = client.get(f"/api/model-tests/runs/{_done_run(session, report)}").json()
    # The copy (captions and all) is read here, not sent: items and questions
    # carry what the report shows.
    assert "keys" not in body["report"]
    (video,) = body["items"]
    assert video["title"] == "Why Your Sourdough Is Dense"
    assert video["facts"] == [["poke test"]]
    assert body["questions"] == [
        {
            "id": "v1-q1-page",
            "q": "How do you tell the dough is proofed?",
            "video": "v1",
            "reference": "The poke test.",
            "facts": ["The poke test"],
        },
        {
            "id": "v1-q1-channel",
            "q": "How do you tell the dough is proofed, according to Crumb Theory?",
            "video": "v1",
            "reference": "The poke test.",
            "facts": ["The poke test"],
        },
    ]


def test_report_with_broken_keys_still_reads(
    client: Any, session: Session, openrouter: None
) -> None:
    report = {"setting": "background", "keys": {"tags.toml": "not = [toml"}}
    body = client.get(f"/api/model-tests/runs/{_done_run(session, report)}").json()
    assert body["report"] == {"setting": "background"}
    assert body["items"] == [] and body["questions"] == []


def test_cancel_a_queued_run(client: Any, session: Session, openrouter: None) -> None:
    queued = ModelTestRun(kind=ModelTestKind.background)
    session.add(queued)
    session.commit()
    session.refresh(queued)
    response = client.post(f"/api/model-tests/runs/{queued.id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_the_writer_caption_cut_matches_the_engine() -> None:
    assert estimate.WRITER_CAPTION_CHARS == eval_writer.CAPTION_CAP_CHARS
    # The writer is also shown the opening captions tagging reads.
    assert estimate.TAG_CAPTION_CHARS == eval_writer.TAGS_READ


def _captioned(add_video: Any, *, words: int) -> Video:
    """A video with an English caption file of ``words`` words."""
    from app.context import get_paths

    rel = "Bakes/bread.en.vtt"
    path = get_paths().downloads / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = " ".join(f"bread{n}" for n in range(words))
    path.write_text(f"WEBVTT\n\n00:00:00.000 --> 00:00:04.000\n{text}\n")
    video: Video = add_video(
        channel="Bakes",
        title="Bread",
        subtitles=json.dumps([{"lang": "en", "path": rel, "auto": False}]),
    )
    return video
