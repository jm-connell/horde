import asyncio
import logging
import os
import secrets
import shutil
import signal
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles

from . import base_path, config
from .api import (
    ai,
    app_settings,
    ask,
    backgrounds,
    backup,
    channels,
    chat_replay,
    comments,
    compat,
    discover,
    downloads,
    follows,
    fonts,
    history,
    live,
    member_view,
    model_tests,
    notifications,
    playlists,
    preview,
    review,
    setup,
    stats,
    system,
    takeout,
    trash,
    users,
    video_ai,
    video_media,
    videos,
)
from .api import (
    auth as auth_api,
)
from .api import (
    stream_ai as stream_ai_api,
)
from .auth import (
    E2E_PUBLIC_ROUTES,
    current_user,
    ensure_admin,
    require_monitor_or_admin,
)
from .config import HORDE_RUNTIME, LIVE_POLL_SEC, short_git_sha
from .context import (
    AppContext,
    activate,
    build_context,
    ctx_for_app,
    deactivate,
    get_ctx,
    install_context,
)
from .database import init_db
from .e2e_mode import enabled as e2e_enabled
from .errors import error_response
from .logging_config import configure_logging
from .openapi_responses import PROMETHEUS_TEXT
from .response_schemas import (
    ErrorResponse,
    HealthFull,
    HealthPublic,
    OkResponse,
    PingResponse,
    UpdateCheckRead,
)
from .schemas import ReadyResponse
from .security import host_policy_warning, install_security
from .services import app_settings as app_settings_svc
from .services import desktop_status, dns_cache, ffmpeg_progress
from .services.ai.worker import recover_ai_jobs
from .services.auth.accounts import AuthUser
from .services.backup import media_restore
from .services.backup import schedule as backup_schedule
from .services.backup.archive import remove_stale_snapshots
from .services.backup.restore import (
    apply_pending,
    finish_pending,
    sweep_unused,
    undo_swapped,
)
from .services.channel_catalog import recover_catalog_jobs
from .services.downloads.staging import gc_orphaned_device_dirs
from .services.duplicate_groups import DuplicateGroupCache
from .services.health import build_readiness
from .services.health import health_cache as _health_cache
from .services.metrics import CONTENT_TYPE as metrics_content_type
from .services.metrics import render_metrics
from .services.scanner import cleanup_orphans, create_scanner_workers
from .services.search_cache import SearchCache
from .services.server_log import ServerLog
from .services.storage_check import network_storage_warning

logger = logging.getLogger(__name__)

configure_logging()

logger = logging.getLogger(__name__)


def _frontend_dir() -> Path:
    """Production image uses backend/static. Browser e2e points at frontend/dist."""
    override = os.environ.get("HORDE_FRONTEND_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parent.parent / "static"


# Static frontend build copied next to the backend in the Docker image.
FRONTEND_DIR = _frontend_dir()
WIKI_DIR = FRONTEND_DIR / "wiki"


#: The Playwright suite runs this module with ``HORDE_E2E=1`` (see ``e2e/serve.py``).
#: This is the only place the environment decides: the mounted routes and the
#: public-route list follow it, everything below reads ``ctx.e2e``.
E2E = e2e_enabled()
if E2E:
    # Before any e2e route is mounted or anything is seeded (e2e_mode explains).
    from .context import Paths
    from .e2e_mode import require_test_runtime

    require_test_runtime(Paths.from_env().data, Paths.from_env().downloads)


def _install_shutdown_signals(event: threading.Event) -> Callable[[], None]:
    """Set ``event`` the moment SIGINT/SIGTERM arrives, then defer to the old handler.

    Uvicorn waits for open connections before it runs the lifespan shutdown, so a
    stream that only watched a lifespan-set flag would hold the shutdown until the
    graceful timeout. Wrapping the handler lets streams end as soon as the signal
    lands. Only the main thread may install handlers (not true under TestClient).

    A signal that is ignored (``SIG_IGN``) or has no Python handler is left alone:
    the process will not shut down because of it, so the event must not be set.
    """
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    previous: dict[int, Any] = {}

    def make_handler(signum: int) -> Callable[[int, Any], None]:
        chained = previous[signum]

        def handler(received: int, frame: Any) -> None:
            event.set()
            if callable(chained):
                chained(received, frame)
            elif chained == signal.SIG_DFL:
                signal.signal(received, signal.SIG_DFL)
                signal.raise_signal(received)

        return handler

    for signum in (signal.SIGINT, signal.SIGTERM):
        old = signal.getsignal(signum)
        if not (callable(old) or old == signal.SIG_DFL):
            continue
        previous[signum] = old
        signal.signal(signum, make_handler(signum))

    def restore() -> None:
        for signum, old in previous.items():
            if old is not None:
                signal.signal(signum, old)

    return restore


def _start_workers(app_: FastAPI, ctx: AppContext) -> None:
    """Recover interrupted work, then start every background worker.

    Workers stop in the reverse of this order, so what others depend on comes first.
    """
    registry = ctx.workers
    download_queue = ctx.download_queue
    from .services import (
        channel_autodownload,
        channel_catalog,
        channel_retention,
        compat_rendition,
        job_metadata,
        stream_ai,
        subtitle_retry,
    )
    from .services import (
        trash as trash_svc,
    )
    from .services.ai import worker as ai_worker
    from .services.comments import worker as comments_worker
    from .services.discovery import gather as discovery_gather
    from .services.discovery import warm as discovery_warm
    from .services.knowledge import worker as knowledge_worker
    from .services.live import directory as live_directory
    from .services.metadata_sync import create_sync_worker
    from .services.model_tests import runner as model_tests_runner
    from .services.sprites import sprite_pool

    registry.start(ffmpeg_progress.children_worker())
    health = _health_cache(app_)
    if health.pot_base_url:
        registry.start(health.create_pot_worker(ctx))
    registry.start(download_queue)
    registry.start(ctx.ffmpeg_queue)
    registry.start(download_queue.create_reaper())
    download_queue.recover()
    gc_orphaned_device_dirs()
    from .services.temp_sweep import run_boot_cleanup

    run_boot_cleanup()
    sweep_unused(ctx.paths)
    remove_stale_snapshots(ctx.paths.data)
    recover_ai_jobs()
    recover_catalog_jobs()
    model_tests_runner.recover_model_tests()
    registry.start(sprite_pool)
    for worker in create_scanner_workers():
        registry.start(worker)
    settings = app_settings_svc.load()
    registry.start(create_sync_worker(settings.get("metadata_sync_interval_hours", 24)))
    for worker in ai_worker.create_workers():
        registry.start(worker)
    registry.start(model_tests_runner.create_worker())
    registry.start(channel_catalog.create_catalog_worker())
    registry.start(channel_autodownload.create_worker())
    if LIVE_POLL_SEC > 0:
        ctx.live.poller = live_directory.create_worker()
        registry.start(ctx.live.poller)
    registry.start(subtitle_retry.create_worker())
    registry.start(knowledge_worker.create_worker())
    registry.start(comments_worker.create_worker())
    registry.start(stream_ai.create_worker())
    registry.start(discovery_gather.create_worker(ctx.discovery))
    registry.start(discovery_warm.create_worker())
    registry.start(job_metadata.create_worker())
    registry.start(trash_svc.create_worker())
    registry.start(channel_retention.create_worker())
    registry.start(ctx.notifier.create_worker())
    registry.start(ctx.sidecars.create_worker())
    registry.start(compat_rendition.create_probe_backfill_worker())
    registry.start(backup_schedule.create_worker(ctx))
    media_restore_worker = media_restore.create_worker(ctx)
    if media_restore_worker is not None:
        registry.start(media_restore_worker)


def install_caches(app_: FastAPI, ctx: AppContext) -> None:
    """Build the request-path caches on the context. ``lifespan`` and the test app call this.

    ``app.state.search_cache`` / ``duplicate_groups`` alias the context's objects,
    which is where the routers read them.
    """
    search = SearchCache()
    search.attach(ctx.engine)
    ctx.caches["search_cache"] = search
    ctx.caches["duplicate_groups"] = DuplicateGroupCache()
    app_.state.search_cache = search
    app_.state.duplicate_groups = ctx.caches["duplicate_groups"]


def _boot_e2e(app_: FastAPI, ctx: AppContext) -> None:
    """Browser-test boot: seed the library, start no worker, never reach the network."""
    from .e2e_seed import prepare

    prepare(ctx, os.environ.get("HORDE_E2E_MODE", "app"))


def _seed_follows() -> None:
    from .services import follows

    try:
        added = follows.seed_administrators()
    except Exception:
        logger.warning("could not seed followed channels", exc_info=True)
        return
    if added:
        logger.info("followed %s library channels for administrators", added)


async def _boot_production(app_: FastAPI, ctx: AppContext) -> None:
    warning = network_storage_warning(ctx.paths.data)
    app_.state.storage_warning = warning
    if warning:
        logger.error("Storage problem: %s", warning)
    cleanup_orphans()
    _seed_follows()
    from .services.ytdlp_common import ensure_plugins_loaded

    ensure_plugins_loaded()
    await preview.init_preview_client()
    _start_workers(app_, ctx)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # A test may have installed a context of its own; otherwise build one from the
    # environment and remove it again on the way out.
    injected = getattr(app.state, "ctx", None)
    ctx = injected or build_context(e2e=E2E)
    previous = activate(ctx)
    restore_signals = None
    stop_dns_cache = None
    try:
        install_context(app, ctx)
        install_caches(app, ctx)
        ctx.paths.ensure()
        ctx.server_log = ServerLog(ctx.paths.logs)
        ctx.server_log.install()
        # Marks each start in the log; no "stopped" before it means a crash.
        logger.info("Horde is starting")
        swapped = False
        if not ctx.e2e:
            # No connection may hold horde.db open while a restore swaps it
            # (Windows refuses to move an open file).
            ctx.engine.dispose()
            swapped = apply_pending(ctx.paths)
            # The swap may have replaced horde.db: no pooled connection may still
            # hold the old file open.
            ctx.engine.dispose()
        try:
            init_db(ctx.engine)
        except Exception as exc:
            # The failed upgrade may still hold the restored file open.
            ctx.engine.dispose()
            # A database this start restored that cannot be upgraded: start on
            # the old data. Any other start's failure is not the restore's.
            if not swapped or not undo_swapped(
                ctx.paths, f"The restored database could not be opened: {exc}"
            ):
                raise
            init_db(ctx.engine)
        if not ctx.e2e:
            finish_pending(ctx.engine, ctx.paths)
        app_settings_svc.sanitize_stored_ui()
        if app.state.auth.config.disabled:
            logger.warning(
                "HORDE_AUTH_DISABLED is set: Horde is NOT asking anyone to sign in. "
                "Every request that reaches it acts as an administrator%s. Only use "
                "this behind a reverse proxy that authenticates users and is the only "
                "way to reach this port.",
                " (or the user named in the trusted header)"
                if app.state.auth.config.trusted_user_header
                else "",
            )
        base_path.report()
        host_warning = host_policy_warning(app.state.host_policy, app.state.auth.config)
        if host_warning:
            logger.warning(host_warning)
        cookie_file = config.YTDLP_COOKIE_FILE
        if cookie_file is not None and not cookie_file.is_file():
            logger.warning(
                "YTDLP_COOKIE_FILE is set to %s, but there is no such file, so no "
                "cookies are used. In Docker this is a path inside the container: "
                "save the file in your DATA_PATH folder and set "
                "YTDLP_COOKIE_FILE=/app/data/cookies.txt.",
                cookie_file,
            )
        restore_signals = _install_shutdown_signals(ctx.shutdown_event)
        if HORDE_RUNTIME == "desktop":
            # Before the boot branch: it runs under HORDE_E2E too, and stopping
            # last makes its final write describe the stopped server.
            ctx.workers.start(desktop_status.create_worker(ctx))
        if ctx.e2e:
            _boot_e2e(app, ctx)
            # Never used offline, but a test serving a local stream needs it.
            await preview.init_preview_client()
        else:
            stop_dns_cache = dns_cache.install()
            await _boot_production(app, ctx)
        yield
    finally:
        ctx.shutdown_event.set()
        try:
            # Join in a thread: a worker mid-write must not block the event loop
            # that still has to finish closing the connections.
            stuck = await asyncio.to_thread(ctx.workers.stop_all)
            if stuck:
                logger.error("shutdown left running: %s", ", ".join(stuck))
            ctx.live.sessions.close_all()
            await asyncio.to_thread(ctx.live_chat.stop_all)
            await preview.close_preview_client()
        finally:
            if stop_dns_cache is not None:
                stop_dns_cache()
            if restore_signals is not None:
                restore_signals()
            if ctx.server_log is not None:
                logger.info("Horde stopped")
                ctx.server_log.uninstall()
                ctx.server_log = None
            deactivate(previous)
            if injected is None:
                if getattr(app.state, "ctx", None) is ctx:
                    del app.state.ctx
                ctx.engine.dispose()


app = FastAPI(
    title="Horde",
    lifespan=lifespan,
    docs_url=None,  # api_docs() below; FastAPI's own load scripts from a CDN
    redoc_url=None,
    # Every route can fail with the envelope in app/errors.py; say so in the schema.
    responses={
        "default": {"model": ErrorResponse, "description": "Error"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)

# Host allowlist, CSRF, media-only CORS, security headers (see app/security.py).
install_security(app, extra_public_routes=E2E_PUBLIC_ROUTES if E2E else frozenset())


#: Random per process. ``/api/ping`` returns it, so a page that waits for a
#: restart (after a restore) can tell the new process from the old one.
BOOT_ID = secrets.token_urlsafe(9)


def ping():
    """Liveness probe for the PWA: no DB or disk work, never cached."""
    return JSONResponse(
        {"ok": True, "boot": BOOT_ID}, headers={"Cache-Control": "no-store"}
    )


def api_docs():
    """The API reference. Swagger UI is one of Horde's own files (``dist/docs``,
    ``frontend/vite-plugin-api-docs.ts``): the content security policy allows no
    other host, and a server may have no internet."""
    base = base_path.public_path
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Horde API</title>
    <link rel="icon" href="{base("/icon-192.png")}" />
    <link rel="stylesheet" href="{base("/docs/swagger-ui.css")}" />
  </head>
  <body>
    <div id="swagger-ui" data-schema="{base("/openapi.json")}"></div>
    <script src="{base("/docs/swagger-ui-bundle.js")}"></script>
    <script src="{base("/docs/init.js")}"></script>
  </body>
</html>"""
    )


def ready(request: Request):
    """Readiness probe: database reachable, migrations at head, workers alive."""
    report = build_readiness(
        request.app,
        ctx_for_app(request.app).engine,
        _health_cache(request.app).head_revision,
    )
    return JSONResponse(report.model_dump(), status_code=200 if report.ready else 503)


def build_health_payload(app_: FastAPI) -> dict[str, Any]:
    """Everything ``GET /api/health`` returns, built from memory plus three COUNTs
    (and, after a failed YouTube request, a few indexed lookups of that video).

    Kept in one function so a caller can trim or wrap it (the unauthenticated view
    shows less than the signed-in one).
    """
    from sqlmodel import Session, col, func, select

    from .models import DownloadJob, JobStatus, Video

    cache = _health_cache(app_)
    ctx = ctx_for_app(app_)
    with Session(ctx.engine) as session:
        video_count = session.scalar(select(func.count(col(Video.id)))) or 0
        review_count = (
            session.scalar(
                select(func.count(col(Video.id))).where(col(Video.needs_review) == True)  # noqa: E712 - SQL column comparison, not a Python truth test
            )
            or 0
        )
        active_downloads = (
            session.scalar(
                select(func.count(col(DownloadJob.id))).where(
                    col(DownloadJob.status).in_(
                        [JobStatus.downloading, JobStatus.queued]
                    )
                )
            )
            or 0
        )

    disk = None
    try:
        usage = shutil.disk_usage(ctx.paths.downloads)
        disk = {
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
        }
    except OSError:
        logger.debug(
            "disk usage unavailable for %s", ctx.paths.downloads, exc_info=True
        )

    ai_health = None
    # Health is polled every few seconds: failures below log at debug, not warning.
    try:
        from .services.ai.provider import health_summary

        # Cache-only; full model status lives on GET /api/ai/status.
        ai_health = health_summary()
    except Exception:
        logger.debug("AI status unavailable for health", exc_info=True)
        ai_health = {"enabled": False, "reachable": False}

    sha = cache.git_sha

    downloads_paused = False
    downloads_hold = ctx.download_queue.space_hold()
    cookies_ok = False
    last_extract = None
    ai_queue_depth = 0
    ai_running = 0
    ai_error_count = 0
    ai_blocked_reason = None
    catalog_queue_depth = 0
    catalog_indexing = False
    try:
        from .services import app_settings as settings_svc
        from .services.ai.worker import (
            blocked_reason,
            error_count,
            queue_breakdown,
            queue_depth,
        )
        from .services.channel_catalog import get_runtime_status
        from .services.extract_failure import describe as describe_extract_failure
        from .services.ytdlp_common import (
            cookie_configured,
            get_last_extract_failure,
        )

        downloads_paused = bool(
            ctx.download_queue.is_paused()
            or settings_svc.load().get("download_queue_paused", False)
        )
        cookies_ok = cookie_configured()
        last_extract = get_last_extract_failure()
        ai_queue_depth = queue_depth()
        breakdown = queue_breakdown()
        ai_running = int(breakdown.get("running") or 0)
        ai_error_count = error_count()
        ai_blocked_reason = blocked_reason()
        cat = get_runtime_status()
        catalog_queue_depth = int(cat.get("queue_depth") or 0)
        catalog_indexing = bool(cat.get("running"))
        if last_extract:
            last_extract = describe_extract_failure(ctx, last_extract)
    except Exception:
        logger.debug("worker status unavailable for health", exc_info=True)

    return {
        # "warning" while downloads wait for disk space; the rest of the payload says why.
        "status": "warning" if downloads_hold else "ok",
        "horde_sha": sha,
        # The release (v1.5.1); a build with none shows its commit.
        "horde_version": cache.release or short_git_sha(sha),
        "yt_dlp_version": cache.ytdlp_version,
        "ffmpeg": cache.ffmpeg(),
        "pot_provider": cache.pot_status(),
        "ai": ai_health,
        "disk": disk,
        "storage_warning": getattr(app_.state, "storage_warning", None),
        "library_video_count": video_count,
        "review_pending_count": review_count,
        "active_downloads": active_downloads,
        "wiki_available": WIKI_DIR.is_dir(),
        "runtime": HORDE_RUNTIME,
        "downloads": {
            "active": active_downloads,
            "paused": downloads_paused,
            "held_code": downloads_hold.code if downloads_hold else None,
            "held_reason": downloads_hold.reason if downloads_hold else None,
        },
        "workers": {
            "ai_queue_depth": ai_queue_depth,
            "ai_running": ai_running,
            "ai_error_count": ai_error_count,
            "ai_blocked_reason": ai_blocked_reason,
            "catalog_queue_depth": catalog_queue_depth,
            "catalog_indexing": catalog_indexing,
        },
        "youtube": {
            "cookies_configured": cookies_ok,
            "last_extract_failure": last_extract,
        },
    }


def _public_health(request: Request) -> dict[str, Any]:
    """All an anonymous caller (a load balancer, the sign-in page) gets to see."""
    from .services.auth import accounts

    with ctx_for_app(request.app).session() as session:
        users = accounts.count_users(session)
    return {
        "status": "ok",
        "setup_required": users == 0
        or not app_settings_svc.load().get("setup_completed"),
        "auth_required": not request.app.state.auth.config.disabled,
    }


def health(request: Request):
    """The full payload for a signed-in user; the bare minimum for anyone else.

    The monitoring token gets what a member gets: every count and status, with no
    titles, addresses or error text.
    """
    user = getattr(request.state, "user", None)
    if user is None and not getattr(request.state, "monitor", False):
        return _public_health(request)
    payload = build_health_payload(request.app)
    return (
        payload if user is not None and user.is_admin else member_view.health(payload)
    )


def metrics(request: Request) -> PlainTextResponse:
    """Prometheus text format: queues, workers, database size, disk, request counts."""
    return PlainTextResponse(
        render_metrics(request.app, ctx_for_app(request.app).engine),
        media_type=metrics_content_type,
    )


def updates(
    refresh: bool = False,
    user: AuthUser = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
):
    """Compare baked-in git SHA to GitHub main (24h cache). Soft-fails offline.

    Forcing a fresh check (``refresh``) is for administrators.
    """
    if refresh:
        ensure_admin(user)
    from .services.updates import check_for_updates

    # System settings polls this; the browser suite stays offline.
    return check_for_updates(refresh=refresh, offline=ctx.e2e)


def include_api(target: FastAPI) -> None:
    """Mount every API router and the status routes on ``target``.

    One list for the production app and the tests' app, so a route added here is
    exercised (and introspected by the contract tests) exactly as it ships.
    """
    for module in (
        videos,
        video_ai,
        video_media,
        comments,
        chat_replay,
        compat,
        channels,
        downloads,
        preview,
        stream_ai_api,
        follows,
        discover,
        live,
        review,
        playlists,
        trash,
        history,
        takeout,
        notifications,
        app_settings,
        ai,
        ask,
        model_tests,
        system,
        backup,
        stats,
        backgrounds,
        fonts,
        setup,
        auth_api,
        users,
    ):
        target.include_router(module.router)
    target.add_api_route("/docs", api_docs, include_in_schema=False)
    # FastAPI's other view of the same reference.
    target.add_api_route(
        "/redoc", lambda: RedirectResponse("/docs"), include_in_schema=False
    )
    target.add_api_route(
        "/api/ping", ping, methods=["GET"], response_model=PingResponse
    )
    target.add_api_route(
        "/api/ready", ready, methods=["GET"], response_model=ReadyResponse
    )
    target.add_api_route(
        "/api/health",
        health,
        methods=["GET"],
        response_model=HealthFull | HealthPublic,
    )
    target.add_api_route(
        "/api/metrics",
        metrics,
        methods=["GET"],
        response_class=PlainTextResponse,
        responses=PROMETHEUS_TEXT,
        dependencies=[Depends(require_monitor_or_admin)],
    )
    target.add_api_route(
        "/api/updates", updates, methods=["GET"], response_model=UpdateCheckRead
    )


include_api(app)


if E2E:

    @app.post("/api/e2e/reset", response_model=OkResponse)
    def e2e_reset(request: Request):
        """Restore browser-test data. Not mounted unless HORDE_E2E=1."""
        _boot_e2e(request.app, ctx_for_app(request.app))
        return {"ok": True}

    @app.post("/api/e2e/age-sessions", response_model=OkResponse)
    def e2e_age_sessions(request: Request):
        """Make every session look long since confirmed (the reauth dialog's trigger)."""
        from .e2e_seed import age_sessions

        age_sessions(ctx_for_app(request.app).engine)
        return {"ok": True}

    @app.post("/api/e2e/bulk-videos", response_model=OkResponse)
    def e2e_bulk_videos(request: Request, count: int = Query(600, ge=1, le=5000)):
        """Add ``count`` filler videos so paging specs cross a page boundary."""
        from .e2e_seed import add_bulk_videos

        add_bulk_videos(ctx_for_app(request.app).engine, count)
        return {"ok": True}

    @app.post("/api/e2e/restored", response_model=OkResponse)
    def e2e_restored(request: Request):
        """Leave the library as a restore would: not-on-disk videos and the prompt."""
        from .e2e_seed import seed_restored

        seed_restored(ctx_for_app(request.app))
        return {"ok": True}


class _ImmutableStaticFiles(StaticFiles):
    """Vite emits content-hashed asset names, so they never change in place."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 206, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


#: Where the public copy of the wiki is (``site_url`` in mkdocs.yml). MkDocs links
#: from its not-found page, which shows at any depth, with this in front.
WIKI_SITE_PATH = "/horde/"


class _WikiFiles(StaticFiles):
    """The wiki, with a not-found page whose links and styles are this Horde's."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code != 404 or not isinstance(response, FileResponse):
            return response
        page = await run_in_threadpool(Path(response.path).read_text, "utf-8")
        here = base_path.public_path("/wiki/")
        return HTMLResponse(
            page.replace(f'"{WIKI_SITE_PATH}', f'"{here}'), status_code=404
        )


# Files the browser / service worker must revalidate on every load so app
# updates are picked up promptly. Everything else at the root (icons) may be
# cached briefly.
_REVALIDATE_FILES = {"index.html", "sw.js", "manifest.json"}


def _spa_file_response(path: Path) -> Response:
    response: Response
    if config.BASE_PATH and path.name == "index.html":
        response = HTMLResponse(base_path.page(path.read_text(encoding="utf-8")))
    elif config.BASE_PATH and path.name == "manifest.json":
        response = Response(
            base_path.web_manifest(path.read_text(encoding="utf-8")),
            media_type="application/json",
        )
    elif config.BASE_PATH and path.name == "sw.js":
        response = Response(
            base_path.worker(path.read_text(encoding="utf-8")),
            media_type="text/javascript",
        )
    else:
        response = FileResponse(path)
    if path.name in _REVALIDATE_FILES:
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "public, max-age=86400"
    return response


def mount_frontend(target: FastAPI, frontend_dir: Path, wiki_dir: Path) -> None:
    """Serve the built React app (and wiki) from ``frontend_dir``."""
    # Pages that are not the app's, asked for with a slash too many or too few.
    respelled = {"docs/": "/docs", "redoc/": "/docs"}
    # Mount before the SPA catch-all so /wiki/ is not swallowed by index.html.
    if wiki_dir.is_dir():
        target.mount("/wiki", _WikiFiles(directory=wiki_dir, html=True), name="wiki")
        respelled["wiki"] = "/wiki/"

    # In dev only the wiki is built here; the Vite server serves the SPA.
    if not (frontend_dir / "index.html").is_file():
        return

    # The service worker fetches every file of a new version: 3 MB, 1 MB compressed.
    # Only here: media is compressed already, and live answers must not wait.
    target.mount(
        "/assets",
        GZipMiddleware(
            _ImmutableStaticFiles(directory=frontend_dir / "assets"), compresslevel=6
        ),
        name="assets",
    )

    root = frontend_dir.resolve()

    @target.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path in respelled:
            return RedirectResponse(respelled[full_path])
        # Serve real files when present, otherwise fall back to the SPA entry.
        candidate = (frontend_dir / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(root):
            return _spa_file_response(candidate)
        if full_path.endswith("/sw.js") and (frontend_dir / "sw.js").is_file():
            # A worker from before the base path was removed or changed looks
            # for its update: this one finds itself left behind, and ends.
            return _spa_file_response(frontend_dir / "sw.js")
        # Routing is exact, so "//api/x" or "/API/x" reach this catch-all too.
        api_path = full_path.lstrip("/").lower()
        if api_path == "api" or api_path.startswith("api/") or full_path == "sw.js":
            # Unknown API routes / missing worker must not look like a page:
            # the service worker would cache index.html as JSON or a script.
            return error_response(404, "Not Found", "not_found")
        page = frontend_dir / "index.html"
        if not config.BASE_PATH:
            html = page.read_text(encoding="utf-8")
            strange = base_path.strange_page(html, full_path)
            if strange != html:
                return HTMLResponse(strange, headers={"Cache-Control": "no-cache"})
        return _spa_file_response(page)


if FRONTEND_DIR.exists():
    mount_frontend(app, FRONTEND_DIR, WIKI_DIR)
