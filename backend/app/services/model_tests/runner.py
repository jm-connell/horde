"""Model tests run one at a time, oldest first, each in a child process
(``python -m evals library write|run``): the eval engine replaces the
process's app context and patches the clock, so it cannot run inside the
server. The child prints its progress and spending as JSON lines; the job's
row and the AI cost ledger follow them."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Update, func, or_, update
from sqlmodel import Session, col, select

from ...context import AppContext, current, get_engine
from ...database import rowcount
from ...models import ModelTestKind, ModelTestRun, ModelTestStatus, require_id, utcnow
from .. import app_settings
from ..ai import cost_ledger, provider
from ..workers import BackgroundWorker
from . import sample, store
from .estimate import RunEstimate
from .runtime import ModelTestsRuntime

logger = logging.getLogger(__name__)

WORKER_NAME = "model-tests"
#: The keys reach the child only in its environment (``evals/library/spec.py``).
KEY_ENV = "HORDE_EVAL_API_KEY"
EMBED_KEY_ENV = "HORDE_EVAL_EMBED_API_KEY"
#: The end of a failed child's error output kept as the job's error.
ERROR_TAIL_CHARS = 2_000
#: How long the worker sleeps when nothing wakes it.
IDLE_SEC = 60.0
#: The folder holding ``app/`` and ``evals/``: where ``-m evals`` is found.
BACKEND_ROOT = Path(__file__).resolve().parents[3]

INTERRUPTED = "Interrupted by a restart"
NO_TEST_SET = "Write a test set first"
NO_CAPTIONS = (
    "No video has captions long enough to write a test set from "
    f"(at least {sample.MIN_CAPTION_WORDS} words)."
)
AI_OFF = "Turn on AI in Settings first"


class _Refused(Exception):
    """A job that cannot start; its message is the job's error."""


def budget_refusal() -> str | None:
    """Why the weekly budget's hard limit stops a job now, or None. Only
    OpenRouter reports what a request cost, so only it is held to it."""
    if not any(
        conn is not None and conn.is_openrouter
        for conn in (provider.chat_connection(), provider.embed_endpoint())
    ):
        return None
    try:
        cost_ledger.assert_budget_allows()
    except cost_ledger.OpenRouterBudgetExceeded as exc:
        return str(exc)
    return None


def child_command(verb: str, spec: Path) -> list[str]:
    return [sys.executable, "-m", "evals", "library", verb, "--spec", str(spec)]


def _wake() -> None:
    current().model_tests.wake.set()


def _kept(estimate: RunEstimate | None) -> tuple[float | None, float | None]:
    """The estimate a job keeps (low, high): none when no line has a price,
    since a 0 would read as free."""
    if estimate is None or all(line.low_usd is None for line in estimate.lines):
        return None, None
    return estimate.low_usd, estimate.high_usd


def queue_test_set(
    session: Session, *, writer: str, sample_size: int, estimate: RunEstimate | None
) -> ModelTestRun:
    """Queue writing a test set; the sample is picked when it starts."""
    low, high = _kept(estimate)
    row = ModelTestRun(
        kind=ModelTestKind.test_set,
        models=json.dumps([writer]),
        writer_model=writer,
        sample_size=sample_size,
        estimate_low_usd=low,
        estimate_high_usd=high,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    _wake()
    return row


def queue_runs(
    session: Session,
    choices: Sequence[tuple[ModelTestKind, list[str], RunEstimate | None]],
    *,
    judge: str | None,
) -> list[ModelTestRun]:
    """Queue one run per setting, in the order given. Each keeps its estimate
    so its report can show what it cost beside it."""
    rows = [
        ModelTestRun(
            kind=kind,
            models=json.dumps(models),
            judge_model=judge if kind == ModelTestKind.assistant else None,
            estimate_low_usd=_kept(estimate)[0],
            estimate_high_usd=_kept(estimate)[1],
        )
        for kind, models, estimate in choices
    ]
    session.add_all(rows)
    session.commit()
    for row in rows:
        session.refresh(row)
    _wake()
    return rows


def runs_behind(
    write_id: int, status: ModelTestStatus, error: str | None = None
) -> Update:
    """End, as ``status``, the runs queued behind the test-set write
    ``write_id`` (up to the next write): they were to be tested on what it
    writes, so when it ends without writing they end with it."""
    later = (
        select(func.min(ModelTestRun.id))
        .where(
            col(ModelTestRun.kind) == ModelTestKind.test_set,
            col(ModelTestRun.id) > write_id,
        )
        .scalar_subquery()
    )
    return (
        update(ModelTestRun)
        .where(
            col(ModelTestRun.id) > write_id,
            or_(later.is_(None), col(ModelTestRun.id) < later),
            col(ModelTestRun.kind) != ModelTestKind.test_set,
            col(ModelTestRun.status) == ModelTestStatus.queued,
        )
        .values(status=status, error=error, finished_at=utcnow())
    )


def not_written(error: str | None) -> str:
    """Why a run queued behind a write that failed did not run."""
    return f"The test set was not written: {error or 'it failed'}"


def _kill(runtime: ModelTestsRuntime, run_id: int | None = None) -> None:
    """Stop the running child (only if it runs ``run_id``, when given)."""
    with runtime.lock:
        child = runtime.child
        if child is None or (run_id is not None and runtime.running_id != run_id):
            return
    child.kill()


def cancel(session: Session, run_id: int) -> ModelTestRun:
    """Cancel a queued or running job (a running one's child is killed); a
    finished one is left as it is. Raises ``LookupError`` for no such job."""
    row = session.get(ModelTestRun, run_id)
    if row is None:
        raise LookupError(run_id)
    # In one statement: the worker may be taking the job or ending it now.
    cancelled = session.execute(
        update(ModelTestRun)
        .where(
            col(ModelTestRun.id) == run_id,
            col(ModelTestRun.status).in_(
                (ModelTestStatus.queued, ModelTestStatus.running)
            ),
        )
        .values(status=ModelTestStatus.cancelled, finished_at=utcnow())
    )
    # In the same transaction, so the worker cannot take one of them first.
    if rowcount(cancelled) and row.kind == ModelTestKind.test_set:
        session.execute(runs_behind(run_id, ModelTestStatus.cancelled))
    session.commit()
    session.refresh(row)
    if rowcount(cancelled):
        _kill(current().model_tests, run_id)
    return row


def _update(run_id: int, **fields: Any) -> ModelTestRun | None:
    with Session(get_engine()) as session:
        row = session.get(ModelTestRun, run_id)
        if row is None:
            return None
        for name, value in fields.items():
            setattr(row, name, value)
        session.add(row)
        session.commit()
        session.refresh(row)
        return row


def _claim(run_id: int) -> bool:
    """Mark the queued job ``run_id`` running; False when it was cancelled or
    deleted since the queue was read."""
    with Session(get_engine()) as session:
        taken = session.execute(
            update(ModelTestRun)
            .where(
                col(ModelTestRun.id) == run_id,
                col(ModelTestRun.status) == ModelTestStatus.queued,
            )
            .values(status=ModelTestStatus.running, started_at=utcnow())
        )
        session.commit()
        return rowcount(taken) == 1


def _finish(run_id: int, status: ModelTestStatus, error: str | None = None) -> None:
    """End the running job ``run_id``; one cancelled meanwhile stays so. A
    write that fails takes the runs queued behind it with it."""
    with Session(get_engine()) as session:
        ended = session.execute(
            update(ModelTestRun)
            .where(
                col(ModelTestRun.id) == run_id,
                col(ModelTestRun.status) == ModelTestStatus.running,
            )
            .values(status=status, error=error, finished_at=utcnow())
        )
        row = session.get(ModelTestRun, run_id)
        if (
            rowcount(ended)
            and status != ModelTestStatus.done
            and row is not None
            and row.kind == ModelTestKind.test_set
        ):
            session.execute(
                runs_behind(run_id, ModelTestStatus.failed, not_written(error))
            )
        session.commit()


def _spend(run_id: int, event: dict[str, Any]) -> None:
    try:
        cost = float(event.get("cost_usd") or 0.0)
    except TypeError, ValueError:
        return
    if not cost > 0:
        return
    model = str(event.get("model") or "")
    with Session(get_engine()) as session:
        row = session.get(ModelTestRun, run_id)
        if row is not None:
            row.cost_usd = round(row.cost_usd + cost, 6)
            session.add(row)
            session.commit()
    cost_ledger.record_cost(cost=cost, kind="model_test", model=model or None)


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def _prepare(session: Session, row: ModelTestRun, job: Path) -> tuple[str, Path]:
    """Write the job's spec (and sample) into ``job``: the child's verb and
    its spec file. No key is written: the child gets them in its environment."""
    chat = provider.chat_connection()
    if chat is None:
        raise _Refused(AI_OFF)
    spec = job / "spec.json"
    if row.kind == ModelTestKind.test_set:
        picked = sample.pick_sample(session, row.sample_size or 0)
        if not picked:
            raise _Refused(NO_CAPTIONS)
        _write_json(job / "sample.json", picked)
        _write_json(
            spec,
            {
                "kind": "write",
                "chat_base_url": chat.base_url,
                "writer_model": row.writer_model or "",
                "sample": str(job / "sample.json"),
                "out_dir": str(job / "test-set"),
            },
        )
        return "write", spec
    if store.read_about() is None:
        raise _Refused(NO_TEST_SET)
    ai = app_settings.ai_settings()
    embed = provider.embed_endpoint()
    store.report_path(require_id(row)).parent.mkdir(parents=True, exist_ok=True)
    _write_json(
        spec,
        {
            "kind": "run",
            "setting": row.kind.value,
            "models": json.loads(row.models),
            "chat_base_url": chat.base_url,
            "embed_base_url": embed.base_url if embed is not None else "",
            # As the estimate reads it: none without an embedding endpoint.
            "embed_model": str(ai.get("embed_model") or "")
            if provider.embed_connection() is not None
            else "",
            "judge_model": row.judge_model,
            "summary_length": ai.get("summary_length") or None,
            "test_set": str(store.test_set_dir()),
            "out": str(store.report_path(require_id(row))),
        },
    )
    return "run", spec


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    chat = provider.chat_connection()
    embed = provider.embed_endpoint()
    env[KEY_ENV] = chat.api_key if chat is not None else ""
    env[EMBED_KEY_ENV] = embed.api_key if embed is not None else ""
    return env


def _old_test_set() -> Path:
    target = store.test_set_dir()
    return target.with_name(target.name + ".old")


def _swap_in(written: Path) -> None:
    """Put a new test set in place of the old one, which stays until then."""
    target = store.test_set_dir()
    old = _old_test_set()
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        target.rename(old)
    try:
        written.rename(target)
    except OSError:
        if old.exists():
            old.rename(target)
        raise
    shutil.rmtree(old, ignore_errors=True)


def _tail(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text.strip()[-ERROR_TAIL_CHARS:]


def _run_child(ctx: AppContext, run_id: int, verb: str, spec: Path, job: Path) -> None:
    """Run the job's child to its end and record how it ended."""
    runtime = ctx.model_tests
    done = False
    detail = ""
    with (job / "stderr.log").open("wb") as errors:
        child = subprocess.Popen(
            child_command(verb, spec),
            cwd=BACKEND_ROOT,
            stdout=subprocess.PIPE,
            stderr=errors,
            env=_child_env(),
        )
        with runtime.lock:
            runtime.child = child
            runtime.running_id = run_id
            # A stop sets this before it looks for the child to kill.
            stopped = runtime.stopping.is_set()
        try:
            # Cancelled or stopped before the child was there to kill.
            with Session(get_engine()) as session:
                row = session.get(ModelTestRun, run_id)
                if stopped or row is None or row.status == ModelTestStatus.cancelled:
                    child.kill()
            for line in child.stdout or ():
                try:
                    event = json.loads(line)
                except ValueError:
                    logger.debug("Model tests: not an event: %r", line[:200])
                    continue
                if not isinstance(event, dict):
                    continue
                name = event.get("event")
                if name == "progress":
                    _update(
                        run_id,
                        progress_step=str(event.get("step") or ""),
                        progress_done=int(event.get("done") or 0),
                        progress_total=int(event.get("total") or 0),
                    )
                elif name == "cost":
                    _spend(run_id, event)
                    # The hard limit holds while a job runs, not only when
                    # it is taken: stop at the request that reached it.
                    refused = budget_refusal()
                    if refused:
                        detail = refused
                        child.kill()
                        break
                elif name == "done":
                    done = True
                elif name == "error":
                    detail = str(event.get("detail") or "")
            code = child.wait()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            with runtime.lock:
                runtime.child = None
                runtime.running_id = None
    with Session(get_engine()) as session:
        row = session.get(ModelTestRun, run_id)
        if row is None or row.status == ModelTestStatus.cancelled:
            return
        kind = row.kind
    # A child that finished has done all its work, even if a stop came since.
    if done and code == 0:
        if kind == ModelTestKind.test_set:
            _swap_in(job / "test-set")
        _finish(run_id, ModelTestStatus.done)
        return
    if runtime.stopping.is_set():
        _finish(run_id, ModelTestStatus.failed, INTERRUPTED)
        return
    error = (
        detail or _tail(job / "stderr.log") or f"The test stopped (exit code {code})"
    )
    _finish(run_id, ModelTestStatus.failed, error)


def run_next(ctx: AppContext) -> bool:
    """Run the first job queued to its end. False when none is queued (or
    the server is stopping: the job waits for the restart)."""
    if ctx.model_tests.stopping.is_set():
        return False
    with Session(ctx.engine) as session:
        run_id = session.exec(
            select(ModelTestRun.id)
            .where(ModelTestRun.status == ModelTestStatus.queued)
            # By id, not time: a clock that steps back must not put the runs
            # queued behind a write before it.
            .order_by(col(ModelTestRun.id))
        ).first()
    if run_id is None:
        return False
    if not _claim(run_id):
        return True  # cancelled or deleted since: look again
    with Session(ctx.engine) as session:
        row = session.get(ModelTestRun, run_id)
        if row is None:  # the API deletes no running job; for the types
            return True
        job = store.job_dir(run_id)
        try:
            # The hard budget is checked when a job is queued and again
            # here: the runs queued with it may have spent it since.
            refused = budget_refusal()
            if refused is not None:
                raise _Refused(refused)
            shutil.rmtree(job, ignore_errors=True)
            job.mkdir(parents=True)
            verb, spec = _prepare(session, row, job)
        except Exception as exc:
            if not isinstance(exc, _Refused):
                logger.warning("Model test %s could not start", run_id, exc_info=True)
            _finish(
                run_id,
                ModelTestStatus.failed,
                str(exc)
                if isinstance(exc, _Refused)
                else f"The test could not start: {exc}",
            )
            shutil.rmtree(job, ignore_errors=True)
            return True
    try:
        _run_child(ctx, run_id, verb, spec, job)
    except Exception as exc:
        logger.warning("Model test %s could not run", run_id, exc_info=True)
        _finish(run_id, ModelTestStatus.failed, f"The test could not run: {exc}")
    finally:
        shutil.rmtree(job, ignore_errors=True)
    return True


def recover_model_tests() -> None:
    """At startup: a job left running was cut off by the restart. Queued
    jobs stay queued and the worker takes them."""
    with Session(get_engine()) as session:
        rows = session.exec(
            select(ModelTestRun).where(ModelTestRun.status == ModelTestStatus.running)
        ).all()
        for row in rows:
            row.status = ModelTestStatus.failed
            row.error = INTERRUPTED
            row.finished_at = utcnow()
            session.add(row)
            if row.kind == ModelTestKind.test_set:
                session.execute(
                    runs_behind(
                        require_id(row),
                        ModelTestStatus.failed,
                        not_written(INTERRUPTED),
                    )
                )
        session.commit()
    shutil.rmtree(store.root() / "jobs", ignore_errors=True)
    # A crash in the middle of ``_swap_in``: the old test set stands until the
    # new one is in place.
    old = _old_test_set()
    if old.exists():
        if store.test_set_dir().exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            old.rename(store.test_set_dir())
    if rows:
        logger.info("Model tests: %d job(s) interrupted by the restart", len(rows))


def create_worker() -> BackgroundWorker:
    ctx = current()
    runtime = ctx.model_tests

    def loop(worker: BackgroundWorker) -> None:
        runtime.stopping.clear()
        while not worker.stopping:
            try:
                ran = run_next(ctx)
            except Exception:
                logger.warning("Model tests: a job could not start", exc_info=True)
                ran = False
            if not ran and worker.wait_for_wake(IDLE_SEC):
                return

    def stop() -> None:
        runtime.stopping.set()
        _kill(runtime)

    return BackgroundWorker(WORKER_NAME, loop, wake_event=runtime.wake, on_stop=stop)
