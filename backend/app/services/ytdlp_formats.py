"""Shared yt-dlp format / quality preset helpers."""

from __future__ import annotations

import contextlib
import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Audio-only bitrate caps (kbps). Shown as labeled presets when the source has audio.
AUDIO_ABR_TIERS: tuple[int, ...] = (160, 128, 64)


def _abr_cap(tier: int) -> int:
    """The highest bitrate that counts as ``tier``. Sites name tracks by a round
    number and send slightly more: YouTube's 128 kbps track is about 129.5."""
    return tier * 11 // 10


# Prefer AV1 + AAC so archives stay 4K/HDR and remux to a Safari-playable MP4
# without an H.264 transcode. VP9 often wins on raw vbr otherwise.
_AV1 = "[vcodec~='^(av01|av1)']"
_H264 = "[vcodec~='^(avc1|avc|h264)']"
_AAC = "[acodec~='^(mp4a|aac)']"

# Playback-compatibility modes (stored as ``download_video_codec`` / job.video_codec):
#   av1          AV1/VP9 originals only (smallest, newest devices).
#   h264_native  YouTube's own H.264 stream, capped at 1080p, never re-encoded.
#   h264_convert ≤1080p native H.264; higher tiers download AV1 and re-encode to
#                H.264 at source resolution (replaces the original).
#   sidecar      AV1 original + a second ≤1080p H.264 file next to it.
VIDEO_CODECS = ("av1", "h264_native", "h264_convert", "sidecar")

# Legacy values: "h264" / "h265" were per-download transcode targets.
_MODE_ALIASES = {
    "av1": "av1",
    "av01": "av1",
    "h264native": "h264_native",
    "native": "h264_native",
    "h264convert": "h264_convert",
    "h264": "h264_convert",
    "avc": "h264_convert",
    "avc1": "h264_convert",
    "avc3": "h264_convert",
    "h265": "h264_convert",
    "hevc": "h264_convert",
    "hev1": "h264_convert",
    "hvc1": "h264_convert",
    "sidecar": "sidecar",
    "dual": "sidecar",
    "av1h264": "sidecar",
}

# Default H.264 copy short-side cap (YouTube's own H.264 tops out here, so new
# downloads need no encode). "source" copies go up to H264_MAX_SHORT_SIDE.
COMPAT_MAX_HEIGHT = 1080
# H.264 level 5.2 / NVENC limit is 4096 wide: 8K sources still get a 4K copy.
H264_MAX_SHORT_SIDE = 2160
COMPAT_RESOLUTIONS = ("1080p", "source")


def normalize_compat_resolution(value: Any) -> str:
    raw = str(value or "").strip().lower()
    return "source" if raw in {"source", "full", "original", "max"} else "1080p"


def compat_copy_cap() -> int:
    """Short-side cap for H.264 copies from the UI setting (1080 or 2160)."""
    try:
        from .app_settings import load

        ui = (load() or {}).get("ui") or {}
        mode = normalize_compat_resolution(ui.get("compat_copy_resolution"))
    except Exception:
        logger.debug("compat resolution setting unreadable; using 1080p", exc_info=True)
        mode = "1080p"
    return H264_MAX_SHORT_SIDE if mode == "source" else COMPAT_MAX_HEIGHT


def normalize_video_codec(value: Any) -> str:
    raw = (
        str(value or "av1")
        .strip()
        .lower()
        .replace("-", "")
        .replace(".", "")
        .replace("_", "")
        .replace("+", "")
    )
    return _MODE_ALIASES.get(raw, "av1")


def default_download_video_codec() -> str:
    """UI-blob default for API clients that omit video_codec."""
    try:
        from .app_settings import load

        ui = (load() or {}).get("ui") or {}
        return normalize_video_codec(ui.get("download_video_codec"))
    except Exception:
        logger.debug("download codec setting unreadable; using av1", exc_info=True)
        return "av1"


def _pair(height_filter: str, *, h264: bool = False) -> str:
    """Video+audio selector: preferred codec + AAC, then that codec, then any."""
    h = height_filter
    pref = _H264 if h264 else _AV1
    return f"bv*{h}{pref}+ba{_AAC}/bv*{h}{pref}+ba/bv*{h}+ba{_AAC}/bv*{h}+ba/b{h}"


QUALITY_FORMATS = {
    "best": _pair(""),
    # Prefer exact tier height when offered, then best under the cap — never unbounded best.
    "2160p": _pair("[height=2160]") + "/" + _pair("[height<=2160]"),
    "1440p": _pair("[height=1440]") + "/" + _pair("[height<=1440]"),
    "1080p": _pair("[height=1080]") + "/" + _pair("[height<=1080]"),
    "720p": _pair("[height=720]") + "/" + _pair("[height<=720]"),
    "480p": _pair("[height=480]") + "/" + _pair("[height<=480]"),
    "audio": f"ba{_AAC}/ba/b",
    **{
        f"audio-{abr}": (
            f"ba{_AAC}[abr<={_abr_cap(abr)}]/ba[abr<={_abr_cap(abr)}]/ba/b"
        )
        for abr in AUDIO_ABR_TIERS
    },
}

PRESET_MAX_HEIGHT: dict[str, int | None] = {
    "best": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "audio": None,
    **{f"audio-{abr}": None for abr in AUDIO_ABR_TIERS},
}

STANDARD_HEIGHTS = (2160, 1440, 1080, 720, 480)

# Must match download YoutubeDL opts so preview sizes pick the same stream.
# vcodec:av01 beats a fatter VP9/H.264 at the same height; AAC for iPhone MP4.
# lang before abr so dubbed higher-bitrate tracks lose to the original.
FORMAT_SORT = [
    "res",
    "fps",
    "hdr:12",
    "vcodec:av01",
    "lang",
    "acodec:mp4a",
    "vbr",
    "abr",
]
FORMAT_SORT_H264 = [
    "res",
    "fps",
    "hdr:12",
    "vcodec:h264",
    "lang",
    "acodec:mp4a",
    "vbr",
    "abr",
]


def is_audio_preset(preset: str) -> bool:
    return preset == "audio" or preset.startswith("audio-")


def uses_native_h264(preset: str, codec: str) -> bool:
    """True when we should grab YouTube avc1 (≤1080p) instead of AV1."""
    if is_audio_preset(preset):
        return False
    mode = normalize_video_codec(codec)
    if mode == "h264_native":
        return True
    if mode != "h264_convert":
        return False
    max_h = PRESET_MAX_HEIGHT.get(preset)
    if max_h is None:
        return False
    return max_h <= 1080


def effective_max_height(preset: str, codec: str = "av1") -> int | None:
    """Preset height cap after the compat mode is applied (native H.264 tops out at 1080p)."""
    max_h = PRESET_MAX_HEIGHT.get(preset)
    if is_audio_preset(preset):
        return max_h
    if normalize_video_codec(codec) == "h264_native":
        return min(max_h or COMPAT_MAX_HEIGHT, COMPAT_MAX_HEIGHT)
    return max_h


def compat_format_spec(max_height: int | None = None, *, vertical: bool = False) -> str:
    """yt-dlp selector for the native H.264 sidecar (≤1080p avc1 + AAC when offered).

    ``max_height`` is the short-side cap; vertical video caps width instead so a
    1080×1920 Short keeps its 1080 short side.
    """
    cap = min(max_height or COMPAT_MAX_HEIGHT, COMPAT_MAX_HEIGHT)
    h = f"[width<={cap}]" if vertical else f"[height<={cap}]"
    return f"bv*{h}{_H264}+ba{_AAC}/bv*{h}{_H264}+ba/b{h}{_H264}"


def format_sort_for(preset: str, codec: str = "av1") -> list[str]:
    if uses_native_h264(preset, codec):
        return list(FORMAT_SORT_H264)
    return list(FORMAT_SORT)


def _primary_spec(preset: str, *, h264: bool, max_height: int | None = None) -> str:
    def pair(filt: str) -> str:
        return _pair(filt, h264=h264)

    audio = QUALITY_FORMATS.get(preset) if is_audio_preset(preset) else None
    if audio:
        return audio
    if max_height is None and preset == "best":
        return pair("")
    max_h = max_height
    if max_h:
        if max_h != PRESET_MAX_HEIGHT.get(preset):
            # Capped by the compat mode (e.g. 4K preset in H.264-native mode).
            return pair(f"[height<={max_h}]")
        return pair(f"[height={max_h}]") + "/" + pair(f"[height<={max_h}]")
    return pair("")


def format_chain(preset: str, codec: str = "av1") -> list[str]:
    """Build yt-dlp format selectors. Height-capped presets never fall back to unbounded best."""
    native = uses_native_h264(preset, codec)
    max_h = effective_max_height(preset, codec)
    primary = _primary_spec(preset, h264=native, max_height=max_h)
    chain = [primary]
    vpref = "avc" if native else "av01"
    if max_h:
        chain.append(
            f"best[vcodec^={vpref}][height<={max_h}]/"
            f"best[ext=mp4][height<={max_h}]/"
            f"best[height<={max_h}]"
        )
    elif is_audio_preset(preset):
        chain.append("bestaudio[acodec~='^(mp4a|aac)']/bestaudio/best")
    elif preset == "best":
        chain.append(f"best[vcodec^={vpref}]/best[ext=mp4]/best")
    unique: list[str] = []
    seen: set[str] = set()
    for fmt in chain:
        if fmt not in seen:
            seen.add(fmt)
            unique.append(fmt)
    return unique


# Back-compat alias used inside downloader historically.
_format_chain = format_chain


def video_heights(info: dict[str, Any]) -> set[int]:
    heights: set[int] = set()
    for fmt in info.get("formats") or []:
        height = fmt.get("height")
        if height and fmt.get("vcodec") not in (None, "none"):
            heights.add(int(height))
    return heights


def has_audio(info: dict[str, Any]) -> bool:
    for fmt in info.get("formats") or []:
        if fmt.get("acodec") not in (None, "none"):
            return True
    return False


def accepts_audio_only(preset: str, info: dict[str, Any] | None) -> bool:
    """True when a download may end as audio-only media rather than a video:
    an audio preset, or a link that offers audio and no video (a podcast)."""
    if is_audio_preset(preset):
        return True
    if not info:
        return False
    return not video_heights(info) and has_audio(info)


def offers_sound_alone(info: dict[str, Any]) -> bool:
    """A format with sound and no known picture. Where every format has both
    (Dailymotion), an audio download would save the whole video."""
    return any(
        fmt.get("acodec") not in (None, "none")
        and fmt.get("vcodec") in (None, "none")
        and not fmt.get("height")
        for fmt in info.get("formats") or []
    )


def _known_abr(fmt: dict[str, Any] | None) -> float | None:
    """An audio-only format's bitrate (kbps), when the site says."""
    if fmt is None:
        return None
    raw = fmt.get("abr") or fmt.get("tbr")
    try:
        abr = float(raw) if raw is not None else 0.0
    except TypeError, ValueError:
        return None
    return abr if abr > 0 else None


def _audio_tiers(info: dict[str, Any]) -> list[int]:
    """The bitrate tiers that save a smaller file than "audio" does, largest first.

    Each names the track it takes by the lowest tier that fits it, so no two
    choices give the same file.
    """
    smallest = _known_abr(pick_original_audio_format(info))
    if smallest is None:
        return []
    tiers: list[int] = []
    for tier in AUDIO_ABR_TIERS:
        abr = _known_abr(pick_original_audio_format(info, max_abr=_abr_cap(tier)))
        if abr is None:
            continue
        if abr < smallest:
            tiers.append(tier)
            smallest = abr
        elif tiers and abr == smallest:
            tiers[-1] = tier
    return tiers


def height_to_tier(height: int) -> int:
    """Map an actual pixel height to the nearest standard quality tier."""
    best = STANDARD_HEIGHTS[-1]
    best_dist = abs(height - best)
    for tier in STANDARD_HEIGHTS:
        dist = abs(height - tier)
        if dist < best_dist or (dist == best_dist and tier > best):
            best = tier
            best_dist = dist
    return best


def available_presets(info: dict[str, Any]) -> list[str]:
    """Return resolution presets present in source, highest first, then audio."""
    heights = video_heights(info)
    tiers_present = {height_to_tier(h) for h in heights}
    presets: list[str] = []
    for tier in STANDARD_HEIGHTS:
        if tier in tiers_present:
            presets.append(f"{tier}p")
    if offers_sound_alone(info):
        presets.append("audio")
        presets.extend(f"audio-{tier}" for tier in _audio_tiers(info))
    return presets


def resolve_quality_preset(preset: str, available: list[str]) -> str:
    """Map ``best`` to the highest concrete video (or audio) tier in ``available``.

    Channel/download UI may request ``best``; the queue stores the resolved
    height so cards show ``4K`` rather than ``Best available``.
    """
    if preset != "best":
        return preset
    if not available:
        return "best"
    present = set(available)
    for tier in STANDARD_HEIGHTS:
        name = f"{tier}p"
        if name in present:
            return name
    if "audio" in present:
        return "audio"
    for abr in AUDIO_ABR_TIERS:
        name = f"audio-{abr}"
        if name in present:
            return name
    return "best"


def encode_available_presets(presets: list[str] | None) -> str | None:
    if not presets:
        return None
    return json.dumps([str(p) for p in presets])


def decode_available_presets(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except TypeError, ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [str(p) for p in data if p]


def quality_from_preview(
    requested: str, preview: dict[str, Any] | None
) -> tuple[str, str | None]:
    """Return (resolved_preset, encoded available_presets) from a preview dict."""
    available: list[str] = []
    if isinstance(preview, dict):
        raw = preview.get("available_presets") or []
        if isinstance(raw, list):
            available = [str(p) for p in raw if p]
    resolved = resolve_quality_preset(requested or "best", available)
    return resolved, encode_available_presets(available)


def original_language(info: dict[str, Any] | None) -> str:
    if not isinstance(info, dict):
        return ""
    return str(info.get("language") or info.get("original_language") or "").lower()


def _is_mp4_audio_codec(acodec: str) -> bool:
    a = acodec.lower()
    return a.startswith("mp4a") or a in ("aac", "mp4a.40.2", "mp4a.40.5")


def score_audio_format(fmt: dict[str, Any], original_lang: str) -> int:
    """Higher is better. Prefers original language over a fatter dubbed track."""
    score = 0
    abr = fmt.get("abr") or fmt.get("tbr") or 0
    with contextlib.suppress(TypeError, ValueError):
        score += int(float(abr))
    with contextlib.suppress(TypeError, ValueError):
        score += int(fmt.get("asr") or 0) // 100
    acodec = str(fmt.get("acodec") or "")
    if _is_mp4_audio_codec(acodec):
        score += 2_000
    format_id = str(fmt.get("format_id") or "")
    note = str(fmt.get("format_note") or "").lower()
    track = fmt.get("audio_track")
    track_id = ""
    if isinstance(track, dict):
        track_id = str(track.get("id") or "").lower()
        display = str(track.get("display_name") or "").lower()
        note = f"{note} {display}"
    blob = f"{format_id} {note} {track_id}"
    if "-drc" in format_id.lower() or "drc" in note:
        score -= 50_000
    if "dubbed" in blob or "dub " in note:
        score -= 40_000
    lang = str(fmt.get("language") or fmt.get("lang") or "").lower()
    if original_lang and lang == original_lang:
        score += 20_000
    elif "original" in blob:
        score += 15_000
    elif (
        lang in ("", "und") and not original_lang or lang == "en" and not original_lang
    ):
        score += 5_000
    elif lang and original_lang and lang != original_lang:
        score -= 10_000
    return score


def pick_original_audio_format(
    info: dict[str, Any] | None,
    *,
    require_mp4: bool = False,
    max_abr: int | None = None,
) -> dict[str, Any] | None:
    """Choose the original-language audio track when YouTube offers autodubs.

    With ``max_abr``, the best track of that same language within the bitrate, or
    None when there is none.
    """
    if not isinstance(info, dict):
        return None
    original_lang = original_language(info)
    candidates: list[tuple[int, dict[str, Any]]] = []
    for fmt in info.get("formats") or []:
        if not isinstance(fmt, dict):
            continue
        vcodec = str(fmt.get("vcodec") or "none")
        acodec = str(fmt.get("acodec") or "none")
        if vcodec != "none" or acodec == "none":
            continue
        if require_mp4:
            ext = str(fmt.get("ext") or "").lower()
            if ext not in ("mp4", "m4a"):
                continue
            if not _is_mp4_audio_codec(acodec):
                continue
            if not fmt.get("url"):
                continue
            if str(fmt.get("format_note") or "").lower().startswith("storyboard"):
                continue
            if fmt.get("protocol") in (
                "mhtml",
                "m3u8",
                "m3u8_native",
                "http_dash_segments",
            ):
                continue
            if fmt.get("fragments"):
                continue
        candidates.append((score_audio_format(fmt, original_lang), fmt))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    best = candidates[0][1]
    if max_abr is None:
        return best
    for _score, fmt in candidates:
        abr = _known_abr(fmt)
        if (
            abr is not None
            and abr <= max_abr
            and fmt.get("language") == best.get("language")
        ):
            return fmt
    return None


def apply_audio_format_id(chain: list[str], audio_id: str) -> list[str]:
    """Pin a concrete audio format id in place of ``ba`` and its filters, not
    ``bestaudio``."""
    aid = (audio_id or "").strip()
    if not aid:
        return chain
    out: list[str] = []
    ba_plus = re.compile(r"\+ba(?:\[[^\]]*\])*")
    ba_token = re.compile(r"(?<![A-Za-z0-9_+])ba(?![A-Za-z0-9_])(?:\[[^\]]*\])*")
    for spec in chain:
        pinned = ba_plus.sub(f"+{aid}", spec)
        pinned = ba_token.sub(aid, pinned)
        out.append(pinned)
    return out


def pin_original_audio(spec: str, preset: str, info: dict[str, Any] | None) -> str:
    """``spec`` with the original-language track in it: for a capped audio preset
    the best one within the cap, or the best one when none is that small.

    A download may be listed other formats than ``info`` has (YouTube's clients
    differ), so another small track of that language stands in for a capped one.
    """
    best = pick_original_audio_format(info)
    pinned = apply_audio_format_id([spec], str((best or {}).get("format_id") or ""))[0]
    tier = next((t for t in AUDIO_ABR_TIERS if preset == f"audio-{t}"), None)
    if tier is None or spec != QUALITY_FORMATS[preset]:
        return pinned
    cap = _abr_cap(tier)
    small = pick_original_audio_format(info, max_abr=cap)
    if small is None:
        return pinned
    language = small.get("language")
    within = f"[abr<={cap}]" + (f"[language='{language}']" if language else "")
    return f"{small['format_id']}/ba{_AAC}{within}/ba{within}/{pinned}"


# Underscore aliases for existing call sites / tests.
_video_heights = video_heights
_has_audio = has_audio
_height_to_tier = height_to_tier
_available_presets = available_presets
_is_audio_preset = is_audio_preset
