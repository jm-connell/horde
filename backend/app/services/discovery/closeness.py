"""How close two videos are, without what every video has in common.

An embed model puts all its text in one corner of the space. Two unrelated
videos have a cosine of 0.6 on one model and 0.7 on another, the same topic
adds less than 0.1 to that, and the centres of two unrelated interests (means
of many vectors, where the differences cancel) sit at 0.85 of each other. A
raw cosine is therefore mostly the direction all videos share, and no cut-off
on it means the same thing on two models, or separates one topic from another
on any.

Taking the mean of a broad set of videos (the *reference*) off every vector
first removes that direction. What is left reads the same on the models tried
(nomic-embed-text, bge-small, all-MiniLM, mxbai-embed-large): unrelated videos
and unrelated centres are around 0 (below 0.2 for 95 in 100 and at most 0.37
for 99 in 100), two halves of one interest's watches have centres at 0.7 of
each other, and a video on a group's topic is 0.35 or more from its centre.
Grouping watches (``interests``), telling whether a group is a stored category
(``category_store``) and what a category shows (``category_feed``) all measure
this way, so their cut-offs are plain numbers on one scale.

A centre is the mean of its videos' vectors, kept at its own length (less
than 1): brought to unit length first, part of the shared direction would stay
in it after the reference is taken off, more of it the looser the group.

Those cut-offs mean nothing on plain cosines. Without a reference (Horde
holds too few vectors to make one) nothing is grouped by vector and there are
no categories.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from sqlalchemy import func
from sqlmodel import Session, col, select

from ...models import Video, VideoEmbedding
from ..ai import vector_index

if TYPE_CHECKING:
    from .runtime import DiscoveryRuntime

#: Rows that must count (after the limit per channel) for a reference in which
#: each channel counts alike.
MIN_REFERENCE = 50
#: Rows of one channel that count: a listed channel's whole video list would
#: otherwise make the reference that channel.
REFERENCE_PER_CHANNEL = 20
#: ... and with the library's added, this many are enough. A reference made
#: of a channel or two still tells their videos apart (measured: an interest
#: keeps its group against a reference made of that interest alone); fewer
#: vectors say too little.
MIN_VECTORS = 20
#: When the found and listed videos are too few: the newest library videos
#: looked at, and how many of them (after the limit per channel) are read.
LIBRARY_SAMPLE = 2000
LIBRARY_ROWS = 500


def unit(vectors: np.ndarray) -> np.ndarray:
    """``vectors`` (one, or rows) at unit length; a zero vector stays zero."""
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    out: np.ndarray = np.divide(
        vectors, norms, out=np.zeros_like(vectors), where=norms > 0
    )
    return out


def _capped(owners: np.ndarray, cap: int) -> np.ndarray:
    """Indexes of the rows that count: each owner's first ``cap``."""
    order = np.argsort(owners, kind="stable")
    sorted_owners = owners[order]
    first = np.ones(len(order), dtype=bool)
    first[1:] = sorted_owners[1:] != sorted_owners[:-1]
    positions = np.arange(len(order))
    rank = positions - np.maximum.accumulate(np.where(first, positions, 0))
    kept: np.ndarray = np.sort(order[rank < cap])
    return kept


def capped_mean(
    rows: np.ndarray,
    owners: np.ndarray,
    cap: int = REFERENCE_PER_CHANNEL,
    *,
    least: int = MIN_REFERENCE,
) -> np.ndarray | None:
    """The mean of ``rows``, each owner (a channel, as a number) counting at
    most ``cap`` of its rows; None when fewer than ``least`` rows count.

    A row that is not all finite numbers is left out: one in the mean would
    make every closeness NaN, for every user.
    """
    if not len(rows):
        return None
    finite = np.flatnonzero(np.isfinite(rows).all(axis=1))
    kept = finite[_capped(owners[finite], cap)]
    if len(kept) < least:
        return None
    mean: np.ndarray = rows[kept].mean(axis=0)
    return mean


def _library_rows(session: Session, dim: int) -> tuple[list[np.ndarray], list[int]]:
    """Profile vectors of the newest library videos, ``REFERENCE_PER_CHANNEL``
    a channel, with a (negative) number for each one's channel."""
    sample = [
        (vid, (channel or "").strip().lower())
        for vid, channel in session.exec(
            select(Video.id, Video.channel)
            .order_by(col(Video.id).desc())
            .limit(LIBRARY_SAMPLE)
        ).all()
        if vid is not None
    ]
    if not sample:
        return [], []
    codes: dict[str, int] = {}
    owners = np.asarray(
        [-1 - codes.setdefault(channel, len(codes)) for _vid, channel in sample],
        dtype=np.int64,
    )
    read = [
        (sample[int(i)][0], int(owners[int(i)]))
        for i in _capped(owners, REFERENCE_PER_CHANNEL)[:LIBRARY_ROWS]
    ]
    profiles = vector_index.profile_vectors(session, [vid for vid, _ in read])
    rows: list[np.ndarray] = []
    kept: list[int] = []
    for vid, owner in read:
        vector = profiles.get(vid)
        if vector is not None and len(vector) == dim:
            rows.append(np.asarray(vector, dtype=np.float32))
            kept.append(owner)
    return rows, kept


def reference(
    session: Session, runtime: DiscoveryRuntime | None, dim: int
) -> np.ndarray | None:
    """What every video's vector shares (a mean, not of unit length), from the
    found videos and the listed channels' uploads, and the library when those
    are few; None when Horde holds too few vectors of ``dim`` to tell."""
    if dim <= 0:
        return None
    store = runtime.vectors.matrix(session) if runtime is not None else None
    if store is not None and store.dim == dim and store.mean is not None:
        return store.mean
    # Seldom needed (a new or small install), and read from the library:
    # kept until the store or the library's vectors change.
    key = (
        store.fingerprint if store is not None else None,
        dim,
        *session.exec(
            select(func.count(col(VideoEmbedding.id)), func.max(VideoEmbedding.id))
        ).one(),
    )
    if runtime is not None:
        kept = runtime.kept_reference(key)
        if kept is not None:
            found: np.ndarray | None = kept[0]
            return found
    rows, owners = _library_rows(session, dim)
    if store is not None and store.dim == dim and len(store.rows):
        rows.extend(store.rows)
        owners.extend(store.owners.tolist())
    mean = (
        capped_mean(
            np.asarray(rows, dtype=np.float32),
            np.asarray(owners, dtype=np.int64),
            least=MIN_VECTORS,
        )
        if rows
        else None
    )
    if runtime is not None:
        runtime.keep_reference(key, mean)
    return mean


def centred(vectors: np.ndarray, mean: np.ndarray) -> np.ndarray:
    """``vectors`` (one, or rows) without the shared direction, at unit length."""
    flat = np.asarray(vectors, dtype=np.float32)
    return unit(flat - mean)


def centred_sims(
    raw: np.ndarray,
    to_mean: np.ndarray,
    centres: np.ndarray,
    lengths: np.ndarray,
    mean: np.ndarray,
) -> np.ndarray:
    """Closeness of videos to centres without the shared direction, from
    cosines alone (the videos' vectors stay where they are stored).

    ``raw``: (videos, centres) cosines of the videos' unit vectors to
    ``centres`` (unit rows); ``lengths``: how long each centre is before that
    (see the module docstring); ``to_mean``: (videos,) cosines to the
    reference's direction. NaN where a video has no vector.
    """
    length = float(np.linalg.norm(mean))
    if length <= 0:
        return raw
    square = length * length
    reach = lengths.astype(np.float64)
    # (x - m) . (c - m) and the two lengths, with |x| = 1 and c = reach * unit.
    video_dot = to_mean.astype(np.float64) * length
    centre_dot = reach * (centres.astype(np.float64) @ mean.astype(np.float64))
    top = (
        raw.astype(np.float64) * reach[None, :]
        - video_dot[:, None]
        - centre_dot[None, :]
        + square
    )
    video_len = np.sqrt(np.maximum(1.0 - 2.0 * video_dot + square, 1e-12))
    centre_len = np.sqrt(np.maximum(reach * reach - 2.0 * centre_dot + square, 1e-12))
    out: np.ndarray = np.clip(
        top / (video_len[:, None] * centre_len[None, :]), -1.0, 1.0
    ).astype(np.float32)
    return out
