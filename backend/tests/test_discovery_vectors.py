"""The vectors of listed and found videos, kept in memory as one matrix
(``candidates.VectorStore``). Every related list asks a few times whether it is
still current, so asking must stay cheap, and miss nothing."""

from __future__ import annotations

import pytest
from sqlalchemy import event
from sqlmodel import select

from app.models import ChannelCatalogEmbedding, ChannelCatalogVideo, DiscoveryVideo
from app.services.ai import tasks
from app.services.discovery import gather
from tests.test_discovery_closeness import _found, _listed

X, Y = [1.0, 0.0], [0.0, 1.0]


class _Provider:
    def __init__(self, vec: list[float]) -> None:
        self._vec = vec

    def embed(self, _text, _model, **_kw):
        return self._vec

    def embed_many(self, texts, _model, **_kw):
        return [self._vec for _ in texts]


@pytest.fixture
def embeds_as(monkeypatch):
    """``embeds_as(vector, model)``: what the AI server makes of any text."""

    def use(vec: list[float], model: str = "m") -> None:
        for module in ("app.services.ai.tasks", "app.services.discovery.gather"):
            monkeypatch.setattr(f"{module}.get_embed_provider", lambda: _Provider(vec))
            monkeypatch.setattr(f"{module}.resolve_embed_model", lambda _p: model)

    return use


def _vector(runtime, session, yt_id: str) -> list[float] | None:
    found = runtime.vectors.vectors(session, [yt_id]).get(yt_id)
    return None if found is None else found.tolist()


def test_asking_whether_the_vectors_changed_reads_no_row_that_has_one(
    session, tmp_dirs
):
    """A row's columns behind its vector are read through the vector: on a
    library of 16,000 listed videos that was 100 MB each time."""
    runtime = tmp_dirs["ctx"].discovery
    _listed(session, "lab", 3, X)
    _found(session, 1, Y, "elsewhere")
    session.commit()
    built = runtime.vectors.matrix(session)

    asked: list[tuple] = []

    def note(_conn, _cursor, statement, params, *_rest):
        asked.append((statement, params))

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", note)
    try:
        assert runtime.vectors.matrix(session) is built
    finally:
        event.remove(engine, "before_cursor_execute", note)
    plans = [
        step[3]
        for statement, params in asked
        for step in session.connection().exec_driver_sql(
            f"EXPLAIN QUERY PLAN {statement}", params
        )
    ]
    assert plans
    assert [p for p in plans if "SCAN" in p and "COVERING INDEX" not in p] == []


def test_a_listed_video_embedded_again_has_its_new_vector(session, tmp_dirs, embeds_as):
    runtime = tmp_dirs["ctx"].discovery
    _listed(session, "lab", 1, X)
    video = session.exec(select(ChannelCatalogVideo)).one()
    assert _vector(runtime, session, video.yt_id) == X
    embeds_as(Y)
    assert tasks.run_embed_catalog_video(session, video.id) is None
    assert _vector(runtime, session, video.yt_id) == Y


def test_a_listed_video_in_a_removed_ones_place_is_seen(session, tmp_dirs, embeds_as):
    """SQLite gives the last row's id again once that row is gone."""
    runtime = tmp_dirs["ctx"].discovery
    _listed(session, "lab", 2, X)
    kept, gone = session.exec(
        select(ChannelCatalogVideo).order_by(ChannelCatalogVideo.id)
    ).all()
    embedded = session.exec(select(ChannelCatalogEmbedding)).all()
    session.delete(embedded[0])
    session.commit()
    assert _vector(runtime, session, kept.yt_id) is None
    session.delete(embedded[1])
    session.commit()
    embeds_as(Y)
    assert tasks.run_embed_catalog_video(session, kept.id) is None
    assert _vector(runtime, session, kept.yt_id) == Y
    assert _vector(runtime, session, gone.yt_id) is None


def test_a_found_video_has_its_vector_once_it_is_embedded(session, tmp_dirs, embeds_as):
    runtime = tmp_dirs["ctx"].discovery
    session.add(DiscoveryVideo(yt_id="found000001", url="u", title="Found"))
    session.commit()
    assert _vector(runtime, session, "found000001") is None
    embeds_as(X)
    assert gather.embed_pending(session) == 1
    assert _vector(runtime, session, "found000001") == X
    # And again by another embed model.
    embeds_as(Y, model="another")
    assert gather.embed_pending(session) == 1
    assert _vector(runtime, session, "found000001") == Y
