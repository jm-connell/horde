"""Ephemeral download-to-device jobs: complete, serve, dismiss, GC."""

import threading
from pathlib import Path
from urllib.parse import unquote

from sqlmodel import Session, select

from app.models import DownloadDestination, DownloadJob, JobStatus, Video
from app.services.downloads import finalize, postprocess, progress, staging
from app.services.downloads.spec import JobSpec


def _write_media(path: Path, size: int = 64) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)


def test_complete_download_reports_post_download_stages(init_db, monkeypatch):
    from app.services.mp4_compat import MediaProbe

    seen: list[tuple[str, str | None]] = []
    job_id = 0

    def fake_ensure(path: Path, **_kwargs: object) -> Path:
        seen.append(("ensure", progress.progress_store.get(job_id, {}).get("stage")))
        return path

    def fake_transcode(path: Path, target: str, **_kwargs: object) -> Path:
        seen.append(("transcode", progress.progress_store.get(job_id, {}).get("stage")))
        return path

    def fake_loudnorm(_path: Path, **_kwargs: object) -> None:
        seen.append(("loudnorm", progress.progress_store.get(job_id, {}).get("stage")))
        return None

    monkeypatch.setattr(postprocess, "apply_loudnorm", fake_loudnorm)
    monkeypatch.setattr(postprocess, "check_quality", lambda *_a, **_k: None)
    monkeypatch.setattr(finalize, "probe_duration", lambda _p: 12.0)
    monkeypatch.setattr(finalize, "probe_dimensions", lambda _p: (1280, 720))
    monkeypatch.setattr(postprocess, "probe_duration", lambda _p: 12.0)
    monkeypatch.setattr(postprocess, "probe_dimensions", lambda _p: (1280, 720))
    monkeypatch.setattr(postprocess, "ensure_safari_mp4", fake_ensure)
    monkeypatch.setattr(postprocess, "transcode_video", fake_transcode)
    monkeypatch.setattr(
        postprocess,
        "probe_media",
        lambda _p: MediaProbe(
            video_codec="av1",
            audio_codec="opus",
            format_name="mov,mp4,m4a,3gp,3g2,mj2",
            moov_front=False,
        ),
    )

    downloads = init_db["downloads"]
    with Session(init_db["engine"]) as session:
        job = DownloadJob(
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            quality_preset="720p",
            status=JobStatus.downloading,
            destination=DownloadDestination.device.value,
            title="Device Clip",
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        job_id = job.id

    progress.progress_store[job_id] = {
        "status": "processing",
        "progress": 99.0,
        "title": "Device Clip",
    }
    final = downloads / "_device" / str(job_id) / "Device Clip [dQw4w9WgXcQ].mp4"
    _write_media(final)

    finalize.complete_download(
        postprocess.PostprocessTask(
            spec=JobSpec(
                job_id=job_id,
                url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                quality_preset="720p",
                normalize_volume=True,
                destination=DownloadDestination.device.value,
                video_codec="h264",
            ),
            final_path=final,
            info={"title": "Device Clip", "id": "dQw4w9WgXcQ", "uploader": "Rick"},
            cancel_event=threading.Event(),
        )
    )
    assert seen == [
        ("ensure", "encoding_audio"),
        ("transcode", "transcoding"),
        ("loudnorm", "normalizing"),
    ]


def _device_job(init_db, **fields) -> int:
    """A device-destination job row; ``device_file_path`` is filled in by the caller."""
    values = {
        "url": "https://example.com/v",
        "quality_preset": "best",
        "status": JobStatus.completed,
        "destination": DownloadDestination.device.value,
        **fields,
    }
    with Session(init_db["engine"]) as session:
        job = DownloadJob(**values)
        session.add(job)
        session.commit()
        return job.id


def _finished_device_job(init_db, **fields) -> tuple[int, Path]:
    """A completed device download with its file on disk."""
    job_id = _device_job(init_db, file_size=64, **fields)
    rel = f"_device/{job_id}/clip.mp4"
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, job_id)
        job.device_file_path = rel
        session.add(job)
        session.commit()
    media = init_db["downloads"] / rel
    _write_media(media)
    return job_id, media


def test_a_finished_device_download_is_served_as_an_attachment(client, init_db):
    job_id, media = _finished_device_job(
        init_db, title="Saved Clip", title_override="My Save"
    )

    resp = client.get(f"/api/downloads/{job_id}/file")

    assert resp.status_code == 200
    assert resp.content == media.read_bytes()
    assert resp.headers["content-type"] == "video/mp4"
    disposition = unquote(resp.headers["content-disposition"])
    assert disposition.startswith("attachment")
    assert "My Save.mp4" in disposition


def test_only_a_finished_device_download_has_a_file(client, init_db):
    library = _device_job(init_db, destination=DownloadDestination.library.value)
    running = _device_job(init_db, status=JobStatus.downloading)
    gone, media = _finished_device_job(init_db)
    media.unlink()

    not_device = client.get(f"/api/downloads/{library}/file")
    assert not_device.status_code == 409
    assert not_device.json()["detail"] == "Job is not a device download"
    not_ready = client.get(f"/api/downloads/{running}/file")
    assert not_ready.status_code == 409
    assert not_ready.json()["detail"] == "File not ready"
    assert client.get(f"/api/downloads/{gone}/file").status_code == 404
    assert client.get("/api/downloads/987654/file").status_code == 404


def test_a_device_file_path_outside_the_device_folder_is_not_served(
    client, init_db, add_video
):
    """The stored path is the only thing naming the file: it must stay in ``_device``."""
    video = add_video(write_file=True)
    job_id = _device_job(init_db)
    with Session(init_db["engine"]) as session:
        job = session.get(DownloadJob, job_id)
        job.device_file_path = video.file_path
        session.add(job)
        session.commit()

    assert client.get(f"/api/downloads/{job_id}/file").status_code == 404


def test_removing_a_finished_device_download_deletes_its_file(client, init_db):
    job_id, media = _finished_device_job(init_db)
    progress.progress_store[job_id] = {"status": "completed", "destination": "device"}

    assert client.delete(f"/api/downloads/{job_id}").status_code == 204

    assert not media.exists()
    assert not media.parent.exists()
    with Session(init_db["engine"]) as session:
        assert session.get(DownloadJob, job_id) is None
    assert job_id not in progress.progress_store
    assert client.get(f"/api/downloads/{job_id}").status_code == 404
    assert client.get(f"/api/downloads/{job_id}/file").status_code == 404


def test_a_job_still_in_the_queue_cannot_be_removed_from_the_list(client, init_db):
    job_id = _device_job(init_db, status=JobStatus.queued)

    resp = client.delete(f"/api/downloads/{job_id}")

    assert resp.status_code == 409
    with Session(init_db["engine"]) as session:
        assert session.get(DownloadJob, job_id) is not None
    assert client.delete("/api/downloads/987654").status_code == 404


def test_gc_orphaned_device_dirs(init_db):
    downloads = init_db["downloads"]
    orphan = downloads / "_device" / "999"
    orphan.mkdir(parents=True)
    (orphan / "leftover.mp4").write_bytes(b"x")

    with Session(init_db["engine"]) as session:
        job = DownloadJob(
            url="https://example.com/v",
            quality_preset="best",
            status=JobStatus.completed,
            destination=DownloadDestination.device.value,
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        keep_id = job.id
        job.device_file_path = f"_device/{keep_id}/keep.mp4"
        session.add(job)
        session.commit()

    keep = downloads / "_device" / str(keep_id)
    keep.mkdir(parents=True, exist_ok=True)
    (keep / "keep.mp4").write_bytes(b"y")

    removed = staging.gc_orphaned_device_dirs()
    assert removed >= 1
    assert not orphan.exists()
    assert keep.exists()


def test_scanner_skips_device_staging(init_db):
    from app.services.scanner import ingest_media_file

    downloads = init_db["downloads"]
    path = downloads / "_device" / "42" / "staged.mp4"
    _write_media(path, size=1024)

    with Session(init_db["engine"]) as session:
        assert ingest_media_file(session, path, require_stable=False) is None
        assert session.exec(select(Video)).first() is None
