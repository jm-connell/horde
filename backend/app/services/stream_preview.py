"""In-app stream preview (progressive + adaptive DASH).

Extracted from downloader.py so download-queue code stays separate from
CDN/manifest caching used by api/preview.py.
"""

from __future__ import annotations

import contextlib
import logging
import math
import secrets
import struct
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlparse
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import quoteattr

import httpx

from ..base_path import public_path
from .media_info import vp9_level
from .url_clean import youtube_video_id
from .url_safety import UnsafeUrlError, UrlFetchError, fetch_bytes
from .ytdlp_common import (
    ERROR_KIND_BOT,
    ERROR_KIND_RATE_LIMIT,
    EXTRACT_PRIORITY_INTERACTIVE,
    MembersOnlyError,
    QuietYtdlpLogger,
    cached_info,
    classify_ytdlp_error,
    extract_has_media,
    extract_info_gated,
    is_members_only_entry,
    is_members_only_error,
    js_client_available,
    with_js_client,
    youtube_extractor_args,
)
from .ytdlp_extract import _best_thumbnail_url, entry_live_status
from .ytdlp_formats import _available_presets, pick_original_audio_format
from .ytdlp_ranges import LISTED_KEY

logger = logging.getLogger(__name__)


def _as_info(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _purge_members_only_yt_id(yt_id: str) -> None:
    try:
        from .channel_catalog.skips import purge_members_only_by_yt_id

        purge_members_only_by_yt_id(yt_id)
    except Exception:
        logger.debug("members-only catalog purge failed", exc_info=True)


def _purge_members_only_url(url: str) -> None:
    yt_id = youtube_video_id(url)
    if yt_id:
        _purge_members_only_yt_id(yt_id)


# --- In-app stream preview (progressive + adaptive DASH) ---
_PREVIEW_CACHE_TTL_SEC = 240
_PREVIEW_MANIFEST_TTL_SEC = 5 * 3600 + 1800  # ~5.5h; CDN URLs last ~6h
_PREVIEW_MAX_HEIGHT = 720
_PREVIEW_PROBE_SIZES = (256 * 1024, 1024 * 1024, 4 * 1024 * 1024)
#: The first probe window. A probe only needs the bytes before the media: the
#: init segment (under 2 KiB) and the index, which holds 12 bytes per segment
#: of 2 s or more. A CDN hands out the first 256 KiB of a file at a few Mbit/s,
#: and a manifest probes twenty-odd files, so asking for no more than that
#: is most of what a manifest costs.
_PREVIEW_PROBE_MIN_BYTES = 8 * 1024
_PREVIEW_PROBE_BYTES_PER_SEC = 6
#: Probes run all at once: each is one short request on its own connection.
_PREVIEW_PROBE_WORKERS = 32
#: A healthy probe answers in a fraction of a second. One whose connection
#: cannot be made or goes silent for this long gives up and is tried again
#: (long enough for a handshake over a slow link).
_PREVIEW_PROBE_TIMEOUT_SEC = 5.0
_PREVIEW_PROBE_TRIES = 2
#: A CDN node now and then answers one request up to a second late (more often
#: for a format it is rarely asked for, the 144p and 240p ones), and the
#: manifest used to wait for its slowest probe. Once half the probes have
#: answered, the rest get this much longer, as a share of the time taken so
#: far and at least the minimum (``_probe_representations``).
_PREVIEW_PROBE_GRACE_SHARE = 0.5
_PREVIEW_PROBE_GRACE_MIN_SEC = 0.1
#: A probe has already downloaded a file's init segment and index, the first
#: two things a player asks for. Up to this many bytes of them are kept with
#: the session, so the media proxy answers those requests from memory.
HEAD_MAX_BYTES = 64 * 1024
#: How long a finished video's details are reused (``extract_stream_preview_meta``):
#: opening it again within this time asks YouTube nothing. Its manifest session
#: lasts hours longer.
_PREVIEW_META_TTL_SEC = 30 * 60
_PREVIEW_META_CACHE_MAX = 64
_PREVIEW_REFRESH_DEBOUNCE_SEC = 10.0
#: Refused addresses are replaced without that wait this many times a minute: new
#: ones are now and then refused as well.
_PREVIEW_REFRESH_BURST = 3
_PREVIEW_REFRESH_BURST_SEC = 60.0
_PREVIEW_REFRESH_PROACTIVE_SEC = 5 * 60
_PREVIEW_REFRESH_MAX_ATTEMPTS = 3
#: How long a media request waits for a refresh another request started. Short:
#: the player gives up on a request well before a minute, and a waiting request
#: holds a worker thread.
_PREVIEW_REFRESH_FOLLOW_WAIT_SEC = 20.0
#: How long a request waits for the manifest build another request started (a
#: hover warm-up, a second tab). Longer than a normal extract plus probes, shorter
#: than the extract gate's queue timeout (``EXTRACT_QUEUE_TIMEOUT_SEC``, 180 s).
_PREVIEW_BUILD_FOLLOW_WAIT_SEC = 90.0
_preview_stream_cache: dict[str, dict[str, Any]] = {}
_preview_manifest_by_url: dict[str, dict[str, Any]] = {}
_preview_manifest_by_token: dict[str, dict[str, Any]] = {}
_preview_stream_lock = threading.Lock()
_preview_extract_sem = threading.Semaphore(2)
#: Manifests being built ahead of their player's request (``prebuild_manifest``).
_prebuild_slots = threading.BoundedSemaphore(2)
_preview_refresh_inflight: dict[str, threading.Event] = {}
#: When each video's addresses were refreshed, within the last minute.
_preview_refreshed_at: dict[str, list[float]] = {}
_preview_refresh_attempts: dict[str, int] = {}


#: How long manifests are built by probing after the CDN refused some file.
_PROBE_AFTER_FAILURE_SEC = 15 * 60.0


def _probe_for_a_while() -> None:
    """The CDN refuses files a lookup hands out. A manifest made from the lookup
    alone would go on promising them, video after video: for a while every format
    is probed, which finds out at once."""
    from ..context import current

    try:
        caches = current().caches
    except RuntimeError:
        return  # no app context: a script or a unit test
    caches["preview_probe_until"] = time.time() + _PROBE_AFTER_FAILURE_SEC


def _trusts_listed_ranges() -> bool:
    from ..context import current

    try:
        until: float = current().caches.get("preview_probe_until", 0.0)
    except RuntimeError:
        return True  # no app context: a script or a unit test
    return until <= time.time()


class PreviewRefreshError(RuntimeError):
    """CDN URL refresh failed; clients should back off."""

    def __init__(self, message: str, *, retry_after: int = 15):
        super().__init__(message)
        self.retry_after = retry_after


#: Longest wait for a fresh media URL to start working (``seconds_until_available``).
_AVAILABLE_WAIT_MAX_SEC = 60.0


def seconds_until_available(item: dict[str, Any]) -> float:
    """How long until a fresh media URL works: 0 when it already does.

    URLs from YouTube's JS client (the retry for made-for-kids videos,
    ``ytdlp_common.with_js_client``) answer 403 until the pre-roll ads YouTube
    would have shown are over; yt-dlp says when (``available_at``). Other
    clients' are already past it.
    """
    at = item.get("available_at")
    if not isinstance(at, int | float):
        return 0.0
    return max(0.0, min(float(at) - time.time(), _AVAILABLE_WAIT_MAX_SEC))


def _wait_until_available(fmt: dict[str, Any]) -> None:
    delay = seconds_until_available(fmt)
    if delay > 0:
        time.sleep(delay)


#: Extensions of playlists and manifests: a format whose URL is one of these is
#: not a single media file the proxy can pass through.
_MANIFEST_EXTS = frozenset({"m3u8", "m3u", "mpd", "f4m", "ism", "ismc", "isml"})


def _is_plain_http_file(fmt: dict[str, Any]) -> bool:
    """True for a format that is one media file fetched over HTTP(S).

    yt-dlp labels every processed format's ``protocol`` (``determine_protocol``):
    ``http``/``https`` for a plain file, and ``m3u8``, ``m3u8_native``,
    ``http_dash_segments``, ``f4m``, ``ism``, ``rtmp``, ``mhtml`` and others for
    playlists, fragments and streams, whose ``url`` the proxy must not serve. A
    format with no label is judged by its URL the way yt-dlp would label it.
    """
    url = str(fmt.get("url") or "")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    protocol = fmt.get("protocol")
    if protocol is not None:
        return protocol in ("http", "https")
    path_ext = parsed.path.rsplit(".", 1)[-1].lower() if "." in parsed.path else ""
    ext = str(fmt.get("ext") or "").lower()
    return path_ext not in _MANIFEST_EXTS and ext not in _MANIFEST_EXTS


def _pick_progressive_format(info: dict[str, Any]) -> dict[str, Any] | None:
    """Best muxed progressive format at or below preview height cap."""
    formats = info.get("formats") or []
    candidates: list[tuple[int, dict[str, Any]]] = []
    for fmt in formats:
        if not isinstance(fmt, dict):
            continue
        if not fmt.get("url") or not _is_plain_http_file(fmt):
            continue
        vcodec = str(fmt.get("vcodec") or "none")
        acodec = str(fmt.get("acodec") or "none")
        if vcodec == "none" or acodec == "none":
            continue
        height = int(fmt.get("height") or 0)
        if height > _PREVIEW_MAX_HEIGHT:
            continue
        ext = str(fmt.get("ext") or "")
        # Prefer mp4, then higher height, then higher tbr.
        score = height * 10
        if ext == "mp4":
            score += 100_000
        elif ext in ("webm", "mkv"):
            score += 50_000
        tbr = fmt.get("tbr") or 0
        with contextlib.suppress(TypeError, ValueError):
            score += int(float(tbr))
        candidates.append((score, fmt))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _is_mp4_video_codec(vcodec: str) -> bool:
    v = vcodec.lower()
    return v.startswith(("avc1", "av01", "avc"))


def _is_mp4_audio_codec(acodec: str) -> bool:
    a = acodec.lower()
    return a.startswith("mp4a") or a in ("aac", "mp4a.40.2", "mp4a.40.5")


def _video_codec_family(vcodec: str) -> str | None:
    v = vcodec.lower()
    if v.startswith("av01"):
        return "av01"
    if v.startswith(("avc1", "avc")):
        return "avc1"
    if v.startswith(("vp09", "vp9")):
        return "vp09"
    return None


#: VP9 joins the ladder only when it reaches above this height; below it the
#: H.264 and AV1 ladders already cover the video and nothing changes.
_VP9_MIN_TOP_HEIGHT = 1080


#: Order of the video AdaptationSets: AV1, then VP9, then H.264.
_FAMILY_ORDER = {"av01": 0, "vp09": 1}


def _is_sdr_vp9_profile0(fmt: dict[str, Any], vcodec: str) -> bool:
    """True for 8-bit SDR VP9 (profile 0), the only VP9 the stream tier offers."""
    if fmt.get("dynamic_range") not in (None, "SDR"):
        return False
    return not vcodec.lower().startswith(("vp09.02", "vp9.2"))


def _pick_adaptive_formats(
    info: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select adaptive video (H.264/AV1 in MP4, VP9 in WebM) + AAC audio.

    Video formats are kept per (codec family, height) so each AdaptationSet
    stays codec-homogeneous. VP9 is kept only for videos whose VP9 goes above
    1080p. Audio prefers non-DRC, original-language AAC.
    """
    formats = info.get("formats") or []
    # (family, height) -> best format
    video_by_key: dict[tuple[str, int], dict[str, Any]] = {}

    for fmt in formats:
        if not isinstance(fmt, dict) or not fmt.get("url"):
            continue
        ext = str(fmt.get("ext") or "").lower()
        if ext not in ("mp4", "m4a", "webm"):
            continue
        # Skip storyboard / image formats.
        if str(fmt.get("format_note") or "").lower().startswith("storyboard"):
            continue
        if not _is_plain_http_file(fmt):
            continue
        # SegmentBase DASH needs a single-file URL with sidx, not a fragment list.
        if fmt.get("fragments"):
            continue

        vcodec = str(fmt.get("vcodec") or "none")
        acodec = str(fmt.get("acodec") or "none")
        height = int(fmt.get("height") or 0)

        # Video-only adaptive (no audio track).
        if vcodec != "none" and acodec == "none" and height > 0:
            family = _video_codec_family(vcodec)
            if family is None:
                continue
            # VP9 comes in WebM and the others in MP4; never the other way round.
            if (family == "vp09") != (ext == "webm"):
                continue
            if family == "vp09" and not _is_sdr_vp9_profile0(fmt, vcodec):
                continue
            score = height * 1000
            tbr = fmt.get("tbr") or fmt.get("vbr") or 0
            with contextlib.suppress(TypeError, ValueError):
                score += int(float(tbr))
            key = (family, height)
            prev = video_by_key.get(key)
            if prev is None or score > int(prev.get("_score") or 0):
                entry = dict(fmt)
                entry["_score"] = score
                entry["_codec_family"] = family
                video_by_key[key] = entry

    vp9_top = max((h for fam, h in video_by_key if fam == "vp09"), default=0)
    if vp9_top <= _VP9_MIN_TOP_HEIGHT:
        video_by_key = {k: v for k, v in video_by_key.items() if k[0] != "vp09"}

    videos = sorted(
        video_by_key.values(),
        key=lambda f: (
            _FAMILY_ORDER.get(str(f.get("_codec_family")), 2),
            -int(f.get("height") or 0),
        ),
    )
    for v in videos:
        v.pop("_score", None)

    audio = pick_original_audio_format(info, require_mp4=True)
    audios: list[dict[str, Any]] = (
        [audio] if audio and _is_plain_http_file(audio) else []
    )
    return videos, audios


def _format_http_headers(fmt: dict[str, Any], info: dict[str, Any]) -> dict[str, str]:
    headers = dict(fmt.get("http_headers") or {})
    cookie = fmt.get("cookies") or info.get("cookies")
    if cookie and "Cookie" not in headers:
        headers["Cookie"] = cookie
    return {str(k): str(v) for k, v in headers.items()}


def _walk_mp4_boxes(
    data: bytes, start: int = 0, end: int | None = None
) -> list[tuple[int, bytes, int]]:
    """Return top-level (offset, type, size) boxes in [start, end)."""
    if end is None:
        end = len(data)
    boxes: list[tuple[int, bytes, int]] = []
    pos = start
    while pos + 8 <= end:
        size = int.from_bytes(data[pos : pos + 4], "big")
        typ = data[pos + 4 : pos + 8]
        header = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = int.from_bytes(data[pos + 8 : pos + 16], "big")
            header = 16
        elif size == 0:
            size = end - pos
        if size < header:
            break
        if pos + size > end:
            # Incomplete box in buffer — still record start for sidx detection.
            boxes.append((pos, typ, size))
            break
        boxes.append((pos, typ, size))
        pos += size
    return boxes


def _sidx_extent(data: bytes) -> tuple[int, int] | None:
    """The first top-level sidx box as (start, end_inclusive), complete or not."""
    for offset, typ, size in _walk_mp4_boxes(data):
        if typ == b"sidx":
            return offset, offset + size - 1
    return None


def _find_sidx_range(data: bytes) -> tuple[int, int] | None:
    """Locate the first complete top-level sidx box; return (start, end_inclusive)."""
    extent = _sidx_extent(data)
    if extent is None or extent[1] >= len(data):
        return None
    return extent


def _fetch_probe_window(direct_url: str, headers: dict[str, str], nbytes: int) -> bytes:
    """The first ``nbytes`` of a media file, tried again once if the CDN stalls.

    direct_url came from the extractor: it is fetched through the SSRF gate
    (public addresses only, redirects re-checked). A server that ignores Range
    and sends more than the window fails the size cap.
    """
    req_headers = {**headers, "Range": f"bytes=0-{nbytes - 1}"}
    for attempt in range(1, _PREVIEW_PROBE_TRIES + 1):
        try:
            return fetch_bytes(
                direct_url,
                max_bytes=nbytes,
                timeout=_PREVIEW_PROBE_TIMEOUT_SEC,
                headers=req_headers,
            ).body
        except UnsafeUrlError:
            raise
        except Exception as exc:
            if attempt == _PREVIEW_PROBE_TRIES or not _is_stall(exc):
                raise
            logger.debug("preview probe request failed, trying again", exc_info=True)
    raise AssertionError("unreachable")


def _is_stall(exc: BaseException) -> bool:
    """True for a connection that failed or went silent, which a second try may
    get past. An error answer (403, 404) or an oversized one would only repeat."""
    if isinstance(exc, httpx.TransportError):
        return True
    return (
        isinstance(exc, UrlFetchError)
        and exc.status is None
        and (
            isinstance(exc.__cause__, httpx.TransportError)
            or str(exc).startswith("Could not connect")
        )
    )


def _probe_windows(duration: float | None) -> list[int]:
    """Probe window sizes to try in turn, smallest first.

    The first is sized for the video's length, so one small request is
    normally all a probe makes; the larger ones are the fallback.
    """
    try:
        seconds = max(0.0, float(duration or 0))
    except TypeError, ValueError:
        seconds = 0.0
    first = _PREVIEW_PROBE_MIN_BYTES + int(seconds * _PREVIEW_PROBE_BYTES_PER_SEC)
    return [first, *(size for size in _PREVIEW_PROBE_SIZES if size > first)]


def parse_sidx(data: bytes, offset: int) -> dict[str, Any]:
    """Parse an ISO-BMFF sidx box at absolute byte offset.

    Returns timescale, earliest_presentation_time, first_offset, duration_sec,
    each subsegment's size in bytes, and cumulative subsegment boundary times
    (seconds).
    """
    if offset + 12 > len(data):
        raise RuntimeError("sidx box truncated")
    size = int.from_bytes(data[offset : offset + 4], "big")
    typ = data[offset + 4 : offset + 8]
    if typ != b"sidx":
        raise RuntimeError("Not a sidx box")
    header = 8
    if size == 1:
        if offset + 16 > len(data):
            raise RuntimeError("sidx largesize truncated")
        size = int.from_bytes(data[offset + 8 : offset + 16], "big")
        header = 16
    elif size == 0:
        size = len(data) - offset
    box_end = offset + size
    if box_end > len(data):
        raise RuntimeError("sidx box incomplete in buffer")

    body = offset + header
    version = data[body]
    # skip flags (3 bytes)
    pos = body + 4
    # reference_ID
    pos += 4
    timescale = int.from_bytes(data[pos : pos + 4], "big")
    pos += 4
    if version == 0:
        ept = int.from_bytes(data[pos : pos + 4], "big")
        pos += 4
        first_offset = int.from_bytes(data[pos : pos + 4], "big")
        pos += 4
    else:
        ept = int.from_bytes(data[pos : pos + 8], "big")
        pos += 8
        first_offset = int.from_bytes(data[pos : pos + 8], "big")
        pos += 8
    # reserved (2) + reference_count (2)
    pos += 2
    ref_count = int.from_bytes(data[pos : pos + 2], "big")
    pos += 2

    total_duration = 0
    boundaries: list[float] = [0.0]
    sizes: list[int] = []
    for _ in range(ref_count):
        if pos + 12 > box_end:
            break
        # referenced_size in low 31 bits of first uint32; bit 31 = reference_type
        sizes.append(int.from_bytes(data[pos : pos + 4], "big") & 0x7FFFFFFF)
        pos += 4
        subseg_dur = int.from_bytes(data[pos : pos + 4], "big")
        pos += 4
        # starts_with_SAP / SAP_type / SAP_delta_time
        pos += 4
        total_duration += subseg_dur
        if timescale > 0:
            boundaries.append(total_duration / timescale)

    duration_sec = (total_duration / timescale) if timescale > 0 else 0.0
    return {
        "timescale": timescale,
        "earliest_presentation_time": ept,
        "first_offset": first_offset,
        "duration_sec": duration_sec,
        "boundaries": boundaries,
        "sizes": sizes,
    }


def _probe_mp4_ranges(
    direct_url: str, headers: dict[str, str], *, duration: float | None = None
) -> tuple[str, str, dict[str, Any]]:
    """Probe ISO-BMFF to compute initRange, indexRange, and parsed sidx.

    ``duration`` (seconds) sizes the first request (see ``_probe_windows``).
    Returns (init_range, index_range, sidx_info).
    """
    last_err: Exception | None = None
    windows = _probe_windows(duration)
    while windows:
        nbytes = windows.pop(0)
        try:
            data = _fetch_probe_window(direct_url, headers, nbytes)
        except UnsafeUrlError:
            raise
        except Exception as exc:
            logger.debug("preview probe range request failed", exc_info=True)
            last_err = exc
            if getattr(exc, "status", None) is not None:
                break  # the CDN refused: a larger window gets the same answer
            continue

        extent = _sidx_extent(data)
        if extent is None or extent[1] >= len(data):
            # Need a larger window, or no sidx present.
            if len(data) < nbytes:
                break
            if extent is not None and extent[1] < _PREVIEW_PROBE_SIZES[-1]:
                # The index starts in this window: ask for exactly all of it.
                windows = [extent[1] + 1]
            continue

        sidx_start, sidx_end = extent
        if sidx_start <= 0:
            raise RuntimeError("Invalid sidx offset in MP4 probe")
        init_range = f"0-{sidx_start - 1}"
        index_range = f"{sidx_start}-{sidx_end}"
        parsed = parse_sidx(data, sidx_start)
        parsed["head"] = data[: sidx_end + 1]
        return init_range, index_range, parsed

    if last_err is not None:
        raise RuntimeError(f"MP4 range probe failed: {last_err}") from last_err
    raise RuntimeError("MP4 stream has no sidx index (cannot build DASH)")


_EBML_SEGMENT = 0x18538067
_EBML_INFO = 0x1549A966
_EBML_CUES = 0x1C53BB6B
_EBML_CLUSTER = 0x1F43B675
_EBML_TIMECODE_SCALE = 0x2AD7B1
_EBML_DURATION = 0x4489


def _ebml_header(data: bytes, pos: int) -> tuple[int, int | None, int] | None:
    """Read an element header at ``pos``.

    Returns (id, size, header_len); size is None when the size is "unknown".
    None when the window ends inside the header or the bytes are not EBML.
    """
    if pos >= len(data):
        return None
    first = data[pos]
    id_len = 9 - first.bit_length() if first else 9
    if id_len > 4 or pos + id_len >= len(data):
        return None
    elem_id = int.from_bytes(data[pos : pos + id_len], "big")
    size_pos = pos + id_len
    first = data[size_pos]
    size_len = 9 - first.bit_length() if first else 9
    if size_len > 8 or size_pos + size_len > len(data):
        return None
    raw = int.from_bytes(data[size_pos : size_pos + size_len], "big")
    value = raw & ((1 << (7 * size_len)) - 1)
    unknown = value == (1 << (7 * size_len)) - 1
    return elem_id, (None if unknown else value), id_len + size_len


def _webm_info_duration(body: bytes) -> float | None:
    """Duration in seconds from an Info element body, None when absent."""
    scale = 1_000_000
    duration: float | None = None
    pos = 0
    while (head := _ebml_header(body, pos)) is not None:
        elem_id, size, head_len = head
        if size is None:
            break
        if pos + head_len + size > len(body):
            return None
        raw = body[pos + head_len : pos + head_len + size]
        if elem_id == _EBML_TIMECODE_SCALE:
            if size > 8:
                return None
            scale = int.from_bytes(raw, "big")
        elif elem_id == _EBML_DURATION and size in (4, 8):
            duration = struct.unpack(">f" if size == 4 else ">d", raw)[0]
        pos += head_len + size
    if duration is None:
        return None
    seconds = duration * scale / 1e9
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _find_webm_ranges(data: bytes) -> tuple[str, str, float | None] | None:
    """Locate the init and index (Cues) byte ranges in a WebM header window.

    Returns (init_range, index_range, duration_sec), or None when ``data`` ends
    before the Cues header (ask for a larger window). Raises RuntimeError when
    a Cluster comes first, i.e. the file has no Cues up front.
    """
    pos = 0
    in_segment = False
    duration: float | None = None
    while (head := _ebml_header(data, pos)) is not None:
        elem_id, size, head_len = head
        if elem_id == _EBML_CLUSTER:
            raise RuntimeError("WebM stream has no Cues index (cannot build DASH)")
        if elem_id == _EBML_CUES:
            if size is None or pos <= 0:
                raise RuntimeError("Invalid Cues element in WebM probe")
            return f"0-{pos - 1}", f"{pos}-{pos + head_len + size - 1}", duration
        if elem_id == _EBML_SEGMENT and not in_segment:
            in_segment = True
            pos += head_len
            continue
        if size is None:
            raise RuntimeError("WebM element of unknown size before Cues")
        end = pos + head_len + size
        if elem_id == _EBML_INFO and end <= len(data):
            duration = _webm_info_duration(data[pos + head_len : end])
        pos = end
    return None


def _probe_webm_ranges(
    direct_url: str, headers: dict[str, str]
) -> tuple[str, str, dict[str, Any]]:
    """Probe a WebM file for initRange and indexRange (the Cues element).

    Same return shape as _probe_mp4_ranges; there is no sidx, so the info has
    no timescale or segment boundaries. Only the header of the Cues element has
    to be inside the window, so the smallest one does however long the video.
    """
    last_err: Exception | None = None
    for nbytes in _probe_windows(None):
        try:
            data = _fetch_probe_window(direct_url, headers, nbytes)
        except UnsafeUrlError:
            raise
        except Exception as exc:
            logger.debug("preview probe range request failed", exc_info=True)
            last_err = exc
            if getattr(exc, "status", None) is not None:
                break  # the CDN refused: a larger window gets the same answer
            continue

        found = _find_webm_ranges(data)
        if found is None:
            if len(data) < nbytes:
                break
            continue

        init_range, index_range, duration = found
        # The Cues may run past the window: only what is whole is kept.
        cues_end = int(index_range.split("-")[1])
        head_end = cues_end if cues_end < len(data) else int(init_range.split("-")[1])
        info: dict[str, Any] = {
            "timescale": 0,
            "earliest_presentation_time": 0,
            "duration_sec": duration,
            "boundaries": [],
            "head": data[: head_end + 1],
        }
        return init_range, index_range, info

    if last_err is not None:
        raise RuntimeError(f"WebM range probe failed: {last_err}") from last_err
    raise RuntimeError("WebM stream has no Cues index (cannot build DASH)")


def _bandwidth_bps(fmt: dict[str, Any], *, kind: str) -> int:
    """Approximate peak bitrate for DASH @bandwidth (yt-dlp tbr is average)."""
    avg = 0
    for key in ("tbr", "vbr", "abr"):
        val = fmt.get(key)
        if val is None:
            continue
        try:
            # yt-dlp tbr is kbps.
            avg = max(1, int(float(val) * 1000))
            break
        except TypeError, ValueError:
            continue
    if avg <= 0:
        filesize = fmt.get("filesize") or fmt.get("filesize_approx")
        duration = fmt.get("duration")  # rarely on format
        if filesize and duration:
            with contextlib.suppress(TypeError, ValueError, ZeroDivisionError):
                avg = max(1, int(int(filesize) * 8 / float(duration)))
    if avg <= 0:
        avg = 1_000_000 if kind == "video" else 128_000
    pad = 1.4 if kind == "video" else 1.1
    return max(1, int(avg * pad))


def _codecs_string(fmt: dict[str, Any], *, kind: str) -> str:
    if kind == "video":
        vcodec = str(fmt.get("vcodec") or "avc1.4D401F")
        if _video_codec_family(vcodec) == "vp09":
            if vcodec.lower().startswith("vp09."):
                return vcodec
            width = int(fmt.get("width") or 0)
            height = int(fmt.get("height") or 0)
            fps = float(fmt.get("fps") or 30)
            return f"vp09.00.{vp9_level(width, height, fps):02d}.08"
        return vcodec
    return str(fmt.get("acodec") or "mp4a.40.2")


def _build_representation(
    fmt: dict[str, Any],
    info: dict[str, Any],
    *,
    kind: str,
) -> dict[str, Any]:
    """The representation of one format, its byte ranges read from the file."""
    direct = str(fmt.get("url") or "")
    if not direct:
        raise RuntimeError("Adaptive format has no URL")
    headers = _format_http_headers(fmt, info)
    _wait_until_available(fmt)
    if _is_webm(fmt, kind):
        init_range, index_range, sidx = _probe_webm_ranges(direct, headers)
    else:
        init_range, index_range, sidx = _probe_mp4_ranges(
            direct, headers, duration=info.get("duration")
        )
    return _representation(fmt, info, kind, init_range, index_range, sidx)


def _listed_representation(
    fmt: dict[str, Any], info: dict[str, Any], *, kind: str
) -> dict[str, Any] | None:
    """The representation of a format whose byte ranges YouTube listed.

    None for one that has to be probed: nothing was listed, or its address
    does not work yet, which the probe waits for (``seconds_until_available``).
    """
    listed = fmt.get(LISTED_KEY)
    if not listed or not fmt.get("url") or seconds_until_available(fmt) > 0:
        return None
    index = {
        # What only the index itself says. YouTube's files start at 0, and a
        # player reads the rest from the index.
        "timescale": 0,
        "earliest_presentation_time": 0,
        "boundaries": [],
        "duration_sec": listed["duration"],
    }
    return _representation(fmt, info, kind, listed["init"], listed["index"], index)


def _is_webm(fmt: dict[str, Any], kind: str) -> bool:
    return kind == "video" and fmt.get("_codec_family") == "vp09"


def _representation(
    fmt: dict[str, Any],
    info: dict[str, Any],
    kind: str,
    init_range: str,
    index_range: str,
    sidx: dict[str, Any],
) -> dict[str, Any]:
    itag = str(fmt.get("format_id") or fmt.get("format") or "")
    if not itag:
        raise RuntimeError("Adaptive format missing format_id")

    webm = _is_webm(fmt, kind)
    mime = "audio/mp4" if kind == "audio" else "video/webm" if webm else "video/mp4"
    codecs = _codecs_string(fmt, kind=kind)
    family = fmt.get("_codec_family") or _video_codec_family(codecs) or "unknown"
    rep: dict[str, Any] = {
        "itag": itag,
        "kind": kind,
        "direct_url": str(fmt["url"]),
        "http_headers": _format_http_headers(fmt, info),
        "content_type": mime,
        "mime_type": mime,
        "codecs": codecs,
        "codec_family": family if kind == "video" else "audio",
        "bandwidth": _bandwidth_bps(fmt, kind=kind),
        "init_range": init_range,
        "index_range": index_range,
        "timescale": int(sidx["timescale"]),
        "earliest_presentation_time": int(sidx["earliest_presentation_time"]),
        "duration_sec": float(sidx["duration_sec"]) if sidx["duration_sec"] else None,
        "boundaries": list(sidx["boundaries"]),
    }
    head = sidx.get("head")
    if isinstance(head, bytes) and 0 < len(head) <= HEAD_MAX_BYTES:
        rep["head"] = head
    if kind == "video":
        rep["width"] = int(fmt.get("width") or 0) or None
        rep["height"] = int(fmt.get("height") or 0) or None
        fps = fmt.get("fps")
        try:
            rep["fps"] = int(float(fps)) if fps is not None else None
        except TypeError, ValueError:
            rep["fps"] = None
    else:
        channels = fmt.get("audio_channels") or 2
        try:
            rep["audio_channels"] = int(channels)
        except TypeError, ValueError:
            rep["audio_channels"] = 2
        asr = fmt.get("asr")
        try:
            rep["audio_sampling_rate"] = int(asr) if asr else None
        except TypeError, ValueError:
            rep["audio_sampling_rate"] = None
        lang = fmt.get("language") or fmt.get("lang") or info.get("language")
        rep["lang"] = str(lang) if lang else "und"
    return rep


def _without_manifests(opts: dict[str, Any]) -> dict[str, Any]:
    """``opts`` for a YouTube lookup that leaves the HLS and DASH manifests alone.

    yt-dlp downloads both to list their formats, which takes from a few tenths
    of a second to over a second per video. A finished video is played and
    downloaded from its plain file formats, which the lookup has without them.
    """
    args = dict(opts.get("extractor_args") or {})
    args["youtube"] = {**(args.get("youtube") or {}), "skip": ["hls", "dash"]}
    return {**opts, "extractor_args": args}


def _needs_manifests(info: dict[str, Any]) -> bool:
    """True when a lookup made without the manifests is not enough for a video.

    A live broadcast plays from its HLS manifest, one that has just ended has
    no file formats yet, and any other video is read in full unless it came
    back with what its stream is built from: separate video and audio files.
    Then the manifests have nothing a download would pick that those lack.
    """
    if info.get("is_live") is True or info.get("live_status") in (
        "is_live",
        "post_live",
        "is_upcoming",
    ):
        return True
    videos, audios = _pick_adaptive_formats(info)
    return not (videos and audios)


#: How long a video found live is looked up in full straight away.
_KNOWN_LIVE_SEC = 12 * 3600.0


def _known_live(url: str) -> bool:
    """True for a video that is live as far as Horde knows: an earlier lookup
    said so, or it is a followed channel's broadcast in the live directory.

    A lookup without the manifests cannot be answered for a live video, so
    this saves it the wasted first try (on every refresh of its addresses too).
    """
    from ..context import current

    try:
        ctx = current()
    except RuntimeError:
        return False  # no app context: a script or a unit test
    with _preview_stream_lock:
        until = ctx.caches.setdefault("preview_live_urls", {}).get(url, 0.0)
    if until > time.time():
        return True
    video_id = youtube_video_id(url)
    return any(
        state.broadcast is not None and state.broadcast.video_id == video_id
        for state in ctx.live.directory.live()
    )


def _remember_live(url: str) -> None:
    from ..context import current

    try:
        ctx = current()
    except RuntimeError:
        return  # no app context: a script or a unit test
    now = time.time()
    with _preview_stream_lock:
        memo: dict[str, float] = ctx.caches.setdefault("preview_live_urls", {})
        memo[url] = now + _KNOWN_LIVE_SEC
        if len(memo) > 256:
            for key in [k for k, until in memo.items() if until <= now]:
                del memo[key]


class _StepLogger(QuietYtdlpLogger):
    """Notes when yt-dlp announced each step of a lookup ("Downloading
    webpage", "Downloading … player API JSON"), so a slow one can be told from
    the server log: where the time went, not only how much."""

    def __init__(self) -> None:
        super().__init__()
        self.steps: list[tuple[float, str]] = []

    def debug(self, msg: str) -> None:
        if msg.startswith("[") and len(self.steps) < 24:
            self.steps.append((time.monotonic(), msg.split(": ", 1)[-1][:60]))


def _log_lookup_steps(url: str, started: float, steps: list[tuple[float, str]]) -> None:
    if not steps:
        return  # answered from the cache
    logger.info(
        "Stream lookup steps for %s: %s | done +%.2fs",
        url,
        " | ".join(f"+{at - started:.2f}s {what}" for at, what in steps),
        time.monotonic() - started,
    )


def _extract_preview_info(
    url: str,
    *,
    force: bool = False,
    priority: int = EXTRACT_PRIORITY_INTERACTIVE,
    js: bool = False,
) -> dict[str, Any]:
    """Look a video up to stream it; ``js`` asks with YouTube's JS client."""
    step_logger = _StepLogger()
    started = time.monotonic()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "logger": step_logger,
        "extractor_args": youtube_extractor_args(),
        # Somebody is waiting to watch this. yt-dlp's defaults (20 s for an
        # unresponsive host, four tries) made a stalled YouTube request an
        # 80 s wait; a request that answers at all does so within a second.
        # The PO token provider keeps its own, longer limit.
        "socket_timeout": 8,
        "extractor_retries": 1,
    }
    if js:
        opts = with_js_client(opts)
    # Share cache with download-preview when possible (same URL). A YouTube
    # video is first read without its manifests, and in full only when that is
    # not enough (``_needs_manifests``); the cache holds the answer that was.
    light = youtube_video_id(url) is not None and not _known_live(url)
    try:
        info = _as_info(
            extract_info_gated(
                url,
                _without_manifests(opts) if light else opts,
                cache_key=url,
                force=force,
                priority=priority,
                full_opts=opts if light else None,
                needs_full=_needs_manifests if light else None,
            )
        )
    except Exception as exc:
        if is_members_only_error(exc):
            _purge_members_only_url(url)
            raise MembersOnlyError("Members-only video — skipped") from exc
        raise
    if is_members_only_entry(info) and not extract_has_media(info):
        yt_id = info.get("id")
        if yt_id:
            _purge_members_only_yt_id(str(yt_id))
        else:
            _purge_members_only_url(url)
        raise MembersOnlyError("Members-only video — skipped")
    if info.get("_type") == "playlist" or (
        info.get("entries") is not None and not info.get("formats")
    ):
        raise ValueError("Playlists cannot be preview-streamed")
    _log_lookup_steps(url, started, step_logger.steps)
    if info.get("is_live") is True or info.get("live_status") == "is_live":
        _remember_live(url)
    return info


def _subtitle_entry_vtt_url(entries: list[Any]) -> str | None:
    """Pick a VTT URL from a yt-dlp subtitle format list for one language."""
    import urllib.parse

    if not isinstance(entries, list):
        return None
    chosen: dict[str, Any] | None = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        url = entry.get("url")
        if not url:
            continue
        if str(entry.get("ext") or "").lower() == "vtt":
            return str(url)
        if chosen is None:
            chosen = entry
    if chosen is None:
        return None
    url = str(chosen["url"])
    if str(chosen.get("ext") or "").lower() == "vtt":
        return url
    # YouTube timedtext honors fmt=vtt even when yt-dlp listed json3/srv3/etc.
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
    query["fmt"] = ["vtt"]
    return urllib.parse.urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urllib.parse.urlencode(query, doseq=True),
            parts.fragment,
        )
    )


def _normalize_lang(lang: str) -> str:
    """Collapse ``en-US`` / ``en-orig`` style codes to a base language tag."""
    return lang.split("-")[0].lower()


def _collect_preview_subtitles(info: dict[str, Any]) -> list[dict[str, Any]]:
    """English caption tracks from yt-dlp info; manual wins over auto."""
    by_lang: dict[str, dict[str, Any]] = {}
    for source_key, is_auto in (("subtitles", False), ("automatic_captions", True)):
        bucket = info.get(source_key) or {}
        if not isinstance(bucket, dict):
            continue
        for raw_lang, entries in bucket.items():
            lang = _normalize_lang(str(raw_lang or ""))
            if lang != "en":
                continue
            # Manual is walked first; skip once a lang is claimed.
            if lang in by_lang:
                continue
            url = _subtitle_entry_vtt_url(entries)
            if not url:
                continue
            by_lang[lang] = {"lang": lang, "auto": is_auto, "url": url}
    return list(by_lang.values())


def list_preview_subtitles(url: str, *, force: bool = False) -> list[dict[str, Any]]:
    """Return [{lang, auto}] for English captions available on a stream URL."""
    info = _extract_preview_info(url, force=force)
    return [
        {"lang": t["lang"], "auto": t["auto"]} for t in _collect_preview_subtitles(info)
    ]


def resolve_preview_subtitle(
    url: str, lang: str, *, force: bool = False
) -> dict[str, Any]:
    """Resolve a proxied caption track: {direct_url, http_headers, lang, auto}."""
    wanted = _normalize_lang(lang)
    info = _extract_preview_info(url, force=force)
    track = next(
        (t for t in _collect_preview_subtitles(info) if t["lang"] == wanted),
        None,
    )
    if track is None:
        raise KeyError(f"No subtitle track for language {lang!r}")
    headers = dict(info.get("http_headers") or {})
    return {
        "direct_url": track["url"],
        "http_headers": {str(k): str(v) for k, v in headers.items()},
        "lang": track["lang"],
        "auto": track["auto"],
    }


def _max_adaptive_height(info: dict[str, Any]) -> int | None:
    videos, _ = _pick_adaptive_formats(info)
    if not videos:
        return None
    heights = [int(v.get("height") or 0) for v in videos if v.get("height")]
    return max(heights) if heights else None


def _boundaries_aligned(
    reps: list[dict[str, Any]], *, tolerance_sec: float = 1.0 / 30.0
) -> bool:
    """True when all representations share subsegment boundaries within tol."""
    if len(reps) < 2:
        return True
    ref = reps[0].get("boundaries") or []
    if len(ref) < 2:
        return False
    for other in reps[1:]:
        bounds = other.get("boundaries") or []
        if len(bounds) != len(ref):
            return False
        for a, b in zip(ref, bounds, strict=False):
            if abs(float(a) - float(b)) > tolerance_sec:
                return False
    return True


def _attr(value: Any) -> str:
    """``value`` as a quoted XML attribute value (quotes escaped too)."""
    return quoteattr(str(value))


def _media_base_url(token: str, itag: str) -> str:
    """The proxied BaseURL for one representation, as XML element text."""
    return xml_escape(
        public_path(
            f"/api/preview/media?token={quote(token, safe='')}"
            f"&itag={quote(itag, safe='')}"
        )
    )


def _segment_base_xml(rep: dict[str, Any]) -> list[str]:
    init_r = _attr(rep["init_range"])
    index_r = _attr(rep["index_range"])
    attrs = [f"indexRange={index_r}", 'indexRangeExact="true"']
    timescale = int(rep.get("timescale") or 0)
    ept = int(rep.get("earliest_presentation_time") or 0)
    if timescale > 0 and ept > 0:
        attrs.append(f'timescale="{timescale}"')
        attrs.append(f'presentationTimeOffset="{ept}"')
    return [
        f"<SegmentBase {' '.join(attrs)}>",
        f"<Initialization range={init_r}/>",
        "</SegmentBase>",
    ]


#: More sheets than this is not a storyboard we want the browser to page through.
_MAX_STORYBOARD_SHEETS = 2000


def _storyboard(info: dict[str, Any]) -> dict[str, Any] | None:
    """YouTube's seek-preview sprite sheets for a finished video, if it has them.

    yt-dlp lists them as ``storyboard`` formats: each fragment is one sheet of
    ``columns`` x ``rows`` tiles, frames evenly spread at ``fps`` per second.
    The sharpest one is kept. A live broadcast has none.
    """
    duration = info.get("duration")
    best: dict[str, Any] | None = None
    for fmt in info.get("formats") or []:
        if not isinstance(fmt, dict) or fmt.get("format_note") != "storyboard":
            continue
        fragments = fmt.get("fragments") or []
        sheets = [f.get("url") for f in fragments if isinstance(f, dict)]
        if (
            not sheets
            or len(sheets) > _MAX_STORYBOARD_SHEETS
            or not all(isinstance(u, str) and u.startswith("https://") for u in sheets)
            or not all(
                fmt.get(k) for k in ("width", "height", "columns", "rows", "fps")
            )
        ):
            continue
        if best is None or int(fmt["width"]) > int(best["width"]):
            best = {**fmt, "sheets": sheets}
    if best is None or not duration:
        return None
    fps = float(best["fps"])
    return {
        "tile_width": int(best["width"]),
        "tile_height": int(best["height"]),
        "columns": int(best["columns"]),
        "rows": int(best["rows"]),
        "interval_sec": 1.0 / fps,
        "count": max(1, round(fps * float(duration))),
        "sheets": best["sheets"],
    }


def _meta_cache() -> dict[str, tuple[float, dict[str, Any]]]:
    """Finished videos' details by URL: ``(expires at, details)``."""
    from ..context import current

    cache: dict[str, tuple[float, dict[str, Any]]] = current().caches.setdefault(
        "preview_meta", {}
    )
    return cache


def _cached_meta(url: str) -> dict[str, Any] | None:
    with _preview_stream_lock:
        cached = _meta_cache().get(url)
    if cached is None or cached[0] <= time.time():
        return None
    return dict(cached[1])


def _remember_meta(url: str, meta: dict[str, Any]) -> None:
    with _preview_stream_lock:
        cache = _meta_cache()
        cache[url] = (time.time() + _PREVIEW_META_TTL_SEC, dict(meta))
        if len(cache) > _PREVIEW_META_CACHE_MAX:
            for key, _ in sorted(cache.items(), key=lambda item: item[1][0])[:16]:
                cache.pop(key, None)


def _published_at(info: dict[str, Any]) -> datetime | None:
    """yt-dlp's ``timestamp`` (epoch seconds) as UTC; None when absent or unusable."""
    raw = info.get("timestamp")
    if raw is None:
        return None
    try:
        seconds = int(raw)
    except TypeError, ValueError:
        return None
    if seconds <= 0:
        return None
    return datetime.fromtimestamp(seconds, UTC)


def extract_stream_preview_meta(
    url: str, *, priority: int = EXTRACT_PRIORITY_INTERACTIVE
) -> dict[str, Any]:
    """Metadata for the in-app preview page (includes description for chapters).

    A finished video's are kept for ``_PREVIEW_META_TTL_SEC``, so opening it
    again soon (or after a hover warm-up) asks YouTube nothing. A live,
    upcoming or just-ended broadcast is looked up every time: its state changes.
    """
    cached = _cached_meta(url)
    if cached is not None:
        return cached
    info = _extract_preview_info(url, priority=priority)
    if info.get("is_live") is not True and info.get("live_status") != "is_live":
        # The player asks for the manifest next. Its build starts here, before
        # the details are put together and the caller reads the library: on a
        # busy server that is a few tenths of a second of head start.
        prebuild_manifest(url)
    preview_height = _max_adaptive_height(info)
    if preview_height is None:
        fmt = _pick_progressive_format(info)
        preview_height = int(fmt["height"]) if fmt and fmt.get("height") else None
    view_count = info.get("view_count")
    if view_count is not None:
        try:
            view_count = int(view_count)
        except TypeError, ValueError:
            view_count = None
    duration = info.get("duration")
    if duration is not None:
        try:
            duration = float(duration)
        except TypeError, ValueError:
            duration = None
    source = info.get("webpage_url") or info.get("original_url") or url
    subtitles = [
        {"lang": t["lang"], "auto": t["auto"]} for t in _collect_preview_subtitles(info)
    ]
    meta = {
        "id": info.get("id"),
        "title": info.get("title"),
        "channel": info.get("uploader") or info.get("channel"),
        "channel_url": info.get("uploader_url") or info.get("channel_url"),
        # Its @handle and its /channel/UC… address (parental.check_stream_meta).
        "channel_urls": [
            u for u in (info.get("uploader_url"), info.get("channel_url")) if u
        ],
        "thumbnail_url": _best_thumbnail_url(info, info.get("id")),
        "description": info.get("description"),
        "duration": duration,
        "view_count": view_count,
        "published_at": _published_at(info),
        "source_url": source,
        "preview_height": preview_height,
        "available_presets": _available_presets(info),
        "subtitles": subtitles,
        "is_live": info.get("is_live") is True or info.get("live_status") == "is_live",
        "was_live": info.get("was_live") is True
        or info.get("live_status") in ("was_live", "post_live"),
        "live_status": entry_live_status(info),
        "storyboard": _storyboard(info),
    }
    if not meta["is_live"] and info.get("live_status") in (
        None,
        "not_live",
        "was_live",
    ):
        _remember_meta(url, meta)
    return meta


def manifest_without_lookup(url: str) -> dict[str, Any] | None:
    """``url``'s manifest session, built if need be from its cached lookup.

    None when only asking YouTube again could give one.
    """
    with _preview_stream_lock:
        built = _preview_manifest_by_url.get(url)
        if built and built.get("expires_at", 0) > time.time() + 60:
            return dict(built)
    return None if cached_info(url) is None else resolve_preview_manifest(url)


def prebuild_manifest(url: str) -> None:
    """Start building ``url``'s manifest now, when its lookup has just been made.

    The player asks for the manifest only after the page has the video's
    details, so building it from here on runs alongside that instead of after
    it. Without a cached lookup nothing happens (the manifest request
    makes its own), and a build already under way or done is left alone.
    """
    if cached_info(url) is None:
        return
    with _preview_stream_lock:
        if url in _preview_manifest_by_url or url in _preview_refresh_inflight:
            return
    if not _prebuild_slots.acquire(blocking=False):
        return  # enough under way: this one's manifest request builds it

    def build() -> None:
        try:
            # Still cached: a build from here must not start a lookup of its own.
            if cached_info(url) is not None:
                resolve_preview_manifest(url)
        except Exception:
            # The player's own manifest request reports what is wrong.
            logger.debug("preview manifest prebuild failed", exc_info=True)
        finally:
            _prebuild_slots.release()

    threading.Thread(target=build, name="preview-prebuild", daemon=True).start()


def resolve_preview_stream(url: str, *, force: bool = False) -> dict[str, Any]:
    """Resolve a short-lived progressive media URL for proxy streaming.

    Returns dict with direct_url, http_headers, height, content_type, expires_at.
    Kept as a fallback for clients that cannot play DASH.
    """
    now = time.time()
    if not force:
        with _preview_stream_lock:
            cached = _preview_stream_cache.get(url)
            if cached and cached.get("expires_at", 0) > now + 15:
                return dict(cached)

    with _preview_extract_sem:
        # Re-check cache after waiting for the semaphore.
        if not force:
            with _preview_stream_lock:
                cached = _preview_stream_cache.get(url)
                if cached and cached.get("expires_at", 0) > now + 15:
                    return dict(cached)

        info = _extract_preview_info(url, force=force)
        fmt = _pick_progressive_format(info)
        if fmt is None:
            raise RuntimeError("No progressive preview format available for this video")
        direct = fmt.get("url")
        if not direct:
            raise RuntimeError("Preview format has no URL")

        headers = _format_http_headers(fmt, info)
        ext = str(fmt.get("ext") or "mp4")
        content_type = {
            "mp4": "video/mp4",
            "webm": "video/webm",
            "mkv": "video/x-matroska",
        }.get(ext, "video/mp4")

        entry = {
            "direct_url": str(direct),
            "http_headers": headers,
            "height": int(fmt["height"]) if fmt.get("height") else None,
            "content_type": content_type,
            "expires_at": now + _PREVIEW_CACHE_TTL_SEC,
            # The proxy waits for it (``seconds_until_available``), holding no lock.
            "available_at": fmt.get("available_at"),
        }
        with _preview_stream_lock:
            _preview_stream_cache[url] = entry
            # Bound cache size.
            if len(_preview_stream_cache) > 64:
                oldest = sorted(
                    _preview_stream_cache.items(),
                    key=lambda item: item[1].get("expires_at", 0),
                )[:16]
                for key, _ in oldest:
                    _preview_stream_cache.pop(key, None)
        return dict(entry)


def _trim_manifest_cache_locked() -> None:
    """Drop sessions once there are too many: unplayed ones first, then the
    least recently used.

    Hover warm-ups build manifests that no player may ever use, while a stream
    plays or sits paused. A session a player has fetched media from (playing,
    or paused and so fetching nothing) must outlast them, so those that never
    served media go first. Least recently used, not soonest to expire, among
    the rest.
    """
    if len(_preview_manifest_by_url) <= 48:
        return
    oldest = sorted(
        _preview_manifest_by_url.items(),
        key=lambda item: (bool(item[1].get("played")), item[1].get("used_at", 0)),
    )[:16]
    for key, entry in oldest:
        _preview_manifest_by_url.pop(key, None)
        token = entry.get("token")
        if token:
            _preview_manifest_by_token.pop(str(token), None)


def _store_manifest_entry(url: str, entry: dict[str, Any]) -> None:
    entry["used_at"] = time.time()
    with _preview_stream_lock:
        old = _preview_manifest_by_url.get(url)
        if old and old.get("token") and old["token"] != entry.get("token"):
            _preview_manifest_by_token.pop(str(old["token"]), None)
        _preview_manifest_by_url[url] = entry
        _preview_manifest_by_token[str(entry["token"])] = entry
        _trim_manifest_cache_locked()


def _essential_jobs(jobs: list[tuple[str, dict[str, Any]]]) -> set[int]:
    """The formats a manifest waits for however long they take (by index):
    every audio track and the tallest video of each codec."""
    essential: set[int] = set()
    tallest: dict[str, int] = {}
    for index, (kind, fmt) in enumerate(jobs):
        if kind != "video":
            essential.add(index)
            continue
        family = str(fmt.get("_codec_family") or "")
        best = tallest.get(family)
        if best is None or int(fmt.get("height") or 0) > int(
            jobs[best][1].get("height") or 0
        ):
            tallest[family] = index
    return essential | set(tallest.values())


def _probe_representations(
    jobs: list[tuple[str, dict[str, Any]]],
    info: dict[str, Any],
    *,
    wait_for_all: bool = False,
    on_late: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[Exception]]:
    """Probe every (kind, format) at once: the representations by itag, and
    the errors of the formats that could not be probed.

    It does not wait for every answer (see ``_PREVIEW_PROBE_GRACE_SHARE``).
    When the wait is over, a format a player can do without is left out. One
    it cannot do without (``_essential_jobs``) is asked for twice from the
    start, and once more when the wait is over, each on its own connection: a
    request the CDN is slow to answer is usually overtaken by another. Tries nobody waits for end on their own; a
    left-out format's representation goes to ``on_late`` when it does answer.

    ``wait_for_all`` makes every format one it cannot do without: a session
    being refreshed must come back with the formats its player is using.
    """
    reps: dict[str, dict[str, Any]] = {}
    errors: list[Exception] = []
    essential = set(range(len(jobs))) if wait_for_all else _essential_jobs(jobs)
    open_jobs = set(range(len(jobs)))
    # URLs that do not work yet (``seconds_until_available``) are waited for
    # inside the probe; that wait is not lateness.
    started = time.monotonic() + max(
        (seconds_until_available(fmt) for _, fmt in jobs), default=0.0
    )
    pool = ThreadPoolExecutor(
        max_workers=min(_PREVIEW_PROBE_WORKERS, max(1, len(jobs) + len(essential))),
        thread_name_prefix="preview-probe",
    )

    def submit(index: int) -> Future[dict[str, Any]]:
        kind, fmt = jobs[index]
        return pool.submit(_build_representation, fmt, info, kind=kind)

    try:
        running = {submit(index): index for index in range(len(jobs))}
        if not wait_for_all:
            # The manifest cannot go out without these, and one slow answer
            # among them is common: two tries each from the start, first wins.
            for index in sorted(essential):
                running[submit(index)] = index
        give_up_at: float | None = None
        asked_again = False
        late: set[int] = set()
        while open_jobs:
            timeout = None
            if give_up_at is not None and not asked_again:
                timeout = max(0.0, give_up_at - time.monotonic())
            done, _ = wait(running, timeout=timeout, return_when=FIRST_COMPLETED)
            if not done:
                # The wait is over: go on only for what a player cannot do without.
                late = open_jobs - essential
                open_jobs &= essential
                asked_again = True
                for index in sorted(open_jobs):
                    running[submit(index)] = index
                continue
            for future in done:
                index = running.pop(future)
                if index not in open_jobs:
                    continue  # its other try answered first, or it was let go
                try:
                    rep = future.result()
                except Exception as exc:
                    if index in running.values():
                        continue  # its other try is still running
                    errors.append(exc)
                    logger.warning("Preview probe failed", exc_info=exc)
                else:
                    reps[rep["itag"]] = rep
                open_jobs.discard(index)
            # Answers, not failures: a burst of quick refusals is no measure
            # of how long a working probe takes.
            if give_up_at is None and len(reps) * 2 >= len(jobs):
                elapsed = max(0.0, time.monotonic() - started)
                give_up_at = time.monotonic() + max(
                    _PREVIEW_PROBE_GRACE_MIN_SEC, elapsed * _PREVIEW_PROBE_GRACE_SHARE
                )
        if on_late is not None:
            for future, index in running.items():
                if index in late:
                    future.add_done_callback(_hand_on_late(on_late))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return reps, errors


def _hand_on_late(
    on_late: Callable[[dict[str, Any]], None],
) -> Callable[[Future[dict[str, Any]]], None]:
    """A done-callback giving a late probe's representation to ``on_late``."""

    def done(future: Future[dict[str, Any]]) -> None:
        if future.cancelled():
            return
        try:
            rep = future.result()
        except Exception:
            logger.debug("late preview probe failed", exc_info=True)
            return
        on_late(rep)

    return done


def _build_manifest_entry(
    url: str, info: dict[str, Any], *, wait_for_all: bool = False
) -> dict[str, Any]:
    videos, audios = _pick_adaptive_formats(info)
    if not videos or not audios:
        raise RuntimeError("No adaptive formats available for DASH preview")

    # Probe representations concurrently; extract semaphore already released.
    jobs: list[tuple[str, dict[str, Any]]] = [("video", fmt) for fmt in videos] + [
        ("audio", fmt) for fmt in audios
    ]
    # A format left out for answering late joins the session when it does
    # answer, so only the player that opened the video first can miss it.
    late: list[dict[str, Any]] = []
    stored: dict[str, dict[str, Any]] = {}

    def add_late(rep: dict[str, Any]) -> None:
        with _preview_stream_lock:
            entry = stored.get("entry")
            if entry is None:
                late.append(rep)
            else:
                # A new dict: a manifest being written reads the old one.
                entry["formats"] = {**entry["formats"], rep["itag"]: rep}

    started = time.monotonic()
    reps: dict[str, dict[str, Any]] = {}
    unlisted = jobs
    if not wait_for_all and _trusts_listed_ranges():
        # A refresh probes instead: the CDN has just refused this session's
        # addresses, and only asking shows whether the new ones work.
        unlisted = []
        for kind, fmt in jobs:
            rep = _listed_representation(fmt, info, kind=kind)
            if rep is None:
                unlisted.append((kind, fmt))
            else:
                reps[rep["itag"]] = rep
    errors: list[Exception] = []
    if unlisted:
        probed, errors = _probe_representations(
            unlisted, info, wait_for_all=wait_for_all, on_late=add_late
        )
        reps.update(probed)
    logger.info(
        "Preview manifest has %d of %d formats after %.2fs (%d listed by YouTube) "
        "for %s",
        len(reps),
        len(jobs),
        time.monotonic() - started,
        len(jobs) - len(unlisted),
        url,
    )

    video_reps = [r for r in reps.values() if r.get("kind") == "video"]
    audio_reps = [r for r in reps.values() if r.get("kind") == "audio"]
    if not video_reps or not audio_reps:
        detail = f": {errors[0]}" if errors else ""
        raise RuntimeError(f"No adaptive formats available for DASH preview{detail}")

    # Prefer exact sidx-derived duration over yt-dlp's rounded seconds.
    sidx_durs = [
        float(r["duration_sec"]) for r in reps.values() if r.get("duration_sec")
    ]
    duration_f = max(sidx_durs) if sidx_durs else None
    if duration_f is None:
        duration = info.get("duration")
        try:
            duration_f = float(duration) if duration is not None else None
        except TypeError, ValueError:
            duration_f = None

    heights = [int(r["height"]) for r in video_reps if r.get("height")]
    max_height = max(heights) if heights else None

    entry: dict[str, Any] = {
        "token": secrets.token_urlsafe(18),
        "source_url": url,
        "duration": duration_f,
        "max_height": max_height,
        "formats": reps,
        "extracted_at": time.time(),
        "expires_at": time.time() + _PREVIEW_MANIFEST_TTL_SEC,
    }
    with _preview_stream_lock:
        stored["entry"] = entry
        for rep in late:
            entry["formats"] = {**entry["formats"], rep["itag"]: rep}
    return entry


def _do_resolve_preview_manifest(
    url: str, *, force: bool = False, js: bool = False
) -> dict[str, Any]:
    """Internal resolve without single-flight wrapping."""
    now = time.time()
    if not force:
        with _preview_stream_lock:
            cached = _preview_manifest_by_url.get(url)
            if cached and cached.get("expires_at", 0) > now + 60:
                return dict(cached)

    # Hold extract semaphore only for yt-dlp; probe concurrently afterwards.
    with _preview_extract_sem:
        if not force:
            with _preview_stream_lock:
                cached = _preview_manifest_by_url.get(url)
                if cached and cached.get("expires_at", 0) > now + 60:
                    return dict(cached)
        info = _extract_preview_info(url, force=force, js=js)

    existing_token: str | None = None
    with _preview_stream_lock:
        prev = _preview_manifest_by_url.get(url)
        if prev:
            existing_token = str(prev.get("token") or "") or None

    # A refresh keeps the session a player holds: every format is waited for.
    entry = _build_manifest_entry(url, info, wait_for_all=force)
    if prev and force and not prev["formats"].keys() <= entry["formats"].keys():
        _probe_for_a_while()
    if existing_token and force:
        entry["token"] = existing_token
        entry["started"] = True  # its player is past its first request
    _store_manifest_entry(url, entry)
    with _preview_stream_lock:
        _preview_refresh_attempts.pop(url, None)
    return dict(entry)


def _resolve_shared_manifest(url: str) -> dict[str, Any]:
    """The cached manifest session, else one build per URL at a time.

    Two builds of the same URL at once would each store a new token, and the
    second evicts the first: a player holding that one gets 404s from the media
    proxy. So a request that finds a build (or a refresh) under way waits for it
    and reads the cache. When the build it waited for failed, it tries once
    itself, still one build at a time.
    """
    for _ in range(2):
        now = time.time()
        with _preview_stream_lock:
            cached = _preview_manifest_by_url.get(url)
            if cached and cached.get("expires_at", 0) > now + 60:
                cached["used_at"] = now
                return dict(cached)
            inflight = _preview_refresh_inflight.get(url)
            leader = inflight is None
            if inflight is None:
                inflight = threading.Event()
                _preview_refresh_inflight[url] = inflight
        if leader:
            try:
                return _do_resolve_preview_manifest(url, force=False)
            finally:
                with _preview_stream_lock:
                    done = _preview_refresh_inflight.pop(url, None)
                if done is not None:
                    done.set()
        if not inflight.wait(timeout=_PREVIEW_BUILD_FOLLOW_WAIT_SEC):
            raise PreviewRefreshError(
                "Preview manifest is still being built", retry_after=5
            )
    with _preview_stream_lock:
        cached = _preview_manifest_by_url.get(url)
    if cached:
        return dict(cached)
    raise PreviewRefreshError("Preview manifest build failed", retry_after=15)


def _refresh_with_js(url: str, recent: int) -> bool:
    """Whether to ask with YouTube's JS client after the media was refused.

    Its addresses were not among the refused ones (0 of 21 lookups, against 5 of
    20, 2026-12). The usual client has its turn too, should this one fail.
    """
    return (
        recent % 2 == 0
        and youtube_video_id(url) is not None
        and js_client_available()
        and not _known_live(url)
    )


def resolve_preview_manifest(
    url: str, *, force: bool = False, refused_at: float | None = None
) -> dict[str, Any]:
    """Resolve adaptive formats and return a cached manifest session.

    Concurrent force refreshes for the same URL collapse into one extraction
    (single-flight) with a short debounce so 403 storms do not queue N extracts.
    ``refused_at`` is the ``extracted_at`` of the addresses the CDN refused: when
    those are still the ones kept, they are replaced without the debounce, up to
    ``_PREVIEW_REFRESH_BURST`` times a minute.
    Builds share the same per-URL slot (see ``_resolve_shared_manifest``).
    """
    if not force:
        return _resolve_shared_manifest(url)

    now = time.time()
    with _preview_stream_lock:
        recent = [
            at
            for at in _preview_refreshed_at.get(url, [])
            if now - at < _PREVIEW_REFRESH_BURST_SEC
        ]
        cached = _preview_manifest_by_url.get(url)
        if cached:
            if refused_at is not None and cached["extracted_at"] > refused_at:
                return dict(cached)  # replaced already
            at_once = refused_at is not None and len(recent) < _PREVIEW_REFRESH_BURST
            if (
                recent
                and not at_once
                and now - recent[-1] < _PREVIEW_REFRESH_DEBOUNCE_SEC
            ):
                return dict(cached)
        inflight = _preview_refresh_inflight.get(url)
        if inflight is None:
            inflight = threading.Event()
            _preview_refresh_inflight[url] = inflight
            leader = True
        else:
            leader = False

    if not leader:
        # Wait for the in-flight refresh. Still running after the wait: the
        # cached addresses are the rejected ones, so say "try again" instead.
        if not inflight.wait(timeout=_PREVIEW_REFRESH_FOLLOW_WAIT_SEC):
            raise PreviewRefreshError(
                "Preview media refresh is still in progress", retry_after=5
            )
        with _preview_stream_lock:
            cached = _preview_manifest_by_url.get(url)
        if cached:
            return dict(cached)
        raise PreviewRefreshError(
            "Preview media refresh in progress failed",
            retry_after=15,
        )

    started = time.monotonic()
    try:
        js = refused_at is not None and _refresh_with_js(url, len(recent))
        try:
            entry = _do_resolve_preview_manifest(url, force=True, js=js)
        except Exception as exc:
            # Where YouTube refuses to answer at all, a second question is worse.
            if not js or classify_ytdlp_error(exc)[0] in (
                ERROR_KIND_BOT,
                ERROR_KIND_RATE_LIMIT,
            ):
                raise
            logger.info("The JS client's lookup failed: %s", url, exc_info=True)
            entry = _do_resolve_preview_manifest(url, force=True)
        with _preview_stream_lock:
            _preview_refreshed_at[url] = [*recent, time.time()]
        logger.info(
            "Preview media addresses refreshed in %.1fs for %s",
            time.monotonic() - started,
            url,
        )
        return entry
    except Exception as exc:
        with _preview_stream_lock:
            _preview_refresh_attempts[url] = _preview_refresh_attempts.get(url, 0) + 1
        _probe_for_a_while()
        logger.warning(
            "Preview manifest refresh failed after %.1fs for %s: %s",
            time.monotonic() - started,
            url,
            exc,
        )
        if isinstance(exc, PreviewRefreshError):
            raise
        raise PreviewRefreshError(
            f"Could not refresh preview media: {exc}",
            retry_after=15,
        ) from exc
    finally:
        with _preview_stream_lock:
            done = _preview_refresh_inflight.pop(url, None)
        if done is not None:
            done.set()


def media_refresh_in_flight(token: str) -> bool:
    """Whether another request is already building or refreshing this session's addresses.

    A request that then asks for a refresh only waits for that one: it runs no
    yt-dlp work of its own.
    """
    with _preview_stream_lock:
        session = _preview_manifest_by_token.get(token)
        url = str(session.get("source_url") or "") if session else ""
        return bool(url) and url in _preview_refresh_inflight


def build_dash_manifest(session: dict[str, Any]) -> str:
    """Build a SegmentBase DASH MPD with proxied BaseURLs.

    Video representations are emitted in one AdaptationSet per codec family
    so ABR never crosses a codec boundary mid-playback.
    """
    token = str(session["token"])
    duration = session.get("duration")
    try:
        dur = float(duration) if duration is not None else 0.0
    except TypeError, ValueError:
        dur = 0.0
    media_duration = f"PT{max(dur, 0.1):.3f}S"

    formats: dict[str, dict[str, Any]] = session.get("formats") or {}
    videos = [r for r in formats.values() if r.get("kind") == "video"]
    audios = [r for r in formats.values() if r.get("kind") == "audio"]

    # Group by codec family (av01 / avc1).
    by_family: dict[str, list[dict[str, Any]]] = {}
    for rep in videos:
        family = str(rep.get("codec_family") or "avc1")
        by_family.setdefault(family, []).append(rep)
    # AV1 first so Shaka's preferredVideoCodecs can pick it, then VP9, H.264.
    family_order = sorted(
        by_family.keys(),
        key=lambda f: (_FAMILY_ORDER.get(f, 2), f),
    )

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" '
            'profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" '
            'type="static" '
            f'mediaPresentationDuration="{media_duration}" '
            'minBufferTime="PT1.5S">'
        ),
        "<Period>",
    ]

    set_id = 0
    for family in family_order:
        family_reps = by_family[family]
        family_reps.sort(key=lambda r: int(r.get("height") or 0), reverse=True)
        mime = str(family_reps[0].get("mime_type") or "video/mp4")
        # A WebM set has no sidx boundaries, so it cannot claim alignment.
        aligned = mime == "video/mp4" and _boundaries_aligned(family_reps)
        widths = [int(r.get("width") or 0) for r in family_reps]
        heights = [int(r.get("height") or 0) for r in family_reps]
        fps_vals = [int(r["fps"]) for r in family_reps if r.get("fps")]
        align_attrs = ""
        if aligned:
            align_attrs = ' segmentAlignment="true" subsegmentAlignment="true"'
        max_w = max(widths) if widths else 0
        max_h = max(heights) if heights else 0
        max_fps = max(fps_vals) if fps_vals else 0
        extra = ""
        if max_w > 0:
            extra += f' maxWidth="{max_w}"'
        if max_h > 0:
            extra += f' maxHeight="{max_h}"'
        if max_fps > 0:
            extra += f' maxFrameRate="{max_fps}"'
        lines.append(
            f'<AdaptationSet id="{set_id}" contentType="video" '
            f'mimeType={_attr(mime)} startWithSAP="1" '
            f'subsegmentStartsWithSAP="1"{align_attrs}{extra}>'
        )
        lines.append('<Role schemeIdUri="urn:mpeg:dash:role:2011" value="main"/>')
        for rep in family_reps:
            itag = str(rep["itag"])
            codecs = str(rep.get("codecs") or "avc1.4D401F")
            bandwidth = int(rep.get("bandwidth") or 1_000_000)
            width = int(rep.get("width") or 0)
            height = int(rep.get("height") or 0)
            fps = rep.get("fps")
            attrs = [
                f"id={_attr(itag)}",
                f'bandwidth="{bandwidth}"',
                f"codecs={_attr(codecs)}",
            ]
            if width > 0:
                attrs.append(f'width="{width}"')
            if height > 0:
                attrs.append(f'height="{height}"')
            if fps:
                attrs.append(f'frameRate="{int(fps)}"')
            lines.append(f"<Representation {' '.join(attrs)}>")
            lines.append(f"<BaseURL>{_media_base_url(token, itag)}</BaseURL>")
            lines.extend(_segment_base_xml(rep))
            lines.append("</Representation>")
        lines.append("</AdaptationSet>")
        set_id += 1

    if audios:
        aligned_a = _boundaries_aligned(audios)
        align_attrs = ""
        if aligned_a:
            align_attrs = ' segmentAlignment="true" subsegmentAlignment="true"'
        lang = _attr(audios[0].get("lang") or "und")
        lines.append(
            f'<AdaptationSet id="{set_id}" contentType="audio" '
            f'mimeType="audio/mp4" startWithSAP="1" '
            f'subsegmentStartsWithSAP="1"{align_attrs} lang={lang}>'
        )
        for rep in audios:
            itag = str(rep["itag"])
            codecs = str(rep.get("codecs") or "mp4a.40.2")
            bandwidth = int(rep.get("bandwidth") or 128_000)
            channels = int(rep.get("audio_channels") or 2)
            base = _media_base_url(token, itag)
            lines.append(
                f'<Representation id={_attr(itag)} bandwidth="{bandwidth}" '
                f"codecs={_attr(codecs)}>"
            )
            lines.append(
                "<AudioChannelConfiguration "
                'schemeIdUri="urn:mpeg:dash:23003:3:'
                'audio_channel_configuration:2011" '
                f'value="{channels}"/>'
            )
            lines.append(f"<BaseURL>{base}</BaseURL>")
            lines.extend(_segment_base_xml(rep))
            lines.append("</Representation>")
        lines.append("</AdaptationSet>")

    lines.append("</Period>")
    lines.append("</MPD>")
    return "\n".join(lines)


def lookup_preview_media(
    token: str, itag: str, *, refresh: bool = False, refused_at: float | None = None
) -> dict[str, Any]:
    """Look up a cached adaptive format for the media proxy.

    On refresh=True (e.g. upstream 403), re-resolve URLs keeping the same token;
    ``refused_at`` is the ``extracted_at`` of the address that was refused.
    Also refreshes proactively when the session is near expiry.
    """
    with _preview_stream_lock:
        session = _preview_manifest_by_token.get(token)
        if session is not None:
            session["used_at"] = time.time()
            session["played"] = True
        attempts = _preview_refresh_attempts.get(
            str(session.get("source_url") or "") if session else "", 0
        )

    if session is None:
        raise KeyError("Unknown or expired preview media token")

    source_url = str(session.get("source_url") or "")
    now = time.time()
    expires_at = float(session.get("expires_at") or 0)
    near_expiry = expires_at > 0 and expires_at - now < _PREVIEW_REFRESH_PROACTIVE_SEC
    need_refresh = refresh or near_expiry

    if need_refresh:
        if not source_url:
            raise RuntimeError("Cannot refresh preview media: missing source URL")
        if attempts >= _PREVIEW_REFRESH_MAX_ATTEMPTS and refresh:
            # Its addresses are refused and new ones cannot be had: let the
            # session go, so that opening the video again starts over instead of
            # being refused for as long as the session is kept.
            with _preview_stream_lock:
                _preview_manifest_by_token.pop(token, None)
                if _preview_manifest_by_url.get(source_url) is session:
                    del _preview_manifest_by_url[source_url]
            raise PreviewRefreshError(
                "Preview media refresh attempts exhausted",
                retry_after=30,
            )
        try:
            session = resolve_preview_manifest(
                source_url, force=True, refused_at=refused_at
            )
            # Ensure token index still points at the refreshed entry.
            with _preview_stream_lock:
                session["token"] = token
                _preview_manifest_by_token[token] = session
                _preview_manifest_by_url[source_url] = session
        except Exception as exc:
            # Explicit 403 refresh must surface; proactive refresh can keep
            # serving the existing CDN URLs until they actually fail.
            if refresh:
                if isinstance(exc, PreviewRefreshError):
                    raise
                raise PreviewRefreshError(
                    f"Could not refresh preview media: {exc}",
                    retry_after=15,
                ) from exc
            logger.warning(
                "Proactive preview refresh failed; using cached URLs: %s", exc
            )

    formats: dict[str, dict[str, Any]] = session.get("formats") or {}
    fmt = formats.get(itag)
    if fmt is None:
        raise KeyError(f"Unknown itag {itag} for preview token")

    started_on: tuple[str, int] | None = None
    if fmt.get("kind") == "video":
        with _preview_stream_lock:
            if not session.get("started"):
                session["started"] = True
                started_on = (str(fmt["codec_family"]), int(fmt.get("height") or 0))

    return {
        "direct_url": str(fmt["direct_url"]),
        "http_headers": dict(fmt.get("http_headers") or {}),
        "content_type": str(fmt.get("content_type") or "video/mp4"),
        "source_url": source_url,
        "extracted_at": float(session.get("extracted_at") or 0),
        # The file's first bytes (init segment and index), when the probe kept them.
        "head": fmt.get("head"),
        # The (codec family, height) of the session's first video request: the
        # quality its player starts on. None on every other request.
        "started_on": started_on,
    }
