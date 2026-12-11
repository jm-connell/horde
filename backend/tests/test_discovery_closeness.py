"""Closeness without what every video shares (``discovery/closeness.py``)."""

from __future__ import annotations

import numpy as np

from app.models import (
    ChannelCatalog,
    ChannelCatalogEmbedding,
    ChannelCatalogStatus,
    ChannelCatalogVideo,
    DiscoveryVideo,
    VideoEmbedding,
)
from app.services.ai import embeddings, vector_index
from app.services.discovery import closeness

DIM = 8


def _unit(rows):
    return closeness.unit(np.asarray(rows, dtype=np.float32))


def _found(session, n, vec, channel):
    session.add(
        DiscoveryVideo(
            yt_id=f"found{n:06d}",
            url=f"https://www.youtube.com/watch?v=found{n:06d}",
            title=f"Found {n}",
            channel=channel,
            channel_url=f"https://www.youtube.com/@{channel}",
            embed_model="m",
            embed_dim=len(vec),
            vector=embeddings.pack_vector(list(vec)),
        )
    )


def _listed(session, channel, count, vec):
    """A listed channel with ``count`` embedded uploads."""
    catalog = ChannelCatalog(
        channel_url=f"https://www.youtube.com/@{channel}",
        channel_name=channel,
        status=ChannelCatalogStatus.ready,
    )
    session.add(catalog)
    session.commit()
    for n in range(count):
        row = ChannelCatalogVideo(
            catalog_id=catalog.id,
            yt_id=f"{channel[:5]}{n:06d}",
            url=f"https://www.youtube.com/watch?v={channel[:5]}{n:06d}",
            title=f"Upload {n}",
            position=n,
        )
        session.add(row)
        session.commit()
        session.add(
            ChannelCatalogEmbedding(
                catalog_video_id=row.id,
                model="m",
                dim=len(vec),
                vector=embeddings.pack_vector(list(vec)),
            )
        )
    session.commit()


def _downloaded(session, add_video, n, vec, channel):
    video = add_video(title=f"Video {n}", channel=channel)
    session.add(
        VideoEmbedding(
            video_id=video.id,
            chunk_index=-1,
            model="m",
            dim=len(vec),
            vector=embeddings.pack_vector(list(vec)),
            content_hash="h",
        )
    )


def test_centred_cosines_match_measuring_the_vectors_themselves():
    """A category's list is measured from cosines alone (the vectors stay in
    their stores): the same numbers as taking the mean off each vector and off
    each centre, a centre being a mean of vectors at its own length."""
    rng = np.random.default_rng(4)
    shared = rng.normal(size=DIM)
    videos = _unit(shared + 0.4 * rng.normal(size=(30, DIM)))
    centres = np.asarray([videos[:6].mean(axis=0), videos[6:9].mean(axis=0)])
    lengths = np.linalg.norm(centres, axis=1)
    assert float(lengths.max()) < 1.0
    mean = videos.mean(axis=0)
    direct = closeness.centred(videos, mean) @ closeness.centred(centres, mean).T
    from_cosines = closeness.centred_sims(
        videos @ _unit(centres).T,
        videos @ closeness.unit(mean),
        _unit(centres),
        lengths,
        mean,
    )
    assert np.allclose(direct, from_cosines, atol=1e-5)
    # The plain cosines are all high (what the vectors share); these are not.
    assert float((videos @ _unit(centres).T).min()) > 0.6
    assert float(from_cosines.min()) < 0.0


def test_a_centre_is_measured_at_its_own_length():
    """The mean of a loose group's vectors is short. Brought to unit length
    before the reference is taken off, part of the shared direction would
    stay in it, and two unrelated centres would look alike."""
    rng = np.random.default_rng(9)
    shared = np.zeros(DIM, dtype=np.float32)
    shared[0] = 1.0
    one = _unit(shared + 0.8 * rng.normal(size=(40, DIM)) * [0, 1, 1, 1, 0, 0, 0, 0])
    two = _unit(shared + 0.8 * rng.normal(size=(40, DIM)) * [0, 0, 0, 0, 1, 1, 1, 1])
    mean = np.vstack([one, two]).mean(axis=0)
    a, b = one.mean(axis=0), two.mean(axis=0)
    as_they_are = float(closeness.centred(a, mean) @ closeness.centred(b, mean))
    at_unit = float(
        closeness.centred(closeness.unit(a), mean)
        @ closeness.centred(closeness.unit(b), mean)
    )
    # Each is the other's opposite once what both share is gone...
    assert as_they_are < -0.9
    # ... and half alike with the rest of it left in.
    assert at_unit > as_they_are + 0.3


def test_closeness_stays_between_minus_one_and_one():
    """A video that is the reference itself has nothing left to compare."""
    mean = np.asarray([0.6, 0.0], dtype=np.float32)
    centres = _unit([[1.0, 0.0], [0.0, 1.0]])
    videos = _unit([[1.0, 0.0], [0.6, 0.8]])
    sims = closeness.centred_sims(
        videos @ centres.T,
        videos @ closeness.unit(mean),
        centres,
        np.asarray([0.6, 1.0]),
        mean,
    )
    assert np.isfinite(sims).all()
    assert float(np.abs(sims).max()) <= 1.0


def test_a_channels_whole_video_list_counts_as_twenty_videos():
    """A listed channel has thousands of uploads in the store. Counted whole,
    the reference would be that channel."""
    theirs = np.tile(np.asarray([1.0, 0.0], dtype=np.float32), (500, 1))
    others = np.tile(np.asarray([0.0, 1.0], dtype=np.float32), (60, 1))
    owners = np.asarray([0] * 500 + list(range(1, 61)), dtype=np.int64)
    mean = closeness.capped_mean(np.vstack([theirs, others]), owners)
    assert mean is not None
    assert np.allclose(mean, [0.25, 0.75])
    # One channel alone, however many videos, is not enough for that.
    assert closeness.capped_mean(theirs, owners[:500]) is None


def test_a_vector_that_is_not_numbers_is_left_out_of_the_reference():
    """One NaN in the mean would make every closeness NaN, for every user."""
    rows = np.tile(np.asarray([0.6, 0.8], dtype=np.float32), (60, 1))
    rows[7] = [np.nan, 0.0]
    rows[8] = [np.inf, 0.0]
    mean = closeness.capped_mean(rows, np.arange(60, dtype=np.int64))
    assert mean is not None
    assert np.allclose(mean, [0.6, 0.8])


def test_the_reference_is_what_the_found_and_listed_videos_share(session, tmp_dirs):
    runtime = tmp_dirs["ctx"].discovery
    a, b = [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]
    _listed(session, "onechannel", 30, a)
    for n in range(30):
        _found(session, n, b, f"channel-{n}")
    session.commit()
    store = runtime.vectors.matrix(session)
    # 20 of the listed channel's 30 uploads, and the 30 found on as many.
    assert len(store.rows) == 60 and len(set(store.owners.tolist())) == 31
    mean = closeness.reference(session, runtime, 4)
    assert mean is not None
    assert np.allclose(mean, [0.4, 0.6, 0.0, 0.0])
    # Vectors of another size (another embed model) have no reference here.
    assert closeness.reference(session, runtime, 3) is None


def test_too_few_vectors_give_no_reference(session, tmp_dirs):
    runtime = tmp_dirs["ctx"].discovery
    for n in range(closeness.MIN_VECTORS - 1):
        _found(session, n, [1.0, 0.0], f"channel-{n}")
    session.commit()
    assert closeness.reference(session, runtime, 2) is None
    # One more, and what there is will do (each channel still counts alike).
    _found(session, 999, [0.0, 1.0], "another")
    session.commit()
    mean = closeness.reference(session, runtime, 2)
    assert mean is not None
    assert np.allclose(mean, [0.95, 0.05])


def test_the_library_stands_in_when_little_was_found(
    session, tmp_dirs, add_video, monkeypatch
):
    runtime = tmp_dirs["ctx"].discovery
    # 30 downloads of one channel (20 count) and 10 of ten others, with 5 found.
    for n in range(30):
        _downloaded(session, add_video, n, [1.0, 0.0], "Binge")
    for n in range(30, 40):
        _downloaded(session, add_video, n, [0.0, 1.0], f"Channel {n}")
    for n in range(5):
        _found(session, n, [0.0, 1.0], f"found-{n}")
    session.commit()
    assert runtime.vectors.matrix(session).mean is None
    mean = closeness.reference(session, runtime, 2)
    assert mean is not None
    assert np.allclose(mean, [20 / 35, 15 / 35], atol=1e-5)

    # It is read from the library once, until the vectors change.
    reads = []
    real = vector_index.profile_vectors
    monkeypatch.setattr(
        vector_index,
        "profile_vectors",
        lambda *args: reads.append(1) or real(*args),
    )
    assert np.allclose(closeness.reference(session, runtime, 2), mean)
    assert reads == []
    _downloaded(session, add_video, 99, [0.0, 1.0], "Late")
    session.commit()
    later = closeness.reference(session, runtime, 2)
    assert reads == [1]
    assert later is not None
    assert np.allclose(later, [20 / 36, 16 / 36], atol=1e-5)
