"""The model-tests worker: one job at a time in a child process, its events
read into the job's row and the cost ledger, cancel and restarts, the keys
handed over in the environment only, and the library sample a test set is
written from. The child here is a small script standing in for the eval
engine (``python -m evals library``)."""

from __future__ import annotations

import json
import sys
import textwrap
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from sqlmodel import Session, select

from app.models import ModelTestKind, ModelTestRun, ModelTestStatus, OpenRouterUsage
from app.services import app_settings
from app.services.model_tests import runner, sample, store
from evals.library import spec as spec_mod
from tests.sql_race import after_first_read

FAKE_CHILD = textwrap.dedent(
    """
    import json, os, sys, time
    from pathlib import Path

    verb, spec_path = sys.argv[1], Path(sys.argv[2])
    spec = json.loads(spec_path.read_text())
    plan = os.environ.get("FAKE_PLAN", "done")

    def emit(event):
        print(json.dumps(event), flush=True)

    if plan == "env":
        Path(os.environ["FAKE_OUT"]).write_text(json.dumps({
            "chat": os.environ.get("HORDE_EVAL_API_KEY"),
            "embed": os.environ.get("HORDE_EVAL_EMBED_API_KEY"),
            "spec": spec_path.read_text(),
            "argv": sys.argv[1:],
        }))
    emit({"event": "progress", "step": "summary", "done": 0, "total": 2})
    emit({"event": "cost", "model": "m1", "cost_usd": 0.003})
    if plan == "fail":
        print("Traceback: something\\n401 invalid key", file=sys.stderr)
        sys.exit(1)
    if plan == "error":
        emit({"event": "error", "detail": "the provider said no"})
        sys.exit(1)
    if plan == "sleep":
        time.sleep(60)
    if verb == "write":
        out = Path(spec["out_dir"])
        out.mkdir(parents=True)
        (out / "queries.toml").write_text('[[query]]\\nq = "new"\\n')
        (out / "about.json").write_text(json.dumps({"writer_model": spec["writer_model"]}))
    else:
        Path(spec["out"]).write_text(json.dumps({"results": {"m1": {}}, "setting": spec["setting"]}))
    emit({"event": "progress", "step": "done", "done": 2, "total": 2})
    emit({"event": "done", "cost_usd": 0.003})
    """
)


@pytest.fixture
def ctx(tmp_dirs: dict[str, Any], init_db: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    script = tmp_dirs["data"].parent / "fake_child.py"
    script.write_text(FAKE_CHILD)
    monkeypatch.setattr(
        runner,
        "child_command",
        lambda verb, spec: [sys.executable, str(script), verb, str(spec)],
    )
    app_settings.save(
        {"ai": {"base_url": "https://openrouter.ai/api/v1", "api_key": "sk-chat"}}
    )
    return tmp_dirs["ctx"]


def _test_set(about: dict[str, Any] | None = None) -> None:
    folder = store.test_set_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "queries.toml").write_text('[[query]]\nq = "old"\n')
    (folder / "about.json").write_text(json.dumps(about or {"writer_model": "old"}))


def _run(session: Session, kind: ModelTestKind = ModelTestKind.background) -> int:
    (row,) = runner.queue_runs(session, [(kind, ["m1"], None)], judge=None)
    assert row.id is not None
    return row.id


def _row(session: Session, run_id: int) -> ModelTestRun:
    session.expire_all()
    row = session.get(ModelTestRun, run_id)
    assert row is not None
    return row


def test_run_next_marks_done_and_stores_the_report(ctx: Any, session: Session) -> None:
    _test_set()
    run_id = _run(session)
    assert runner.run_next(ctx) is True
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.done
    assert row.cost_usd == pytest.approx(0.003)
    assert (row.progress_done, row.progress_total) == (2, 2)
    assert row.started_at is not None and row.finished_at is not None
    assert store.read_report(run_id) == {
        "results": {"m1": {}},
        "setting": "background",
    }
    assert not store.job_dir(run_id).exists()
    assert runner.run_next(ctx) is False


def test_failed_child_records_partial_cost_and_error(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _test_set()
    monkeypatch.setenv("FAKE_PLAN", "fail")
    run_id = _run(session)
    runner.run_next(ctx)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.cost_usd == pytest.approx(0.003)
    assert row.error is not None and "401 invalid key" in row.error
    spent = session.exec(
        select(OpenRouterUsage).where(OpenRouterUsage.kind == "model_test")
    ).all()
    assert [(u.model, u.cost) for u in spent] == [("m1", pytest.approx(0.003))]
    assert store.read_report(run_id) is None


def test_an_error_event_is_the_error_shown(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _test_set()
    monkeypatch.setenv("FAKE_PLAN", "error")
    run_id = _run(session)
    runner.run_next(ctx)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.error == "the provider said no"


def test_cancel_kills_the_child(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _test_set()
    monkeypatch.setenv("FAKE_PLAN", "sleep")
    run_id = _run(session)
    worker = threading.Thread(target=runner.run_next, args=(ctx,))
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while ctx.model_tests.child is None or _row(session, run_id).cost_usd == 0:
            assert time.monotonic() < deadline, "the child never started"
            time.sleep(0.05)
        child = ctx.model_tests.child
        started = time.monotonic()
        runner.cancel(session, run_id)
        worker.join(5)
        assert not worker.is_alive()
        assert time.monotonic() - started < 5
        assert child.poll() is not None
    finally:
        if ctx.model_tests.child is not None:
            ctx.model_tests.child.kill()
        worker.join(10)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.cancelled
    assert row.cost_usd == pytest.approx(0.003)
    assert row.finished_at is not None
    assert ctx.model_tests.child is None


def test_a_queued_run_stops_at_the_hard_budget(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Run all queues several runs; the first can spend the budget, and the
    # hard limit must then stop the rest before they start.
    from app.services.ai import cost_ledger

    _test_set()
    run_id = _run(session)

    def blocked() -> None:
        raise cost_ledger.OpenRouterBudgetExceeded("AI weekly budget of $1 exceeded")

    monkeypatch.setattr(cost_ledger, "assert_budget_allows", blocked)
    assert runner.run_next(ctx) is True
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.error == "AI weekly budget of $1 exceeded"
    assert row.cost_usd == 0
    assert not store.job_dir(run_id).exists()


def test_a_running_job_stops_when_its_spending_reaches_the_hard_budget(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The budget allows the job to start; its first reported cost reaches the
    # hard limit, and the child is stopped then, not after the whole run.
    from app.services.ai import cost_ledger

    _test_set()
    monkeypatch.setenv("FAKE_PLAN", "sleep")
    run_id = _run(session)
    checks = 0

    def allows() -> None:
        nonlocal checks
        checks += 1
        if checks > 1:
            raise cost_ledger.OpenRouterBudgetExceeded(
                "AI weekly budget of $1 exceeded"
            )

    monkeypatch.setattr(cost_ledger, "assert_budget_allows", allows)
    started = time.monotonic()
    assert runner.run_next(ctx) is True
    assert time.monotonic() - started < 30
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.error == "AI weekly budget of $1 exceeded"
    assert row.cost_usd == pytest.approx(0.003)


def test_a_job_that_cannot_be_prepared_fails(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A full disk while writing the spec: the job must not stay "running",
    # which nothing would end before a restart and which cannot be deleted.
    _test_set()
    run_id = _run(session)

    def full(*_args: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(runner, "_prepare", full)
    assert runner.run_next(ctx) is True
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.error is not None and "No space left on device" in row.error
    assert row.finished_at is not None
    assert not store.job_dir(run_id).exists()


def test_cancel_takes_a_queued_job_off_the_queue(ctx: Any, session: Session) -> None:
    _test_set()
    run_id = _run(session)
    assert runner.cancel(session, run_id).status == ModelTestStatus.cancelled
    assert runner.run_next(ctx) is False


def test_a_cancel_as_the_worker_takes_the_job_holds(ctx: Any, session: Session) -> None:
    # The cancel lands between the worker's read of the queue and its claim:
    # the job must stay cancelled and its child never start.
    _test_set()
    run_id = _run(session)

    def cancel() -> None:
        with Session(ctx.engine) as other:
            runner.cancel(other, run_id)

    with after_first_read(ctx.engine, "model_test_runs", cancel):
        runner.run_next(ctx)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.cancelled
    assert row.started_at is None
    assert store.read_report(run_id) is None
    assert runner.run_next(ctx) is False


def test_a_job_deleted_as_the_worker_takes_it_is_passed_over(
    ctx: Any, session: Session
) -> None:
    _test_set()
    gone, kept = runner.queue_runs(
        session,
        [
            (ModelTestKind.embedding, ["e1"], None),
            (ModelTestKind.background, ["m1"], None),
        ],
        judge=None,
    )
    assert gone.id is not None and kept.id is not None
    gone_id = gone.id

    def delete() -> None:
        with Session(ctx.engine) as other:
            found = other.get(ModelTestRun, gone_id)
            assert found is not None
            other.delete(found)
            other.commit()

    with after_first_read(ctx.engine, "model_test_runs", delete):
        runner.run_next(ctx)
    runner.run_next(ctx)
    assert _row(session, kept.id).status == ModelTestStatus.done
    assert runner.run_next(ctx) is False


def test_a_stopping_worker_takes_no_new_job(ctx: Any, session: Session) -> None:
    # A queued job waits for the restart rather than start only to be cut off.
    _test_set()
    run_id = _run(session)
    ctx.model_tests.stopping.set()
    assert runner.run_next(ctx) is False
    assert _row(session, run_id).status == ModelTestStatus.queued


def test_a_stop_while_the_job_prepares_kills_its_child(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The server stops while the spec is written: no child is there to kill
    # yet, and the one started next must not run on after the server.
    _test_set()
    monkeypatch.setenv("FAKE_PLAN", "sleep")
    run_id = _run(session)
    prepare = runner._prepare

    def stopped_meanwhile(*args: Any) -> Any:
        ctx.model_tests.stopping.set()
        runner._kill(ctx.model_tests)
        return prepare(*args)

    monkeypatch.setattr(runner, "_prepare", stopped_meanwhile)
    worker = threading.Thread(target=runner.run_next, args=(ctx,))
    worker.start()
    try:
        worker.join(10)
        assert not worker.is_alive(), "the child ran on after the stop"
    finally:
        if ctx.model_tests.child is not None:
            ctx.model_tests.child.kill()
        worker.join(70)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.error == "Interrupted by a restart"


def test_a_job_that_finishes_as_the_server_stops_is_kept(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The child has written its report and said "done" when the stop comes:
    # the run is complete and paid for, so it is not thrown away.
    _test_set()
    run_id = _run(session)
    spend = runner._spend

    def stop_after(*args: Any) -> None:
        spend(*args)
        ctx.model_tests.stopping.set()

    monkeypatch.setattr(runner, "_spend", stop_after)
    runner.run_next(ctx)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.done
    assert row.error is None
    assert store.read_report(run_id) is not None


def test_recover_puts_back_a_test_set_cut_off_mid_swap(ctx: Any) -> None:
    # A crash between moving the old test set aside and moving the new one
    # in: the old one is the test set again.
    _test_set({"writer_model": "old"})
    target = store.test_set_dir()
    target.rename(target.with_name("test-set.old"))
    runner.recover_model_tests()
    assert store.read_about() == {"writer_model": "old"}
    assert not target.with_name("test-set.old").exists()
    # A crash after the new one was in place: the old one only goes.
    old = target.with_name("test-set.old")
    old.mkdir()
    (old / "about.json").write_text('{"writer_model": "older"}')
    runner.recover_model_tests()
    assert store.read_about() == {"writer_model": "old"}
    assert not old.exists()


def test_recover_marks_running_as_failed(ctx: Any, session: Session) -> None:
    row = ModelTestRun(kind=ModelTestKind.assistant, status=ModelTestStatus.running)
    session.add(row)
    session.commit()
    assert row.id is not None
    store.job_dir(row.id).mkdir(parents=True)
    runner.recover_model_tests()
    row = _row(session, row.id)
    assert row.status == ModelTestStatus.failed
    assert row.error == "Interrupted by a restart"
    assert row.finished_at is not None
    assert not store.job_dir(row.id).exists()


def test_jobs_run_one_at_a_time_oldest_first(ctx: Any, session: Session) -> None:
    _test_set()
    first, second = runner.queue_runs(
        session,
        [
            (ModelTestKind.embedding, ["e1"], None),
            (ModelTestKind.background, ["m1"], None),
        ],
        judge=None,
    )
    assert first.id is not None and second.id is not None
    runner.run_next(ctx)
    assert _row(session, first.id).status == ModelTestStatus.done
    assert _row(session, second.id).status == ModelTestStatus.queued
    runner.run_next(ctx)
    assert _row(session, second.id).status == ModelTestStatus.done


def test_a_run_without_a_test_set_fails_with_a_reason(
    ctx: Any, session: Session
) -> None:
    run_id = _run(session)
    runner.run_next(ctx)
    row = _row(session, run_id)
    assert row.status == ModelTestStatus.failed
    assert row.error == "Write a test set first"


def test_keys_are_passed_in_the_environment_not_the_spec(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app_settings.save(
        {
            "ai": {
                "base_url": "https://openrouter.ai/api/v1",
                "api_key": "sk-chat",
                "embed_base_url": "http://embed.lan/v1",
                "embed_api_key": "sk-embed",
                "embed_model": "nomic-embed-text",
            }
        }
    )
    _test_set()
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_PLAN", "env")
    monkeypatch.setenv("FAKE_OUT", str(seen))
    run_id = _run(session, ModelTestKind.embedding)
    runner.run_next(ctx)
    assert _row(session, run_id).status == ModelTestStatus.done
    got = json.loads(seen.read_text())
    assert got["chat"] == "sk-chat"
    assert got["embed"] == "sk-embed"
    assert "sk-" not in got["spec"]
    spec = json.loads(got["spec"])
    assert spec["kind"] == "run" and spec["setting"] == "embedding"
    assert spec["chat_base_url"] == "https://openrouter.ai/api/v1"
    assert spec["embed_base_url"] == "http://embed.lan/v1"
    assert spec["embed_model"] == "nomic-embed-text"
    assert spec["models"] == ["m1"]
    assert got["argv"][0] == "run"
    # The names the engine reads its keys from.
    assert (runner.KEY_ENV, runner.EMBED_KEY_ENV) == (
        spec_mod.KEY_ENV,
        spec_mod.EMBED_KEY_ENV,
    )


def test_new_test_set_replaces_the_old_only_when_done(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch, add_video: Any
) -> None:
    _captioned(add_video, "Alpha", "Kept", words=400)
    _test_set({"writer_model": "old"})
    monkeypatch.setenv("FAKE_PLAN", "fail")
    failed = runner.queue_test_set(session, writer="w1", sample_size=10, estimate=None)
    runner.run_next(ctx)
    assert failed.id is not None
    assert _row(session, failed.id).status == ModelTestStatus.failed
    assert store.read_about() == {"writer_model": "old"}
    monkeypatch.setenv("FAKE_PLAN", "done")
    row = runner.queue_test_set(session, writer="w1", sample_size=10, estimate=None)
    runner.run_next(ctx)
    assert row.id is not None
    assert _row(session, row.id).status == ModelTestStatus.done
    assert store.read_about() == {"writer_model": "w1"}
    assert "new" in (store.test_set_dir() / "queries.toml").read_text()
    assert not store.test_set_dir().with_name("test-set.old").exists()


def test_writing_a_test_set_needs_captioned_videos(ctx: Any, session: Session) -> None:
    row = runner.queue_test_set(session, writer="w1", sample_size=10, estimate=None)
    runner.run_next(ctx)
    assert row.id is not None
    failed = _row(session, row.id)
    assert failed.status == ModelTestStatus.failed
    assert failed.error is not None and "captions" in failed.error


def _write_then_runs(session: Session) -> tuple[int, list[int]]:
    """A test-set write with two runs queued behind it, as a start that
    writes first queues them."""
    write = runner.queue_test_set(session, writer="w1", sample_size=10, estimate=None)
    runs = runner.queue_runs(
        session,
        [
            (ModelTestKind.background, ["m1"], None),
            (ModelTestKind.assistant, ["m2"], None),
        ],
        judge=None,
    )
    assert write.id is not None and all(r.id is not None for r in runs)
    return write.id, [r.id for r in runs if r.id is not None]


def test_runs_behind_a_failed_write_fail_with_its_reason(
    ctx: Any, session: Session
) -> None:
    # They were to be tested on what it wrote: not on the old set, and not
    # with a reason ("Write a test set first") that hides what went wrong.
    _test_set()
    write, runs = _write_then_runs(session)
    later = runner.queue_test_set(session, writer="w1", sample_size=10, estimate=None)
    (behind_later,) = runner.queue_runs(
        session, [(ModelTestKind.background, ["m3"], None)], judge=None
    )
    runner.run_next(ctx)  # no captioned video: the write fails as it starts
    assert _row(session, write).status == ModelTestStatus.failed
    for run_id in runs:
        row = _row(session, run_id)
        assert row.status == ModelTestStatus.failed
        assert row.error is not None
        assert row.error.startswith("The test set was not written:")
        assert "captions" in row.error
        assert row.finished_at is not None
    # Those behind the next write wait for it.
    assert later.id is not None and behind_later.id is not None
    assert _row(session, later.id).status == ModelTestStatus.queued
    assert _row(session, behind_later.id).status == ModelTestStatus.queued


def test_runs_behind_a_write_whose_child_fails_fail_too(
    ctx: Any, session: Session, monkeypatch: pytest.MonkeyPatch, add_video: Any
) -> None:
    _captioned(add_video, "Alpha", "Kept", words=400)
    _test_set()
    monkeypatch.setenv("FAKE_PLAN", "fail")
    write, runs = _write_then_runs(session)
    runner.run_next(ctx)
    assert _row(session, write).status == ModelTestStatus.failed
    assert [_row(session, r).status for r in runs] == [ModelTestStatus.failed] * 2
    assert runner.run_next(ctx) is False


def test_cancelling_a_write_cancels_the_runs_behind_it(
    ctx: Any, session: Session
) -> None:
    _test_set()
    write, runs = _write_then_runs(session)
    runner.cancel(session, write)
    assert [_row(session, r).status for r in runs] == [ModelTestStatus.cancelled] * 2
    assert runner.run_next(ctx) is False


def test_deleting_a_queued_write_cancels_the_runs_behind_it(
    client: Any, ctx: Any, session: Session
) -> None:
    _test_set()
    write, runs = _write_then_runs(session)
    assert client.delete(f"/api/model-tests/runs/{write}").status_code == 204
    assert [_row(session, r).status for r in runs] == [ModelTestStatus.cancelled] * 2


def test_runs_behind_a_write_cut_off_by_a_restart_fail(
    ctx: Any, session: Session
) -> None:
    _test_set()
    write, runs = _write_then_runs(session)
    row = _row(session, write)
    row.status = ModelTestStatus.running
    session.add(row)
    session.commit()
    runner.recover_model_tests()
    assert _row(session, write).status == ModelTestStatus.failed
    for run_id in runs:
        failed = _row(session, run_id)
        assert failed.status == ModelTestStatus.failed
        assert failed.error == "The test set was not written: Interrupted by a restart"


def test_jobs_run_in_the_order_queued_whatever_the_clock_says(
    ctx: Any, session: Session
) -> None:
    from datetime import timedelta

    _test_set()
    first, second = _run(session), _run(session)
    # The clock stepped back between the two.
    row = _row(session, second)
    row.created_at = _row(session, first).created_at - timedelta(hours=1)
    session.add(row)
    session.commit()
    runner.run_next(ctx)
    assert _row(session, first).status == ModelTestStatus.done
    assert _row(session, second).status == ModelTestStatus.queued


# -- the sample -----------------------------------------------------------------


def _captioned(
    add_video: Any,
    channel: str,
    title: str,
    *,
    words: int,
    auto: bool = False,
    write: bool = True,
    **fields: Any,
) -> Any:
    from app.context import get_paths

    rel = f"{channel}/{title}.en.vtt"
    if write:
        path = get_paths().downloads / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        word = title.lower().replace(" ", "")
        text = " ".join(f"{word}{n}" for n in range(words))
        path.write_text(f"WEBVTT\n\n00:00:00.000 --> 00:00:04.000\n{text}\n")
    return add_video(
        channel=channel,
        title=title,
        subtitles=json.dumps([{"lang": "en", "path": rel, "auto": auto}]),
        **fields,
    )


def test_pick_sample_spreads_channels_and_skips_short_captions(
    ctx: Any, session: Session, add_video: Any
) -> None:
    from datetime import UTC, datetime, timedelta

    day = datetime(2025, 1, 1, tzinfo=UTC)
    _captioned(add_video, "Alpha", "A old", words=400, added_at=day)
    _captioned(add_video, "Alpha", "A new", words=400, added_at=day + timedelta(3))
    _captioned(add_video, "Alpha", "A mid", words=400, added_at=day + timedelta(2))
    _captioned(add_video, "Beta", "B one", words=400, added_at=day + timedelta(1))
    _captioned(add_video, "Beta", "B short", words=50, added_at=day + timedelta(4))
    _captioned(
        add_video,
        "Gamma",
        "G gone",
        words=400,
        write=False,
        added_at=day + timedelta(5),
    )
    picked = sample.pick_sample(session, 3)
    # One from each channel in turn, each channel's newest usable one first.
    assert {v["title"] for v in picked[:2]} == {"A new", "B one"}
    assert picked[2]["title"] == "A mid"
    (first,) = [v for v in picked if v["title"] == "A new"]
    assert first["channel"] == "Alpha"
    assert len(first["captions"].split()) == 400
    assert set(first) == {
        "id",
        "title",
        "channel",
        "description",
        "tags",
        "captions",
        "duration_sec",
        "published",
    }
    assert len(sample.pick_sample(session, 10)) == 4


# -- the test set, read back ------------------------------------------------------


def test_read_test_set_groups_the_keys_by_video(ctx: Any) -> None:
    from evals import tomlw
    from evals.library import writer
    from evals.library.spec import SampleVideo

    words = " ".join(f"word{n}" for n in range(700))
    captions = (
        # Summary facts and tag subjects come from the opening, which both
        # features read; the parts need a long video.
        "Do the poke test with a floured finger before shaping the loaf for a "
        "dutch oven. "
        + words
        + " Okay now let's talk about shaping the loaf. "
        + words
        + " Finally the bake itself in a dutch oven."
    )
    video = SampleVideo(
        id="7",
        title="Why Your Sourdough Is Dense",
        channel="Crumb Theory",
        description="Three fixes.",
        tags=(),
        captions=captions,
        duration_sec=900.0,
        published="",
    )
    keys, _ = writer.check_keys(
        video,
        {
            "facts": [["poke test"], ["floured finger"], ["dutch oven"]],
            "subjects": [["loaf"], ["shaping"]],
            "parts": [
                {"at": "Okay now let's talk about shaping", "about": ["shaping"]},
                {"at": "Finally the bake itself", "about": ["bake"]},
            ],
            "searches": {"describes": "", "captions_only": "poke test floured finger"},
            "questions": [
                {
                    "q": "How do you tell the dough is proofed?",
                    "reference": "The poke test.",
                    "facts": [{"says": "The poke test", "any": ["poke test"]}],
                }
            ],
        },
    )
    assert keys is not None
    folder = store.test_set_dir()
    for relative, doc in writer.tables_for([(video, keys)]).items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tomlw.dumps(doc))
    (folder / "about.json").write_text(json.dumps({"writer_model": "w"}))
    read = store.read_test_set()
    assert read is not None
    assert read["about"] == {"writer_model": "w"}
    (got,) = read["videos"]
    assert got["id"] == "7" and got["channel"] == "Crumb Theory"
    assert got["facts"] == [["poke test"], ["floured finger"], ["dutch oven"]]
    assert got["topics"] == [["loaf"], ["shaping"]]
    assert [p["at"] for p in got["parts"]] == [
        "Okay now let's talk about shaping",
        "Finally the bake itself",
    ]
    assert got["searches"] == [{"q": "poke test floured finger", "kind": "caption"}]
    # Asked from the page and over the channel: shown once.
    assert got["questions"] == [
        {
            "q": "How do you tell the dough is proofed?",
            "reference": "The poke test.",
            "facts": ["The poke test"],
        }
    ]


def test_no_test_set_reads_as_none(ctx: Any) -> None:
    assert store.read_test_set() is None
    assert store.read_about() is None
