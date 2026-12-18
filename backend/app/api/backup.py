"""Backups and restore: Settings → System → Backup, and the first-run screen.

Every route is for administrators except the four under ``/first-run/``. Those are
public (``FIRST_RUN_ROUTES``) and answer only while no account exists, under the
same trust as creating the first administrator (``/api/auth/bootstrap``).
``AuthMiddleware`` refuses them once one does, before reading the body.

A browser download takes two steps: a token (the request carries the CSRF header
and keeps the passphrase out of the URL), then an ordinary link the browser can
save at any size.
"""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import AsyncIterator, Generator, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import anyio.to_thread
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from sqlmodel import Session
from starlette.concurrency import iterate_in_threadpool

from ..auth import (
    RESTORE_NOT_ALLOWED,
    AuthUser,
    CodedHTTPException,
    current_user,
    require_admin,
    require_recent_auth,
)
from ..context import AppContext, get_ctx, get_session
from ..openapi_responses import RAW, ZIP_ARCHIVE
from ..schemas import (
    BackupCountsRead,
    BackupEstimateRead,
    BackupRunRead,
    BackupSettingsRead,
    BackupSettingsUpdate,
    BackupStatusRead,
    DownloadTokenRead,
    DownloadTokenRequest,
    FoundBackupRead,
    LastRestoreRead,
    MediaRestoreRead,
    ModeEstimateRead,
    PreparedRead,
    RestorePrepareRequest,
    RestoreQueueRead,
    RestoreQueueRequest,
    RestoreReason,
    RestoreReasonCounts,
    RestoreReportItemRead,
    RestoreReportPage,
    RestoreScanRequest,
    RestoreStartedRead,
    RestoreStartRequest,
)
from ..services import pagination, uploads
from ..services.auth import accounts
from ..services.backup import report as report_svc
from ..services.backup.archive import archive_name, estimate, stream_archive
from ..services.backup.errors import BackupInvalid, BackupTooNew, WrongPassphrase
from ..services.backup.restore import (
    LastRestore,
    Prepared,
    last_restore,
    load_prepared,
    mark_answered,
    prepare,
    request_restart,
    scan_folder,
    start,
    upload_dir,
)
from ..services.backup.schedule import (
    BackupBusy,
    BackupDirError,
    BackupSettings,
    load_settings,
    save_settings,
    start_manual,
)
from ..services.backup.state import DownloadToken
from ..services.fsutil import is_within

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])

ADMIN = [Depends(require_admin)]
RECENT_ADMIN = [Depends(require_admin), Depends(require_recent_auth)]
#: How long a download link works after it is made.
TOKEN_TTL_SEC = 60.0
REPORT_LIMIT = 50


# --- Helpers -----------------------------------------------------------------


@contextmanager
def _reading_backup() -> Iterator[None]:
    """The errors a backup file raises, as the API's codes."""
    try:
        yield
    except WrongPassphrase as exc:
        raise CodedHTTPException(400, str(exc), "backup_wrong_passphrase") from exc
    except BackupTooNew as exc:
        raise CodedHTTPException(
            409, str(exc), "backup_too_new", extra={"revision": exc.revision}
        ) from exc
    except BackupInvalid as exc:
        raise CodedHTTPException(400, str(exc), "backup_invalid") from exc
    except OSError as exc:
        raise CodedHTTPException(
            400,
            f"Horde can't read the backup: {exc.strerror or exc}",
            "backup_invalid",
        ) from exc


def _prepared_read(prepared: Prepared) -> PreparedRead:
    manifest = prepared.manifest
    return PreparedRead(
        id=prepared.id,
        created_at=manifest.created_at,
        horde_version=manifest.horde_version,
        mode=manifest.mode,
        encrypted=manifest.encryption is not None,
        counts=BackupCountsRead.model_validate(prepared.counts),
        media_found=prepared.media_found,
        media_missing=prepared.media_missing,
        size=prepared.archive.stat().st_size,
    )


def _settings_read(ctx: AppContext, settings: BackupSettings) -> BackupSettingsRead:
    return BackupSettingsRead(
        enabled=settings.enabled,
        dir=settings.dir,
        frequency=settings.frequency,
        hour=settings.hour,
        keep=settings.keep,
        media=settings.media,
        passphrase_set=bool(settings.passphrase),
        dir_inside_data=is_within(
            Path(settings.dir).resolve(), ctx.paths.data.resolve()
        ),
    )


def _last_read(report: LastRestore | None) -> LastRestoreRead | None:
    if report is None:
        return None
    return LastRestoreRead(
        at=report.at,
        backup_created_at=report.backup_created_at,
        horde_version=report.horde_version,
        counts=BackupCountsRead.model_validate(report.counts),
        missing=report.missing,
        media_pending=report.media_pending,
        error=report.error,
        answered=report.answered,
    )


def _ensure_first_run(session: Session) -> None:
    """403 ``restore_not_allowed`` once any account exists."""
    if accounts.count_users(session) > 0:
        raise CodedHTTPException(403, RESTORE_NOT_ALLOWED, "restore_not_allowed")


async def _closing(chunks: Generator[bytes]) -> AsyncIterator[bytes]:
    """``chunks`` sent from a thread, and closed (which stops the archive writer
    and removes its snapshot) when the browser cancels the download."""
    try:
        async for chunk in iterate_in_threadpool(chunks):
            yield chunk
    finally:
        await anyio.to_thread.run_sync(chunks.close)


# --- The four restore steps, shared by the admin and first-run routes --------


def _upload(ctx: AppContext, file: UploadFile, passphrase: str | None) -> PreparedRead:
    dest = upload_dir(ctx.paths) / f"upload-{secrets.token_hex(8)}.zip"
    try:
        uploads.save_upload(
            file,
            dest,
            max_bytes=uploads.max_video_upload_bytes(),
            free_space_dir=ctx.paths.downloads,
            headroom_bytes=uploads.IMPORT_HEADROOM_BYTES,
        )
    except HTTPException as exc:
        if exc.status_code == 507:
            raise CodedHTTPException(
                507,
                "Not enough free space in the library folder for this backup",
                "not_enough_space",
            ) from exc
        raise
    try:
        with ctx.backup.restore_lock, _reading_backup():
            prepared = prepare(
                dest, passphrase or None, paths=ctx.paths, delete_archive_after=True
            )
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return _prepared_read(prepared)


def _scan(body: RestoreScanRequest) -> list[FoundBackupRead]:
    folder = Path(body.folder)
    if not folder.is_absolute():
        raise CodedHTTPException(
            400, "Use a full path to the folder, starting with /.", "backup_invalid"
        )
    return [
        FoundBackupRead(
            path=str(found.path),
            created_at=found.manifest.created_at,
            horde_version=found.manifest.horde_version,
            mode=found.manifest.mode,
            encrypted=found.manifest.encryption is not None,
            size=found.size,
            counts=BackupCountsRead.model_validate(found.manifest.counts),
        )
        for found in scan_folder(folder)
    ]


def _prepare(ctx: AppContext, body: RestorePrepareRequest) -> PreparedRead:
    archive = Path(body.path)
    if not archive.is_absolute() or archive.suffix.lower() != ".zip":
        raise CodedHTTPException(
            400, "Choose a .zip backup by its full path.", "backup_invalid"
        )
    if not archive.is_file():
        raise CodedHTTPException(
            400, f"There is no backup file at {archive}.", "backup_invalid"
        )
    with ctx.backup.restore_lock, _reading_backup():
        prepared = prepare(
            archive,
            body.passphrase or None,
            paths=ctx.paths,
            delete_archive_after=False,
        )
    return _prepared_read(prepared)


def _start(
    ctx: AppContext,
    body: RestoreStartRequest,
    background: BackgroundTasks,
    requested_by: str,
) -> RestoreStartedRead:
    with ctx.backup.restore_lock:
        prepared = load_prepared(ctx.paths, body.id)
        if prepared is None:
            raise CodedHTTPException(
                404,
                "That backup is no longer ready to restore. Choose it again.",
                "restore_not_prepared",
            )
        start(ctx.paths, prepared, requested_by=requested_by)
    # After the response is sent, so the page learns the restore started.
    background.add_task(request_restart)
    return RestoreStartedRead(restarting=True)


# --- Creating backups --------------------------------------------------------


@router.get("/estimate", response_model=BackupEstimateRead, dependencies=ADMIN)
def get_estimate(ctx: AppContext = Depends(get_ctx)):
    """Rough size of a backup in each mode."""
    sizes = estimate(ctx.engine, ctx.paths)
    return BackupEstimateRead(
        **{
            mode: ModeEstimateRead(bytes=size.bytes, videos=size.videos)
            for mode, size in sizes.items()
        }
    )


@router.post(
    "/download-token", response_model=DownloadTokenRead, dependencies=RECENT_ADMIN
)
def create_download_token(
    body: DownloadTokenRequest, ctx: AppContext = Depends(get_ctx)
):
    """A single-use link, valid for a minute, that downloads a new backup."""
    tokens = ctx.backup.download_tokens
    now = time.monotonic()
    for key, held in list(tokens.items()):
        if now - held.created > TOKEN_TTL_SEC:
            tokens.pop(key, None)
    token = secrets.token_urlsafe(32)
    tokens[token] = DownloadToken(
        created=now, media=body.media, passphrase=body.passphrase or None
    )
    return DownloadTokenRead(url=f"{router.prefix}/download/{token}")


@router.get(
    "/download/{token}",
    response_class=RAW,
    responses=ZIP_ARCHIVE,
    dependencies=ADMIN,
)
def download_backup(token: str, ctx: AppContext = Depends(get_ctx)):
    """The backup as a zip, written while it is sent."""
    held = ctx.backup.download_tokens.pop(token, None)
    if held is None or time.monotonic() - held.created > TOKEN_TTL_SEC:
        raise CodedHTTPException(
            404,
            "This download link has expired. Start the backup again.",
            "download_token_invalid",
        )
    name = archive_name(held.media, datetime.now().astimezone())
    logger.info("backup download started (%s)", held.media)
    chunks = stream_archive(
        engine=ctx.engine, paths=ctx.paths, mode=held.media, passphrase=held.passphrase
    )
    return StreamingResponse(
        _closing(chunks),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


# --- Scheduled backups -------------------------------------------------------


@router.get("/settings", response_model=BackupSettingsRead, dependencies=ADMIN)
def get_backup_settings(ctx: AppContext = Depends(get_ctx)):
    return _settings_read(ctx, load_settings(ctx.paths))


@router.put("/settings", response_model=BackupSettingsRead, dependencies=RECENT_ADMIN)
def put_backup_settings(body: BackupSettingsUpdate, ctx: AppContext = Depends(get_ctx)):
    """Save the schedule. The folder must be a full path Horde can write to,
    outside the library folder."""
    passphrase = body.passphrase
    if passphrase is None:
        passphrase = load_settings(ctx.paths).passphrase
    try:
        saved = save_settings(
            ctx.paths,
            BackupSettings(
                enabled=body.enabled,
                dir=body.dir,
                frequency=body.frequency,
                hour=body.hour,
                keep=body.keep,
                media=body.media,
                passphrase=passphrase,
            ),
        )
    except BackupDirError as exc:
        raise CodedHTTPException(400, str(exc), "backup_dir_invalid") from exc
    return _settings_read(ctx, saved)


@router.post(
    "/run", status_code=202, response_model=BackupStatusRead, dependencies=ADMIN
)
def run_now(ctx: AppContext = Depends(get_ctx)):
    """**Back up now** to the backup folder, in the background."""
    try:
        start_manual(ctx)
    except BackupBusy as exc:
        raise CodedHTTPException(
            409, "A backup is already running", "backup_running"
        ) from exc
    return get_status(ctx)


@router.get("/status", response_model=BackupStatusRead, dependencies=ADMIN)
def get_status(ctx: AppContext = Depends(get_ctx)):
    """The backup running now, the last result, and the copy of restored files."""
    state = ctx.backup
    last = state.last
    progress = state.media_progress
    return BackupStatusRead(
        running=state.running,
        last=None
        if last is None
        else BackupRunRead(
            at=last.at, ok=last.ok, path=last.path, size=last.size, error=last.error
        ),
        media_restore=None
        if progress is None
        else MediaRestoreRead(
            total=progress.total,
            done=progress.done,
            failed=progress.failed,
            current=progress.current,
            error=progress.error,
            running=progress.running,
        ),
    )


# --- Restoring (administrator) -----------------------------------------------


@router.post("/restore/upload", response_model=PreparedRead, dependencies=ADMIN)
def restore_upload(
    file: UploadFile = File(...),
    passphrase: str | None = Form(None, max_length=1024),
    ctx: AppContext = Depends(get_ctx),
):
    """Upload a backup and check it. Nothing changes until ``start``."""
    return _upload(ctx, file, passphrase)


@router.post("/restore/scan", response_model=list[FoundBackupRead], dependencies=ADMIN)
def restore_scan(body: RestoreScanRequest):
    """The backups in a folder on the server, newest first. Reads only."""
    return _scan(body)


@router.post("/restore/prepare", response_model=PreparedRead, dependencies=ADMIN)
def restore_prepare(body: RestorePrepareRequest, ctx: AppContext = Depends(get_ctx)):
    """Check a backup in a folder on the server (read in place)."""
    return _prepare(ctx, body)


@router.post(
    "/restore/start",
    status_code=202,
    response_model=RestoreStartedRead,
    dependencies=RECENT_ADMIN,
)
def restore_start(
    body: RestoreStartRequest,
    background: BackgroundTasks,
    user: AuthUser = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
):
    """Replace this install's data with the checked backup: Horde restarts."""
    return _start(ctx, body, background, user.username)


# --- Restoring on a new install (no account yet) -----------------------------


@router.post("/first-run/upload", response_model=PreparedRead)
def first_run_upload(
    file: UploadFile = File(...),
    passphrase: str | None = Form(None, max_length=1024),
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
):
    _ensure_first_run(session)
    return _upload(ctx, file, passphrase)


@router.post("/first-run/scan", response_model=list[FoundBackupRead])
def first_run_scan(
    body: RestoreScanRequest,
    session: Session = Depends(get_session),
):
    _ensure_first_run(session)
    return _scan(body)


@router.post("/first-run/prepare", response_model=PreparedRead)
def first_run_prepare(
    body: RestorePrepareRequest,
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
):
    _ensure_first_run(session)
    return _prepare(ctx, body)


@router.post("/first-run/start", status_code=202, response_model=RestoreStartedRead)
def first_run_start(
    body: RestoreStartRequest,
    request: Request,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
):
    # The first-account lock: no account can be made between the check and
    # recording the restore.
    with request.app.state.auth.bootstrap_lock:
        _ensure_first_run(session)
        return _start(ctx, body, background, "first run")


# --- After a restore ---------------------------------------------------------


@router.get("/restore/last", response_model=LastRestoreRead | None, dependencies=ADMIN)
def get_last_restore(ctx: AppContext = Depends(get_ctx)):
    """The last restore, for the Restore finished dialog (null if none)."""
    return _last_read(last_restore(ctx.paths))


@router.post(
    "/restore/dismiss", response_model=LastRestoreRead | None, dependencies=ADMIN
)
def dismiss_last_restore(ctx: AppContext = Depends(get_ctx)):
    """The administrator has answered the Restore finished dialog."""
    mark_answered(ctx.paths)
    return _last_read(last_restore(ctx.paths))


@router.get("/restore/report", response_model=RestoreReportPage, dependencies=ADMIN)
def get_restore_report(
    reason: RestoreReason | None = None,
    cursor: str | None = Query(None, max_length=512),
    limit: int = Query(REPORT_LIMIT, ge=1, le=500),
    session: Session = Depends(get_session),
):
    """Videos that are not on disk, why, grouped by reason."""
    try:
        page = pagination.parse_cursor(
            cursor,
            limit=limit,
            sort=report_svc.REPORT_SORT,
            order=reason or "all",
            kind="offset",
        )
    except pagination.InvalidCursor as exc:
        raise CodedHTTPException(400, str(exc), "invalid_cursor") from exc
    items, next_cursor = report_svc.report(session, reason=reason, page=page)
    totals = report_svc.report_totals(session)
    return RestoreReportPage(
        items=[
            RestoreReportItemRead(
                video_id=item.video_id,
                title=item.title,
                channel=item.channel,
                reason=item.reason,
                error=item.error,
                error_kind=item.error_kind,
                size=item.size,
            )
            for item in items
        ],
        next_cursor=next_cursor,
        counts=RestoreReasonCounts(**totals.counts),
        sizes=RestoreReasonCounts(**totals.sizes),
    )


@router.post("/restore/queue", response_model=RestoreQueueRead, dependencies=ADMIN)
def queue_restored(
    body: RestoreQueueRequest,
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
):
    """**Queue all** (every video not queued yet) or **Retry failed**."""
    copying = ctx.backup.media_progress
    if copying is not None and copying.running:
        raise CodedHTTPException(
            409,
            "Wait until the video files from the backup are copied back",
            "restore_copy_running",
        )
    return RestoreQueueRead(
        queued=report_svc.queue_missing(session, only_failed=body.only_failed)
    )
