"""Flat index, description pass, embeds, and feed-head sync."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from itertools import islice
from typing import Any

from sqlmodel import Session, col, func, select

from ...context import current, get_engine
from ...models import (
    ChannelCatalog,
    ChannelCatalogEmbedding,
    ChannelCatalogStatus,
    ChannelCatalogVideo,
    as_utc,
    require_id,
    utcnow,
)
from .. import activity, app_settings
from ..extract_failure import PAUSING_KINDS
from ..feed_meta_cache import parse_upload_date, published_meta_from_entry
from ..ytdlp_common import (
    ERROR_KIND_MEMBERS,
    EXTRACT_PRIORITY_BACKGROUND,
    CatalogSkipError,
    MembersOnlyError,
    QuietYtdlpLogger,
    catalog_skip_message,
    classify_ytdlp_error,
    cookie_configured,
    extract_info_gated,
    is_members_only_entry,
    is_members_only_error,
    is_skippable_catalog_kind,
    youtube_extractor_args,
)
from .documents import catalog_content_hash
from .runtime import (
    _DESC_LIMIT,
    _MAX_DESC_CHARS,
    _PAGE_SIZE,
    DETAILS,
    NEWEST,
    _enabled,
    _max_videos,
    _normalize_channel_url,
    _set_runtime,
    get_catalog_by_url,
    others_first,
    should_stop,
)
from .skips import (
    _reject_members_or_skipped,
    delete_catalog_video_row,
    purge_catalog_video,
    skipped_yt_ids,
)

logger = logging.getLogger(__name__)

#: A channel's newest uploads whose details are read before others get their turn,
#: and the only ones for a channel nobody has opened (``NEWEST``).
_DETAILS_FIRST = 10


def _fetch_flat_page(channel_url: str, offset: int, limit: int) -> dict[str, Any]:
    from ..ytdlp_extract import fetch_channel_feed

    return fetch_channel_feed(channel_url, offset=offset, limit=limit)


class _ListingPages:
    """The pages of one channel listing, for the full index.

    Pages asked for in order are read from one streamed listing. A page asked
    for anywhere else (the index skipped past one that failed) reopens the
    listing and reads up to it.
    """

    def __init__(self, channel_url: str) -> None:
        self._url = channel_url
        self._stack: ExitStack | None = None
        self._listing: dict[str, Any] = {}
        self._pos = 0

    def fetch(self, offset: int, limit: int) -> dict[str, Any]:
        if self._stack is None or self._pos != offset:
            self._open(offset)
        try:
            items = list(islice(self._listing["entries"], limit))
        except Exception:
            self.close()
            raise
        self._pos += len(items)
        return {
            "channel": self._listing.get("channel"),
            "entries": [e for e in items if e is not None],
            "fetched": len(items),
            "has_more": len(items) == limit,
            "playlist_count": self._listing.get("playlist_count"),
        }

    def _open(self, offset: int) -> None:
        from ..ytdlp_extract import open_channel_listing

        self.close()
        stack = ExitStack()
        try:
            self._listing = stack.enter_context(open_channel_listing(self._url))
            deque(islice(self._listing["entries"], offset), maxlen=0)
        except Exception:
            stack.close()
            raise
        self._stack = stack
        self._pos = offset

    def close(self) -> None:
        if self._stack is not None:
            self._stack.close()
            self._stack = None


@contextmanager
def _flat_pages(channel_url: str) -> Iterator[Callable[[int, int], dict[str, Any]]]:
    """``fetch(offset, limit)`` for the full index's flat pass."""
    pages = _ListingPages(channel_url)
    try:
        yield pages.fetch
    finally:
        pages.close()


def _apply_mapped_fields(row: ChannelCatalogVideo, raw: dict[str, Any]) -> None:
    row.url = str(raw.get("url") or row.url)
    row.title = raw.get("title") or row.title
    if raw.get("duration") is not None:
        row.duration = raw.get("duration")
    if raw.get("view_count") is not None:
        row.view_count = raw.get("view_count")
    published = parse_upload_date(raw.get("published_at"))
    if raw.get("published_label"):
        published = None
    if published:
        row.published_at = published
    if raw.get("thumbnail_url"):
        row.thumbnail_url = raw.get("thumbnail_url")
    live_status = raw.get("live_status")
    if live_status:
        row.live_status = str(live_status)


def _upsert_flat_entries(
    session: Session,
    catalog: ChannelCatalog,
    entries: list[dict[str, Any]],
    start_position: int,
    *,
    allow_gated: bool = False,
) -> tuple[int, list[str]]:
    """Upsert flat entries starting at start_position. Returns (next position, new yt ids)."""
    pos = start_position
    inserted: list[str] = []
    skipped = skipped_yt_ids(session, require_id(catalog))
    for raw in entries:
        rejected = _reject_members_or_skipped(
            session, catalog, raw, skipped=skipped, allow_gated=allow_gated
        )
        if rejected is not None:
            skipped.add(rejected)
            continue
        yt_id = raw.get("id")
        entry_url = raw.get("url")
        if not yt_id or not entry_url:
            continue
        existing = session.exec(
            select(ChannelCatalogVideo).where(
                ChannelCatalogVideo.catalog_id == catalog.id,
                ChannelCatalogVideo.yt_id == str(yt_id),
            )
        ).first()
        if existing is None:
            existing = ChannelCatalogVideo(
                catalog_id=require_id(catalog),
                yt_id=str(yt_id),
                url=str(entry_url),
            )
            inserted.append(str(yt_id))
        _apply_mapped_fields(existing, raw)
        existing.position = pos
        existing.indexed_at = utcnow()
        session.add(existing)
        pos += 1
    session.commit()
    return pos, inserted


def _trim_beyond_cap(
    session: Session, catalog: ChannelCatalog, *, read_since: datetime | None = None
) -> None:
    """``read_since``: when a listing began. What it did not come across goes first,
    as those rows still have the places that newer uploads have now."""
    rows = session.exec(
        select(ChannelCatalogVideo)
        .where(ChannelCatalogVideo.catalog_id == catalog.id)
        .order_by(col(ChannelCatalogVideo.position).asc())
    ).all()
    if read_since is not None:
        rows = sorted(rows, key=lambda row: as_utc(row.indexed_at) < read_since)
    keep_ids = {r.id for r in rows[: catalog.max_videos] if r.id is not None}
    for row in rows:
        if row.id is not None and row.id not in keep_ids:
            delete_catalog_video_row(session, row)
    session.commit()


def sync_feed_head(
    channel_url: str,
    *,
    channel_name: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Fetch the newest uploads from YouTube and merge into the local catalog.

    Used to keep the feed snappy (serve catalog first) while catching new uploads
    and refreshing metadata in the background.
    """
    # Imported here: channel_autodownload imports this module.
    from ..channel_autodownload import is_active_live_status

    url = _normalize_channel_url(channel_url)
    data = _fetch_flat_page(url, offset=0, limit=limit)
    entries = [e for e in (data.get("entries") or []) if e.get("id") and e.get("url")]
    pc = data.get("playlist_count")
    live_name = data.get("channel") or channel_name

    with Session(get_engine()) as session:
        catalog = get_catalog_by_url(session, url, channel_name=live_name)
        if catalog is None:
            if not _enabled():
                return data
            catalog = ChannelCatalog(
                channel_url=url,
                channel_name=live_name,
                status=ChannelCatalogStatus.ready,
                max_videos=_max_videos(),
                updated_at=utcnow(),
            )
            session.add(catalog)
            session.commit()
            session.refresh(catalog)
        else:
            if live_name and not catalog.channel_name:
                catalog.channel_name = live_name
            if isinstance(pc, int) and pc > 0:
                catalog.channel_total = pc

        existing = session.exec(
            select(ChannelCatalogVideo)
            .where(ChannelCatalogVideo.catalog_id == catalog.id)
            .order_by(col(ChannelCatalogVideo.position).asc())
        ).all()
        by_yt: dict[str, ChannelCatalogVideo] = {v.yt_id: v for v in existing}
        gap = catalog.phase == NEWEST and catalog.indexed_count < len(existing)
        skipped = skipped_yt_ids(session, require_id(catalog))

        live_ids: list[str] = []
        inserted: list[str] = []
        live_finished: list[str] = []
        pos = 0
        for raw in entries:
            rejected = _reject_members_or_skipped(
                session, catalog, raw, skipped=skipped
            )
            if rejected is not None:
                skipped.add(rejected)
                by_yt.pop(rejected, None)
                continue
            yt_id = str(raw["id"])
            live_ids.append(yt_id)
            row = by_yt.get(yt_id)
            old_live = row.live_status if row is not None else None
            published = parse_upload_date(raw.get("published_at"))
            if raw.get("published_label"):
                published = None
            if row is None:
                row = ChannelCatalogVideo(
                    catalog_id=require_id(catalog),
                    yt_id=yt_id,
                    url=str(raw["url"]),
                )
                by_yt[yt_id] = row
                inserted.append(yt_id)
            row.url = str(raw["url"])
            row.title = raw.get("title") or row.title
            if raw.get("duration") is not None:
                row.duration = raw.get("duration")
            if raw.get("view_count") is not None:
                row.view_count = raw.get("view_count")
            if published:
                row.published_at = published
            if raw.get("thumbnail_url"):
                row.thumbnail_url = raw.get("thumbnail_url")
            if raw.get("live_status"):
                row.live_status = str(raw["live_status"])
            row.position = pos
            row.indexed_at = utcnow()
            session.add(row)
            pos += 1
            if is_active_live_status(old_live) and not is_active_live_status(
                row.live_status
            ):
                live_finished.append(yt_id)

        live_set = set(live_ids)
        next_pos = len(live_ids)
        if catalog.phase == NEWEST and existing and len(inserted) == next_pos > 0:
            # Nothing but new videos: there may be more before the ones listed.
            gap = True
        for row in list(existing):
            if row.yt_id in skipped:
                continue
            if row.yt_id in live_set:
                continue
            # Row may have been purged during reject.
            if session.get(ChannelCatalogVideo, row.id) is None:
                continue
            row.position = next_pos
            next_pos += 1
            session.add(row)

        session.commit()
        _trim_beyond_cap(session, catalog)
        count = session.exec(
            select(func.count(col(ChannelCatalogVideo.id))).where(
                ChannelCatalogVideo.catalog_id == catalog.id
            )
        ).one()
        # Fewer than there are says how far the list was read: ``index_catalog``
        # reads it in full then, instead of its newest page.
        catalog.indexed_count = len(live_ids) if gap else int(count or 0)
        if isinstance(pc, int) and pc > 0:
            catalog.channel_total = pc
        catalog.updated_at = utcnow()
        # Keep ready if we already were; don't clobber an in-progress full index.
        if catalog.status == ChannelCatalogStatus.idle:
            catalog.status = ChannelCatalogStatus.ready
        session.add(catalog)
        session.commit()

    try:
        from ..channel_autodownload import after_catalog_update

        after_catalog_update(
            url,
            new_yt_ids=inserted,
            live_finished_ids=live_finished,
            source="head",
        )
    except Exception:
        logger.debug("autodownload after head sync failed for %s", url, exc_info=True)

    return data


def _caught_up(catalog_id: int, channel_url: str) -> bool:
    """Read a list's newest page. False when all of it is new, so there may be more."""
    with Session(get_engine()) as session:
        known = set(
            session.exec(
                select(ChannelCatalogVideo.yt_id).where(
                    ChannelCatalogVideo.catalog_id == catalog_id
                )
            ).all()
        )
    page = sync_feed_head(channel_url, limit=_PAGE_SIZE)
    return any(entry.get("id") in known for entry in page.get("entries") or [])


_head_sync_lock = threading.Lock()
_head_sync_inflight: set[str] = set()


def schedule_feed_head_sync(
    channel_url: str, *, channel_name: str | None = None
) -> None:
    """Non-blocking newest-page sync; coalesces duplicate requests per channel."""
    url = _normalize_channel_url(channel_url)
    with _head_sync_lock:
        if url in _head_sync_inflight:
            return
        _head_sync_inflight.add(url)

    def _run() -> None:
        try:
            sync_feed_head(url, channel_name=channel_name, limit=50)
        except Exception:
            logger.debug("feed head sync failed for %s", url, exc_info=True)
        finally:
            with _head_sync_lock:
                _head_sync_inflight.discard(url)

    threading.Thread(target=_run, daemon=True, name="catalog-feed-head").start()


class _PushedBackError(Exception):
    """YouTube refused (bot check, rate limit): asking on only makes it worse."""


def _fetch_description(
    url: str,
    *,
    title: str | None = None,
    channel: str | None = None,
) -> tuple[str | None, str | None]:
    """Full extract for description; also returns published_at when yt-dlp has it.

    The description is "" for a video that has none and None when the extract
    failed, so the next pass retries only the failures. Raises
    ``_PushedBackError`` when YouTube refuses to answer at all.
    """
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "logger": QuietYtdlpLogger(),
        "extractor_args": youtube_extractor_args(),
    }
    try:
        info = extract_info_gated(
            url,
            opts,
            cache_key=f"catalog-desc:{url}",
            title=title,
            channel=channel,
            priority=EXTRACT_PRIORITY_BACKGROUND,
        )
    except Exception as exc:
        kind, _message = classify_ytdlp_error(
            exc, url=url, title=title, channel=channel
        )
        if kind in PAUSING_KINDS:
            raise _PushedBackError from exc
        if is_skippable_catalog_kind(kind) or is_members_only_error(exc):
            skip_kind = kind if is_skippable_catalog_kind(kind) else ERROR_KIND_MEMBERS
            raise CatalogSkipError(
                skip_kind,
                catalog_skip_message(skip_kind, url=url, title=title, channel=channel),
            ) from exc
        return None, None
    desc = info.get("description")
    if not isinstance(desc, str):
        desc_out = None
    else:
        desc_out = desc.strip() and desc[:_MAX_DESC_CHARS]
    meta = published_meta_from_entry(info)
    published = meta.iso if meta.precision == "day" else None
    return desc_out, published


def _run_description_pass(session: Session, catalog: ChannelCatalog) -> bool:
    """Fetch the missing descriptions of the newest uploads, one request each.

    YouTube refusing one ends the pass: the rest wait until ``catalog_pause`` is
    over, as does a pass that would start during it. After the first
    ``_DETAILS_FIRST`` a channel whose turn is before this one's ends it too: it
    is queued to go on later, and the answer is True.
    """
    pause = current().catalog_pause
    catalog_id = require_id(catalog)
    if pause.seconds_paused() > 0:
        pause.wait_for_end(catalog_id)
        return False
    newest = catalog.phase == NEWEST
    if not newest:
        catalog.phase = DETAILS
    catalog.updated_at = utcnow()
    session.add(catalog)
    session.commit()
    _set_runtime(current_phase=DETAILS)

    rows = session.exec(
        select(ChannelCatalogVideo)
        .where(ChannelCatalogVideo.catalog_id == catalog.id)
        .where(
            ChannelCatalogVideo.position < (_DETAILS_FIRST if newest else _DESC_LIMIT)
        )
        .order_by(col(ChannelCatalogVideo.position).asc())
    ).all()
    total = len(rows)
    _set_runtime(done=0, total=total)
    for i, row in enumerate(rows):
        if should_stop():
            return False
        if is_members_only_entry({"title": row.title}) and not cookie_configured():
            purge_catalog_video(session, row)
            _set_runtime(done=i + 1)
            continue
        if row.description is not None or pause.was_refused(row.yt_id):
            _set_runtime(done=i + 1)
            continue
        if i >= _DETAILS_FIRST and others_first(session, catalog):
            catalog.status = ChannelCatalogStatus.queued
            catalog.updated_at = utcnow()
            session.add(catalog)
            session.commit()
            return True
        try:
            desc, published = _fetch_description(
                row.url, title=row.title, channel=catalog.channel_name
            )
        except _PushedBackError:
            pause.push_back()
            pause.refuse(row.yt_id)
            pause.wait_for_end(catalog_id)
            return False
        except (CatalogSkipError, MembersOnlyError) as skip:
            skip_kind = getattr(skip, "kind", ERROR_KIND_MEMBERS)
            reason = "members_only" if skip_kind == ERROR_KIND_MEMBERS else skip_kind
            purge_catalog_video(session, row, reason=reason)
            if not catalog.last_error:
                catalog.last_error = str(skip)[:500]
                session.add(catalog)
                session.commit()
            _set_runtime(done=i + 1)
            continue
        except Exception:
            logger.debug(
                "catalog description fetch failed for %s", row.url, exc_info=True
            )
            _set_runtime(done=i + 1)
            continue
        if desc is not None:
            pause.succeeded()
        changed = False
        if desc is not None:
            row.description = desc
            changed = True
        if published and not row.published_at:
            row.published_at = published
            changed = True
        if changed:
            row.indexed_at = utcnow()
            session.add(row)
            session.commit()
        _set_runtime(done=i + 1)
    return False


def _enqueue_catalog_embeds(catalog_id: int) -> None:
    try:
        from ...models import AiJobKind
        from ..ai import worker as ai_worker
        from ..ai.provider import embeddings_configured

        # Not without a model: the AI timer calls this for every list once one is set.
        if app_settings.ai_settings().get("paused") or not embeddings_configured():
            return
        with Session(get_engine()) as session:
            rows = session.exec(
                select(ChannelCatalogVideo)
                .where(ChannelCatalogVideo.catalog_id == catalog_id)
                .where(ChannelCatalogVideo.position < _DESC_LIMIT)
                .order_by(col(ChannelCatalogVideo.position).asc())
            ).all()
            # A refresh re-reads every video; only queue the ones whose text
            # changed since they were embedded (the job would skip the rest).
            embedded = dict(
                session.exec(
                    select(
                        ChannelCatalogEmbedding.catalog_video_id,
                        ChannelCatalogEmbedding.content_hash,
                    ).where(
                        col(ChannelCatalogEmbedding.catalog_video_id).in_(
                            [row.id for row in rows]
                        )
                    )
                ).all()
            )
            for row in rows:
                if row.id is None:
                    continue
                if not (row.title or row.description):
                    continue
                if embedded.get(row.id) == catalog_content_hash(row):
                    continue
                ai_worker.enqueue_job(
                    AiJobKind.embed_catalog_video,
                    catalog_video_id=row.id,
                    force=False,
                )
    except Exception:
        logger.debug("catalog embed enqueue skipped", exc_info=True)


def enqueue_missing_embeds() -> None:
    """Queue embeds for every channel's list, as after reading it."""
    with Session(get_engine()) as session:
        ids = session.exec(select(col(ChannelCatalog.id))).all()
    for catalog_id in ids:
        if catalog_id is not None:
            _enqueue_catalog_embeds(catalog_id)


def _note_catalog_warning(catalog_id: int, message: str) -> None:
    text = (message or "").strip()[:500]
    if not text:
        return
    with Session(get_engine()) as session:
        catalog = session.get(ChannelCatalog, catalog_id)
        if catalog is None or catalog.last_error:
            return
        catalog.last_error = text
        catalog.updated_at = utcnow()
        session.add(catalog)
        session.commit()


def index_catalog(catalog_id: int) -> None:
    from ..channel_autodownload import after_catalog_update

    with Session(get_engine()) as session:
        catalog = session.get(ChannelCatalog, catalog_id)
        if catalog is None:
            return
        # Listed before, and another channel had its turn since.
        listed = catalog.phase == DETAILS and catalog.indexed_count > 0
        newest = catalog.phase == NEWEST
        whole = (
            catalog.channel_total is not None
            and catalog.indexed_count >= catalog.channel_total
        )
        # The daily look at a list as long as it gets: its first page will do.
        refresh = (
            newest
            and catalog.indexed_count > 0
            and (whole or catalog.indexed_count >= _max_videos())
        )
        catalog.status = ChannelCatalogStatus.indexing
        started_at = catalog.started_at = utcnow()
        catalog.finished_at = None
        catalog.last_error = None
        if not newest:
            catalog.phase = DETAILS if listed else "flat"
        catalog.max_videos = _max_videos()
        catalog.updated_at = utcnow()
        session.add(catalog)
        session.commit()
        session.refresh(catalog)

        channel_url = catalog.channel_url
        channel_name = catalog.channel_name
        max_videos = catalog.max_videos
        channel_total = catalog.channel_total if listed else None
        # As the listing found it; the details may take some videos away since.
        reached_end = listed and whole

    _set_runtime(
        running=True,
        current_channel=channel_name,
        current_channel_url=channel_url,
        current_phase="flat",
        done=0,
        total=max_videos,
        catalog_id=catalog_id,
    )

    act = activity.start(
        "catalog",
        "Listing channel videos",
        reason="Channel video list queued",
        engine="yt-dlp",
        detail=channel_name or channel_url,
        total=max_videos,
        done=0,
    )

    try:
        offset = 0
        position = 0
        listing_skips = 0
        if refresh and _caught_up(catalog_id, channel_url):
            listed, reached_end = True, whole
        with _flat_pages(channel_url) as fetch_page:
            while not listed and position < max_videos and not should_stop():
                limit = min(_PAGE_SIZE, max_videos - position)
                try:
                    data = fetch_page(offset, limit)
                except Exception as exc:
                    kind, _message = classify_ytdlp_error(
                        exc, url=channel_url, channel=channel_name
                    )
                    if not is_skippable_catalog_kind(kind):
                        raise
                    listing_skips += 1
                    _note_catalog_warning(
                        catalog_id,
                        catalog_skip_message(
                            kind, url=channel_url, channel=channel_name
                        ),
                    )
                    if listing_skips >= 3:
                        # Gave up, not the end: the size stays unknown.
                        break
                    offset += limit
                    time.sleep(0.35)
                    continue
                listing_skips = 0
                entries = data.get("entries") or []
                raw_fetched = data.get("fetched")
                fetched = int(raw_fetched) if raw_fetched is not None else len(entries)
                if data.get("channel") and not channel_name:
                    channel_name = data.get("channel")
                pc = data.get("playlist_count")
                if isinstance(pc, int) and pc > 0:
                    channel_total = pc
                with Session(get_engine()) as session:
                    catalog = session.get(ChannelCatalog, catalog_id)
                    if catalog is None:
                        act.discard()
                        return
                    if channel_name and catalog.channel_name != channel_name:
                        catalog.channel_name = channel_name
                    if channel_total is not None:
                        catalog.channel_total = channel_total
                    position, new_ids = _upsert_flat_entries(
                        session,
                        catalog,
                        entries,
                        position,
                        allow_gated=cookie_configured(),
                    )
                    catalog.indexed_count = position
                    catalog.updated_at = utcnow()
                    session.add(catalog)
                    session.commit()
                try:
                    after_catalog_update(
                        channel_url, new_yt_ids=new_ids, source="index"
                    )
                except Exception:
                    logger.debug(
                        "autodownload after index page failed for %s",
                        channel_url,
                        exc_info=True,
                    )
                _set_runtime(
                    done=position,
                    total=channel_total or max_videos,
                    current_channel=channel_name,
                )
                act.update(
                    done=position,
                    total=channel_total or max_videos,
                    detail=f"{channel_name or channel_url} · listing videos",
                    label="Listing channel videos",
                )
                if fetched <= 0 or not data.get("has_more"):
                    reached_end = True
                    break
                offset += fetched
                # Brief yield so downloads/previews can use the extract gate.
                time.sleep(0.35)

        # A subscription's list that broke off counts what was read, so that the next
        # refresh reads it in full (see ``sync_feed_head``).
        broke_off = newest and not (listed or reached_end or position >= max_videos)

        with Session(get_engine()) as session:
            catalog = session.get(ChannelCatalog, catalog_id)
            if catalog is None:
                act.discard()
                return
            _trim_beyond_cap(
                session, catalog, read_since=None if listed else as_utc(started_at)
            )
            count = session.exec(
                select(func.count(col(ChannelCatalogVideo.id))).where(
                    ChannelCatalogVideo.catalog_id == catalog_id
                )
            ).one()
            catalog.indexed_count = position if broke_off else int(count or 0)
            # yt-dlp reports no count for a paged listing, so the end of this
            # listing is the only size we know. A total kept from an earlier,
            # shorter listing would make a capped index look complete.
            if channel_total is not None:
                catalog.channel_total = channel_total
            elif reached_end:
                catalog.channel_total = catalog.indexed_count
            else:
                catalog.channel_total = None
            # Don't mark complete until descriptions finish — flat pass alone
            # would make the UI look done while enrichment is still running.
            catalog.complete = False
            catalog.updated_at = utcnow()
            session.add(catalog)
            session.commit()
            _set_runtime(current_phase=DETAILS)
            act.update(
                detail=f"{channel_name or channel_url} · fetching descriptions",
                label="Adding details to the channel video list",
            )
            if _run_description_pass(session, catalog):
                act.finish(detail=channel_name or channel_url)
                return
            catalog = session.get(ChannelCatalog, catalog_id)
            if catalog is None:
                act.discard()
                return
            count = session.exec(
                select(func.count(col(ChannelCatalogVideo.id))).where(
                    ChannelCatalogVideo.catalog_id == catalog_id
                )
            ).one()
            catalog.indexed_count = position if broke_off else int(count or 0)
            catalog.complete = bool(
                reached_end
                or (
                    catalog.channel_total is not None
                    and catalog.indexed_count >= catalog.channel_total
                )
            )
            if catalog.complete and catalog.channel_total is None:
                catalog.channel_total = catalog.indexed_count
            catalog.status = ChannelCatalogStatus.ready
            if not newest:
                catalog.phase = "embed"
            catalog.finished_at = utcnow()
            catalog.updated_at = utcnow()
            session.add(catalog)
            session.commit()

        _set_runtime(current_phase="embed")
        act.update(
            detail=f"{channel_name or channel_url} · queueing embeddings",
            label="Queueing video list embeddings",
            engine="ai",
        )
        _enqueue_catalog_embeds(catalog_id)

        with Session(get_engine()) as session:
            catalog = session.get(ChannelCatalog, catalog_id)
            if catalog is not None and newest and catalog.phase == DETAILS:
                # Somebody opened the channel meanwhile: on with the older ones.
                catalog.status = ChannelCatalogStatus.queued
                session.add(catalog)
                session.commit()
            elif catalog is not None:
                catalog.phase = NEWEST if newest else None
                catalog.status = ChannelCatalogStatus.ready
                catalog.updated_at = utcnow()
                session.add(catalog)
                session.commit()
        act.finish(detail=channel_name or channel_url)
    except Exception as exc:
        kind, message = classify_ytdlp_error(exc, url=channel_url, channel=channel_name)
        if kind in PAUSING_KINDS:
            pause = current().catalog_pause
            pause.push_back()
            pause.wait_for_end(catalog_id)
        logger.warning("Catalog index failed for %s", channel_url, exc_info=True)
        with Session(get_engine()) as session:
            catalog = session.get(ChannelCatalog, catalog_id)
            if catalog is not None:
                catalog.status = ChannelCatalogStatus.error
                catalog.last_error = message[:500]
                catalog.phase = NEWEST if newest else None
                catalog.finished_at = utcnow()
                catalog.updated_at = utcnow()
                session.add(catalog)
                session.commit()
        act.finish(status="failed", error=message[:500])
    finally:
        if not act._closed:
            act.discard()
        _set_runtime(
            running=False,
            current_channel=None,
            current_channel_url=None,
            current_phase=None,
            done=0,
            total=0,
            catalog_id=None,
        )
