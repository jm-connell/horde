"""Aggregate numbers for dashboards (Homepage, Grafana): ``GET /api/stats/summary``.

Readable with the monitoring token (``Authorization: Bearer hrd_mon_...``) or an
administrator's session; see ``services/stats_summary.py`` for what it counts.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_monitor_or_admin
from ..context import AppContext, get_ctx
from ..response_schemas import StatsSummary
from ..services.stats_summary import summary_cache

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get(
    "/summary",
    response_model=StatsSummary,
    dependencies=[Depends(require_monitor_or_admin)],
)
def stats_summary(request: Request, ctx: AppContext = Depends(get_ctx)):
    """Library, disk, queue, live, watch, AI and system numbers (cached ~20 s)."""
    return summary_cache(request.app).get(request.app, ctx)
