"""List-size thumbnail generation and the ?size=sm endpoint."""

from io import BytesIO

from PIL import Image


def test_list_thumbnail_endpoint_generates_sm(client, add_video, session):
    from app.context import get_paths

    get_paths().thumbnails.mkdir(parents=True, exist_ok=True)
    video = add_video()
    full = get_paths().thumbnails / f"{video.id}.jpg"
    Image.new("RGB", (1280, 720), (10, 20, 30)).save(full, quality=95)
    video.thumbnail_path = str(full)
    session.add(video)
    session.commit()

    full_resp = client.get(f"/api/thumbnails/{video.id}")
    assert full_resp.status_code == 200
    sm_resp = client.get(f"/api/thumbnails/{video.id}", params={"size": "sm"})
    assert sm_resp.status_code == 200
    sm = Image.open(BytesIO(sm_resp.content))
    assert sm.size == (320, 180)
    assert len(sm_resp.content) < len(full_resp.content)


def test_unknown_thumbnail_size_is_rejected(client, add_video, session):
    from app.context import get_paths

    get_paths().thumbnails.mkdir(parents=True, exist_ok=True)
    video = add_video()
    full = get_paths().thumbnails / f"{video.id}.jpg"
    Image.new("RGB", (64, 36), (1, 2, 3)).save(full, "JPEG")
    video.thumbnail_path = str(full)
    session.add(video)
    session.commit()

    resp = client.get(f"/api/thumbnails/{video.id}", params={"size": "tiny"})
    assert resp.status_code == 400


def test_a_candidate_frame_is_served_and_becomes_the_thumbnail_when_picked(
    client, add_video
):
    from app.context import get_paths
    from app.services.metadata import candidate_thumb_path

    video = add_video()
    base = f"/api/videos/{video.id}/thumbnail/candidates"
    assert client.get(f"{base}/2").status_code == 404
    assert client.post(f"{base}/2").status_code == 404
    assert client.get("/api/videos/999/thumbnail/candidates/2").status_code == 404

    get_paths().thumbnails.mkdir(parents=True, exist_ok=True)
    frame = candidate_thumb_path(get_paths().thumbnails, video.id, 2)
    Image.new("RGB", (1280, 720), (200, 30, 30)).save(frame, "JPEG")

    shown = client.get(f"{base}/2")
    assert shown.status_code == 200
    assert shown.headers["content-type"] == "image/jpeg"
    assert shown.content == frame.read_bytes()

    assert client.get(f"/api/thumbnails/{video.id}").status_code == 404

    picked = client.post(f"{base}/2")
    assert picked.status_code == 200
    assert picked.json()["id"] == video.id
    assert client.get(f"/api/thumbnails/{video.id}").content == frame.read_bytes()
    small = client.get(f"/api/thumbnails/{video.id}", params={"size": "sm"})
    assert Image.open(BytesIO(small.content)).size == (320, 180)


def test_seek_preview_details_are_served_only_once_the_sheet_exists(client, add_video):
    import json

    from app.context import get_paths
    from app.services.metadata import sprite_image_path, sprite_meta_path

    video = add_video()
    url = f"/api/videos/{video.id}/sprites/meta"
    meta = {
        "interval_sec": 5,
        "tile_width": 160,
        "tile_height": 90,
        "columns": 10,
        "count": 24,
        "duration_sec": 120.0,
    }
    sprites = get_paths().sprites
    sprites.mkdir(parents=True, exist_ok=True)

    assert client.get(url).status_code == 404
    # Details without the picture (a build still running) are not ready either.
    sprite_meta_path(sprites, video.id).write_text(json.dumps(meta))
    assert client.get(url).status_code == 404
    assert client.get(f"/api/videos/{video.id}/sprites").status_code == 404

    Image.new("RGB", (1600, 270), (5, 5, 5)).save(
        sprite_image_path(sprites, video.id), "JPEG"
    )

    assert client.get(url).json() == meta
    sheet = client.get(f"/api/videos/{video.id}/sprites")
    assert sheet.headers["content-type"] == "image/jpeg"
    assert sheet.headers["cache-control"] == "private, no-cache"
    assert client.get("/api/videos/999/sprites/meta").status_code == 404
