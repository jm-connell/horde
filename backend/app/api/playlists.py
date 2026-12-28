import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import delete, func
from sqlalchemy import update as sa_update
from sqlmodel import Session, col, select

from ..auth import current_user, ensure_permission, require_permission
from ..context import AppContext, get_ctx, get_session
from ..errors import CodedHTTPException
from ..models import (
    Playlist,
    PlaylistItem,
    PlaylistSource,
    User,
    Video,
    require_id,
)
from ..openapi_responses import IMAGE_JPEG, RAW
from ..parental_guard import NOT_ALLOWED
from ..schemas import (
    BulkPlaylistAdd,
    DownloadCreate,
    PlaylistCreate,
    PlaylistDetail,
    PlaylistDownloadResult,
    PlaylistEntry,
    PlaylistImport,
    PlaylistItemAdd,
    PlaylistListReorder,
    PlaylistOwner,
    PlaylistPreview,
    PlaylistRead,
    PlaylistReorder,
    PlaylistServerCopies,
    PlaylistSizeEstimate,
    PlaylistSizeEstimateRequest,
    PlaylistUpdate,
)
from ..services import (
    library,
    parental,
    playlist_entries,
    stream_preview,
    uploads,
    ytdlp_extract,
)
from ..services import playlists as access
from ..services.auth.accounts import AuthUser
from ..services.downloads import playlist_import
from ..services.limits import ExtractionGate, extraction_gate, ytdlp_slot
from ..services.playlist_sync import (
    find_subscribed_by_url,
    start_playlist_sync,
)
from ..services.thumbnails import (
    resolve_thumbnail_file,
    unlink_playlist_cover,
    write_playlist_cover,
)
from ..services.url_clean import clean_url, is_playlist_only_url, youtube_video_id
from ..services.url_safety import UnsafeUrlError, validate_public_url
from .preview import preview_extraction_error
from .video_serialize import to_read_many as _to_read_many

logger = logging.getLogger(__name__)

#: How long a request waits for a playlist's list before the page asks again:
#: well below what browsers and reverse proxies give one answer.
LISTING_WAIT_SEC = 20.0
#: The same for an import whose list was not read before (the page always does).
IMPORT_LISTING_WAIT_SEC = 300.0

router = APIRouter(prefix="/api/playlists", tags=["playlists"])


def _is_public_url(url: str) -> bool:
    try:
        validate_public_url(url)
    except UnsafeUrlError:
        return False
    return True


def _item_count(session: Session, playlist_id: int) -> int:
    return (
        session.scalar(
            select(func.count(col(PlaylistItem.id))).where(
                PlaylistItem.playlist_id == playlist_id
            )
        )
        or 0
    )


def _library_video_id_for_url(session: Session, raw_url: str) -> int | None:
    cleaned = clean_url(raw_url, keep_playlist=False) or raw_url.strip()
    yt_id = youtube_video_id(cleaned) or youtube_video_id(raw_url)
    if yt_id:
        existing = library.find_video_by_youtube_id(session, yt_id)
        if existing is not None and existing.id is not None:
            return existing.id
    candidates = [value for value in (cleaned, raw_url.strip()) if value]
    if not candidates:
        return None
    row = session.exec(
        select(Video).where(col(Video.source_url).in_(candidates))
    ).first()
    if row is not None and row.id is not None:
        return row.id
    return None


def _playlist_items(session: Session, playlist_id: int) -> list[PlaylistItem]:
    return list(
        session.exec(
            select(PlaylistItem)
            .where(PlaylistItem.playlist_id == playlist_id)
            .order_by(col(PlaylistItem.position))
        ).all()
    )


def _allowed_items(
    session: Session,
    items: list[PlaylistItem],
    viewer: AuthUser,
    found: dict[int, Video] | None = None,
) -> list[PlaylistItem]:
    """Parental controls: the entries ``viewer`` may see (all when unrestricted).

    ``found`` is ``playlist_entries.resolve`` of ``items`` when already read.
    """
    allowed = viewer.allowed
    if allowed is None:
        return items
    if found is None:
        found = playlist_entries.resolve(session, items)
    return [
        i
        for i in items
        if (
            parental.video_allowed(allowed, found[require_id(i)])
            if require_id(i) in found
            else allowed.allows(i.channel_url, i.channel)
        )
    ]


def _thumb_ok(session: Session, video_ids: list[int]) -> dict[int, bool]:
    unique = list(dict.fromkeys(vid for vid in video_ids if vid is not None))
    if not unique:
        return {}
    videos = session.exec(select(Video).where(col(Video.id).in_(unique))).all()
    found = {video.id: video for video in videos}
    out: dict[int, bool] = {}
    for vid in unique:
        video = found.get(vid)
        out[vid] = bool(
            video is not None
            and video.thumbnail_path
            and Path(video.thumbnail_path).is_file()
        )
    return out


def _member_video_ids(session: Session, items: list[PlaylistItem]) -> list[int]:
    """The library videos of the entries, in playlist order."""
    found = playlist_entries.resolve(session, items)
    return [
        require_id(found[i]) for i in (require_id(item) for item in items) if i in found
    ]


def _owners(session: Session, playlists: list[Playlist]) -> dict[int, PlaylistOwner]:
    ids = {p.owner_user_id for p in playlists if p.owner_user_id is not None}
    if not ids:
        return {}
    rows = session.exec(select(User).where(col(User.id).in_(ids))).all()
    return {
        require_id(u): PlaylistOwner(id=require_id(u), username=u.username)
        for u in rows
    }


def _to_playlist_read(
    session: Session,
    playlist: Playlist,
    viewer: AuthUser,
    *,
    owners: dict[int, PlaylistOwner] | None = None,
    items: list[PlaylistItem] | None = None,
    members: list[int] | None = None,
    thumbs: dict[int, bool] | None = None,
) -> PlaylistRead:
    if items is None:
        items = _allowed_items(
            session, _playlist_items(session, require_id(playlist)), viewer
        )
    if members is None:
        members = _member_video_ids(session, items)
    if thumbs is None:
        needed = list(members)
        if playlist.cover_video_id:
            needed.append(playlist.cover_video_id)
        thumbs = _thumb_ok(session, needed)
    if owners is None:
        owners = _owners(session, [playlist])
    member_set = set(members)
    first_id = members[0] if members else None
    has_custom = bool(playlist.cover_path and Path(playlist.cover_path).is_file())
    pinned = playlist.cover_video_id if playlist.cover_video_id in member_set else None
    thumb_video = None if has_custom else (pinned if pinned is not None else first_id)
    has_thumb = has_custom or (
        thumb_video is not None and thumbs.get(thumb_video, False)
    )
    streamed_cover = (
        None
        if has_thumb
        else next(
            (i.youtube_id for i in items if i.video_id is None and i.youtube_id), None
        )
    )
    return PlaylistRead(
        id=require_id(playlist),
        name=playlist.name,
        description=playlist.description,
        source_type=playlist.source_type,
        source_url=playlist.source_url,
        subscribed=bool(playlist.subscribed),
        quality_preset=playlist.quality_preset,
        last_synced_at=playlist.last_synced_at,
        sync_error=playlist.sync_error,
        created_at=playlist.created_at,
        item_count=len(items),
        position=int(playlist.position or 0),
        cover_video_id=pinned,
        has_custom_cover=has_custom,
        thumbnail_video_id=thumb_video,
        has_thumbnail=has_thumb,
        visibility=playlist.visibility,
        owner=owners.get(playlist.owner_user_id)
        if playlist.owner_user_id is not None
        else None,
        can_edit=access.can_edit(viewer, playlist),
        downloaded_count=len(members),
        cover_youtube_id=streamed_cover,
    )


def _shift_playlists_down(session: Session) -> None:
    session.execute(sa_update(Playlist).values(position=Playlist.position + 1))


def _clear_custom_cover(playlist: Playlist) -> None:
    unlink_playlist_cover(playlist.id, playlist.cover_path)
    playlist.cover_path = None


def _resolved_cover_file(
    session: Session, playlist: Playlist, viewer: AuthUser
) -> Path | None:
    custom = resolve_thumbnail_file(playlist.cover_path)
    if custom is not None:
        return custom
    items = _allowed_items(
        session, _playlist_items(session, require_id(playlist)), viewer
    )
    members = _member_video_ids(session, items)
    pinned = (
        playlist.cover_video_id if playlist.cover_video_id in set(members) else None
    )
    video_id = pinned if pinned is not None else (members[0] if members else None)
    if video_id is None:
        return None
    video = session.get(Video, video_id)
    if video is None:
        return None
    return resolve_thumbnail_file(video.thumbnail_path)


def _playlist_detail(
    session: Session, playlist: Playlist, viewer: AuthUser
) -> PlaylistDetail:
    items = _playlist_items(session, require_id(playlist))
    found = playlist_entries.resolve(session, items)
    items = _allowed_items(session, items, viewer, found)
    in_order = [found[require_id(i)] for i in items if require_id(i) in found]
    reads = _to_read_many(in_order, session, viewer=viewer)
    read_by_id = {r.id: r for r in reads}
    entries = [
        PlaylistEntry(
            id=require_id(item),
            video=read_by_id.get(require_id(found[require_id(item)]))
            if require_id(item) in found
            else None,
            youtube_id=item.youtube_id,
            url=item.url,
            title=item.title,
            channel=item.channel,
            channel_url=item.channel_url,
            duration_sec=item.duration_sec,
        )
        for item in items
    ]
    base = _to_playlist_read(session, playlist, viewer, items=items)
    return PlaylistDetail(**base.model_dump(), videos=reads, entries=entries)


@router.get(
    "/preview",
    response_model=PlaylistPreview,
    dependencies=[Depends(require_permission("download")), Depends(ytdlp_slot)],
)
def preview_playlist(
    url: str, refresh: bool = False, ctx: AppContext = Depends(get_ctx)
):
    """The videos of a playlist or channel; ``reading`` while that takes longer.

    ``refresh`` with the first request for a link asks for a new list.
    """
    if not url.strip():
        raise HTTPException(status_code=400, detail="URL is required")
    validate_public_url(url)
    try:
        data = ctx.listings.read(
            clean_url(url, keep_playlist=True), LISTING_WAIT_SEC, refresh=refresh
        )
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Could not read playlist: {exc}"
        ) from exc
    if data is None:
        return PlaylistPreview(reading=True)
    return PlaylistPreview(**data)


@router.post(
    "/estimate", response_model=PlaylistSizeEstimate, dependencies=[Depends(ytdlp_slot)]
)
def estimate_playlist_sizes(
    payload: PlaylistSizeEstimateRequest,
    gate: ExtractionGate = Depends(extraction_gate),
):
    urls = [u for u in payload.urls if _is_public_url(u)]
    if not urls:
        return PlaylistSizeEstimate(sizes={})
    sizes = gate.run(ytdlp_extract.estimate_playlist_sizes, urls)
    return PlaylistSizeEstimate(sizes=sizes)


@router.get("", response_model=list[PlaylistRead])
def list_playlists(
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Public playlists and your own private ones, in their saved order.

    ``limit`` caps a pathological library.
    """
    return _playlist_reads(session, user, limit=limit, offset=offset)


def _playlist_reads(
    session: Session, user: AuthUser, *, limit: int = 1000, offset: int = 0
) -> list[PlaylistRead]:
    playlists = session.exec(
        select(Playlist)
        .where(access.visible_to(user))
        .order_by(col(Playlist.position), col(Playlist.created_at).desc())
        .offset(offset)
        .limit(limit)
    ).all()
    if not playlists:
        return []
    ids = [p.id for p in playlists if p.id is not None]
    grouped: dict[int, list[PlaylistItem]] = {pid: [] for pid in ids}
    items = session.exec(
        select(PlaylistItem)
        .where(col(PlaylistItem.playlist_id).in_(ids))
        .order_by(col(PlaylistItem.playlist_id), col(PlaylistItem.position))
    ).all()
    for item in items:
        grouped.setdefault(item.playlist_id, []).append(item)
    found = playlist_entries.resolve(session, list(items))
    video_ids = [require_id(video) for video in found.values()]
    video_ids.extend(
        p.cover_video_id for p in playlists if p.cover_video_id is not None
    )
    thumbs = _thumb_ok(session, video_ids)
    owners = _owners(session, list(playlists))
    out: list[PlaylistRead] = []
    for playlist in playlists:
        plist = _allowed_items(
            session, grouped.get(require_id(playlist), []), user, found
        )
        members = [
            require_id(found[require_id(item)])
            for item in plist
            if require_id(item) in found
        ]
        out.append(
            _to_playlist_read(
                session,
                playlist,
                user,
                owners=owners,
                items=plist,
                members=members,
                thumbs=thumbs,
            )
        )
    return out


@router.post("", response_model=PlaylistRead)
def create_playlist(
    payload: PlaylistCreate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Anyone may make a private playlist; an App-wide one needs manage_playlists."""
    visibility = access.new_visibility(user, payload.visibility)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is required")
    _shift_playlists_down(session)
    playlist = Playlist(
        name=name,
        description=payload.description,
        source_type=PlaylistSource.user,
        position=0,
        owner_user_id=user.id,
        visibility=visibility,
    )
    session.add(playlist)
    session.commit()
    session.refresh(playlist)
    return _to_playlist_read(session, playlist, user)


@router.patch("/reorder", response_model=list[PlaylistRead])
def reorder_playlists(
    payload: PlaylistListReorder,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Put the playlists you can edit in the given order.

    Positions are shared, so they are redistributed among the slots those
    playlists already hold; everyone else's playlists keep their places. Ids you
    can't edit (or can't see) are ignored.
    """
    editable = {
        p.id: p
        for p in session.exec(
            select(Playlist).where(
                col(Playlist.id).in_(payload.playlist_ids), access.visible_to(user)
            )
        ).all()
        if access.can_edit(user, p)
    }
    ordered = [
        editable[pid] for pid in dict.fromkeys(payload.playlist_ids) if pid in editable
    ]
    slots = sorted(int(p.position or 0) for p in ordered)
    for playlist, slot in zip(ordered, slots, strict=True):
        playlist.position = slot
        session.add(playlist)
    session.commit()
    return _playlist_reads(session, user)


@router.get("/{playlist_id}", response_model=PlaylistDetail)
def get_playlist(
    playlist_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    playlist = access.get_visible(session, user, playlist_id)
    return _playlist_detail(session, playlist, user)


@router.patch("/{playlist_id}", response_model=PlaylistRead)
def update_playlist(
    playlist_id: int,
    payload: PlaylistUpdate,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    playlist = access.get_editable(session, user, playlist_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("visibility") is not None:
        access.change_visibility(user, playlist, data["visibility"])
    if "name" in data:
        name = (data["name"] or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name is required")
        playlist.name = name
    if "description" in data:
        playlist.description = data["description"]
    if "quality_preset" in data:
        preset = (data["quality_preset"] or "").strip() or None
        playlist.quality_preset = preset
    enable_sub = data.get("subscribed")
    if enable_sub is True:
        ensure_permission(user, "download")  # subscribing fetches new videos
        if playlist.source_type != PlaylistSource.youtube or not playlist.source_url:
            raise HTTPException(
                status_code=400,
                detail="Only YouTube playlists can be subscribed",
            )
        other = find_subscribed_by_url(
            session, playlist.source_url, user, exclude_id=playlist.id
        )
        if other is not None:
            raise HTTPException(
                status_code=409,
                detail="Already subscribed to this YouTube playlist",
            )
        playlist.subscribed = True
        if not playlist.quality_preset:
            playlist.quality_preset = "best"
    elif enable_sub is False:
        playlist.subscribed = False
        playlist.sync_error = None
    if "cover_video_id" in data:
        cover_id = data["cover_video_id"]
        if cover_id is not None:
            members = set(
                _member_video_ids(
                    session, _playlist_items(session, require_id(playlist))
                )
            )
            if cover_id not in members:
                raise HTTPException(
                    status_code=400, detail="Video is not in this playlist"
                )
        _clear_custom_cover(playlist)
        playlist.cover_video_id = cover_id
    session.add(playlist)
    session.commit()
    session.refresh(playlist)
    if enable_sub is True:
        start_playlist_sync(require_id(playlist))
    return _to_playlist_read(session, playlist, user)


@router.delete("/{playlist_id}", status_code=204)
def delete_playlist(
    playlist_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    playlist = access.get_editable(session, user, playlist_id)
    session.execute(
        delete(PlaylistItem).where(col(PlaylistItem.playlist_id) == playlist_id)
    )
    unlink_playlist_cover(playlist.id, playlist.cover_path)
    session.delete(playlist)
    session.commit()
    return Response(status_code=204)


@router.post("/{playlist_id}/items", response_model=PlaylistDetail)
def add_item(
    playlist_id: int,
    payload: PlaylistItemAdd,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
    gate: ExtractionGate = Depends(extraction_gate),
):
    playlist = access.get_editable(session, user, playlist_id)

    video_id = payload.video_id
    if video_id is None:
        raw_url = (payload.url or "").strip()
        if not raw_url:
            raise HTTPException(status_code=400, detail="video_id or url is required")
        found = _library_video_id_for_url(session, raw_url)
        if found is None:
            if payload.download:
                _download_into(session, user, playlist, raw_url)
            else:
                _add_streamed(session, user, playlist_id, raw_url, gate)
            return get_playlist(playlist_id, session, user)
        video_id = found

    video = session.get(Video, video_id)
    if video is None or not parental.video_allowed(user.allowed, video):
        raise HTTPException(status_code=404, detail="Video not found")
    _add_library_video(session, playlist_id, video)
    session.commit()
    return get_playlist(playlist_id, session, user)


def _download_into(
    session: Session, user: AuthUser, playlist: Playlist, url: str
) -> None:
    """Queue ``url`` for download into ``playlist`` (it joins when it finishes)."""
    from .downloads import create_download

    quality = (playlist.quality_preset or "").strip() or "best"
    create_download(
        DownloadCreate(url=url, quality_preset=quality, playlist_id=playlist.id),
        session,
        user,
    )


def _add_library_video(session: Session, playlist_id: int, video: Video) -> bool:
    """Add a library video (or link its streamed entry). False if already there."""
    existing = session.exec(
        select(PlaylistItem).where(
            PlaylistItem.playlist_id == playlist_id,
            PlaylistItem.video_id == video.id,
        )
    ).first()
    if existing is not None:
        return False
    if playlist_entries.link_video(session, playlist_id, video) is None:
        session.add(
            playlist_entries.new_item(
                playlist_id, video, _item_count(session, playlist_id)
            )
        )
    return True


def _add_streamed(
    session: Session,
    user: AuthUser,
    playlist_id: int,
    raw_url: str,
    gate: ExtractionGate,
) -> None:
    """Add a video that is not in the library, to be streamed."""
    if is_playlist_only_url(raw_url):
        raise CodedHTTPException(
            400, "Add a single video, not a playlist or channel", "not_a_video"
        )
    url = clean_url(raw_url, keep_playlist=False) or raw_url
    validate_public_url(url)
    yt_id = youtube_video_id(url)
    if playlist_entries.streamed_entry(session, playlist_id, yt_id, url):
        return
    try:
        meta = gate.run(stream_preview.extract_stream_preview_meta, url)
    except HTTPException:
        raise  # 429 / 504 from the gate
    except Exception as exc:
        logger.warning("could not read %s for a playlist", url, exc_info=True)
        raise preview_extraction_error(exc, url) from exc
    if user.allowed is not None and not user.allowed.allows(
        meta.get("channel_url"), meta.get("channel")
    ):
        raise CodedHTTPException(403, NOT_ALLOWED, "channel_not_allowed")
    session.add(
        PlaylistItem(
            playlist_id=playlist_id,
            video_id=None,
            position=_item_count(session, playlist_id),
            youtube_id=yt_id,
            url=url,
            title=meta.get("title"),
            channel=meta.get("channel"),
            channel_url=meta.get("channel_url"),
            duration_sec=meta.get("duration"),
        )
    )
    session.commit()


@router.post("/{playlist_id}/items/bulk", status_code=204)
def bulk_add_items(
    playlist_id: int,
    payload: BulkPlaylistAdd,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    access.get_editable(session, user, playlist_id)
    videos = [session.get(Video, video_id) for video_id in payload.video_ids]
    if any(
        v is not None and not parental.video_allowed(user.allowed, v) for v in videos
    ):
        # Parental controls: as if it did not exist (``video_guard``).
        raise HTTPException(status_code=404, detail="Video not found")
    for video in videos:
        if video is not None:
            _add_library_video(session, playlist_id, video)
            session.flush()  # the next one counts this one's position
    session.commit()
    return Response(status_code=204)


@router.delete("/{playlist_id}/items/{video_id}", status_code=204)
def remove_item(
    playlist_id: int,
    video_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    access.get_editable(session, user, playlist_id)
    item = session.exec(
        select(PlaylistItem).where(
            PlaylistItem.playlist_id == playlist_id,
            PlaylistItem.video_id == video_id,
        )
    ).first()
    if item is not None:
        session.delete(item)
        session.commit()
    return Response(status_code=204)


@router.delete("/{playlist_id}/entries/{entry_id}", status_code=204)
def remove_entry(
    playlist_id: int,
    entry_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Remove one entry, downloaded or streamed. The video stays in the library."""
    access.get_editable(session, user, playlist_id)
    item = session.get(PlaylistItem, entry_id)
    if item is not None and item.playlist_id == playlist_id:
        session.delete(item)
        session.commit()
    return Response(status_code=204)


@router.patch("/{playlist_id}/reorder", response_model=PlaylistDetail)
def reorder_items(
    playlist_id: int,
    payload: PlaylistReorder,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    access.get_editable(session, user, playlist_id)
    by_item = {iid: idx for idx, iid in enumerate(payload.item_ids)}
    by_video = {vid: idx for idx, vid in enumerate(payload.video_ids)}
    items = session.exec(
        select(PlaylistItem).where(PlaylistItem.playlist_id == playlist_id)
    ).all()
    for item in items:
        if item.id in by_item:
            item.position = by_item[require_id(item)]
        elif item.video_id in by_video:
            item.position = by_video[item.video_id]
        else:
            continue
        session.add(item)
    session.commit()
    return get_playlist(playlist_id, session, user)


@router.get("/{playlist_id}/server-copies", response_model=PlaylistServerCopies)
def server_copies(
    playlist_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """What "Download all" and "Remove from server" would do to this playlist.

    Removing skips videos that any other playlist (anyone's) also holds, so it
    never takes a video out from under another playlist.
    """
    access.get_visible(session, user, playlist_id)
    items = _playlist_items(session, playlist_id)
    found = playlist_entries.resolve(session, items)
    items = _allowed_items(session, items, user, found)
    found = {k: v for k, v in found.items() if k in {require_id(i) for i in items}}
    missing = sum(1 for item in items if require_id(item) not in found and item.url)
    # A video with no link to stream from (an upload, a scanned file) would
    # leave the playlist when deleted, so removing never touches those.
    video_ids = list(
        dict.fromkeys(
            require_id(v)
            for v in found.values()
            if playlist_entries.streamable_url(v.source_url)
        )
    )
    elsewhere = (
        set(
            session.exec(
                select(PlaylistItem.video_id).where(
                    col(PlaylistItem.video_id).in_(video_ids),
                    PlaylistItem.playlist_id != playlist_id,
                )
            ).all()
        )
        if video_ids
        else set()
    )
    removable = [vid for vid in video_ids if vid not in elsewhere]
    sizes = {require_id(v): v.file_size or 0 for v in found.values()}
    return PlaylistServerCopies(
        missing=missing,
        removable_video_ids=removable,
        shared=len(video_ids) - len(removable),
        removable_bytes=sum(sizes[vid] for vid in removable),
    )


@router.post(
    "/{playlist_id}/download",
    response_model=PlaylistDownloadResult,
    dependencies=[Depends(require_permission("download"))],
)
def download_all(
    playlist_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Download every streamed entry; each joins the playlist in its place."""
    playlist = access.get_editable(session, user, playlist_id)
    items = _playlist_items(session, playlist_id)
    found = playlist_entries.resolve(session, items)
    urls = [item.url for item in items if require_id(item) not in found and item.url]
    queued = 0
    for url in urls:
        try:
            _download_into(session, user, playlist, url)
            queued += 1
        except HTTPException as exc:
            # Already downloading, a Short, a link that is no longer valid...
            logger.info(
                "playlist %s: not queueing %s: %s", playlist_id, url, exc.detail
            )
    return PlaylistDownloadResult(queued=queued, skipped=len(urls) - queued)


@router.get("/{playlist_id}/thumbnail", response_class=RAW, responses=IMAGE_JPEG)
def get_playlist_thumbnail(
    playlist_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    playlist = access.get_visible(session, user, playlist_id)
    path = _resolved_cover_file(session, playlist, user)
    if path is None:
        raise HTTPException(status_code=404, detail="No thumbnail")
    return FileResponse(path, media_type="image/jpeg")


@router.post("/{playlist_id}/thumbnail", response_model=PlaylistRead)
def upload_playlist_thumbnail(
    playlist_id: int,
    file: UploadFile,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    playlist = access.get_editable(session, user, playlist_id)
    data = uploads.read_upload_bytes(file, uploads.IMAGE_MAX_BYTES)
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    try:
        dest = write_playlist_cover(playlist_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Could not read image") from exc
    playlist.cover_path = dest
    session.add(playlist)
    session.commit()
    session.refresh(playlist)
    return _to_playlist_read(session, playlist, user)


@router.post("/{playlist_id}/sync", response_model=PlaylistRead)
def sync_playlist(
    playlist_id: int,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    playlist = access.get_editable(session, user, playlist_id)
    ensure_permission(user, "download")  # a sync downloads whatever is new
    if not playlist.subscribed:
        raise HTTPException(
            status_code=400, detail="Playlist is not a YouTube subscription"
        )
    start_playlist_sync(playlist_id)
    return _to_playlist_read(session, playlist, user)


@router.post(
    "/import",
    response_model=PlaylistRead,
    dependencies=[Depends(require_permission("download")), Depends(ytdlp_slot)],
)
def import_playlist(
    payload: PlaylistImport,
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
):
    visibility = access.new_visibility(user, payload.visibility)
    url = clean_url(payload.url, keep_playlist=True)
    if not url:
        raise HTTPException(status_code=400, detail="URL is required")
    validate_public_url(url)

    if payload.subscribe:
        other = find_subscribed_by_url(session, url, user)
        if other is not None:
            raise HTTPException(
                status_code=409,
                detail="Already subscribed to this YouTube playlist",
            )

    selected_entries = [e.strip() for e in payload.entries if e.strip()]
    for entry in selected_entries:
        # A YouTube video is queued by its id, never by the URL that was sent.
        if not youtube_video_id(entry):
            validate_public_url(entry)
    title = (payload.name or "").strip()
    listing: dict[str, Any] = {}
    if not selected_entries or not title:
        try:
            listed = ctx.listings.read(url, IMPORT_LISTING_WAIT_SEC)
            if listed is None:
                raise TimeoutError("reading its list takes too long, try again")
            listing = listed
        except Exception as exc:
            if not selected_entries:
                raise HTTPException(
                    status_code=400, detail=f"Could not read playlist: {exc}"
                ) from exc
            logger.debug("could not read the playlist title", exc_info=True)
        title = title or listing.get("title") or "Imported playlist"
    entries = selected_entries or [e["url"] for e in listing["entries"]]

    if not entries:
        raise HTTPException(status_code=400, detail="No videos found in playlist")

    quality = (payload.quality_preset or "best").strip() or "best"
    _shift_playlists_down(session)
    playlist = Playlist(
        name=title,
        source_type=PlaylistSource.youtube,
        source_url=url,
        subscribed=bool(payload.subscribe),
        quality_preset=quality,
        position=0,
        owner_user_id=user.id,
        visibility=visibility,
    )
    session.add(playlist)
    session.commit()
    session.refresh(playlist)

    playlist_import.start_playlist_import(
        require_id(playlist), entries, quality, ctx.listings.videos()
    )
    return _to_playlist_read(session, playlist, user)
