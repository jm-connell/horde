import bisect
import logging
from dataclasses import asdict
from pathlib import Path
from typing import TypedDict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlmodel import Session, col, select

from ..auth import current_user, require_admin, require_permission
from ..context import AppContext, get_ctx, get_session
from ..errors import CodedHTTPException
from ..models import Video, require_id
from ..parental_guard import video_guard
from ..response_schemas import (
    TagPage,
    TagStatPage,
    VideoPage,
)
from ..schemas import (
    BulkMetadataRefresh,
    BulkVideoDelete,
    BulkVideoNotes,
    MetadataRefreshResult,
    MetadataSyncStatus,
    NextPartRead,
    StorageStats,
    TagStat,
    VideoRead,
    VideoRedownload,
    VideoUpdate,
    WatchProgressUpdate,
)
from ..services import (
    channel_retention,
    library,
    media_sidecars,
    parental,
    source_changes,
    trash,
    user_state,
)
from ..services import next_part as next_part_svc
from ..services.auth.accounts import AuthUser
from ..services.backup.report import new_replace_job
from ..services.channel_catalog import skips
from ..services.discovery.other_interests import Viewer
from ..services.downloads import jobs as download_jobs
from ..services.library_usage import library_usage
from ..services.pagination import (
    InvalidCursor,
    PageRequest,
    keyset_cursor,
    offset_cursor,
    parse_cursor,
)
from ..services.parental import AllowList
from ..services.paths import (
    effective_source_url,
    is_manual_import,
    manual_import_rel_path,
    rename_video_file,
)
from ..services.search_cache import library_fingerprint
from ..services.thumbnails import (
    save_from_url,
)
from ..services.url_safety import validate_public_url
from ..services.video_delete import delete_video_cascade, remove_files
from ..services.watch_stats import record_save as record_watch_time
from ..services.ytdlp_formats import default_download_video_codec, normalize_video_codec
from .video_page import DEFAULT_LIMIT, MAX_LIMIT, build_page, page_request
from .video_serialize import (
    to_read as _to_read,
)
from .video_serialize import (
    to_read_many as _to_read_many,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["videos"], dependencies=[Depends(video_guard)])

#: Set on the 204 of a delete that moved the video to the trash, so the client can
#: offer Undo (``POST /api/trash/{id}/restore``). The bulk form lists the ids.
TRASH_ENTRY_HEADER = "X-Horde-Trash-Entry"
TRASH_ENTRIES_HEADER = "X-Horde-Trash-Entries"
_DELETE_RESPONSES: dict[int | str, dict] = {
    204: {
        "description": "Deleted. A video moved to the trash carries its entry id.",
        "headers": {
            TRASH_ENTRY_HEADER: {
                "description": "Trash entry id, when the video went to the trash.",
                "schema": {"type": "integer"},
            }
        },
    }
}
_BULK_DELETE_RESPONSES: dict[int | str, dict] = {
    204: {
        "description": "Deleted. Videos moved to the trash are listed by entry id.",
        "headers": {
            TRASH_ENTRIES_HEADER: {
                "description": "Comma-separated trash entry ids.",
                "schema": {"type": "string"},
            }
        },
    },
    500: {
        "description": (
            "Some videos could not be moved to the trash (code `trash_failed`). "
            "The ones that were moved are still listed by entry id."
        ),
        "headers": {
            TRASH_ENTRIES_HEADER: {
                "description": "Comma-separated trash entry ids of the videos that moved.",
                "schema": {"type": "string"},
            }
        },
    },
}


class _Paging(TypedDict):
    """The keyword arguments ``build_page`` takes from the list endpoint."""

    page: PageRequest
    sort: str
    order: str
    seed: int | None
    session: Session
    user_id: int


class _Filters(TypedDict):
    """The keyword arguments ``library.query_videos`` takes from the list endpoint."""

    q: str | None
    channel: str | None
    tag: str | None
    sort: str
    order: str
    needs_review: bool
    continue_watching: bool
    watched_only: bool
    missing_only: bool
    seed: int | None
    user_id: int
    allowed: AllowList | None


@router.get("/videos", response_model=VideoPage)
def list_videos(
    request: Request,
    q: str | None = None,
    channel: str | None = None,
    tag: str | None = None,
    sort: str = Query("added_at"),
    order: str = Query("desc"),
    continue_watching: bool = False,
    watched_only: bool = False,
    missing: bool = False,
    seed: int | None = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    cursor: str | None = None,
    include_total: bool = False,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """One page of the library. Follow ``next_cursor`` until it is null.

    ``continue_watching`` is a fixed short shelf and is never paged.
    """
    # Expiry is a write; it now runs on a background tick, not this read path.
    page, seed = page_request(
        cursor,
        limit=MAX_LIMIT if continue_watching else limit,
        sort=sort,
        order=order,
        seed=seed,
        searching=bool(q and not continue_watching and not watched_only),
    )
    paging = _Paging(
        page=page, sort=sort, order=order, seed=seed, session=session, user_id=user.id
    )
    if q and not continue_watching and not watched_only:
        from ..services.ai import embeddings
        from ..services.ai.provider import resolve_embed_model
        from ..services.ai.search import explain_library_video, hybrid_search

        cache = request.app.state.search_cache
        # Embedding the query can cost money: only members allowed AI get it.
        semantic = user.can("use_ai")
        # Parental controls: not found through, nor quoting, hidden comments.
        comments = not user.hide_comments
        # The ranking is otherwise the same for every user, so they share an entry.
        key = (q.strip(), channel, tag, sort, order, seed, semantic, comments)

        def rank() -> tuple[list[int], dict[int, int]]:
            found, found_chunks = hybrid_search(
                session,
                q,
                channel=channel,
                tag=tag,
                sort=sort,
                order=order,
                needs_review=False,
                seed=seed,
                user_id=user.id,
                semantic=semantic,
                comments=comments,
                embed_query=lambda text: cache.query_vector(
                    (text.strip(), resolve_embed_model()),
                    lambda: embeddings.embed_query(text),
                ),
            )
            return [v.id for v in found if v.id is not None], found_chunks

        def only_allowed(ids: list[int]) -> list[int]:
            # Parental controls: the shared ranking, less other channels.
            if user.allowed is None:
                return ids
            ok = set(
                session.exec(
                    select(col(Video.id)).where(parental.video_clause(user.allowed))
                ).all()
            )
            return [i for i in ids if i in ok]

        if sort == "last_watched_at":
            # Ordered by the caller's watch history, which changes with every
            # play and is not part of the cache's invalidation: rank afresh.
            ranked_ids, chunks = rank()
        else:
            ranked_ids, chunks = cache.ranking(
                key, lambda: library_fingerprint(session), rank
            )
        ranked_ids = only_allowed(ranked_ids)
        window_ids = ranked_ids[page.offset : page.offset + page.fetch]
        by_id = {
            v.id: v
            for v in session.exec(
                select(Video).where(col(Video.id).in_(window_ids))
            ).all()
        }
        # A video deleted since the ranking was cached drops out of the page.
        videos = [by_id[i] for i in window_ids if i in by_id]

        def serialize_hits(rows, states):
            return [
                _to_read(
                    v,
                    session,
                    viewer=user,
                    states=states,
                    compact=True,
                    match_reason=explain_library_video(
                        session,
                        v,
                        q,
                        chunk_index=chunks.get(v.id) if v.id is not None else None,
                        comments=comments,
                    ),
                )
                for v in rows
            ]

        # Ranked in Python, so the cursor is a position in that ranking.
        return build_page(
            videos,
            serialize=serialize_hits,
            total=len(ranked_ids) if include_total else None,
            keyset=False,
            **paging,
        )
    filters = _Filters(
        q=q,
        channel=channel,
        tag=tag,
        sort=sort,
        order=order,
        needs_review=False,
        continue_watching=continue_watching,
        watched_only=watched_only,
        missing_only=missing,
        seed=seed,
        user_id=user.id,
        allowed=user.allowed,
    )
    videos = library.query_videos(session, page=page, **filters)
    total = None
    if include_total and not continue_watching:
        total = library.query_videos(session, count_only=True, **filters)
    return build_page(
        videos,
        serialize=lambda rows, states: _to_read_many(
            rows, session, viewer=user, states=states, compact=True
        ),
        total=total,
        **paging,
    )


@router.get("/tags", response_model=TagPage)
def list_tags(
    limit: int = Query(1000, ge=1, le=5000),
    cursor: str | None = None,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Every tag, alphabetically, ``limit`` at a time (keyset on the tag itself)."""
    page = _tag_page_request(cursor, limit, sort="tags", kind="keyset")
    tags = library.all_tags(session, user.allowed)
    if page.has_position:
        if not isinstance(page.value, str):
            raise HTTPException(status_code=400, detail="Invalid cursor")
        tags = tags[bisect.bisect_right(tags, page.value) :]
    window = tags[: page.limit]
    more = len(tags) > page.limit
    return TagPage(
        items=window,
        next_cursor=keyset_cursor(sort="tags", order="asc", value=window[-1], last_id=0)
        if more
        else None,
    )


@router.get("/tags/stats", response_model=TagStatPage)
def tag_stats(
    channel: str | None = None,
    limit: int = Query(500, ge=1, le=2000),
    cursor: str | None = None,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Tags with their video counts, most common first, ``limit`` at a time."""
    page = _tag_page_request(cursor, limit, sort="tagstats", kind="offset")
    ranked = library.tag_stats(session, channel=channel, allowed=user.allowed)
    window = ranked[page.offset : page.offset + page.limit]
    more = len(ranked) > page.offset + page.limit
    return TagStatPage(
        items=[TagStat(tag=t, count=n) for t, n in window],
        next_cursor=offset_cursor(
            sort="tagstats", order="asc", offset=page.offset + page.limit
        )
        if more
        else None,
    )


def _tag_page_request(cursor: str | None, limit: int, *, sort: str, kind):
    try:
        return parse_cursor(cursor, limit=limit, sort=sort, order="asc", kind=kind)
    except InvalidCursor as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/stats/storage", response_model=StorageStats)
def storage_stats(session: Session = Depends(get_session)):
    return StorageStats(**asdict(library_usage(session)))


# Static /videos/... paths must be registered before /videos/{video_id}
# or FastAPI treats the last segment as an int and returns 422.
@router.post(
    "/videos/bulk-delete",
    status_code=204,
    dependencies=[Depends(require_permission("delete_videos"))],
    responses=_BULK_DELETE_RESPONSES,
)
def bulk_delete_videos(
    payload: BulkVideoDelete,
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
    user: AuthUser = Depends(current_user),
):
    use_trash = payload.delete_files and trash.enabled()
    doomed: list[Path] = []
    entry_ids: list[int] = []
    failed = 0
    for vid_id in payload.video_ids:
        video = session.get(Video, vid_id)
        if video is None:
            continue
        if not use_trash:
            if payload.delete_files:
                skips.record_deleted_video(session, video)
            doomed += delete_video_cascade(
                session, video, payload.delete_files, commit=False
            )
            continue
        try:
            entry_ids.append(require_id(trash.trash_video(session, video, user.id)))
        except trash.VideoAlreadyDeleted:
            continue  # someone else got there first
        except trash.TrashError:
            failed += 1  # already logged; the rest still go to the trash
    session.commit()
    remove_files(doomed)
    # Trashed bytes still use disk, so a trash move does not make room.
    ctx.download_queue.library_changed(room_made=not use_trash)
    headers = (
        {TRASH_ENTRIES_HEADER: ",".join(map(str, entry_ids))} if entry_ids else None
    )
    if failed:
        # The ones that did move are in the trash: say so, so the client can offer Undo.
        raise CodedHTTPException(
            500,
            f"Could not move {failed} video(s) to the trash; "
            f"{len(entry_ids)} were moved.",
            "trash_failed",
            headers=headers,
        )
    return Response(status_code=204, headers=headers)


@router.patch(
    "/videos/bulk-notes",
    status_code=204,
    dependencies=[Depends(require_permission("edit_metadata"))],
)
def bulk_update_notes(
    payload: BulkVideoNotes,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Add a note to each video, below the one it has. An empty note clears them."""
    note = payload.notes.strip()
    for vid_id in payload.video_ids:
        video = session.get(Video, vid_id)
        if video is None:
            continue
        before = channel_retention.Exposure.of(video)
        old = (video.notes or "").rstrip()
        if not note:
            video.notes = None
        elif f"\n{note}\n" not in f"\n{old}\n":
            video.notes = f"{old}\n{note}" if old else note
        channel_retention.keep_if_exposed(
            session, video, before, may_delete=user.can("delete_videos")
        )
        session.add(video)
    session.commit()
    return Response(status_code=204)


@router.get("/videos/{video_id}", response_model=VideoRead)
def get_video(
    video_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    return _to_read(video, session, viewer=user, include_processing=True)


@router.get("/videos/{video_id}/related", response_model=list[VideoRead])
def related_videos(
    video_id: int,
    limit: int = Query(8, ge=1, le=24),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
    user: AuthUser = Depends(current_user),
):
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    rows = library.related_videos(
        session,
        video_id,
        limit=limit,
        offset=offset,
        user_id=user.id,
        viewer=Viewer(user.id, ctx.discovery, user.allowed),
    )
    rows = [r for r in rows if parental.video_allowed(user.allowed, r)]
    return _to_read_many(rows, session, viewer=user, compact=True)


@router.get("/videos/{video_id}/next-part", response_model=NextPartRead)
def next_part(
    video_id: int,
    session: Session = Depends(get_session),
    _user: AuthUser = Depends(current_user),
):
    """The channel's next upload when it clearly continues this video's series.

    For "autoplay the next part": the player plays it (downloaded or not)
    instead of a related video. ``entry`` is None when there is no clear one.
    """
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    found = next_part_svc.find_next_part(session, video)
    if found is None:
        return NextPartRead()
    return NextPartRead(
        entry=found.to_entry(), reason=found.reason, numbered=found.numbered
    )


@router.patch(
    "/videos/{video_id}",
    response_model=VideoRead,
    dependencies=[Depends(require_permission("edit_metadata"))],
)
def update_video(
    video_id: int,
    payload: VideoUpdate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")

    data = payload.model_dump(exclude_unset=True)
    before = channel_retention.Exposure.of(video)
    manual = is_manual_import(video)
    path_fields_changed = "title" in data or "channel" in data

    tags_edited = False
    user_tag = data.pop("user_tag", None)
    if "tags" in data and data["tags"] is not None:
        video.tags = library.dump_tags(data.pop("tags"))
        tags_edited = True
    if "thumbnail_url" in data and data["thumbnail_url"]:
        _fetch_thumbnail_from_url(video, data.pop("thumbnail_url"))
    data.pop("thumbnail_url", None)

    # Track user customizations so metadata resync / replace can preserve them.
    # Adopting source_* clears the flag; any other edit sets it.
    explicit_title_custom = data.pop("title_is_custom", None)
    explicit_desc_custom = data.pop("description_is_custom", None)

    # A form sends what it left alone too: that answers nothing.
    if explicit_title_custom is not None or (
        data.get("title", video.title) != video.title
    ):
        source_changes.answered(video_id, "title")
    if explicit_desc_custom is not None or (
        data.get("description", video.description) != video.description
    ):
        source_changes.answered(video_id, "description")

    if "title" in data:
        new_title = data["title"]
        if video.source_title is not None and new_title == video.source_title:
            video.title_is_custom = False
        else:
            video.title_is_custom = True
    if "description" in data:
        new_desc = data["description"]
        if (
            video.source_description is not None
            and new_desc == video.source_description
        ):
            video.description_is_custom = False
        else:
            video.description_is_custom = True

    if explicit_title_custom is not None:
        video.title_is_custom = bool(explicit_title_custom)
    if explicit_desc_custom is not None:
        video.description_is_custom = bool(explicit_desc_custom)

    for key, value in data.items():
        setattr(video, key, value)

    was_review = video.needs_review
    # Auto-clear the review flag once the required fields are present.
    if video.needs_review and video.title and video.channel:
        video.needs_review = False
    channel_retention.keep_if_exposed(
        session, video, before, may_delete=user.can("delete_videos")
    )

    if manual and path_fields_changed and video.title:
        ext = Path(video.file_path).suffix or ".mp4"
        target = manual_import_rel_path(video.channel, video.title, ext)
        if target.replace("\\", "/") != video.file_path.replace("\\", "/"):
            try:
                rename_video_file(session, video, target)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except OSError as exc:
                raise HTTPException(
                    status_code=500, detail=f"Could not rename file: {exc}"
                ) from exc

    session.add(video)
    session.commit()
    session.refresh(video)

    if tags_edited:
        try:
            from ..services.ai.embeddings import sync_tag_provenance

            sync_tag_provenance(
                session,
                require_id(video),
                user_tag=user_tag if isinstance(user_tag, str) else None,
            )
            session.commit()
        except Exception:
            logger.warning(
                "could not record tag provenance for video %s",
                video.id,
                exc_info=True,
            )

    media_sidecars.refresh(video.id)

    # After leaving review, queue AI enrichment for scanner-ingested files.
    if was_review and not video.needs_review and video.id is not None:
        try:
            from ..services.ai import enqueue_for_video

            enqueue_for_video(video.id, include_tags=True, force=False)
        except Exception:
            logger.warning(
                "could not queue AI enrichment for video %s",
                video.id,
                exc_info=True,
            )

    return _to_read(video, session, viewer=user)


@router.patch("/videos/{video_id}/progress", status_code=204)
def update_progress(
    video_id: int,
    payload: WatchProgressUpdate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
):
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    record_watch_time(
        session,
        ctx.watch_refs,
        user.id,
        video,
        payload.position_sec,
        payload.watched_at,
        finished=payload.finished,
    )
    # Treat the first few seconds as "not started" so brief opens don't clutter
    # the Continue watching row. A reset to 0 is always honored, but only an
    # explicit ``finished`` counts as having watched the video.
    # Near-complete watches (>=90%) clear progress so it leaves Continue watching.
    position = max(0.0, payload.position_sec)
    duration = video.duration_sec
    if duration and duration > 0 and position > 0 and position >= duration * 0.9:
        position = 0.0
    if position >= 5 or position == 0 or payload.finished:
        user_state.record_progress(
            session,
            user.id,
            video_id,
            position,
            payload.watched_at,
            finished=payload.finished,
        )
    return Response(status_code=204)


@router.delete(
    "/videos/{video_id}",
    status_code=204,
    dependencies=[Depends(require_permission("delete_videos"))],
    responses=_DELETE_RESPONSES,
)
def delete_video(
    video_id: int,
    delete_file: bool = False,
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
    user: AuthUser = Depends(current_user),
):
    """Delete a video. With ``delete_file`` it waits in the trash (when enabled)."""
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    if delete_file and trash.enabled():
        try:
            entry = trash.trash_video(session, video, user.id)
        except trash.VideoAlreadyDeleted as exc:
            raise CodedHTTPException(404, "Video not found", "not_found") from exc
        except trash.TrashCrossDevice as exc:
            raise CodedHTTPException(409, str(exc), "trash_cross_device") from exc
        except trash.TrashError as exc:
            raise CodedHTTPException(500, str(exc), "trash_failed") from exc
        # Trashed bytes still use disk, so a trash move does not make room.
        ctx.download_queue.library_changed()
        return Response(
            status_code=204, headers={TRASH_ENTRY_HEADER: str(require_id(entry))}
        )
    if delete_file:
        skips.record_deleted_video(session, video)
    delete_video_cascade(session, video, delete_file)
    ctx.download_queue.library_changed(room_made=True)
    return Response(status_code=204)


@router.post(
    "/videos/{video_id}/redownload",
    response_model=VideoRead,
    dependencies=[Depends(require_permission("download"))],
)
def redownload_video(
    video_id: int,
    payload: VideoRedownload,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    if not effective_source_url(video):
        raise HTTPException(status_code=400, detail="No source URL for this video")

    # Keep existing media until the replacement download completes so playback
    # stays available if the job fails. Old files are removed in _complete_download.
    job = new_replace_job(
        video,
        quality_preset=payload.quality_preset,
        normalize_volume=payload.normalize_volume,
        video_codec=normalize_video_codec(
            payload.video_codec or default_download_video_codec()
        ),
    )
    session.add(job)
    session.commit()
    session.refresh(job)

    download_jobs.enqueue_download(require_id(job))
    return _to_read(video, session, viewer=user)


def _fetch_thumbnail_from_url(video: Video, url: str) -> None:
    from ..services.ytdlp_extract import list_thumbnail_url

    if video.id is None:
        raise HTTPException(status_code=400, detail="Could not fetch thumbnail")
    validate_public_url(url)  # 400 with the reason instead of a generic failure
    dest = save_from_url(url, video.id, list_url=list_thumbnail_url({"thumbnail": url}))
    if dest is None:
        raise HTTPException(status_code=400, detail="Could not fetch thumbnail")
    video.thumbnail_path = dest


@router.post(
    "/videos/refresh-metadata",
    response_model=MetadataRefreshResult,
    dependencies=[Depends(require_admin)],
)
def bulk_refresh_metadata(
    payload: BulkMetadataRefresh,
    session: Session = Depends(get_session),
):
    from ..services.metadata_sync import start_bulk_sync

    # Validate ids exist when provided (start_bulk_sync also filters).
    if payload.video_ids:
        for vid_id in payload.video_ids:
            if session.get(Video, vid_id) is None:
                raise HTTPException(status_code=404, detail=f"Video {vid_id} not found")

    result = start_bulk_sync(payload.video_ids or None, payload.fields or None)
    return MetadataRefreshResult(
        started=bool(result.get("started")),
        detail=str(result.get("detail") or ""),
        total=int(result.get("total") or 0),
        refreshed=0,
        failed=0,
        skipped=0,
    )


@router.get(
    "/videos/refresh-metadata/status",
    response_model=MetadataSyncStatus,
    dependencies=[Depends(require_admin)],
)
def metadata_sync_status():
    """Progress of the library-wide metadata refresh (raw errors included)."""
    from ..services.metadata_sync import get_sync_status

    return MetadataSyncStatus(**get_sync_status())


@router.post(
    "/videos/{video_id}/refresh-metadata",
    response_model=VideoRead,
    dependencies=[Depends(require_permission("edit_metadata"))],
)
def refresh_metadata(
    video_id: int,
    session: Session = Depends(get_session),
    fields: str | None = Query(None, description="Comma-separated sync fields"),
    user: AuthUser = Depends(current_user),
):
    from ..services.metadata_sync import refresh_video_metadata

    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    field_list = [f.strip() for f in fields.split(",") if f.strip()] if fields else None
    try:
        refresh_video_metadata(video_id, fields=field_list)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Refresh failed: {exc}") from exc
    session.expire_all()
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")
    return _to_read(video, session, viewer=user)
