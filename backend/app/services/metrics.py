"""Prometheus text exposition for ``GET /api/metrics``.

Hand-rolled (the format is a few lines of text) so there is no new dependency. Every
value comes from memory, a handful of ``GROUP BY`` queries or a ``stat`` call, so a
scrape every 15 s costs next to nothing.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from sqlalchemy import func
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from ..context import ctx_for_app, get_paths
from ..models import (
    AiJob,
    AiJobStatus,
    ChannelCatalog,
    ChannelCatalogStatus,
    DownloadJob,
    JobStatus,
    Video,
)
from ..response_schemas import StatsSummary
from . import app_settings
from .backup import schedule as backup_schedule
from .stats_summary import summary_cache

logger = logging.getLogger(__name__)

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


class RequestStats:
    """Counts HTTP responses by status class and sums their latency.

    One instance lives on ``app.state`` (created by ``install_security``), so every
    app, including each test app, has its own.
    """

    CLASSES = ("1xx", "2xx", "3xx", "4xx", "5xx")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts = dict.fromkeys(self.CLASSES, 0)
        self._seconds = 0.0

    def record(self, status: int, seconds: float) -> None:
        klass = f"{status // 100}xx"
        with self._lock:
            if klass in self._counts:
                self._counts[klass] += 1
            self._seconds += seconds

    def snapshot(self) -> tuple[dict[str, int], float]:
        with self._lock:
            return dict(self._counts), self._seconds


def _label_value(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class _Exposition:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def metric(
        self,
        name: str,
        help_text: str,
        kind: str,
        samples: Iterable[tuple[dict[str, str], float | int]],
    ) -> None:
        self.lines.append(f"# HELP {name} {help_text}")
        self.lines.append(f"# TYPE {name} {kind}")
        for labels, value in samples:
            if labels:
                rendered = ",".join(
                    f'{key}="{_label_value(val)}"' for key, val in labels.items()
                )
                self.lines.append(f"{name}{{{rendered}}} {value}")
            else:
                self.lines.append(f"{name} {value}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def _status_counts(engine: Engine, column: Any) -> dict[str, int]:
    with Session(engine) as session:
        rows = session.exec(select(column, func.count()).group_by(column)).all()
    return {getattr(status, "value", str(status)): int(n) for status, n in rows}


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _summary_metrics(out: _Exposition, summary: StatsSummary) -> None:
    """The ``/api/stats/summary`` numbers the gauges around them do not cover."""
    lib = summary.library
    out.metric(
        "horde_library_channels",
        "Channels in the library.",
        "gauge",
        [({}, lib.channel_count)],
    )
    out.metric(
        "horde_library_duration_seconds",
        "Running time of the library.",
        "gauge",
        [({}, lib.total_duration_seconds)],
    )
    out.metric(
        "horde_library_bytes",
        "Disk the library uses: videos, everything (the Storage panel's total), trash.",
        "gauge",
        [
            ({"kind": "videos"}, lib.video_bytes),
            ({"kind": "total"}, lib.total_bytes),
            ({"kind": "trash"}, lib.trash_bytes),
        ],
    )
    out.metric(
        "horde_library_videos_added",
        "Videos added to the library in the last 24 hours and 7 days.",
        "gauge",
        [({"window": "24h"}, lib.added_24h), ({"window": "7d"}, lib.added_7d)],
    )
    dl = summary.downloads
    out.metric(
        "horde_download_queue_held",
        "1 while queued downloads wait for disk space.",
        "gauge",
        [({}, int(dl.held_code is not None))],
    )
    out.metric(
        "horde_downloads_completed_24h",
        "Library downloads whose video arrived in the last 24 hours.",
        "gauge",
        [({}, dl.completed_24h)],
    )
    live = summary.live
    out.metric(
        "horde_live_followed_channels",
        "Channels anyone follows.",
        "gauge",
        [({}, live.followed_channels)],
    )
    out.metric(
        "horde_live_channels_live",
        "Followed channels live at their last check.",
        "gauge",
        [({}, live.live_now)],
    )
    out.metric(
        "horde_live_recording",
        "Live broadcasts Horde is relaying and buffering for rewind.",
        "gauge",
        [({}, live.recording_now)],
    )
    out.metric(
        "horde_watch_seconds_7d",
        "Seconds watched in the last 7 days, all accounts together.",
        "gauge",
        [({}, summary.watch.watch_seconds_7d)],
    )
    out.metric(
        "horde_watch_videos_finished_7d",
        "Videos played to the end in the last 7 days, all accounts together.",
        "gauge",
        [({}, summary.watch.videos_finished_7d)],
    )
    out.metric(
        "horde_ask_videos_indexed",
        "Videos whose captions are in Ask's index.",
        "gauge",
        [({}, summary.ai.videos_indexed)],
    )
    out.metric(
        "horde_review_pending_videos",
        "Downloaded videos waiting in Review.",
        "gauge",
        [({}, summary.library.review_pending)],
    )
    yt = summary.youtube
    out.metric(
        "horde_youtube_paused",
        "1 while Horde's YouTube work backs off after a rate limit or bot check.",
        "gauge",
        [({}, int(yt.paused))],
    )
    out.metric(
        "horde_youtube_paused_seconds",
        "Seconds until the paused YouTube work resumes (0 when not paused).",
        "gauge",
        [({}, yt.paused_seconds_left)],
    )
    if yt.last_failure_kind is not None and yt.last_failure_age_seconds is not None:
        out.metric(
            "horde_youtube_last_failure_timestamp_seconds",
            "When the last YouTube request failed, by kind (absent until one fails).",
            "gauge",
            [
                (
                    {"kind": yt.last_failure_kind},
                    int(time.time()) - yt.last_failure_age_seconds,
                )
            ],
        )
    out.metric(
        "horde_youtube_cookies_configured",
        "1 when YouTube cookies are set up.",
        "gauge",
        [({}, int(yt.cookies_configured))],
    )
    if yt.pot_provider_up is not None:
        out.metric(
            "horde_pot_provider_up",
            "1 when the PO-token provider answered its last probe.",
            "gauge",
            [({}, int(yt.pot_provider_up))],
        )
    system = summary.system
    out.metric(
        "horde_build_info",
        "The running version (always 1).",
        "gauge",
        [({"version": system.version}, 1)],
    )
    if system.update_available is not None:
        out.metric(
            "horde_update_available",
            "1 when the last update check found a newer version.",
            "gauge",
            [({}, int(system.update_available))],
        )
    out.metric(
        "horde_uptime_seconds",
        "Seconds since the Horde process started.",
        "gauge",
        [({}, system.uptime_seconds)],
    )
    if system.memory_rss_bytes is not None:
        out.metric(
            "horde_process_resident_memory_bytes",
            "Resident memory of the Horde process.",
            "gauge",
            [({}, system.memory_rss_bytes)],
        )
    out.metric(
        "horde_storage_warning",
        "1 when the data folder is on a network filesystem (SQLite can be corrupted).",
        "gauge",
        [({}, int(system.storage_warning))],
    )
    out.metric(
        "horde_ready",
        "1 when /api/ready would answer ready.",
        "gauge",
        [({}, int(system.ready))],
    )


def render_metrics(app: FastAPI, engine: Engine) -> str:
    """The full exposition text."""
    from .downloads.queue import download_queue

    out = _Exposition()

    jobs = _status_counts(engine, DownloadJob.status)
    out.metric(
        "horde_download_jobs",
        "Download jobs by status.",
        "gauge",
        ((({"status": s.value}), jobs.get(s.value, 0)) for s in JobStatus),
    )
    outcomes = download_queue.outcomes.snapshot()
    out.metric(
        "horde_downloads_finished_total",
        "Download jobs that ended since Horde started, by outcome.",
        "counter",
        (({"outcome": s.value}, outcomes.get(s, 0)) for s in outcomes),
    )
    out.metric(
        "horde_download_queue_paused",
        "1 while the download queue is paused.",
        "gauge",
        [({}, int(download_queue.is_paused()))],
    )
    ai_jobs = _status_counts(engine, AiJob.status)
    out.metric(
        "horde_ai_jobs",
        "AI jobs by status.",
        "gauge",
        ((({"status": s.value}), ai_jobs.get(s.value, 0)) for s in AiJobStatus),
    )
    catalogs = _status_counts(engine, ChannelCatalog.status)
    out.metric(
        "horde_catalog_channels",
        "Channel catalogs by status (queued and indexing form the catalog queue).",
        "gauge",
        (
            (({"status": s.value}), catalogs.get(s.value, 0))
            for s in ChannelCatalogStatus
        ),
    )
    with Session(engine) as session:
        videos = int(session.scalar(select(func.count(col(Video.id)))) or 0)
    out.metric(
        "horde_library_videos", "Videos in the library.", "gauge", [({}, videos)]
    )
    _summary_metrics(out, summary_cache(app).get(app, ctx_for_app(app)))

    registry = getattr(app.state, "workers", None)
    workers = registry.status() if registry is not None else {}
    out.metric(
        "horde_worker_up",
        "1 when the background worker is running (or finished its one-shot job).",
        "gauge",
        (({"worker": name}, int(ok)) for name, ok in sorted(workers.items())),
    )

    db_file = engine.url.database
    if db_file and db_file != ":memory:":
        db_path = Path(db_file)
        out.metric(
            "horde_db_size_bytes",
            "Size of the SQLite database file and its write-ahead log.",
            "gauge",
            [
                ({"file": "db"}, _file_size(db_path)),
                ({"file": "wal"}, _file_size(db_path.with_name(db_path.name + "-wal"))),
            ],
        )
    try:
        latest = backup_schedule.newest_archive(get_paths())
        backup_time = int(latest.stat().st_mtime) if latest is not None else 0
    except app_settings.SettingsError, OSError:
        # A prune or a share that went away between listing and reading.
        logger.debug("the newest backup is unavailable for metrics", exc_info=True)
        backup_time = 0
    out.metric(
        "horde_last_backup_timestamp_seconds",
        "Modification time of the newest scheduled backup (0 when there is none).",
        "gauge",
        [({}, backup_time)],
    )

    disk_samples: list[tuple[dict[str, str], float | int]] = []
    for label, path in (
        ("downloads", get_paths().downloads),
        ("data", Path(db_file or ".")),
    ):
        target = path if path.is_dir() else path.parent
        try:
            usage = shutil.disk_usage(target)
        except OSError:
            logger.debug("disk usage unavailable for %s", target, exc_info=True)
            continue
        disk_samples.append(({"volume": label, "kind": "free"}, usage.free))
        disk_samples.append(({"volume": label, "kind": "total"}, usage.total))
    out.metric(
        "horde_disk_bytes",
        "Free and total bytes of the volume holding the downloads and the data folder.",
        "gauge",
        disk_samples,
    )

    stats = getattr(app.state, "request_stats", None)
    if stats is not None:
        counts, seconds = stats.snapshot()
        out.metric(
            "horde_http_requests_total",
            "HTTP responses by status class.",
            "counter",
            (({"status_class": klass}, n) for klass, n in counts.items()),
        )
        out.metric(
            "horde_http_request_seconds_total",
            "Total time spent handling HTTP requests.",
            "counter",
            [({}, round(seconds, 6))],
        )
    return out.text()
