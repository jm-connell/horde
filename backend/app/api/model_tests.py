"""Model tests (Settings -> AI -> Model tests): write a test set from a sample
of the library, test models for a setting on it, and read the reports. The
jobs run in the model-tests worker (``services/model_tests/runner.py``)."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete
from sqlmodel import Session, col, select

from ..auth import require_admin
from ..context import AppContext, get_ctx, get_session
from ..database import rowcount
from ..errors import CodedHTTPException
from ..models import ModelTestKind, ModelTestRun, ModelTestStatus, as_utc, require_id
from ..schemas import (
    EstimateLineRead,
    EstimateRead,
    EstimateRequest,
    ModelTestDefaults,
    ModelTestJob,
    ModelTestReport,
    ModelTestRunPage,
    ModelTestRunRead,
    ModelTestSettingModels,
    ModelTestsOverview,
    ReportQuestion,
    RunChoice,
    StartRunsRequest,
    TestSetDropped,
    TestSetRead,
    TestSetSummary,
    TestSetVideo,
    WriteTestSetRequest,
)
from ..services.ai import provider
from ..services.model_tests import choices, runner, store
from ..services.model_tests.estimate import RunEstimate, unknown_models
from ..services.pagination import InvalidCursor, keyset_cursor, parse_cursor

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/model-tests",
    tags=["model-tests"],
    dependencies=[Depends(require_admin)],
)

_SORT = "id"
_ORDER = "desc"


def _run_read(row: ModelTestRun) -> ModelTestRunRead:
    return ModelTestRunRead(
        id=require_id(row),
        kind=row.kind,
        status=row.status,
        models=json.loads(row.models or "[]"),
        judge_model=row.judge_model,
        writer_model=row.writer_model,
        sample_size=row.sample_size,
        progress_step=row.progress_step,
        progress_done=row.progress_done,
        progress_total=row.progress_total,
        cost_usd=row.cost_usd,
        estimate_low_usd=row.estimate_low_usd,
        estimate_high_usd=row.estimate_high_usd,
        error=row.error,
        created_at=as_utc(row.created_at),
        started_at=as_utc(row.started_at),
        finished_at=as_utc(row.finished_at),
    )


def _summary(about: dict[str, object]) -> TestSetSummary:
    videos = about.get("videos")
    dropped = about.get("dropped")
    cost = about.get("cost_usd")
    return TestSetSummary(
        written_at=str(about.get("written_at") or ""),
        writer_model=str(about.get("writer_model") or ""),
        videos=len(videos) if isinstance(videos, list) else 0,
        cost_usd=float(cost) if isinstance(cost, int | float) else 0.0,
        dropped=len(dropped) if isinstance(dropped, list) else 0,
    )


def _row_or_404(session: Session, run_id: int) -> ModelTestRun:
    row = session.get(ModelTestRun, run_id)
    if row is None:
        raise CodedHTTPException(404, "No such model test", "model_test_not_found")
    return row


def _require_ai() -> None:
    if provider.chat_connection() is None:
        raise CodedHTTPException(400, runner.AI_OFF, "model_tests_ai_off")


def _require_budget() -> None:
    """The weekly budget's hard limit, as every OpenRouter request checks it
    (the worker checks it again when it takes the job)."""
    refused = runner.budget_refusal()
    if refused is not None:
        raise CodedHTTPException(409, refused, "ai_budget_exceeded")


def _require_known_models(estimates: list[RunEstimate]) -> None:
    """OpenRouter answers a model it does not have with a 400, which the
    tests would read as that model's own refusal; refuse it here instead."""
    unknown = list(dict.fromkeys(m for part in estimates for m in unknown_models(part)))
    if unknown:
        raise CodedHTTPException(
            409,
            f"Your provider does not list {', '.join(unknown)}: check the name",
            "model_tests_unknown_model",
        )


def _require_test_set() -> None:
    if store.read_about() is None:
        raise CodedHTTPException(409, runner.NO_TEST_SET, "model_tests_no_test_set")


def _judge(request_judge: str | None) -> str:
    return (request_judge or "").strip() or choices.judge_default()


def _run_estimates(
    ctx: AppContext,
    runs: list[RunChoice],
    judge: str,
    plan: choices.WritePlan | None = None,
) -> list[RunEstimate]:
    """Each run's estimate, on the test set ``plan`` writes when there is one."""
    counts = plan.counts if plan is not None else None
    return [
        choices.estimate_run(ctx, choice.setting, choice.models, judge, counts)
        for choice in runs
    ]


def _plan_write(
    ctx: AppContext, session: Session, body: WriteTestSetRequest
) -> choices.WritePlan:
    plan = choices.plan_write(ctx, session, body.writer_model.strip(), body.sample_size)
    if plan is None:
        raise CodedHTTPException(409, runner.NO_CAPTIONS, "model_tests_no_captions")
    return plan


def _queue_write(
    session: Session, body: WriteTestSetRequest, plan: choices.WritePlan
) -> ModelTestRun:
    return runner.queue_test_set(
        session,
        writer=body.writer_model.strip(),
        sample_size=body.sample_size,
        estimate=plan.estimate,
    )


def _lines(setting: ModelTestJob, estimate: RunEstimate) -> list[EstimateLineRead]:
    return [
        EstimateLineRead(
            setting=setting,
            model=line.model,
            role=line.role,
            low_usd=line.low_usd,
            high_usd=line.high_usd,
            reason=line.reason,
        )
        for line in estimate.lines
    ]


@router.get("", response_model=ModelTestsOverview)
def overview(
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = None,
    session: Session = Depends(get_session),
) -> ModelTestsOverview:
    """The test set, what each setting would start from, and the runs, newest
    first."""
    try:
        page = parse_cursor(cursor, limit=limit, sort=_SORT, order=_ORDER)
    except InvalidCursor as exc:
        raise CodedHTTPException(400, str(exc), "invalid_cursor") from exc
    query = select(ModelTestRun).order_by(col(ModelTestRun.id).desc())
    if page.after_id is not None:
        query = query.where(col(ModelTestRun.id) < page.after_id)
    rows = session.exec(query.limit(page.fetch)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    about = store.read_about()
    found = choices.defaults()
    return ModelTestsOverview(
        test_set=_summary(about) if about is not None else None,
        defaults=ModelTestDefaults(
            writer=found.writer,
            judge=found.judge,
            settings={
                name: ModelTestSettingModels(
                    current=models.current, recommended=models.recommended
                )
                for name, models in found.settings.items()
            },
        ),
        runs=ModelTestRunPage(
            items=[_run_read(row) for row in rows],
            next_cursor=keyset_cursor(
                sort=_SORT, order=_ORDER, value=None, last_id=require_id(rows[-1])
            )
            if more
            else None,
        ),
    )


@router.get("/test-set", response_model=TestSetRead)
def test_set() -> TestSetRead:
    """The test set by video, with every key."""
    found = store.read_test_set()
    if found is None:
        raise CodedHTTPException(404, runner.NO_TEST_SET, "model_tests_no_test_set")
    about = found["about"]
    dropped = about.get("dropped")
    return TestSetRead(
        **_summary(about).model_dump(),
        items=[TestSetVideo.model_validate(video) for video in found["videos"]],
        dropped_videos=[
            TestSetDropped(
                video=str(entry.get("video") or ""),
                title=str(entry.get("title") or ""),
                reason=str(entry.get("reason") or ""),
            )
            for entry in (dropped if isinstance(dropped, list) else [])
            if isinstance(entry, dict)
        ],
    )


@router.post("/test-set", response_model=ModelTestRunRead)
def write_test_set(
    body: WriteTestSetRequest,
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
) -> ModelTestRunRead:
    """Queue writing a new test set; the current one stays until it is done."""
    _require_ai()
    _require_budget()
    plan = _plan_write(ctx, session, body)
    _require_known_models([plan.estimate])
    return _run_read(_queue_write(session, body, plan))


@router.post("/estimate", response_model=EstimateRead)
def estimate_cost(
    body: EstimateRequest,
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
) -> EstimateRead:
    """What the jobs chosen would cost, the runs on the test set ``write``
    would write when it is given. Changes nothing."""
    parts: list[tuple[ModelTestJob, RunEstimate]] = []
    plan = (
        choices.plan_write(
            ctx, session, body.write.writer_model.strip(), body.write.sample_size
        )
        if body.write is not None
        else None
    )
    if plan is not None:
        parts.append(("test_set", plan.estimate))
    judge = _judge(body.judge_model)
    parts += zip(
        (choice.setting for choice in body.runs),
        _run_estimates(ctx, body.runs, judge, plan),
        strict=True,
    )
    return EstimateRead(
        low_usd=round(sum(part.low_usd for _, part in parts), 6),
        high_usd=round(sum(part.high_usd for _, part in parts), 6),
        lines=[line for setting, part in parts for line in _lines(setting, part)],
    )


@router.post("/runs", response_model=ModelTestRunPage)
def start_runs(
    body: StartRunsRequest,
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
) -> ModelTestRunPage:
    """Queue one run per setting chosen, in the order given; with ``write``,
    a new test set first, which the runs are tested on."""
    _require_ai()
    if body.write is None:
        _require_test_set()
    _require_budget()
    plan = _plan_write(ctx, session, body.write) if body.write is not None else None
    judge = _judge(body.judge_model)
    estimates = _run_estimates(ctx, body.runs, judge, plan)
    _require_known_models(
        [plan.estimate, *estimates] if plan is not None else estimates
    )
    rows = (
        [_queue_write(session, body.write, plan)]
        if body.write is not None and plan is not None
        else []
    )
    rows += runner.queue_runs(
        session,
        [
            (ModelTestKind(choice.setting), choice.models, part)
            for choice, part in zip(body.runs, estimates, strict=True)
        ],
        judge=judge,
    )
    return ModelTestRunPage(items=[_run_read(row) for row in rows])


@router.get("/runs/{run_id}", response_model=ModelTestReport)
def run_report(run_id: int, session: Session = Depends(get_session)) -> ModelTestReport:
    """A run and, once it is done, its report."""
    row = _row_or_404(session, run_id)
    report = store.read_report(run_id) if row.status == ModelTestStatus.done else None
    kept = store.report_keys(report or {})
    return ModelTestReport(
        run=_run_read(row),
        # The keys' copy holds every caption: ``items`` and ``questions`` are
        # what the report shows of it.
        report={k: v for k, v in report.items() if k != "keys"}
        if report is not None
        else None,
        items=[TestSetVideo.model_validate(video) for video in kept["videos"]],
        questions=[ReportQuestion.model_validate(q) for q in kept["questions"]],
    )


@router.post("/runs/{run_id}/cancel", response_model=ModelTestRunRead)
def cancel_run(
    run_id: int, session: Session = Depends(get_session)
) -> ModelTestRunRead:
    """Cancel a queued or running job; a finished one is left as it is."""
    _row_or_404(session, run_id)
    return _run_read(runner.cancel(session, run_id))


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(run_id: int, session: Session = Depends(get_session)) -> None:
    """Delete a job and its report. A running one must be cancelled first."""
    row = _row_or_404(session, run_id)
    # Only a write still waiting to run ends the runs queued behind it: a
    # finished one already wrote the test set they will use.
    write_pending = (
        row.kind == ModelTestKind.test_set and row.status == ModelTestStatus.queued
    )
    # In one statement: the worker may be taking the job now.
    removed = session.execute(
        delete(ModelTestRun).where(
            col(ModelTestRun.id) == run_id,
            col(ModelTestRun.status) != ModelTestStatus.running,
        )
    )
    # Then the runs queued behind a write: they were to be tested on it.
    if rowcount(removed) and write_pending:
        session.execute(runner.runs_behind(run_id, ModelTestStatus.cancelled))
    session.commit()
    if not rowcount(removed):
        raise CodedHTTPException(
            409, "Cancel the test before deleting it", "model_tests_running"
        )
    store.report_path(run_id).unlink(missing_ok=True)
