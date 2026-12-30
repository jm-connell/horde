"""Uploading a video on the Import page: ``POST /api/review/upload``."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.api import review as review_api
from app.models import Video
from app.services import scanner

MEDIA = b"\x1a\x45\xdf\xa3" * 512


@pytest.fixture
def playable(monkeypatch):
    """The uploads are not real media: answer for ffprobe/ffmpeg.

    ``playable["ok"]`` is what the check of the uploaded file says.
    """
    state = {"ok": True}
    monkeypatch.setattr(review_api, "probe_is_playable", lambda _p: state["ok"])
    monkeypatch.setattr(scanner, "probe_is_playable", lambda _p: True)
    monkeypatch.setattr(scanner, "probe_dimensions", lambda _p: (640, 360))
    monkeypatch.setattr(scanner, "probe_duration", lambda _p: 10.0)
    monkeypatch.setattr(scanner, "probe_frame_rate", lambda _p: 30.0)
    monkeypatch.setattr(scanner, "grab_frame", lambda *_a, **_k: False)
    monkeypatch.setattr("app.services.media_info.probe_stream_info", lambda _p: None)
    monkeypatch.setattr(
        "app.services.sprites.enqueue_sprite_generation", lambda *a, **k: None
    )
    return state


def _upload(client, name: str, payload: bytes = MEDIA):
    return client.post("/api/review/upload", files={"file": (name, payload)})


def _on_disk(init_db) -> list[str]:
    """Every file under the media folder, relative to it."""
    root = init_db["downloads"]
    return sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
    )


def _rows(init_db) -> list[Video]:
    with Session(init_db["engine"]) as session:
        return list(session.exec(select(Video).order_by(Video.id)).all())


def test_an_uploaded_video_lands_in_imports_and_waits_for_review(
    client, init_db, playable
):
    resp = _upload(client, "Holiday Trip.MP4")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["file_path"] == "imports/Holiday Trip.mp4"
    assert body["title"] == "Holiday Trip"
    assert body["needs_review"] is True
    # The whole file, under its final name: no partial upload is left beside it.
    assert _on_disk(init_db) == ["imports/Holiday Trip.mp4"]
    assert (init_db["downloads"] / body["file_path"]).read_bytes() == MEDIA
    queue = client.get("/api/review").json()["items"]
    assert [item["id"] for item in queue] == [body["id"]]
    # Not in the library until someone approves it.
    assert client.get("/api/videos").json()["items"] == []


def test_a_second_upload_of_the_same_name_gets_its_own_file(client, init_db, playable):
    first = _upload(client, "clip.mp4")
    second = _upload(client, "clip.mp4", MEDIA + b"second")

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["file_path"] == "imports/clip.mp4"
    assert second.json()["file_path"] == "imports/clip (2).mp4"
    assert (init_db["downloads"] / "imports/clip.mp4").read_bytes() == MEDIA
    assert (init_db["downloads"] / "imports/clip (2).mp4").read_bytes() == (
        MEDIA + b"second"
    )
    assert len(client.get("/api/review").json()["items"]) == 2


def _same_file(client, video_id: int):
    resp = client.get(f"/api/review/{video_id}/same-file")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_second_upload_of_the_same_file_names_the_one_that_is_there(
    client, init_db, playable
):
    first = _upload(client, "clip.mp4").json()
    second = _upload(client, "renamed.mp4").json()

    # Only the later one is the copy, while both wait for review.
    assert _same_file(client, first["id"]) is None
    there = _same_file(client, second["id"])
    assert (there["id"], there["needs_review"]) == (first["id"], True)
    # Nothing is refused or deleted: that is for the person to decide.
    assert _on_disk(init_db) == ["imports/clip.mp4", "imports/renamed.mp4"]

    # A video in the library counts, whichever came first.
    approved = client.patch(
        f"/api/videos/{second['id']}", json={"title": "Trip", "channel": "Us"}
    )
    assert approved.status_code == 200, approved.text
    there = _same_file(client, first["id"])
    assert (there["title"], there["needs_review"]) == ("Trip", False)

    (init_db["downloads"] / there["file_path"]).unlink()
    assert _same_file(client, first["id"]) is None


@pytest.mark.parametrize("at", [0, 5_000_000, 9_999_999])
def test_another_video_of_the_same_size_is_not_the_same_file(
    client, init_db, playable, at
):
    payload = bytearray(10_000_000)
    assert _upload(client, "a.mp4", bytes(payload)).status_code == 200
    payload[at] = 1
    second = _upload(client, "b.mp4", bytes(payload)).json()

    assert _same_file(client, second["id"]) is None


def test_an_empty_upload_is_refused_and_leaves_nothing(client, init_db, playable):
    resp = _upload(client, "clip.mp4", b"")

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Empty file"
    assert _on_disk(init_db) == []
    assert _rows(init_db) == []


def test_an_upload_that_does_not_play_is_refused_and_removed(client, init_db, playable):
    playable["ok"] = False

    resp = _upload(client, "clip.mp4")

    assert resp.status_code == 400
    assert resp.json()["detail"] == "File is not a playable video"
    assert _on_disk(init_db) == []
    assert _rows(init_db) == []
    assert client.get("/api/review").json()["items"] == []


def test_an_upload_cannot_name_a_place_outside_the_imports_folder(
    client, init_db, playable
):
    resp = _upload(client, "../../Alpha/2024/evil.mp4")

    assert resp.status_code == 200, resp.text
    assert resp.json()["file_path"] == "imports/evil.mp4"
    assert _on_disk(init_db) == ["imports/evil.mp4"]
