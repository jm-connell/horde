"""Whole-job behaviour of the download pipeline, driven with a fake yt-dlp.

These tests pin what a download does from the queue to the library row, so the
code behind ``downloader`` can be reorganised without changing it. They go
through the public queue (``download_queue``/``ffmpeg_queue``) wherever the
scenario is about scheduling (cancel, pause/resume) and through
``run_job_inline`` where it is about the outcome of one run.
"""

from __future__ import annotations

import io
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image
from sqlmodel import Session, select
from ytdlp_fakes import FakeYtdlp, make_info, run_job_inline, stub_media_probes

from app.models import (
    DownloadDestination,
    DownloadJob,
    JobStatus,
    Video,
    VideoAiMeta,
)
from app.services import activity, library, thumbnails, ytdlp_common
from app.services.downloads import (
    artifacts,
    errors,
    jobs,
    postprocess,
    progress,
    runner,
)
from app.services.downloads.queue import download_queue
from app.services.ffmpeg_progress import FfmpegCancelled
from app.services.paths import STAGING_DIR_NAME
from app.services.url_safety import FetchResult, UrlFetchError
from app.services.ytdlp_common import (
    ERROR_KIND_CANCELLED,
    ERROR_KIND_MEMBERS,
    ERROR_KIND_POSTPROCESS,
    ERROR_KIND_POT,
    ERROR_KIND_UNKNOWN,
)

YT = "pipeline001"
URL = f"https://www.youtube.com/watch?v={YT}"


@pytest.fixture
def fake(init_db, monkeypatch):
    f = FakeYtdlp()
    f.install(monkeypatch)
    stub_media_probes(monkeypatch)
    f.add(URL, make_info(YT, "Clip", uploader="Chan"))
    return f


def _add_job(init_db, url: str = URL, quality_preset: str = "best", **fields) -> int:
    with Session(init_db["engine"]) as s:
        job = DownloadJob(
            url=url, quality_preset=quality_preset, status=JobStatus.queued, **fields
        )
        s.add(job)
        s.commit()
        return job.id


def _job(init_db, job_id: int) -> DownloadJob | None:
    with Session(init_db["engine"]) as s:
        return s.get(DownloadJob, job_id)


def _videos(init_db) -> list[Video]:
    with Session(init_db["engine"]) as s:
        return list(s.exec(select(Video)).all())


def _wait(condition: Callable[[], bool], what: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def _wait_idle(job_id: int) -> None:
    """The download thread and any ffmpeg stage of the job have ended."""
    _wait(lambda: not download_queue.is_running(job_id), "job to stop")


def _staging(init_db, job_id: int) -> Path:
    return init_db["downloads"] / STAGING_DIR_NAME / str(job_id)


def test_queue_runs_a_new_download_to_a_library_video(init_db, fake):
    job_id = _add_job(init_db)
    download_queue.enqueue(job_id)
    _wait(
        lambda: _job(init_db, job_id).status == JobStatus.completed,
        "download to complete",
    )
    _wait_idle(job_id)

    (video,) = _videos(init_db)
    job = _job(init_db, job_id)
    assert job.video_id == video.id
    assert (video.title, video.channel) == ("Clip", "Chan")
    # Started at once, so nothing looked it up in the queue: its card and the
    # notification name the channel from the download itself.
    assert (job.title, job.channel) == ("Clip", "Chan")
    assert (init_db["downloads"] / video.file_path).is_file()
    assert not _staging(init_db, job_id).exists()
    snap = progress.progress_store[job_id]
    assert (snap["status"], snap["video_id"]) == ("completed", video.id)
    assert snap["title"] == "Clip"


def test_a_live_broadcast_is_found_under_its_stamped_file_name(
    init_db, fake, monkeypatch
):
    """yt-dlp stamps a live stream's title with the time it reads it and names
    the file after that title; the gated metadata read gives the runner the
    title without the stamp. Looking for the file under the plain title found
    nothing, so the recording ended in "Download produced no file"."""
    yt_id = "livestream1"
    url = f"https://www.youtube.com/watch?v={yt_id}"
    fake.add(
        url,
        make_info(
            yt_id,
            "CS2 Major Day 3 2026-11-30 12:34",
            fulltitle="CS2 Major Day 3",
            uploader="ESL",
        ),
    )
    monkeypatch.setattr(
        runner,
        "extract_info_gated",
        lambda u, *_a, **_k: {**fake.fetch(u), "title": "CS2 Major Day 3"},
    )
    job_id = _add_job(init_db, url=url)
    download_queue.enqueue(job_id)
    _wait(
        lambda: _job(init_db, job_id).status in (JobStatus.completed, JobStatus.error),
        "download to end",
    )
    _wait_idle(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    (video,) = _videos(init_db)
    assert video.title == "CS2 Major Day 3"
    assert (init_db["downloads"] / video.file_path).is_file()


def test_cookie_gate_retries_once_with_cookies(init_db, fake, monkeypatch, tmp_path):
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setattr(ytdlp_common, "YTDLP_COOKIE_FILE", cookies)
    monkeypatch.setattr(ytdlp_common, "_cookie_required_until", {})
    calls: list[int] = []

    def gate_first_attempt(_path, _info):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(
                "Sign in to confirm your age. This video may be inappropriate"
            )

    fake.before_merge = gate_first_attempt
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    first, second = (d["opts"] for d in fake.downloads)
    assert "cookiefile" not in first
    assert second["cookiefile"] == str(cookies)
    assert ytdlp_common.url_cookie_required(URL)


def test_a_video_only_the_js_client_opens_downloads_with_it(init_db, fake, monkeypatch):
    # Made-for-kids videos: the JS-less clients answer "not available", which
    # yt-dlp (told to ignore errors) only logs.
    monkeypatch.setattr(ytdlp_common, "YTDLP_JS_RUNTIME", "deno:/opt/deno/deno")
    fake.unavailable_without_js = True
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    (download,) = fake.downloads
    assert download["opts"]["js_runtimes"] == {"deno": {"path": "/opt/deno/deno"}}
    youtube = download["opts"]["extractor_args"]["youtube"]
    assert youtube["player_client"] == ["tv_samsung"]


@pytest.mark.parametrize("js_runtime", ["deno:/opt/deno/deno", ""])
def test_media_youtube_refuses_is_looked_up_again(
    init_db, fake, monkeypatch, js_runtime
):
    # One lookup in four gets addresses that answer 403 part-way (2026-12). yt-dlp
    # only logs it, and the job used to end with "Download produced no file".
    monkeypatch.setattr(runner, "REFUSED_MEDIA_RETRY_DELAYS", (0.0, 0.0, 0.0))
    monkeypatch.setattr(ytdlp_common, "YTDLP_JS_RUNTIME", js_runtime)
    fake.refuse_media = 3
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    clients = [
        d["opts"]["extractor_args"]["youtube"]["player_client"] for d in fake.downloads
    ]
    # The JS client's addresses are not refused: with it, one retry is enough.
    assert len(clients) == (2 if js_runtime else 4)
    assert (clients[-1] == ["tv_samsung"]) is bool(js_runtime)


def test_media_refused_every_time_says_so(init_db, fake, monkeypatch):
    monkeypatch.setattr(runner, "REFUSED_MEDIA_RETRY_DELAYS", (0.0, 0.0, 0.0))
    monkeypatch.setattr(ytdlp_common, "YTDLP_JS_RUNTIME", "")
    fake.refuse_media = 100
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.error
    assert job.error_kind == ERROR_KIND_POT
    assert "HTTP 403" in job.error
    assert not _staging(init_db, job_id).exists()


def test_failed_format_falls_back_to_the_next_selector(init_db, fake):
    from app.services.ytdlp_formats import format_chain

    calls: list[int] = []

    def first_selector_unavailable(_path, _info):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Requested format is not available")

    fake.before_merge = first_selector_unavailable
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    chain = format_chain("best", "av1")
    assert [d["opts"]["format"] for d in fake.downloads] == chain[:2]
    assert _job(init_db, job_id).status == JobStatus.completed
    assert len(_videos(init_db)) == 1


def test_a_height_cap_on_a_link_without_video_downloads_the_audio(init_db, fake):
    """A default quality such as 1080p reaches audio-only links (podcasts,
    SoundCloud) from places that cannot see the formats first. Every
    height-capped selector matches nothing there, so the job falls back to
    the selectors of "best" instead of failing."""
    from app.services.ytdlp_formats import format_chain

    url = "https://soundcloud.example.test/artist/track"
    fake.add(
        url,
        make_info(
            "track01",
            "Track",
            width=None,
            height=None,
            formats=[{"format_id": "mp3", "vcodec": "none", "acodec": "mp3"}],
        ),
    )

    def no_video_formats(_path, _info):
        if "height" in fake.downloads[-1]["opts"]["format"]:
            raise RuntimeError("Requested format is not available")

    fake.before_merge = no_video_formats
    job_id = _add_job(init_db, url=url, quality_preset="1080p")
    run_job_inline(job_id)

    tried = [d["opts"]["format"] for d in fake.downloads]
    # Every capped selector first (the runner pins the link's own audio
    # stream in them), then the first selector of "best", which has no cap.
    capped = len(format_chain("1080p", "av1"))
    assert len(tried) == capped + 1
    assert all("height" in fmt for fmt in tried[:capped])
    assert "height" not in tried[-1]
    assert _job(init_db, job_id).status == JobStatus.completed


def test_a_height_cap_never_falls_back_to_best_on_a_video(init_db, fake):
    def nothing_under_the_cap(_path, _info):
        if "height" in fake.downloads[-1]["opts"]["format"]:
            raise RuntimeError("Requested format is not available")

    fake.before_merge = nothing_under_the_cap
    job_id = _add_job(init_db, quality_preset="1080p")
    run_job_inline(job_id)

    assert all("height" in d["opts"]["format"] for d in fake.downloads)
    assert _job(init_db, job_id).status == JobStatus.error


def test_every_selector_failing_ends_the_job_in_error(init_db, fake):
    def always(_path, _info):
        raise RuntimeError("HTTP Error 500")

    fake.before_merge = always
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.error
    assert job.error_kind == ERROR_KIND_UNKNOWN
    assert "HTTP Error 500" in job.error
    assert progress.progress_store[job_id]["status"] == "error"
    assert _videos(init_db) == []
    assert not _staging(init_db, job_id).exists()


@pytest.mark.parametrize("has_ffmpeg", [False, True])
def test_unmerged_streams_without_ffmpeg_say_ffmpeg_is_missing(
    init_db, fake, monkeypatch, has_ffmpeg
):
    # Without ffmpeg yt-dlp leaves the video and audio streams apart and
    # reports no error, so the attempts end with no file at all.
    fake.merge = False
    monkeypatch.setattr(runner, "ffmpeg_available", lambda: has_ffmpeg)
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.error
    if has_ffmpeg:
        assert job.error_kind == ERROR_KIND_UNKNOWN
        assert "Download produced no file" in job.error
    else:
        assert job.error_kind == ERROR_KIND_POSTPROCESS
        assert "ffmpeg is not installed" in job.error
        assert progress.progress_store[job_id]["error_kind"] == ERROR_KIND_POSTPROCESS
    assert _videos(init_db) == []
    assert not _staging(init_db, job_id).exists()


def test_yt_dlp_is_given_the_ffmpeg_horde_found(init_db, fake, monkeypatch):
    # yt-dlp only searches PATH, and caches a failed lookup per path for the
    # life of the process: an explicit path covers FFMPEG_BIN and a later install.
    monkeypatch.setattr(runner, "ffmpeg_available", lambda: True)
    monkeypatch.setattr(runner, "ffmpeg_bin", lambda: "/opt/ffmpeg/bin/ffmpeg")
    run_job_inline(_add_job(init_db))
    assert fake.downloads[0]["opts"]["ffmpeg_location"] == "/opt/ffmpeg/bin/ffmpeg"

    monkeypatch.setattr(runner, "ffmpeg_available", lambda: False)
    fake.downloads.clear()
    run_job_inline(_add_job(init_db))
    assert "ffmpeg_location" not in fake.downloads[0]["opts"]


def test_postprocessor_error_after_the_merge_still_completes(init_db, fake):
    fake.fail_after_merge = RuntimeError("Postprocessing: Unable to rename file")
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    (video,) = _videos(init_db)
    assert (init_db["downloads"] / video.file_path).stat().st_size == fake.merged_bytes


def test_cancel_during_download_ends_cancelled_and_clean(init_db, fake):
    job_id = _add_job(init_db)
    in_merge = threading.Event()

    def wait_for_cancel(_path, _info):
        in_merge.set()
        download_queue.cancel_event(job_id).wait(10)
        raise errors.DownloadCancelled()

    fake.before_merge = wait_for_cancel
    download_queue.enqueue(job_id)
    assert in_merge.wait(10)
    assert download_queue.cancel_job(job_id) is True
    _wait_idle(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.error_kind) == (JobStatus.cancelled, ERROR_KIND_CANCELLED)
    assert _videos(init_db) == []
    assert not _staging(init_db, job_id).exists()
    assert progress.progress_store[job_id]["status"] == "cancelled"


def test_pause_requeues_the_job_and_resume_finishes_it(init_db, fake):
    job_id = _add_job(init_db)
    in_merge = threading.Event()

    def wait_for_pause(_path, _info):
        in_merge.set()
        download_queue.cancel_event(job_id).wait(10)
        raise errors.DownloadCancelled()

    fake.before_merge = wait_for_pause
    download_queue.enqueue(job_id)
    assert in_merge.wait(10)
    try:
        download_queue.pause_all()
        _wait_idle(job_id)

        job = _job(init_db, job_id)
        assert (job.status, job.paused) == (JobStatus.queued, True)
        # The staging dir stays for the resume (only a finished, failed or
        # cancelled job drops it); a pause itself discards the partial fragments.
        assert _staging(init_db, job_id).is_dir()
        assert progress.progress_store[job_id]["status"] == "queued"
    finally:
        fake.before_merge = None
        download_queue.resume_all()
    _wait(
        lambda: _job(init_db, job_id).status == JobStatus.completed,
        "resumed download to complete",
    )
    _wait_idle(job_id)
    assert not _job(init_db, job_id).paused
    assert len(_videos(init_db)) == 1


def test_a_device_download_keeps_its_picture(client, init_db, fake, monkeypatch):
    """The page's CSP lets it read no other site, so the server has the picture."""
    out = io.BytesIO()
    Image.new("RGB", (64, 36), (200, 40, 40)).save(out, "PNG")
    asked: list[str] = []
    fake.infos[URL].update(thumbnail="https://pbs.example/clip.png")

    def fetch(url, **_kwargs):
        asked.append(url)
        return FetchResult(out.getvalue(), "image/png", url)

    monkeypatch.setattr(thumbnails, "fetch_bytes", fetch)
    job_id = _add_job(init_db, destination=DownloadDestination.device.value)
    run_job_inline(job_id)

    assert asked == ["https://pbs.example/clip.png"]
    picture = client.get(f"/api/downloads/{job_id}/thumbnail")
    assert (picture.status_code, picture.headers["content-type"]) == (
        200,
        "image/jpeg",
    )
    library = _add_job(init_db)
    assert client.get(f"/api/downloads/{library}/thumbnail").status_code == 404
    # It goes with the download.
    assert client.delete(f"/api/downloads/{job_id}").status_code == 204
    assert not (init_db["downloads"] / "_device" / str(job_id)).exists()


def test_a_device_download_keeps_its_subtitles(
    client, member_client, init_db, fake, monkeypatch
):
    """Library videos saved to a device have them; a direct save had none."""
    captions = {"en": [{"url": "https://captions.example/en", "ext": "vtt"}]}
    fake.infos[URL].update(automatic_captions=captions)
    given: list[dict] = []

    def write(media: Path, info: dict) -> None:
        given.append(info)
        track = media.with_name(f"{media.stem}.en.vtt")
        track.write_text("WEBVTT\n\nhello", newline="\n")

    monkeypatch.setattr("app.services.downloads.subtitles.write_known_subtitles", write)
    job_id = _add_job(init_db, destination=DownloadDestination.device.value)
    run_job_inline(job_id)

    # From what the download read already: the video is not looked up again.
    assert [info["automatic_captions"] for info in given] == [captions]
    job = client.get(f"/api/downloads/{job_id}").json()
    assert job["subtitles"] == [{"lang": "en", "auto": False}]
    track = client.get(f"/api/downloads/{job_id}/subtitles/en")
    assert (track.status_code, track.text) == (200, "WEBVTT\n\nhello")
    assert track.headers["content-type"].startswith("text/vtt")
    assert client.get(f"/api/downloads/{job_id}/subtitles/fr").status_code == 404

    # The library's own go to the library, not through here.
    library = _add_job(init_db)
    run_job_inline(library)
    assert len(given) == 1
    assert client.get(f"/api/downloads/{library}").json()["subtitles"] == []
    assert client.get(f"/api/downloads/{library}/subtitles/en").status_code == 404

    assert client.delete(f"/api/downloads/{job_id}").status_code == 204
    assert not (init_db["downloads"] / "_device" / str(job_id)).exists()


def test_a_cancel_while_the_picture_is_fetched_counts(init_db, fake, monkeypatch):
    job_id = _add_job(init_db, destination=DownloadDestination.device.value)
    fake.infos[URL].update(thumbnail="https://pbs.example/clip.png")

    def slow(_url, **_kwargs):
        download_queue.cancel_job(job_id)
        raise UrlFetchError("The answer took too long")

    monkeypatch.setattr(thumbnails, "fetch_bytes", slow)
    download_queue.enqueue(job_id)
    _wait_idle(job_id)
    assert _job(init_db, job_id).status == JobStatus.cancelled


def test_device_download_stays_out_of_the_library(init_db, fake):
    job_id = _add_job(init_db, destination=DownloadDestination.device.value)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.completed
    assert job.video_id is None
    assert (job.title, job.channel) == ("Clip", "Chan")
    assert job.device_file_path.startswith(f"_device/{job_id}/")
    assert (init_db["downloads"] / job.device_file_path).is_file()
    assert _videos(init_db) == []
    snap = progress.progress_store[job_id]
    assert (snap["status"], snap["destination"]) == ("completed", "device")
    assert "video_id" not in snap


@pytest.fixture
def audio_file(fake, monkeypatch):
    """yt-dlp writes one ``.m4a``; a file without video passes the playable
    check only where the caller accepts audio."""
    fake.audio_only = True
    monkeypatch.setattr(
        artifacts,
        "validate_playable",
        lambda _p, *, audio_ok=False: audio_ok,
    )
    return fake


def test_audio_preset_downloads_to_the_device(init_db, audio_file):
    job_id = _add_job(
        init_db, quality_preset="audio", destination=DownloadDestination.device.value
    )
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.completed, job.error
    assert job.device_file_path.endswith(".m4a")
    assert (init_db["downloads"] / job.device_file_path).is_file()


def test_audio_preset_downloads_to_the_library_as_mp4(init_db, audio_file):
    job_id = _add_job(init_db, quality_preset="audio")
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.completed, job.error
    (video,) = _videos(init_db)
    # The same MP4 container under the name the library scans and serves.
    assert video.file_path.endswith(".mp4")
    assert (init_db["downloads"] / video.file_path).is_file()
    assert not _staging(init_db, job_id).exists()


def test_a_link_without_video_downloads_its_audio_under_any_preset(init_db, audio_file):
    url = "https://soundcloud.example.test/artist/song"
    audio_file.add(
        url,
        make_info(
            "song01",
            "Song",
            width=None,
            height=None,
            formats=[{"format_id": "m4a", "vcodec": "none", "acodec": "mp4a.40.2"}],
        ),
    )
    job_id = _add_job(init_db, url=url, quality_preset="best")
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    assert len(_videos(init_db)) == 1


def test_a_video_preset_still_rejects_a_file_without_video(init_db, audio_file):
    job_id = _add_job(init_db, quality_preset="1080p")
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.error
    assert _videos(init_db) == []


def test_unplayable_download_ends_in_error_and_leaves_no_files(
    init_db, fake, monkeypatch
):
    stub_media_probes(monkeypatch, playable=False)
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.error
    assert _videos(init_db) == []
    leftovers = [
        p
        for p in init_db["downloads"].rglob("*")
        if p.is_file()
        and STAGING_DIR_NAME not in p.relative_to(init_db["downloads"]).parts
    ]
    assert leftovers == []
    assert not _staging(init_db, job_id).exists()


def test_members_only_video_is_reported_not_retried(init_db, fake, monkeypatch):
    purged: list[str] = []
    monkeypatch.setattr(
        "app.services.channel_catalog.skips.purge_members_only_by_yt_id", purged.append
    )
    fake.fetch_error = RuntimeError(
        "ERROR: [youtube] x: Join this channel to get access to members-only content"
    )
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.error_kind) == (JobStatus.error, ERROR_KIND_MEMBERS)
    assert fake.downloads == []
    assert purged == [YT]
    assert progress.progress_store[job_id]["error_kind"] == ERROR_KIND_MEMBERS


def test_a_short_someone_chose_is_downloaded(init_db, fake):
    url = "https://www.youtube.com/watch?v=shortvid001"
    fake.add(url, make_info("shortvid001", "Tiny #shorts", duration=20))
    job_id = _add_job(init_db, url=url)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    assert [v.youtube_id for v in _videos(init_db)] == ["shortvid001"]


@pytest.mark.parametrize("origin", ["channel_autodownload", "playlist_sync"])
def test_automatic_shorts_are_skipped_and_their_job_row_removed(init_db, fake, origin):
    short_url = "https://www.youtube.com/shorts/shortvid001"
    fake.add(short_url, make_info("shortvid001", "Tiny", duration=20))
    job_id = _add_job(init_db, url=short_url, origin=origin)
    run_job_inline(job_id)

    assert _job(init_db, job_id) is None
    assert progress.progress_store[job_id] == {
        "status": "skipped",
        "reason": "shorts",
        "url": short_url,
    }
    assert fake.downloads == []
    assert _videos(init_db) == []


# -- characterization of the steps cut out of the runner and finalize -----------


def _seed_curated_video(init_db, add_video, **fields) -> tuple[Video, Path, Path]:
    """A library video the user has edited, with media and a subtitle on disk."""
    downloads = init_db["downloads"]
    sub_rel = "Alpha/2024/Curated.en.vtt"
    video = add_video(
        write_file=True,
        yt_id=YT,
        title="Curated title",
        title_is_custom=True,
        description="My own description",
        description_is_custom=True,
        tags=["mine"],
        subtitles=library.dump_subtitles([{"lang": "en", "path": sub_rel}]),
        **fields,
    )
    old_media = downloads / video.file_path
    old_sub = downloads / sub_rel
    old_sub.write_text("WEBVTT\n")
    with Session(init_db["engine"]) as s:
        s.add(VideoAiMeta(video_id=video.id, tags_locked=True))
        s.commit()
    return video, old_media, old_sub


@pytest.mark.parametrize("explicit_id", [True, False], ids=["replace_id", "same_yt_id"])
def test_replacing_a_video_keeps_curated_fields_and_drops_the_old_files(
    init_db, fake, add_video, explicit_id
):
    fake.infos[URL].update(
        description="Remote description", tags=["remote"], title="Remote title"
    )
    video, old_media, old_sub = _seed_curated_video(init_db, add_video)
    assert old_media.is_file() and old_sub.is_file()
    job_id = _add_job(
        init_db,
        replace_video_id=video.id if explicit_id else None,
        notes_pending="remember this",
    )
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    (row,) = _videos(init_db)
    assert row.id == video.id
    assert row.title == "Curated title"
    assert row.description == "My own description"
    assert row.source_title == "Remote title"
    assert row.source_description == "Remote description"
    assert library.parse_tags(row.tags) == ["mine"]
    assert row.notes == "remember this"
    assert row.file_path != video.file_path
    assert (init_db["downloads"] / row.file_path).is_file()
    assert not old_media.exists()
    assert not old_sub.exists()
    assert library.parse_subtitles(row.subtitles) == []


def test_replacing_without_curation_takes_the_remote_copy(init_db, fake, add_video):
    fake.infos[URL].update(description="Remote description", tags=["remote"])
    video = add_video(
        yt_id=YT, title="Old", description="Old text", tags=["old"], write_file=True
    )
    job_id = _add_job(init_db, replace_video_id=video.id)
    run_job_inline(job_id)

    (row,) = _videos(init_db)
    assert (row.id, row.title, row.description) == (
        video.id,
        "Clip",
        "Remote description",
    )
    assert library.parse_tags(row.tags) == ["remote"]


@pytest.mark.parametrize("explicit_id", [True, False], ids=["replace_id", "same_yt_id"])
def test_a_download_of_another_source_never_replaces_a_video(
    init_db, fake, add_video, explicit_id
):
    """An edited ``source_url`` must not let a download delete another file."""
    video = add_video(
        file_path="Alpha/Home movie.mp4", source_url=URL, title="Home movie"
    )
    assert video.youtube_id == YT  # derived from the edited source_url
    old_media = init_db["downloads"] / video.file_path
    old_media.parent.mkdir(parents=True, exist_ok=True)
    old_media.write_bytes(b"home movie")
    job_id = _add_job(init_db, replace_video_id=video.id if explicit_id else None)
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    assert old_media.read_bytes() == b"home movie"
    rows = {row.id: row for row in _videos(init_db)}
    assert len(rows) == 2
    assert rows[video.id].file_path == "Alpha/Home movie.mp4"
    assert _job(init_db, job_id).video_id != video.id


def test_a_member_cannot_redownload_another_source_over_a_video(
    init_db, fake, add_video, member_client
):
    """edit_metadata + download, without delete_videos, never deletes media."""
    video = add_video(file_path="Alpha/Home movie.mp4", title="Home movie")
    old_media = init_db["downloads"] / video.file_path
    old_media.parent.mkdir(parents=True, exist_ok=True)
    old_media.write_bytes(b"home movie")
    assert member_client.delete(f"/api/videos/{video.id}").status_code == 403

    patched = member_client.patch(f"/api/videos/{video.id}", json={"source_url": URL})
    assert patched.status_code == 200
    queued = member_client.post(f"/api/videos/{video.id}/redownload", json={})
    assert queued.status_code == 200
    with Session(init_db["engine"]) as s:
        (job,) = s.exec(select(DownloadJob)).all()
    run_job_inline(job.id)

    assert _job(init_db, job.id).status == JobStatus.completed
    assert old_media.read_bytes() == b"home movie"
    assert len(_videos(init_db)) == 2


def test_a_finished_download_clears_other_import_queue_copies_of_the_video(
    init_db, fake, add_video
):
    """Files waiting in the import queue under the same ``[id]`` are the video
    that was just downloaded: their rows go, nothing else in the queue does."""
    downloads = init_db["downloads"]

    def waiting(file_path: str) -> int:
        return add_video(file_path=file_path, needs_review=True, write_file=True).id

    first = waiting(f"imports/Clip [{YT}].mp4")
    copy = waiting(f"imports/old drive/Clip [{YT}].mp4")
    other = waiting("imports/Other [zzzzzzzzzzz].mp4")
    near = waiting(f"imports/Clip [{YT}2].mp4")
    untagged = waiting("imports/holiday.mp4")
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert job.status == JobStatus.completed
    rows = {row.id: row for row in _videos(init_db)}
    still_waiting = {row.id for row in rows.values() if row.needs_review}
    assert still_waiting == {other, near, untagged}
    # The download is the one library video of this source: the oldest queue
    # entry became it, the other copy's entry is gone.
    assert set(rows) - still_waiting == {job.video_id} == {first}
    assert copy not in rows
    # Only the queue entry goes: the user's file is not deleted.
    assert (downloads / f"imports/old drive/Clip [{YT}].mp4").is_file()


def test_completed_snapshot_carries_quality_and_volume_warnings(
    init_db, fake, monkeypatch
):
    # The fake file probes as 720p, so a 1080p request is short of its tier.
    monkeypatch.setattr(
        postprocess, "apply_loudnorm", lambda *_a, **_k: "Volume normalization failed"
    )
    job_id = _add_job(init_db, normalize_volume=True)
    with Session(init_db["engine"]) as s:
        job = s.get(DownloadJob, job_id)
        job.quality_preset = "1080p"
        s.add(job)
        s.commit()
    run_job_inline(job_id)

    assert _job(init_db, job_id).status == JobStatus.completed
    snap = progress.progress_store[job_id]
    assert snap["status"] == "completed"
    assert "1080p" in snap["quality_warning"] and "720p" in snap["quality_warning"]
    assert snap["volume_warning"] == "Volume normalization failed"


def test_unrecognised_error_inside_the_attempt_keeps_the_finished_file(init_db, fake):
    # Not a "recoverable" yt-dlp error, so the attempt loop re-raises it; the
    # finished file is still picked up and postprocessed.
    fake.fail_after_merge = ValueError("progress hook blew up")
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.error) == (JobStatus.completed, None)
    (video,) = _videos(init_db)
    assert (init_db["downloads"] / video.file_path).stat().st_size == fake.merged_bytes
    assert job.video_id == video.id
    assert len(fake.downloads) == 1


def test_failure_after_the_attempt_loop_hands_the_finished_file_off_once(
    init_db, fake, monkeypatch
):
    # The file is fully written and the attempt loop is over when the hand-off
    # itself fails once (here: queueing the postprocess stage). The run's
    # error path must find the finished file and hand it off again.
    real = runner.handoff_postprocess
    attempts: list[int] = []

    def flaky_handoff(task):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("queueing failed")
        real(task)

    monkeypatch.setattr(runner, "handoff_postprocess", flaky_handoff)
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.error) == (JobStatus.completed, None)
    assert len(attempts) == 2
    assert len(fake.downloads) == 1
    (video,) = _videos(init_db)
    assert (init_db["downloads"] / video.file_path).stat().st_size == fake.merged_bytes


def test_cancel_during_ffmpeg_ends_cancelled_not_error(init_db, fake, monkeypatch):
    def cancelled(*_a, **_k):
        raise FfmpegCancelled()

    monkeypatch.setattr(postprocess, "ensure_safari_mp4", cancelled)
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.error_kind) == (JobStatus.cancelled, ERROR_KIND_CANCELLED)
    assert _videos(init_db) == []
    assert not _staging(init_db, job_id).exists()


def test_cookie_retry_is_not_turned_into_a_members_only_skip(
    init_db, fake, monkeypatch, tmp_path
):
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setattr(ytdlp_common, "YTDLP_COOKIE_FILE", cookies)
    monkeypatch.setattr(ytdlp_common, "_cookie_required_until", {})
    calls: list[int] = []

    def members_gate_first_attempt(_path, _info):
        calls.append(1)
        if len(calls) == 1:
            # yt-dlp reports the gate through its logger, then fails.
            fake.downloads[-1]["opts"]["logger"].error(
                "ERROR: Join this channel to get access to members-only content"
            )
            raise RuntimeError("Sign in to confirm your age")

    # The retry itself must succeed; the error path's file recovery would
    # otherwise hide a retry that was wrongly turned into a members-only skip.
    monkeypatch.setattr(
        runner.DownloadRun, "_hand_off_recovered_file", lambda _s: False
    )
    fake.before_merge = members_gate_first_attempt
    job_id = _add_job(init_db)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.error_kind) == (JobStatus.completed, None)
    assert len(fake.downloads) == 2
    assert len(_videos(init_db)) == 1


def test_failed_device_download_leaves_nothing_in_the_device_dir(init_db, fake):
    def leave_a_stray_file_then_fail(path, _info):
        (path.parent / "stray.tmp").write_bytes(b"x")
        raise RuntimeError("HTTP Error 500")

    fake.before_merge = leave_a_stray_file_then_fail
    job_id = _add_job(init_db, destination=DownloadDestination.device.value)
    run_job_inline(job_id)

    job = _job(init_db, job_id)
    assert (job.status, job.device_file_path) == (JobStatus.error, None)
    device_dir = init_db["downloads"] / "_device" / str(job_id)
    assert not device_dir.exists() or not any(device_dir.iterdir())


def test_pausing_leaves_no_activity_entry_behind(init_db, fake):
    job_id = _add_job(init_db)
    in_merge = threading.Event()

    def wait_for_pause(_path, _info):
        in_merge.set()
        download_queue.cancel_event(job_id).wait(10)
        raise errors.DownloadCancelled()

    def download_entries() -> list[dict]:
        snap = activity.snapshot()
        return [t for t in snap["running"] + snap["recent"] if t["kind"] == "download"]

    before = len(download_entries())
    fake.before_merge = wait_for_pause
    download_queue.enqueue(job_id)
    assert in_merge.wait(10)
    try:
        download_queue.pause_all()
        _wait_idle(job_id)
        # A pause is not a finished download: it must not show as cancelled or
        # stay "running" in the activity list.
        assert len(download_entries()) == before
    finally:
        fake.before_merge = None
        download_queue.resume_all()
    _wait(
        lambda: _job(init_db, job_id).status == JobStatus.completed,
        "resumed download to complete",
    )
    _wait_idle(job_id)


def test_finishing_a_restart_of_an_already_completed_job_keeps_its_quality(
    init_db, monkeypatch
):
    requeued: list[int] = []
    monkeypatch.setattr(jobs, "enqueue_download", requeued.append)
    job_id = _add_job(init_db)
    with Session(init_db["engine"]) as s:
        job = s.get(DownloadJob, job_id)
        job.status = JobStatus.completed
        job.quality_preset = "720p"
        s.add(job)
        s.commit()
        # The old attempt finished before the restart took hold.
        jobs._finish_restart(s, job_id, "1080p", "720p")
    assert _job(init_db, job_id).quality_preset == "720p"
    assert _job(init_db, job_id).status == JobStatus.completed
    assert requeued == []


@pytest.mark.parametrize(
    ("info_id", "token", "same"),
    [
        ("pipeline001", "pipeline001", True),
        ("pipeline001", "pipeline002", False),
        ("pipeline-01", "pipeline_01", False),  # plain ids must match exactly
        ("abc:def", "abc：def", True),  # yt-dlp's fullwidth rewrite
        ("a/b", "a⧸b", True),
        ("a/b", "a_b", True),
        ("a/b", "a_c", False),
    ],
)
def test_same_source_tolerates_ids_yt_dlp_rewrites_in_file_names(info_id, token, same):
    from app.services.downloads.finalize import _same_source

    video = Video(file_path=f"Chan/2024/Title [{token}].mp4", title="t")
    assert _same_source(video, {"id": info_id}) is same


def test_a_small_video_is_what_the_lowest_quality_asks_for():
    """The Download panel offers a 240p video as "240p" and sends 480p."""
    assert postprocess.check_quality("480p", 240) is None
    assert "Requested 1080p" in (postprocess.check_quality("1080p", 480) or "")
