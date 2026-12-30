"""Periodic and on-demand metadata refresh for videos from remote sources."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlmodel import Session, col, select

from ..context import get_engine, get_paths
from ..models import Video, require_id
from . import activity, media_sidecars, parental
from .extract_failure import PAUSING_KINDS
from .thumbnails import save_from_url
from .workers import BackgroundWorker
from .ytdlp_common import (
    EXTRACT_PRIORITY_BACKGROUND,
    classify_ytdlp_error,
    extract_info_gated,
    is_network_error,
    youtube_extractor_args,
)
from .ytdlp_extract import entry_live_status, list_thumbnail_url

logger = logging.getLogger(__name__)

SyncField = Literal["views", "thumbnails", "captions", "titles_descriptions", "all"]

_sync_lock = threading.Lock()
_job_lock = threading.Lock()
_job_state: dict[str, Any] = {
    "running": False,
    "total": 0,
    "done": 0,
    "failed": 0,
    "skipped": 0,
    "current_title": None,
    "current_video_id": None,
    "fields": [],
    "last_error": None,
    "last_error_kind": None,
    "finished_at": None,
}


def get_sync_status() -> dict[str, Any]:
    with _job_lock:
        return dict(_job_state)


def _set_job(**kwargs: Any) -> None:
    with _job_lock:
        _job_state.update(kwargs)


def _extract_metadata(url: str) -> dict[str, Any]:
    return extract_source_info(url, priority=EXTRACT_PRIORITY_BACKGROUND)


def extract_source_info(url: str, *, priority: int) -> dict[str, Any]:
    """Full yt-dlp metadata (description, tags, dates) for ``url``, no download."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extractor_args": youtube_extractor_args(),
    }
    info = extract_info_gated(
        url,
        opts,
        cache_key=f"meta-sync:{url}",
        priority=priority,
    )
    return info or {}


def _normalize_fields(fields: list[str] | None) -> set[str]:
    if not fields or "all" in fields:
        return {"views", "thumbnails", "captions", "titles_descriptions"}
    allowed = {"views", "thumbnails", "captions", "titles_descriptions"}
    return {f for f in fields if f in allowed} or {
        "views",
        "thumbnails",
        "captions",
        "titles_descriptions",
    }


def refresh_video_metadata(
    video_id: int,
    *,
    fields: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch fresh metadata from the source URL and update the video row.

    Returns a dict of changed fields (useful for the watch-page banner).
    Customized title/description are preserved; only view counts and other
    non-user-editable stats are force-updated.
    """
    want = _normalize_fields(fields)

    with Session(get_engine()) as session:
        video = session.get(Video, video_id)
        if video is None:
            raise ValueError(f"Video {video_id} not found")
        if not video.source_url:
            raise ValueError("No source URL to refresh from")
        source_url = video.source_url

    info = _extract_metadata(source_url)
    changed: dict[str, Any] = {}

    with Session(get_engine()) as session:
        video = session.get(Video, video_id)
        if video is None:
            return {}

        remote_title = info.get("title")
        remote_description = info.get("description")

        if "titles_descriptions" in want or "views" in want:
            if remote_title and remote_title != video.source_title:
                video.source_title = remote_title
            if remote_description != video.source_description:
                video.source_description = remote_description

        if "views" in want:
            new_view_count = info.get("view_count")
            if new_view_count is not None and new_view_count != video.view_count:
                changed["view_count"] = (video.view_count, new_view_count)
                video.view_count = new_view_count

            new_sub_count = info.get("channel_follower_count")
            if (
                new_sub_count is not None
                and new_sub_count != video.channel_subscriber_count
            ):
                video.channel_subscriber_count = new_sub_count

            channel_url = info.get("uploader_url") or info.get("channel_url")
            if channel_url and channel_url != video.channel_url:
                video.channel_url = channel_url

            channel_name = info.get("uploader") or info.get("channel")
            if channel_name and not video.channel:
                video.channel = channel_name

        if "thumbnails" in want and video.id is not None:
            thumb_path = save_from_url(
                info.get("thumbnail"),
                video.id,
                list_url=list_thumbnail_url(info, info.get("id")),
            )
            if thumb_path:
                video.thumbnail_path = thumb_path

        if "titles_descriptions" in want:
            if (
                not video.title_is_custom
                and remote_title
                and remote_title != video.title
            ):
                changed["title"] = (video.title, remote_title)
                video.title = remote_title

            if (
                not video.description_is_custom
                and remote_description != video.description
            ):
                changed["description"] = (video.description, remote_description)
                video.description = remote_description

        from .chapters import apply_source_chapters

        apply_source_chapters(video, info, replace_empty=False)

        # Whether it was a livestream (chat replay), whatever fields were asked
        # for. A file downloaded while YouTube was still processing the stream
        # (post_live) holds only its last hours: it keeps that value for good.
        live_status = entry_live_status(info)
        if (
            live_status is not None
            and video.live_status != "post_live"
            and live_status != video.live_status
        ):
            video.live_status = live_status

        video.metadata_synced_at = datetime.now(UTC)
        session.add(video)
        parental.learn_addresses(
            session, info.get("uploader_url"), info.get("channel_url")
        )
        session.commit()

    media_sidecars.refresh(video_id)

    if "captions" in want:
        try:
            from .downloads.subtitles import download_subtitles
            from .subtitle_retry import apply_subtitle_outcome, captions_fetch_allowed

            with Session(get_engine()) as session:
                video = session.get(Video, video_id)
                if video is None:
                    return changed
                if not captions_fetch_allowed(video):
                    return changed
                media = get_paths().downloads / video.file_path
                tracks_url = source_url
            outcome = download_subtitles(media, tracks_url)
            apply_subtitle_outcome(video_id, outcome)
        except Exception:
            logger.warning(
                "caption refresh failed for video %s", video_id, exc_info=True
            )

    return changed


def _log_refresh_failure(what: str, video_id: int | None, exc: Exception) -> None:
    """One line when the source is unreachable (offline, proxy down), else a traceback."""
    if is_network_error(exc):
        first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
        logger.warning(
            "%s skipped for video %s: source unreachable (%s)",
            what,
            video_id,
            first_line[:200] or type(exc).__name__,
        )
        logger.debug("%s failed for video %s", what, video_id, exc_info=True)
        return
    logger.warning("%s failed for video %s", what, video_id, exc_info=True)


def _should_sync(video: Video, min_interval_hours: int = 24) -> bool:
    if not video.source_url:
        return False
    if video.metadata_synced_at is None:
        return True
    cutoff = datetime.now(UTC) - timedelta(hours=min_interval_hours)
    synced = video.metadata_synced_at
    if synced.tzinfo is None:
        synced = synced.replace(tzinfo=UTC)
    return synced < cutoff


def _run_bulk_job(video_ids: list[int], want: list[str]) -> None:
    act = activity.start(
        "metadata_sync",
        "Syncing video metadata",
        reason="Bulk metadata refresh started",
        engine="yt-dlp",
        total=len(video_ids),
        done=0,
        detail=f"0/{len(video_ids)}",
    )
    try:
        for vid in video_ids:
            with Session(get_engine()) as session:
                video = session.get(Video, vid)
                if video is None or not video.source_url:
                    _set_job(skipped=_job_state["skipped"] + 1)
                    continue
                title = video.title
                _set_job(current_title=title, current_video_id=vid)
                act.update(
                    detail=title,
                    done=_job_state["done"]
                    + _job_state["failed"]
                    + _job_state["skipped"],
                )
            try:
                with _sync_lock:
                    refresh_video_metadata(vid, fields=want)
                _set_job(done=_job_state["done"] + 1)
            except Exception as exc:  # noqa: BLE001 - logged by _log_refresh_failure
                _log_refresh_failure("metadata refresh", vid, exc)
                _set_job(
                    failed=_job_state["failed"] + 1,
                    last_error=str(exc),
                    last_error_kind=classify_ytdlp_error(exc)[0],
                )
        act.finish(
            detail=(
                f"{_job_state['done']} synced"
                + (f", {_job_state['failed']} failed" if _job_state["failed"] else "")
            )
        )
    except Exception as exc:
        act.finish(status="failed", error=str(exc)[:500])
        raise
    finally:
        if not act._closed:
            act.discard()
        _set_job(
            running=False,
            current_title=None,
            current_video_id=None,
            finished_at=datetime.now(UTC).isoformat(),
        )


def start_bulk_sync(
    video_ids: list[int] | None = None,
    fields: list[str] | None = None,
) -> dict[str, Any]:
    """Queue a background bulk metadata sync. Returns immediate status."""
    with Session(get_engine()) as session:
        if video_ids:
            chosen = [video for vid in video_ids if (video := session.get(Video, vid))]
            ids = [require_id(video) for video in chosen]
            if chosen and not any(video.source_url for video in chosen):
                return {
                    "started": False,
                    "detail": (
                        "The selected video has no source link to sync from"
                        if len(chosen) == 1
                        else "None of the selected videos has a source link to sync from"
                    ),
                    "total": 0,
                }
        else:
            ids = [
                vid
                for vid in session.exec(
                    select(col(Video.id)).where(col(Video.source_url).is_not(None))
                ).all()
                if vid is not None
            ]

    if not ids:
        return {"started": False, "detail": "No videos to sync", "total": 0}

    want = sorted(_normalize_fields(fields))
    with _job_lock:
        if _job_state["running"]:
            return {
                "started": False,
                "detail": "Metadata sync already running",
                **dict(_job_state),
            }
        # Running from here on, not from when the thread gets going: whoever
        # started it asks how it went, and two must not start side by side.
        _job_state.update(
            running=True,
            total=len(ids),
            done=0,
            failed=0,
            skipped=0,
            current_title=None,
            current_video_id=None,
            fields=want,
            last_error=None,
            last_error_kind=None,
            finished_at=None,
        )

    t = threading.Thread(
        target=_run_bulk_job,
        args=(ids, want),
        daemon=True,
        name="metadata-sync-bulk",
    )
    t.start()
    return {
        "started": True,
        "detail": f"Syncing {len(ids)} video(s)",
        "total": len(ids),
        "fields": want,
    }


class _Failures:
    """Which videos the periodic sync leaves alone for now, after they failed.

    A video that is gone from YouTube waits the interval like one that worked. Tried
    again every hour, a batch of them was asked for around the clock and no other
    video got its turn. When YouTube refuses or cannot be reached it is not the
    video's fault: after a few of those in a row the pass ends, and nothing waits
    longer than for the next one.
    """

    #: Refusals in a row that mean an outage, not videos YouTube always refuses.
    IN_A_ROW = 3

    def __init__(self) -> None:
        self._tried_at: dict[int, datetime] = {}
        self._waits: set[int] = set()
        self._refused: list[int] = []

    def next_first(self, videos: list[Video], interval_hours: int) -> list[Video]:
        """``videos`` that may be tried now, the longest untried first."""
        cutoff = datetime.now(UTC) - timedelta(hours=interval_hours)
        never = datetime.min.replace(tzinfo=UTC)

        def tried_at(video: Video) -> datetime:
            return self._tried_at.get(require_id(video), never)

        ready = [
            v
            for v in videos
            if require_id(v) not in self._waits or tried_at(v) <= cutoff
        ]
        self._refused = []
        return sorted(ready, key=tried_at)

    def answered(self) -> None:
        """YouTube answered, so the refusals just before were about those videos."""
        self._waits.update(self._refused)
        self._refused = []

    def outage(self, video_id: int, exc: Exception) -> bool:
        """Take in a failure. True when it looks like YouTube is not answering."""
        self._tried_at[video_id] = datetime.now(UTC)
        self._waits.discard(video_id)
        kind, _ = classify_ytdlp_error(exc)
        if kind not in PAUSING_KINDS and not is_network_error(exc):
            self.answered()
            self._waits.add(video_id)
            return False
        self._refused.append(video_id)
        return len(self._refused) >= self.IN_A_ROW


def run_periodic_sync(
    worker: BackgroundWorker, interval_hours: int = 24, batch_size: int = 20
) -> None:
    """Worker loop: refresh stale metadata for all syncable videos, hourly."""
    failures = _Failures()
    while not worker.stopping:
        with _sync_lock:
            with Session(get_engine()) as session:
                all_videos = session.exec(
                    select(Video).where(col(Video.source_url).is_not(None))
                ).all()
                stale = failures.next_first(
                    [v for v in all_videos if _should_sync(v, interval_hours)],
                    interval_hours,
                )

            batch = stale[:batch_size]
            if batch:
                act = activity.start(
                    "metadata_sync",
                    "Periodic metadata refresh",
                    reason=f"Scheduled sync (every {interval_hours}h)",
                    engine="yt-dlp",
                    total=len(batch),
                    done=0,
                )
                try:
                    for i, video in enumerate(batch):
                        if worker.stopping:
                            break
                        act.update(done=i, detail=video.title)
                        try:
                            refresh_video_metadata(require_id(video))
                            failures.answered()
                        except Exception as exc:  # noqa: BLE001 - logged by _log_refresh_failure
                            _log_refresh_failure(
                                "periodic metadata refresh", video.id, exc
                            )
                            if failures.outage(require_id(video), exc):
                                break
                    act.finish(detail=f"{len(batch)} video(s)")
                except Exception as exc:
                    logger.warning("periodic metadata refresh failed", exc_info=True)
                    act.finish(status="failed", error=str(exc)[:500])
                finally:
                    if not act._closed:
                        act.discard()

        if worker.stopping:
            return
        try:
            from . import channel_catalog

            channel_catalog.refresh_stale_catalogs()
        except Exception:
            logger.warning("refreshing stale channel catalogs failed", exc_info=True)

        try:
            from .playlist_sync import sync_subscribed_playlists

            sync_subscribed_playlists()
        except Exception:
            logger.warning("syncing subscribed playlists failed", exc_info=True)

        # Re-read interval so Settings changes apply without restart.
        try:
            from . import app_settings as settings_svc

            interval_hours = int(
                settings_svc.load().get("metadata_sync_interval_hours")
                or interval_hours
            )
        except Exception:
            logger.warning(
                "could not re-read the metadata sync interval", exc_info=True
            )
        if worker.sleep(3600):
            return


def create_sync_worker(interval_hours: int = 24) -> BackgroundWorker:
    return BackgroundWorker(
        "metadata-sync",
        lambda worker: run_periodic_sync(worker, interval_hours=interval_hours),
    )
