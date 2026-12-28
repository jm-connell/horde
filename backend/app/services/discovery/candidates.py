"""Every video Recommended may show, and the vectors that score it.

Three pools, one key space (the YouTube id; ``video:<id>`` for a library video
without one), and a video in more than one pool is listed once, from the first
of: the library, a channel catalog, the discovered videos.

Library vectors come from ``vector_index`` (whole-video profiles). Catalog and
discovered vectors are stacked into one matrix (``VectorStore``) rebuilt only
when their rows change, so scoring a feed is a matrix product, not a decode.
"""

from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import numpy as np
from sqlalchemy import func
from sqlalchemy import select as sa_select
from sqlalchemy.orm import defer
from sqlmodel import Session, col, select

from ...models import (
    ChannelCatalog,
    ChannelCatalogEmbedding,
    ChannelCatalogSkip,
    ChannelCatalogVideo,
    DiscoveryVideo,
    Video,
    VideoTag,
)
from ...schemas import ChannelFeedEntry
from ..channel_catalog.query import is_hidden_catalog_video
from ..follows import normalize_channel_url
from ..url_clean import youtube_thumbnail_url
from ..ytdlp_common import cookie_configured
from ..ytdlp_extract import is_library_short
from .closeness import capped_mean
from .history import library_key


def parse_published(raw: str | datetime | None) -> datetime | None:
    """A publish date from a datetime, ISO text, or yt-dlp's YYYYMMDD."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    return _parse_published_text(raw)


@lru_cache(maxsize=8192)
def _parse_published_text(raw: str) -> datetime | None:
    # Cached: a feed parses tens of thousands of dates, most of them repeats.
    text = raw.strip()
    if not text:
        return None
    try:
        if len(text) == 8 and text.isdigit():
            return datetime.strptime(text, "%Y%m%d").replace(tzinfo=UTC)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass
class Candidate:
    key: str
    #: library | catalog | discovery
    pool: str
    title: str
    channel: str
    channel_url: str
    yt_id: str | None = None
    video_id: int | None = None
    #: The ``discovery_videos`` id (pool ``discovery``).
    discovery_id: int | None = None
    # How a video that is not downloaded is shown (copied from its row: the
    # ranked feed is cached across requests, where ORM rows would expire).
    url: str = ""
    thumbnail_url: str | None = None
    published_raw: str | None = None
    published_label: str | None = None
    live_status: str | None = None
    #: The channel as the source spelled it (``channel_url`` is normalized).
    source_channel_url: str | None = None
    published: datetime | None = None
    duration: float | None = None
    view_count: int | None = None
    tags: list[str] = field(default_factory=list)


def stream_entry(c: Candidate) -> ChannelFeedEntry:
    """A candidate that is not downloaded, as the card that opens it as a stream."""
    yt_id = c.yt_id or ""
    return ChannelFeedEntry(
        id=yt_id,
        url=c.url,
        title=c.title or None,
        duration=c.duration,
        thumbnail_url=c.thumbnail_url or youtube_thumbnail_url(yt_id),
        view_count=c.view_count,
        published_at=c.published_raw,
        published_label=c.published_label,
        channel=c.channel or None,
        channel_url=c.source_channel_url,
        live_status=c.live_status,
    )


def library_candidates(session: Session) -> list[Candidate]:
    out: list[Candidate] = []
    rows = session.execute(
        sa_select(
            col(Video.id),
            col(Video.youtube_id),
            col(Video.title),
            col(Video.channel),
            col(Video.channel_url),
            col(Video.published_at),
            col(Video.added_at),
            col(Video.duration_sec),
            col(Video.view_count),
            col(Video.source_url),
        ).where(col(Video.needs_review) == False)  # noqa: E712 - SQL column comparison, not a Python truth test
    ).all()
    tags: dict[int, list[str]] = {}
    for vid, tag in session.exec(select(VideoTag.video_id, VideoTag.tag)).all():
        tags.setdefault(vid, []).append(tag.lower())
    for row in rows:
        vid, yt_id, title, channel, channel_url, published, added, dur, views, _ = row
        if vid is None or is_library_short(row):
            continue
        out.append(
            Candidate(
                key=library_key(vid, yt_id),
                pool="library",
                title=title or "",
                channel=(channel or "").strip(),
                channel_url=normalize_channel_url(channel_url or ""),
                yt_id=yt_id,
                video_id=vid,
                published=parse_published(published or added),
                duration=dur,
                view_count=views,
                tags=tags.get(vid, []),
            )
        )
    return out


class CatalogPool:
    """The catalog's candidates, kept between feeds.

    Held on the ``DiscoveryRuntime``. They are the same for every user and
    most of a feed's loading time, so they are read again only when the
    catalog changed (a cheap aggregate query decides). The candidates are
    shared between feeds: never change one.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._built: tuple[tuple[Any, ...], list[Candidate]] | None = None

    @staticmethod
    def _fingerprint(session: Session) -> tuple[Any, ...]:
        videos = session.execute(
            sa_select(
                func.count(col(ChannelCatalogVideo.id)),
                func.max(col(ChannelCatalogVideo.id)),
                func.max(col(ChannelCatalogVideo.indexed_at)),
            )
        ).one()
        skips = session.execute(
            sa_select(
                func.count(col(ChannelCatalogSkip.id)),
                func.max(col(ChannelCatalogSkip.id)),
            )
        ).one()
        catalogs = session.execute(
            sa_select(
                func.count(col(ChannelCatalog.id)),
                func.max(col(ChannelCatalog.updated_at)),
            )
        ).one()
        # Members-only videos are hidden only without cookies.
        return (*videos, *skips, *catalogs, cookie_configured())

    def candidates(self, session: Session) -> list[Candidate]:
        fingerprint = self._fingerprint(session)
        with self._lock:
            built = self._built
            if built is not None and built[0] == fingerprint:
                return built[1]
        out = _load_catalog_candidates(session)
        with self._lock:
            self._built = (fingerprint, out)
        return out


def catalog_candidates(
    session: Session, exclude: set[str], pool: CatalogPool | None = None
) -> list[Candidate]:
    """Visible catalog videos of every indexed channel (not only followed ones),
    without those in ``exclude`` (which gains the ones returned)."""
    rows = pool.candidates(session) if pool else _load_catalog_candidates(session)
    out = [c for c in rows if c.yt_id not in exclude]
    exclude.update(c.yt_id for c in out if c.yt_id)
    return out


def _load_catalog_candidates(session: Session) -> list[Candidate]:
    """Every visible catalog video, once each (the first catalog listing it)."""
    exclude: set[str] = set()
    names = {
        cid: (normalize_channel_url(url), (name or "").strip())
        for cid, url, name in session.exec(
            select(
                ChannelCatalog.id,
                ChannelCatalog.channel_url,
                ChannelCatalog.channel_name,
            )
        ).all()
    }
    # Unplayable videos, and videos a user deleted: neither is worth suggesting.
    skipped = {
        (cid, yt_id)
        for cid, yt_id in session.exec(
            select(ChannelCatalogSkip.catalog_id, ChannelCatalogSkip.yt_id)
        ).all()
    }
    out: list[Candidate] = []
    for row in session.exec(
        select(ChannelCatalogVideo).options(
            defer(col(ChannelCatalogVideo.description))  # type: ignore[arg-type]  # SQLModel attribute vs. the loader option signature
        )
    ).all():
        if row.yt_id in exclude or (row.catalog_id, row.yt_id) in skipped:
            continue
        if row.live_status in ("is_live", "is_upcoming"):
            continue  # The Live row lists these.
        if is_hidden_catalog_video(row, set()):
            continue
        channel_url, channel = names.get(row.catalog_id, ("", ""))
        out.append(
            Candidate(
                key=row.yt_id,
                pool="catalog",
                title=row.title or "",
                channel=channel,
                channel_url=channel_url,
                yt_id=row.yt_id,
                url=row.url,
                thumbnail_url=row.thumbnail_url,
                published_raw=row.published_at,
                live_status=row.live_status,
                source_channel_url=channel_url or None,
                published=parse_published(row.published_at),
                duration=row.duration,
                view_count=row.view_count,
            )
        )
        exclude.add(row.yt_id)
    return out


def discovered_candidates(
    session: Session, exclude: set[str], ids: set[int]
) -> list[Candidate]:
    """The discovered videos with ``ids`` (those hit for this user)."""
    if not ids:
        return []
    out: list[Candidate] = []
    for row in session.exec(
        select(DiscoveryVideo).where(col(DiscoveryVideo.id).in_(list(ids)))
    ).all():
        if row.yt_id in exclude:
            continue
        out.append(
            Candidate(
                key=row.yt_id,
                pool="discovery",
                title=row.title or "",
                channel=(row.channel or "").strip(),
                channel_url=normalize_channel_url(row.channel_url or ""),
                yt_id=row.yt_id,
                discovery_id=row.id,
                url=row.url,
                thumbnail_url=row.thumbnail_url,
                published_raw=row.published_at,
                published_label=row.published_label,
                live_status=row.live_status,
                source_channel_url=row.channel_url,
                published=parse_published(row.published_at),
                duration=row.duration,
                view_count=row.view_count,
            )
        )
        exclude.add(row.yt_id)
    return out


@dataclass
class _Matrix:
    fingerprint: tuple[Any, ...]
    dim: int
    keys: list[str]
    index: dict[str, int]
    rows: np.ndarray
    #: Whose each row is (a number for each listed channel and each found
    #: video's channel), for the mean below.
    owners: np.ndarray
    #: What every row shares (``closeness.reference``); None when too few rows
    #: count for it.
    mean: np.ndarray | None = None


def _unit_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    out: np.ndarray = np.divide(
        matrix, norms, out=np.zeros_like(matrix), where=norms > 0
    )
    return out


class VectorStore:
    """Catalog and discovered vectors by YouTube id, as one matrix of unit rows.

    Held on the ``DiscoveryRuntime``. ``matrix`` rebuilds when the rows behind
    it change and otherwise returns the last build. Every related list asks a
    few times, so it looks at the rows' ids alone, which an index holds: a
    column behind a row's vector is reached by reading the vector, 100 MB of
    them on a large library. Ids do not tell of a vector that was replaced, or
    of a new row that got a removed one's id, so whoever stores vectors says so
    (``changed``). The catalog vector wins when a video is in both.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._built: _Matrix | None = None
        self._stored = 0

    def changed(self) -> None:
        """Vectors were stored and committed: the next ``matrix`` reads them."""
        with self._lock:
            self._stored += 1

    def _fingerprint(self, session: Session) -> tuple[Any, ...]:
        with self._lock:
            stored = self._stored
        catalog = session.execute(
            sa_select(
                func.count(col(ChannelCatalogEmbedding.id)),
                func.max(col(ChannelCatalogEmbedding.id)),
            )
        ).one()
        discovered = session.execute(
            sa_select(
                func.count(col(DiscoveryVideo.id)),
                func.max(col(DiscoveryVideo.id)),
            )
        ).one()
        return (stored, *catalog, *discovered)

    def matrix(self, session: Session) -> _Matrix:
        fingerprint = self._fingerprint(session)
        with self._lock:
            built = self._built
            if built is not None and built.fingerprint == fingerprint:
                return built
        blobs: dict[str, tuple[int, bytes]] = {}
        codes: dict[str, int] = {}
        owner_of: dict[str, int] = {}
        for yt_id, dim, blob, channel_url, channel in session.execute(
            sa_select(
                col(DiscoveryVideo.yt_id),
                col(DiscoveryVideo.embed_dim),
                col(DiscoveryVideo.vector),
                col(DiscoveryVideo.channel_url),
                col(DiscoveryVideo.channel),
            ).where(col(DiscoveryVideo.embed_dim) > 0)
        ).all():
            blobs[yt_id] = (dim, blob)
            owner_of[yt_id] = codes.setdefault(
                f"d:{channel_url or channel or yt_id}", len(codes)
            )
        for yt_id, dim, blob, catalog_id in session.exec(
            select(
                ChannelCatalogVideo.yt_id,
                ChannelCatalogEmbedding.dim,
                ChannelCatalogEmbedding.vector,
                ChannelCatalogVideo.catalog_id,
            ).join(
                ChannelCatalogVideo,
                col(ChannelCatalogEmbedding.catalog_video_id)
                == col(ChannelCatalogVideo.id),
            )
        ).all():
            if dim:
                blobs[yt_id] = (dim, blob)
                owner_of[yt_id] = codes.setdefault(f"c:{catalog_id}", len(codes))
        # Rows from an older embed model cannot be compared: keep the common size.
        dims = Counter(dim for dim, _blob in blobs.values())
        dim = dims.most_common(1)[0][0] if dims else 0
        keys = [k for k, (d, blob) in blobs.items() if d == dim and len(blob) >= 4 * d]
        rows = np.zeros((len(keys), dim), dtype=np.float32)
        for i, key in enumerate(keys):
            rows[i] = np.frombuffer(blobs[key][1], dtype=np.float32, count=dim)
        unit_rows = _unit_rows(rows)
        owners = np.asarray([owner_of[k] for k in keys], dtype=np.int64)
        built = _Matrix(
            fingerprint=fingerprint,
            dim=dim,
            keys=keys,
            index={k: i for i, k in enumerate(keys)},
            rows=unit_rows,
            owners=owners,
            mean=capped_mean(unit_rows, owners),
        )
        with self._lock:
            self._built = built
        return built

    def vectors(self, session: Session, yt_ids: list[str]) -> dict[str, np.ndarray]:
        built = self.matrix(session)
        return {k: built.rows[built.index[k]] for k in yt_ids if k in built.index}
