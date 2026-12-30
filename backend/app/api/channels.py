"""Channel list, catalog, and feed routes."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
)
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from .. import e2e_mode
from ..auth import current_user, require_permission
from ..context import AppContext, get_ctx, get_session
from ..errors import CodedHTTPException
from ..models import ChannelRetention
from ..parental_guard import NOT_ALLOWED, restricted_forbidden
from ..response_schemas import ChannelRenameResult
from ..schemas import (
    ChannelAutodownloadRead,
    ChannelAutodownloadUpdate,
    ChannelAvatarRead,
    ChannelCatalogIndexRequest,
    ChannelCatalogIndexResult,
    ChannelCatalogStatusResponse,
    ChannelCatalogYoutubeSearchPref,
    ChannelCatalogYoutubeSearchUpdate,
    ChannelFeedEntry,
    ChannelFeedPage,
    ChannelRename,
    ChannelRetentionPreview,
    ChannelRetentionPreviewRequest,
    ChannelRetentionRead,
    ChannelRetentionSummary,
    ChannelRetentionUpdate,
    ChannelSearchHit,
    ChannelSearchResponse,
    ChannelStat,
    RetentionException,
    RetentionPreviewItem,
    SubscriptionList,
)
from ..services import app_settings as app_settings_svc
from ..services import (
    channel_autodownload,
    channel_avatar,
    channel_catalog,
    channel_retention,
    feed_enrich,
    feed_meta_cache,
    follows,
    library,
    media_sidecars,
    parental,
    subscriptions,
    trash,
    ytdlp_extract,
)
from ..services.auth.accounts import AuthUser
from ..services.limits import ytdlp_slot
from ..services.takeout import history as takeout_history
from ..services.url_safety import validate_public_url
from ..services.ytdlp_common import cookie_configured, is_members_only_entry
from ..services.ytdlp_extract import (
    search_youtube_channel_videos,
    search_youtube_videos,
)
from . import member_view

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["channels"])


def _checked_url(raw: str | None) -> str | None:
    """A caller-supplied channel URL, trimmed. It reaches yt-dlp, so it must be public."""
    url = (raw or "").strip() or None
    if url:
        validate_public_url(url)
    return url


def _without_videos(
    rows: list[ChannelStat], channels: Iterable[tuple[str, str | None]]
) -> list[ChannelStat]:
    """The ``channels`` (url, name) that ``rows`` lack, one row each, with a count
    of 0."""
    normalize = follows.normalize_channel_url
    listed = [(normalize(r.channel_url), r.channel) for r in rows if r.channel_url]
    more = [(normalize(url), name) for url, name in channels]
    keys = follows.channel_keys([*listed, *more])
    seen = {keys[url] for url, _name in listed}
    out = []
    # Of a channel's two addresses the handle: streams and downloads go by it.
    for url, name in sorted(more, key=lambda c: "/channel/" in c[0]):
        if keys[url] not in seen:
            seen.add(keys[url])
            label = name or url.rsplit("/", 1)[-1]
            out.append(ChannelStat(channel=label, count=0, channel_url=url))
    return sorted(out, key=lambda row: row.channel.casefold())


def _allowed_without_videos(
    rows: list[ChannelStat], allowed: parental.AllowList
) -> list[ChannelStat]:
    """The allowed channels that ``rows`` lack, with a count of 0. The app opens a
    channel by its name, so a second one of a name gets its address to tell them
    apart."""
    listed = {follows.normalize_channel_url(r.channel_url or "") for r in rows}
    # A row without an address is any allowed channel of its name.
    bare = {parental.name_key(r.channel) for r in rows if not r.channel_url}
    names = {parental.name_key(r.channel) for r in rows}
    out = []
    for c in allowed.channels:
        url = follows.normalize_channel_url(c.url or "")
        if not url or c.addresses & listed or parental.name_key(c.name) in bare:
            continue
        listed |= c.addresses
        address = url.rsplit("/", 1)[-1]
        label = c.name or address
        if parental.name_key(label) in names:
            label = f"{label} ({address})"
        names.add(parental.name_key(label))
        out.append(ChannelStat(channel=label, count=0, channel_url=url))
    return sorted(out, key=lambda row: row.channel.casefold())


@router.get("/channels", response_model=list[ChannelStat])
def list_channels(
    sort: str = Query("recent_download"),
    order: str = Query("desc"),
    subscribed: bool = Query(
        False,
        description="For an administrator: also the channels anybody here is "
        "subscribed to and nothing was downloaded from, with a count of 0.",
    ),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """The library's channels. A member limited to chosen channels gets those
    without a video too, with a count of 0: nothing else names them."""
    rules = {r.channel: r for r in channel_retention.enabled_rows(session)}
    allowed = user.allowed
    rows = [
        ChannelStat(
            channel=row.channel,
            count=row.count,
            last_download_at=row.last_download_at,
            subscriber_count=row.subscriber_count,
            channel_url=row.channel_url,
            retention=_retention_summary(rules.get(row.channel)),
        )
        for row in library.channel_stats(session, sort=sort, order=order)
        if allowed is None or allowed.allows_library(row.channel_url, row.channel)
    ]
    if allowed is not None:
        rows += _allowed_without_videos(rows, allowed)
    elif subscribed and user.is_admin:
        rows += _without_videos(rows, follows.all_followed_urls(session).items())
    return rows


@router.get("/channels/avatar", response_model=ChannelAvatarRead)
async def get_channel_avatar(
    request: Request,
    background: BackgroundTasks,
    url: str = Query(..., max_length=2048, description="The channel's URL"),
):
    """The channel's profile picture and subscriber count, read from its YouTube page
    and remembered. Older than a week they are answered as they are, and read again
    after that."""
    channel_url = follows.normalize_channel_url(url)
    if not channel_url or not ytdlp_extract.is_youtube_url(channel_url):
        raise CodedHTTPException(400, "Not a YouTube channel URL", "invalid_url")
    avatars = channel_avatar.cache()
    known, face = avatars.get(channel_url)

    async def read() -> channel_avatar.ChannelFace:
        found = face
        try:
            async with request.app.state.ytdlp_slots.slot():
                found = await run_in_threadpool(channel_avatar.read_face, channel_url)
        except channel_avatar.AvatarUnreadable:
            # Keep what was known (or remember "none") and try again later.
            logger.debug("could not read the channel page of %s", url, exc_info=True)
        await run_in_threadpool(avatars.put, channel_url, found)
        return found

    shown = face
    if not known and not e2e_mode.enabled():
        if face.avatar:
            background.add_task(read)
        else:
            shown = await read()
    return ChannelAvatarRead(url=shown.avatar, subscriber_count=shown.subscribers)


def _retention_summary(row: ChannelRetention | None) -> ChannelRetentionSummary | None:
    if row is None or not channel_retention.rule_of(row).active:
        return None
    return ChannelRetentionSummary(
        keep_latest=row.keep_latest,
        max_age_days=row.max_age_days,
        remove_watched_after_days=row.remove_watched_after_days,
    )


@router.patch(
    "/channels",
    response_model=ChannelRenameResult,
    dependencies=[Depends(require_permission("edit_metadata"))],
)
def rename_channel(
    payload: ChannelRename,
    session: Session = Depends(get_session),
    ctx: AppContext = Depends(get_ctx),
):
    old = payload.old_name.strip()
    new = payload.new_name.strip()
    if not old or not new:
        raise HTTPException(status_code=400, detail="Both names are required")
    renamed = library.rename_channel(session, old, new)
    if media_sidecars.enabled():
        # The files name the channel; rewrite them in the background.
        ctx.sidecars.write_videos(renamed.video_ids)
    return {
        "updated": renamed.updated,
        "retention_disabled": renamed.retention_disabled,
    }


def _require_allowed_channel(
    user: AuthUser, channel_url: str | None, channel_name: str | None
) -> None:
    """Parental controls: a channel page outside the allowed list is refused."""
    if user.allowed is not None and not user.allowed.allows(channel_url, channel_name):
        raise CodedHTTPException(403, NOT_ALLOWED, "channel_not_allowed")


@router.get(
    "/channels/search",
    response_model=ChannelSearchResponse,
    dependencies=[Depends(restricted_forbidden), Depends(ytdlp_slot)],
)
def search_channels(
    q: str = Query(..., min_length=1),
    limit: int = Query(8, ge=1, le=20),
):
    hits = ytdlp_extract.search_youtube_channels(q, limit=limit)
    return ChannelSearchResponse(results=[ChannelSearchHit(**h) for h in hits])


@router.get("/channels/catalog/status", response_model=ChannelCatalogStatusResponse)
def channel_catalog_status(
    channel_url: str | None = Query(
        None, description="Also return this channel's catalog as channel_catalog."
    ),
    channel: str | None = Query(None, description="Channel name, for URL aliases."),
    user: AuthUser = Depends(current_user),
):
    # Only matched against stored catalogs, never fetched: no URL safety check.
    payload = channel_catalog.get_runtime_status(
        (channel_url or "").strip() or None,
        channel_name=(channel or "").strip() or None,
    )
    if not user.is_admin:
        payload = member_view.catalog_status(payload)
    if user.allowed is not None:
        payload = _allowed_catalog_status(user.allowed, payload)
    return ChannelCatalogStatusResponse(**payload)


def _allowed_catalog_status(
    allowed: parental.AllowList, payload: dict[str, Any]
) -> dict[str, Any]:
    """Parental controls: only the allowed channels' catalogs."""

    def ok(row: dict[str, Any] | None) -> bool:
        return row is not None and allowed.allows(
            row.get("channel_url"), row.get("channel_name")
        )

    current = allowed.allows(
        payload.get("current_channel_url"), payload.get("current_channel")
    )
    return {
        **payload,
        "catalogs": [row for row in payload.get("catalogs") or [] if ok(row)],
        "channel_catalog": payload.get("channel_catalog")
        if ok(payload.get("channel_catalog"))
        else None,
        "current_channel": payload.get("current_channel") if current else None,
        "current_channel_url": payload.get("current_channel_url") if current else None,
    }


@router.post(
    "/channels/catalog/index",
    response_model=ChannelCatalogIndexResult,
    dependencies=[Depends(require_permission("download"))],
)
def channel_catalog_index(
    payload: ChannelCatalogIndexRequest,
    session: Session = Depends(get_session),
):
    """Manually queue catalog indexing for one channel (or all library channels)."""
    if not app_settings_svc.load().get("channel_catalog_enabled", True):
        raise HTTPException(
            status_code=400, detail="Channel video lists are turned off"
        )

    channel_url = _checked_url(payload.url)
    channel_name = (payload.channel or "").strip() or None

    # No channel specified → refresh or full-index every library channel with a URL.
    if not channel_url and not channel_name:
        if payload.mode == "full" or payload.force:
            result = channel_catalog.enqueue_all_library_channels(force=True)
        else:
            result = channel_catalog.refresh_all_library_channels()
        return ChannelCatalogIndexResult(**result)

    if not channel_url and channel_name:
        channel_url = library.resolve_channel_url(session, channel_name)
    if not channel_url:
        raise HTTPException(
            status_code=400,
            detail="No YouTube channel URL known for this channel",
        )

    catalog_id = channel_catalog.enqueue_channel(
        channel_url,
        channel_name=channel_name,
        force=payload.force,
    )
    if catalog_id is None:
        return ChannelCatalogIndexResult(
            queued=0,
            skipped=1,
            refreshed=0,
            detail="Could not queue channel (disabled or unsupported URL)",
        )
    return ChannelCatalogIndexResult(
        queued=1,
        catalog_id=catalog_id,
        detail=f"Queued listing for {channel_name or channel_url}",
    )


def _resolve_youtube_channel_url(
    session: Session,
    *,
    url: str | None,
    channel: str | None,
) -> tuple[str, str | None]:
    channel_url = _checked_url(url)
    channel_name = (channel or "").strip() or None
    if not channel_url and channel_name:
        channel_url = library.resolve_channel_url(session, channel_name)
    if not channel_url:
        raise HTTPException(
            status_code=400,
            detail="No YouTube channel URL known for this channel",
        )
    if not channel_catalog.is_youtube_channel_url(channel_url):
        raise HTTPException(
            status_code=400,
            detail="Autodownload is only available for YouTube channels",
        )
    return channel_url, channel_name


@router.get("/channels/subscriptions", response_model=SubscriptionList)
def list_subscriptions(
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
) -> SubscriptionList:
    """Followed channels and every channel with automatic downloads or a cleanup
    rule, in one list (one page; ``next_cursor`` is always null)."""
    return SubscriptionList(
        items=subscriptions.list_for(session, user.id, user.allowed)
    )


@router.get("/channels/autodownload", response_model=ChannelAutodownloadRead)
def get_channel_autodownload(
    channel: str | None = None,
    url: str | None = None,
    session: Session = Depends(get_session),
):
    channel_url, channel_name = _resolve_youtube_channel_url(
        session, url=url, channel=channel
    )
    policy = channel_autodownload.get_policy(session, channel_url)
    return ChannelAutodownloadRead(
        **channel_autodownload.policy_to_read(
            session,
            policy,
            channel_url=channel_url,
            channel_name=channel_name,
        )
    )


@router.put(
    "/channels/autodownload",
    response_model=ChannelAutodownloadRead,
    dependencies=[Depends(require_permission("download"))],
)
def put_channel_autodownload(
    payload: ChannelAutodownloadUpdate,
    session: Session = Depends(get_session),
):
    channel_url, channel_name = _resolve_youtube_channel_url(
        session, url=payload.url, channel=payload.channel
    )
    policy = channel_autodownload.upsert_policy(
        session,
        channel_url=channel_url,
        channel_name=channel_name,
        enabled=payload.enabled,
        previous_mode=payload.previous_mode,
        previous_count=payload.previous_count,
        quality_preset=payload.quality_preset,
        include_completed_streams=payload.include_completed_streams,
    )
    if policy.enabled:
        channel_autodownload.schedule_apply_saved_policy(
            channel_url, channel_name=channel_name or policy.channel_name
        )
    return ChannelAutodownloadRead(
        **channel_autodownload.policy_to_read(
            session,
            policy,
            channel_url=channel_url,
            channel_name=channel_name,
        )
    )


PREVIEW_LIST_LIMIT = 200


def _retention_read(channel: str, row: ChannelRetention | None) -> ChannelRetentionRead:
    always_kept = [
        RetentionException(code=code, label=label)
        for code, label in channel_retention.ALWAYS_KEPT
    ]
    if row is None:
        return ChannelRetentionRead(
            channel=channel, trash_enabled=trash.enabled(), always_kept=always_kept
        )
    return ChannelRetentionRead(
        channel=channel,
        enabled=row.enabled,
        configured=True,
        keep_latest=row.keep_latest,
        max_age_days=row.max_age_days,
        remove_watched_after_days=row.remove_watched_after_days,
        last_run_at=row.last_run_at,
        last_removed_count=row.last_removed_count,
        last_removed_at=row.last_removed_at,
        trash_enabled=trash.enabled(),
        always_kept=always_kept,
    )


@router.get("/channels/retention", response_model=ChannelRetentionRead)
def get_channel_retention(
    channel: str = Query(..., min_length=1),
    session: Session = Depends(get_session),
):
    """The channel's retention rule (all limits unset when it has none)."""
    return _retention_read(channel, channel_retention.get(session, channel))


@router.put(
    "/channels/retention",
    response_model=ChannelRetentionRead,
    dependencies=[Depends(require_permission("delete_videos"))],
)
def put_channel_retention(
    payload: ChannelRetentionUpdate, session: Session = Depends(get_session)
):
    """Save the rule and run the rules now; what they remove goes to the trash."""
    rule = channel_retention.Rule(
        payload.keep_latest, payload.max_age_days, payload.remove_watched_after_days
    )
    if payload.enabled and not rule.active:
        raise CodedHTTPException(
            400, "Set at least one limit before turning the rule on.", "no_limit"
        )
    if not channel_retention.channel_exists(session, payload.channel):
        raise CodedHTTPException(404, "Channel not found", "channel_not_found")
    row = channel_retention.save(
        session, payload.channel, enabled=payload.enabled, rule=rule
    )
    if row.enabled:
        channel_retention.wake_worker()
    return _retention_read(payload.channel, row)


@router.post(
    "/channels/retention/preview",
    response_model=ChannelRetentionPreview,
    dependencies=[Depends(require_permission("delete_videos"))],
)
def preview_channel_retention(
    payload: ChannelRetentionPreviewRequest, session: Session = Depends(get_session)
):
    """What a rule would move to the trash right now. Nothing changes."""
    result = channel_retention.plan(
        session,
        payload.channel,
        channel_retention.Rule(
            payload.keep_latest, payload.max_age_days, payload.remove_watched_after_days
        ),
    )
    return ChannelRetentionPreview(
        would_remove=[
            RetentionPreviewItem(
                id=r.video_id, title=r.title, size_bytes=r.size_bytes, reason=r.reason
            )
            for r in result.removals[:PREVIEW_LIST_LIMIT]
        ],
        count=len(result.removals),
        total_bytes=sum(r.size_bytes for r in result.removals),
        kept_by_exception=result.kept_by_exception,
    )


def _published_fields(
    raw: dict[str, Any],
    cached: dict[str, Any] | None,
    library_iso: str | None,
) -> tuple[str | None, str | None]:
    """Return (sort ISO, display label). Library dates are real calendar days."""
    label = raw.get("published_label")
    if not label and cached and not raw.get("published_at"):
        label = cached.get("published_label")
    label = (label.strip() or None) if isinstance(label, str) else None
    iso = feed_meta_cache.parse_upload_date(raw.get("published_at"))
    if iso is None and cached:
        iso = feed_meta_cache.parse_upload_date(cached.get("published_at"))
    if iso is None and label:
        iso = feed_meta_cache.parse_upload_date(label)
    if library_iso:
        return library_iso, None
    return iso, label


def _feed_entries_from_raw(
    session: Session,
    raw_entries: list[dict[str, Any]],
    *,
    channel_name: str | None,
    channel_url: str | None = None,
    global_search: bool = False,
) -> list[ChannelFeedEntry]:
    lib_map = library.youtube_library_map(
        session, channel=None if global_search else channel_name
    )
    yt_ids = [str(e["id"]) for e in raw_entries if e.get("id")]
    meta_cache = feed_meta_cache.get_many(yt_ids)
    entries: list[ChannelFeedEntry] = []
    to_cache: list[dict[str, Any]] = []
    catalog_updates: list[dict[str, Any]] = []
    for raw in raw_entries:
        if is_members_only_entry(raw) and not cookie_configured():
            continue
        yt_id = raw.get("id")
        lib = lib_map.get(yt_id) if yt_id else None
        video_id = lib[0] if lib else None
        library_height = lib[1] if lib else None
        in_library = video_id is not None
        if global_search and in_library:
            continue
        cached = meta_cache.get(str(yt_id)) if yt_id else None
        view_count = raw.get("view_count")
        if view_count is None and cached:
            view_count = cached.get("view_count")
        if view_count is None and lib:
            view_count = lib[2]
        like_count = cached.get("like_count") if cached else None
        dislike_count = cached.get("dislike_count") if cached else None
        published_at, published_label = _published_fields(
            raw, cached, lib[3] if lib else None
        )
        duration = raw.get("duration")
        if duration is None and cached:
            duration = cached.get("duration")
        thumbnail_url = raw.get("thumbnail_url") or (
            cached.get("thumbnail_url") if cached else None
        )
        if yt_id and (
            raw.get("published_at")
            or raw.get("published_label")
            or raw.get("view_count") is not None
            or raw.get("duration") is not None
            or raw.get("thumbnail_url")
        ):
            to_cache.append(
                {
                    "id": str(yt_id),
                    "view_count": raw.get("view_count"),
                    "published_at": published_at or raw.get("published_at"),
                    "published_label": published_label,
                    "duration": raw.get("duration"),
                    "thumbnail_url": raw.get("thumbnail_url"),
                    "title": raw.get("title"),
                }
            )
        if yt_id and (published_at or view_count is not None):
            catalog_updates.append(
                {
                    "id": str(yt_id),
                    "published_at": None if published_label else published_at,
                    "published_label": published_label,
                    "view_count": view_count,
                    "duration": duration,
                    "thumbnail_url": thumbnail_url,
                }
            )
        entries.append(
            ChannelFeedEntry(
                id=yt_id,
                url=raw["url"],
                title=raw.get("title"),
                duration=duration,
                thumbnail_url=thumbnail_url,
                view_count=view_count,
                like_count=int(like_count) if like_count is not None else None,
                dislike_count=(
                    int(dislike_count) if dislike_count is not None else None
                ),
                published_at=published_at,
                published_label=published_label,
                channel=raw.get("channel") or channel_name,
                channel_url=raw.get("channel_url") or channel_url,
                in_library=in_library,
                video_id=video_id,
                library_height_px=library_height,
                match_reason=raw.get("match_reason"),
            )
        )
    if to_cache:
        feed_meta_cache.upsert_many(to_cache)
    if channel_url and catalog_updates:
        try:
            channel_catalog.update_catalog_video_fields(channel_url, catalog_updates)
        except Exception:
            logger.warning(
                "could not store feed metadata in the catalog for %s",
                channel_url,
                exc_info=True,
            )
    return entries


@router.patch(
    "/channels/catalog/youtube-search",
    response_model=ChannelCatalogYoutubeSearchPref,
    dependencies=[Depends(require_permission("edit_metadata"))],
)
def channel_youtube_search_pref(
    payload: ChannelCatalogYoutubeSearchUpdate,
    session: Session = Depends(get_session),
):
    """Set per-channel Direct YouTube search override (null = inherit)."""
    channel_url = _checked_url(payload.url)
    channel_name = (payload.channel or "").strip() or None
    if not channel_url and channel_name:
        channel_url = library.resolve_channel_url(session, channel_name)
    if not channel_url:
        raise HTTPException(
            status_code=400,
            detail="No YouTube channel URL known for this channel",
        )
    result = channel_catalog.set_direct_youtube_search(
        channel_url,
        payload.direct_youtube_search,
        channel_name=channel_name,
    )
    if result is None:
        raise HTTPException(
            status_code=400,
            detail="Direct YouTube search is only available for YouTube channels",
        )
    return ChannelCatalogYoutubeSearchPref(**result)


@router.get(
    "/channels/youtube-search",
    response_model=ChannelFeedPage,
    dependencies=[Depends(ytdlp_slot)],
)
def channel_youtube_search(
    q: str = Query(..., min_length=2),
    channel: str | None = None,
    url: str | None = None,
    limit: int = Query(20, ge=1, le=40),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    channel_url = _checked_url(url)
    channel_name = (channel or "").strip() or None
    if not channel_url and channel_name:
        channel_url = library.resolve_channel_url(session, channel_name)
    _require_allowed_channel(user, channel_url, channel_name)
    empty = ChannelFeedPage(
        channel=channel_name,
        channel_url=channel_url,
        entries=[],
        has_more=False,
        from_catalog=False,
        direct_youtube_search_effective=False,
    )
    if not channel_url or not channel_catalog.is_youtube_channel_url(channel_url):
        return empty
    pref = channel_catalog.youtube_search_pref(
        session, channel_url, channel_name=channel_name
    )
    effective = bool(pref.get("direct_youtube_search_effective"))
    empty.direct_youtube_search_effective = effective
    if not effective:
        return empty
    raw_entries = search_youtube_channel_videos(channel_url, q, limit=limit)
    entries = _feed_entries_from_raw(
        session,
        raw_entries,
        channel_name=channel_name,
        channel_url=channel_url,
    )
    return ChannelFeedPage(
        channel=channel_name,
        channel_url=channel_url,
        entries=_mark_youtube_watched(session, user.id, entries),
        has_more=False,
        from_catalog=False,
        direct_youtube_search_effective=True,
    )


@router.get(
    "/youtube/search",
    response_model=ChannelFeedPage,
    dependencies=[Depends(restricted_forbidden), Depends(ytdlp_slot)],
)
def youtube_video_search(
    q: str = Query(..., min_length=2),
    limit: int = Query(20, ge=1, le=40),
    offset: int = Query(0, ge=0, le=200),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    """Site-wide YouTube video search for Library home."""
    effective = app_settings_svc.youtube_video_search_system()
    empty = ChannelFeedPage(
        entries=[],
        has_more=False,
        from_catalog=False,
        youtube_video_search_effective=effective,
    )
    if not effective:
        return empty
    data = search_youtube_videos(q, limit=limit, offset=offset)
    raw_entries = data.get("entries") or []
    entries = _feed_entries_from_raw(
        session,
        raw_entries,
        channel_name=None,
        global_search=True,
    )
    return ChannelFeedPage(
        entries=_mark_youtube_watched(session, user.id, entries),
        has_more=bool(data.get("has_more")),
        from_catalog=False,
        youtube_video_search_effective=True,
    )


@router.get("/channels/catalog/search", response_model=ChannelFeedPage)
def channel_catalog_search(
    q: str = Query(..., min_length=1),
    channel: str | None = None,
    url: str | None = None,
    limit: int = Query(60, ge=1, le=200),
    semantic: bool = Query(True),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    # The embedding half spends the AI provider's quota: only accounts with use_ai.
    semantic = semantic and user.can("use_ai")
    channel_url = (url or "").strip() or None
    channel_name = (channel or "").strip() or None
    if not channel_url and channel_name:
        channel_url = library.resolve_channel_url(session, channel_name)

    global_search = not channel_url
    if global_search or channel_url is None:
        raw_entries = channel_catalog.search_all_catalogs(
            session, q, limit=limit, semantic=semantic
        )
        progress: dict[str, Any] = {}
    else:
        raw_entries = channel_catalog.search_catalog(
            session, channel_url, q, limit=limit, semantic=semantic
        )
        progress = channel_catalog.catalog_progress(session, channel_url)

    entries = _feed_entries_from_raw(
        session,
        raw_entries,
        channel_name=channel_name,
        channel_url=channel_url,
        global_search=global_search,
    )
    if user.allowed is not None:
        entries = [
            e
            for e in entries
            if user.allowed.allows(
                e.channel_url or channel_url, e.channel or channel_name
            )
        ]
    return ChannelFeedPage(
        channel=channel_name,
        channel_url=channel_url,
        entries=_mark_youtube_watched(session, user.id, entries),
        has_more=False,
        from_catalog=True,
        indexing=bool(progress.get("indexing")),
        catalog_indexed=int(progress.get("catalog_indexed") or 0),
        catalog_total=progress.get("catalog_total"),
        catalog_complete=bool(progress.get("catalog_complete")),
        catalog_status=progress.get("catalog_status"),
    )


def _mark_youtube_watched(
    session: Session, user_id: int, entries: list[ChannelFeedEntry]
) -> list[ChannelFeedEntry]:
    """Flag the entries the viewer watched on YouTube (their Takeout history)."""
    watched = takeout_history.watched_among(
        session, user_id, (e.id for e in entries if e.id)
    )
    for entry in entries:
        entry.youtube_watched = bool(entry.id) and entry.id in watched
    return entries


def _feed_unavailable() -> CodedHTTPException:
    """The fixed answer for a feed that could not load (the cause can quote a proxy)."""
    return CodedHTTPException(
        400, "Could not load the channel feed", "channel_feed_unavailable"
    )


@router.get(
    "/channels/feed", response_model=ChannelFeedPage, dependencies=[Depends(ytdlp_slot)]
)
def channel_feed(
    channel: str | None = None,
    url: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    live: bool = Query(
        False,
        description="If true, fetch from YouTube and merge into the catalog. "
        "If false, prefer the local catalog for a fast response.",
    ),
    tab: Literal["videos", "streams"] = Query(
        "videos",
        description="The channel tab: uploads, or past and current live streams. "
        "Streams always come from YouTube (the catalog holds uploads only).",
    ),
    session: Session = Depends(get_session),
    user: AuthUser = Depends(current_user),
):
    channel_url = _checked_url(url)
    channel_name = (channel or "").strip() or None
    if not channel_url and channel_name:
        channel_url = library.resolve_channel_url(session, channel_name)
    _require_allowed_channel(user, channel_url, channel_name)
    if not channel_url:
        return ChannelFeedPage(
            channel=channel_name, channel_url=None, entries=[], has_more=False
        )

    if tab == "videos":
        # Kick off / refresh catalog in the background without blocking.
        try:
            channel_catalog.maybe_enqueue_for_feed(
                channel_url, channel_name=channel_name
            )
        except Exception:
            logger.warning(
                "could not queue a catalog refresh for %s",
                channel_url,
                exc_info=True,
            )

    data = None
    from_catalog = False
    indexing = False

    if tab == "streams":
        try:
            data = ytdlp_extract.fetch_channel_feed(
                channel_url, offset=offset, limit=limit, tab="streams"
            )
        except Exception as exc:
            logger.warning(
                "could not load the streams of %s", channel_url, exc_info=True
            )
            raise _feed_unavailable() from exc
    elif live:
        live_error: Exception | None
        # Blocking YouTube fetch — used as a soft refresh after catalog paint.
        try:
            data = channel_catalog.sync_feed_head(
                channel_url, channel_name=channel_name, limit=max(limit, 50)
            )
            # Re-read the requested page from the updated catalog when possible.
            catalog_page = channel_catalog.catalog_feed_page(
                session, channel_url, offset=offset, limit=limit
            )
            if catalog_page is not None:
                data = catalog_page
                from_catalog = True
                indexing = bool(catalog_page.get("indexing"))
            else:
                from_catalog = False
        except Exception as exc:
            logger.debug(
                "live channel feed sync failed for %s", channel_url, exc_info=True
            )
            # Fall back to catalog or live flat extract below.
            data = None
            live_error = exc
        else:
            live_error = None
        if data is None:
            try:
                data = ytdlp_extract.fetch_channel_feed(
                    channel_url, offset=offset, limit=limit
                )
                from_catalog = False
            except Exception as exc:
                err = live_error or exc
                logger.warning(
                    "could not load channel feed %s", channel_url, exc_info=True
                )
                raise _feed_unavailable() from err
    else:
        data = channel_catalog.catalog_feed_page(
            session, channel_url, offset=offset, limit=limit
        )
        from_catalog = bool(data and data.get("from_catalog"))
        indexing = bool(data and data.get("indexing"))

        if data is None:
            try:
                data = ytdlp_extract.fetch_channel_feed(
                    channel_url, offset=offset, limit=limit
                )
            except Exception as exc:
                logger.warning(
                    "could not load channel feed %s", channel_url, exc_info=True
                )
                raise _feed_unavailable() from exc
            from_catalog = False
            indexing = False
        elif offset == 0:
            # Catalog hit — refresh newest uploads in the background.
            try:
                channel_catalog.schedule_feed_head_sync(
                    channel_url, channel_name=channel_name
                )
            except Exception:
                logger.warning(
                    "could not schedule a feed-head sync for %s",
                    channel_url,
                    exc_info=True,
                )

    lib_map = library.youtube_library_map(session, channel=channel_name)
    yt_ids = [str(e["id"]) for e in (data.get("entries") or []) if e.get("id")]
    meta_cache = feed_meta_cache.get_many(yt_ids)
    to_cache: list[dict] = []
    entries: list[ChannelFeedEntry] = []
    for raw in data.get("entries") or []:
        if is_members_only_entry(raw) and not cookie_configured():
            continue
        yt_id = raw.get("id")
        lib = lib_map.get(yt_id) if yt_id else None
        video_id = lib[0] if lib else None
        library_height = lib[1] if lib else None
        library_views = lib[2] if lib else None
        cached = meta_cache.get(str(yt_id)) if yt_id else None
        feed_views = raw.get("view_count")
        view_count = (
            feed_views
            if feed_views is not None
            else (cached.get("view_count") if cached else None)
        )
        if view_count is None:
            view_count = library_views
        like_count = cached.get("like_count") if cached else None
        dislike_count = cached.get("dislike_count") if cached else None
        published_at, published_label = _published_fields(
            raw, cached, lib[3] if lib else None
        )
        duration = raw.get("duration")
        if duration is None and cached:
            duration = cached.get("duration")
        thumbnail_url = raw.get("thumbnail_url") or (
            cached.get("thumbnail_url") if cached else None
        )
        max_height = cached.get("max_height") if cached else None
        if yt_id and (
            feed_views is not None
            or raw.get("published_at")
            or raw.get("published_label")
            or raw.get("duration")
            or raw.get("thumbnail_url")
        ):
            to_cache.append(
                {
                    "id": yt_id,
                    "view_count": feed_views,
                    "published_at": published_at or raw.get("published_at"),
                    "published_label": published_label,
                    "duration": raw.get("duration"),
                    "thumbnail_url": raw.get("thumbnail_url"),
                    "title": raw.get("title"),
                }
            )
        entries.append(
            ChannelFeedEntry(
                id=yt_id,
                url=raw["url"],
                title=raw.get("title") or (cached.get("title") if cached else None),
                duration=duration,
                thumbnail_url=thumbnail_url,
                view_count=view_count,
                like_count=int(like_count) if like_count is not None else None,
                dislike_count=(
                    int(dislike_count) if dislike_count is not None else None
                ),
                published_at=published_at,
                published_label=published_label,
                in_library=video_id is not None,
                video_id=video_id,
                library_height_px=library_height,
                max_height=int(max_height) if max_height else None,
                live_status=raw.get("live_status"),
                concurrent_view_count=raw.get("concurrent_view_count"),
            )
        )
    if to_cache:
        feed_meta_cache.upsert_many(to_cache)
    if channel_url:
        catalog_updates = [
            {
                "id": e.id,
                "published_at": None if e.published_label else e.published_at,
                "published_label": e.published_label,
                "view_count": e.view_count,
                "duration": e.duration,
                "thumbnail_url": e.thumbnail_url,
            }
            for e in entries
            if e.id and (e.published_at or e.view_count is not None)
        ]
        if catalog_updates:
            try:
                channel_catalog.update_catalog_video_fields(
                    channel_url, catalog_updates
                )
            except Exception:
                logger.warning(
                    "could not store feed metadata in the catalog for %s",
                    channel_url,
                    exc_info=True,
                )

    # Background-fill missing views / dates / votes (catalog + live).
    missing_meta = [
        e for e in entries if e.id and (e.view_count is None or not e.published_at)
    ][:8]
    missing_votes = [
        e for e in entries if e.id and (e.like_count is None or e.dislike_count is None)
    ][:8]
    if missing_meta or missing_votes:
        feed_enrich.schedule(
            [(e.id, e.url) for e in missing_meta if e.id],
            [e.id for e in missing_votes if e.id],
            channel_url,
            channel_name or data.get("channel"),
        )

    progress = channel_catalog.catalog_progress(session, channel_url)
    # Prefer live page flags when serving from catalog mid-index.
    if from_catalog:
        indexing = indexing or bool(progress.get("indexing"))
    else:
        indexing = bool(progress.get("indexing"))

    catalog_indexed = data.get("catalog_indexed")
    if catalog_indexed is None:
        catalog_indexed = progress.get("catalog_indexed") or 0
    return ChannelFeedPage(
        channel=channel_name or data.get("channel"),
        channel_url=data.get("channel_url") or channel_url,
        entries=_mark_youtube_watched(session, user.id, entries),
        has_more=bool(data.get("has_more")),
        indexing=indexing,
        from_catalog=from_catalog,
        catalog_indexed=int(catalog_indexed),
        catalog_total=(
            data.get("catalog_total")
            if data.get("catalog_total") is not None
            else progress.get("catalog_total")
        ),
        catalog_complete=bool(
            data.get("catalog_complete")
            if data.get("catalog_complete") is not None
            else progress.get("catalog_complete")
        ),
        catalog_status=(
            data.get("catalog_status")
            if data.get("catalog_status") is not None
            else progress.get("catalog_status")
        ),
    )
