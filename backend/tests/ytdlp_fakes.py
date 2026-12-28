"""A fake yt-dlp that writes the same files the real one does.

``FakeYtdlp`` stands in for ``yt_dlp.YoutubeDL`` and for the metadata fetch in
the download pipeline. It renders file names with the *real* yt-dlp (``prepare_filename``
with the options the runner passes), so output-template, byte-length and
sanitisation behaviour is exercised for real, then writes per-format
``.fNNN`` fragments / ``.part`` files and the merged media on disk. Tests drive
whole jobs through ``DownloadQueue``/``run_download`` and assert on files + DB.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import prepend_extension

from app.services.downloads import artifacts, finalize, postprocess, runner
from app.services.downloads.ffmpeg_queue import ffmpeg_queue
from app.services.downloads.queue import download_queue

RealYoutubeDL = yt_dlp.YoutubeDL


def make_info(
    yt_id: str = "dQw4w9WgXcQ",
    title: str = "A Title",
    *,
    uploader: str | None = "Chan",
    upload_date: str | None = "20240102",
    **extra: Any,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "id": yt_id,
        "title": title,
        "ext": "mp4",
        "webpage_url": f"https://www.youtube.com/watch?v={yt_id}",
        "duration": 600,
        "width": 1280,
        "height": 720,
        "extractor_key": "Youtube",
    }
    if uploader is not None:
        info["uploader"] = uploader
        info["channel"] = uploader
    if upload_date is not None:
        info["upload_date"] = upload_date
    info.update(extra)
    return info


class FakeYtdlp:
    def __init__(self) -> None:
        self.infos: dict[str, dict[str, Any]] = {}
        self.downloads: list[dict[str, Any]] = []
        self.written: list[Path] = []
        self.merged_bytes = 4096
        # Called after the fragments are on disk and before the merge: raise to
        # simulate a failure (reported as yt-dlp does, see ``extract_info``), or block
        # on an event to simulate a cancel.
        self.before_merge: Callable[[Path, dict[str, Any]], None] | None = None
        # Raised by the metadata fetch (the gate in front of every download).
        self.fetch_error: Exception | None = None
        # Raised after the merged file is on disk, like a yt-dlp postprocessor
        # that fails once the media already exists.
        self.fail_after_merge: Exception | None = None
        # Reported to the logger the runner passed in, the way yt-dlp reports a
        # failure it was told to ignore (``ignoreerrors``).
        self.log_error: str | None = None
        # False leaves the separate streams unmerged and returns without error,
        # the way yt-dlp behaves when ffmpeg is not installed.
        self.merge = True
        # True writes one audio-only ``.m4a`` and no video, the way yt-dlp
        # downloads an audio format ("Audio" presets, podcasts).
        self.audio_only = False
        # How many downloads YouTube refuses with a 403 part-way, as it does when
        # a lookup's media addresses are bad; the JS client's are never refused.
        self.refuse_media = 0
        # True answers like YouTube does for a made-for-kids video unless the
        # JS client asks: yt-dlp (``ignoreerrors``) logs the error, returns None.
        self.unavailable_without_js = False

    def add(self, url: str, info: dict[str, Any]) -> dict[str, Any]:
        self.infos[url] = info
        return info

    def fetch(self, url: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        if self.fetch_error is not None:
            raise self.fetch_error
        return dict(self.infos[url])

    def install(self, monkeypatch) -> None:
        fake = self

        class FakeYDL:
            def __init__(self, opts: dict[str, Any] | None = None, *_a, **_k) -> None:
                self.opts = dict(opts or {})
                self.params = self.opts
                if opts is not None:
                    # Like yt-dlp, which writes its defaults into the dict it is given.
                    opts.setdefault("js_runtimes", {"deno": {}})
                self._real = RealYoutubeDL(
                    {
                        "quiet": True,
                        "outtmpl": self.opts.get("outtmpl", "%(title)s.%(ext)s"),
                        "windowsfilenames": self.opts.get("windowsfilenames"),
                    }
                )

            def __enter__(self):
                return self

            def __exit__(self, *_exc) -> None:
                self._real.close()

            def close(self) -> None:
                self._real.close()

            def prepare_filename(self, info: dict[str, Any], **kwargs: Any) -> str:
                return self._real.prepare_filename(info, **kwargs)

            def extract_info(self, url: str, download: bool = True, **_k: Any):
                """Like yt-dlp: under ``ignoreerrors`` a failure, a cancel from a
                progress hook included, is logged and None returned, never raised."""
                try:
                    return self._extract(url, download)
                except Exception as exc:
                    if not self.opts.get("ignoreerrors"):
                        raise
                    self.opts["logger"].error(f"ERROR: {exc}")
                    return None

            def _extract(self, url: str, download: bool) -> Any:
                info = dict(fake.infos[url])
                youtube = (self.opts.get("extractor_args") or {}).get("youtube") or {}
                if fake.unavailable_without_js and youtube.get("player_client") != [
                    "tv_samsung"
                ]:
                    raise RuntimeError(
                        f"[youtube] {info['id']}: This video is not available"
                    )
                if not download:
                    return info
                path = Path(self._real.prepare_filename(info))
                fake.downloads.append({"url": url, "path": path, "opts": self.opts})
                path.parent.mkdir(parents=True, exist_ok=True)
                hooks = self.opts.get("progress_hooks") or []
                if fake.audio_only:
                    audio = path.with_suffix(".m4a")
                    audio.write_bytes(b"\x00" * fake.merged_bytes)
                    fake.written.append(audio)
                    return {**info, "ext": "m4a", "filepath": str(audio)}
                video_frag = Path(
                    prepend_extension(str(path.with_suffix(".mp4")), "f137", "mp4")
                )
                audio_frag = Path(
                    prepend_extension(str(path.with_suffix(".m4a")), "f140", "m4a")
                )
                for frag, size in ((video_frag, 3000), (audio_frag, 1000)):
                    part = frag.with_name(frag.name + ".part")
                    part.write_bytes(b"\x00" * (size // 2))
                    fake.written.append(part)
                    for hook in hooks:
                        hook(
                            {
                                "status": "downloading",
                                "filename": str(part),
                                "downloaded_bytes": size // 2,
                                "total_bytes": size,
                                "info_dict": info,
                            }
                        )
                    part.replace(frag)
                    frag.write_bytes(b"\x00" * size)
                    fake.written.append(frag)
                    for hook in hooks:
                        hook(
                            {
                                "status": "finished",
                                "filename": str(frag),
                                "downloaded_bytes": size,
                                "info_dict": info,
                            }
                        )
                js = youtube.get("player_client") == ["tv_samsung"]
                if fake.refuse_media > 0 and not js:
                    fake.refuse_media -= 1
                    # The download step logs this one itself and still returns
                    # the video's info.
                    self.opts["logger"].error(
                        "ERROR: unable to download video data: HTTP Error 403: Forbidden"
                    )
                    return info
                if fake.before_merge is not None:
                    fake.before_merge(path, info)
                if not fake.merge:
                    return info
                merged = path.with_suffix(".mp4")
                merged.write_bytes(b"\x00" * fake.merged_bytes)
                fake.written.append(merged)
                video_frag.unlink()
                audio_frag.unlink()
                if fake.fail_after_merge is not None:
                    raise fake.fail_after_merge
                if fake.log_error is not None and self.opts.get("logger") is not None:
                    self.opts["logger"].error(fake.log_error)
                for hook in hooks:
                    hook(
                        {
                            "status": "finished",
                            "filename": str(merged),
                            "downloaded_bytes": fake.merged_bytes,
                            "info_dict": info,
                        }
                    )
                return {**info, "ext": "mp4", "filepath": str(merged)}

        monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
        monkeypatch.setattr(runner, "extract_info_gated", fake.fetch)


def stub_media_probes(monkeypatch, *, playable: bool = True) -> None:
    """The fake media is zero bytes: stub everything that would run ffprobe/ffmpeg."""
    monkeypatch.setattr(artifacts, "validate_playable", lambda _p, **_k: playable)
    for module in (finalize, postprocess):
        monkeypatch.setattr(module, "probe_duration", lambda _p: 12.0)
        monkeypatch.setattr(module, "probe_dimensions", lambda _p: (1280, 720))
    monkeypatch.setattr(finalize, "probe_stream_info", lambda _p: None)
    monkeypatch.setattr(postprocess, "probe_media", lambda _p: None)
    monkeypatch.setattr(postprocess, "ensure_safari_mp4", lambda p, **_k: p)
    monkeypatch.setattr(finalize, "finalize_in_background", lambda *a, **k: None)
    monkeypatch.setattr("app.services.ai.enqueue_for_video", lambda *a, **k: None)
    monkeypatch.setattr(
        "app.services.channel_catalog.enqueue_channel", lambda *a, **k: None
    )


def run_job_inline(job_id: int, cancel_event: threading.Event | None = None) -> None:
    """Run the download stage, then the ffmpeg/finish stage, on this thread."""

    def enqueue(task) -> None:
        download_queue.claim_ffmpeg(task.job_id)
        ffmpeg_queue._worker(task)

    original = ffmpeg_queue.enqueue
    ffmpeg_queue.enqueue = enqueue  # type: ignore[method-assign]
    try:
        runner.run_download(job_id, cancel_event=cancel_event or threading.Event())
    finally:
        ffmpeg_queue.enqueue = original  # type: ignore[method-assign]


class SideEffects:
    """Calls a finished download makes into the other subsystems."""

    def __init__(self) -> None:
        self.ai: list[tuple[Any, dict[str, Any]]] = []
        self.sprites: list[Any] = []
        self.catalog: list[tuple[Any, dict[str, Any]]] = []
        self.subtitles: list[Any] = []
        self.thumbnails: list[Any] = []
        self.finalize: list[tuple[Any, ...]] = []


def record_side_effects(monkeypatch) -> SideEffects:
    """Replace what a download triggers elsewhere with recorders (call after stubbing probes)."""
    fx = SideEffects()
    monkeypatch.setattr(
        "app.services.ai.enqueue_for_video",
        lambda video_id, **kw: fx.ai.append((video_id, kw)),
    )
    monkeypatch.setattr(
        "app.services.sprites.enqueue_sprite_generation",
        lambda video_id, **_kw: fx.sprites.append(video_id),
    )
    monkeypatch.setattr(
        "app.services.channel_catalog.enqueue_channel",
        lambda url, **kw: fx.catalog.append((url, kw)),
    )

    def fetch_subtitles(media, source_url):
        fx.subtitles.append((media, source_url))
        from app.services.subtitle_retry import outcome_from_fetch

        return outcome_from_fetch([])

    monkeypatch.setattr(
        "app.services.downloads.subtitles.download_subtitles", fetch_subtitles
    )

    def save_thumbnail(url, video_id, list_url=None):
        fx.thumbnails.append((url, video_id, list_url))
        return f"{video_id}.jpg"

    monkeypatch.setattr(finalize, "save_from_url", save_thumbnail)
    return fx
