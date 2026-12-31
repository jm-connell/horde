"""Tests for download format / media helper functions (no yt-dlp)."""

from app.services import ytdlp_formats
from app.services.downloads import artifacts, errors


def test_format_chain_height_capped_no_unbounded_best():
    chain = ytdlp_formats.format_chain("1080p")
    assert chain
    assert all("bestvideo" in c or "best[" in c or "height" in c for c in chain)
    # Must not fall back to unrestricted best/best for capped presets.
    assert "best[ext=mp4]/best" not in chain
    assert not any(c == "best" for c in chain)
    assert any("vcodec^=av01" in c for c in chain)


def test_format_chain_best_and_audio():
    best = ytdlp_formats.format_chain("best")
    assert any("vcodec^=av01" in c for c in best)
    assert any("best[ext=mp4]" in c for c in best)
    audio = ytdlp_formats.format_chain("audio")
    assert any("bestaudio/best" in c for c in audio)
    assert "mp4a" in audio[0] or "aac" in audio[0]
    capped = ytdlp_formats.format_chain("audio-128")
    # YouTube's "128 kbps" track is really about 129.5.
    assert "abr<=140" in capped[0]
    assert "mp4a" in capped[0] or "aac" in capped[0]
    assert any("bestaudio/best" in c for c in capped)


def test_format_chain_h264_1080_prefers_avc():
    from app.services.ytdlp_formats import (
        format_chain,
        format_sort_for,
        uses_native_h264,
    )

    assert uses_native_h264("1080p", "h264_convert")
    assert uses_native_h264("720p", "h265")  # legacy → h264_convert
    assert not uses_native_h264("2160p", "h264_convert")
    assert not uses_native_h264("best", "h264_convert")
    chain = format_chain("1080p", "h264_convert")
    assert any("avc1" in c or "h264" in c for c in chain)
    assert "vcodec:h264" in format_sort_for("1080p", "h264_convert")


def test_format_chain_4k_convert_still_prefers_av1_source():
    from app.services.ytdlp_formats import format_chain, format_sort_for

    for codec in ("h264_convert", "h264", "h265"):
        chain = format_chain("2160p", codec)
        assert any("av01" in c for c in chain)
        assert "vcodec:av01" in format_sort_for("2160p", codec)


def test_h264_native_caps_every_video_preset_at_1080():
    from app.services.ytdlp_formats import (
        effective_max_height,
        format_chain,
        format_sort_for,
        uses_native_h264,
    )

    for preset in ("best", "2160p", "1440p", "1080p"):
        assert uses_native_h264(preset, "h264_native")
        assert effective_max_height(preset, "h264_native") == 1080
        chain = format_chain(preset, "h264_native")
        assert all("height<=1080" in c or "height=1080" in c for c in chain)
        assert not any("height=2160" in c or "height<=2160" in c for c in chain)
        assert "vcodec:h264" in format_sort_for(preset, "h264_native")
    assert effective_max_height("720p", "h264_native") == 720
    assert not uses_native_h264("audio", "h264_native")


def test_sidecar_mode_downloads_av1_original():
    from app.services.ytdlp_formats import (
        format_chain,
        format_sort_for,
        uses_native_h264,
    )

    assert not uses_native_h264("1080p", "sidecar")
    assert any("av01" in c for c in format_chain("2160p", "sidecar"))
    assert "vcodec:av01" in format_sort_for("best", "sidecar")


def test_normalize_video_codec_modes_and_legacy():
    from app.services.ytdlp_formats import normalize_video_codec

    assert normalize_video_codec(None) == "av1"
    assert normalize_video_codec("garbage") == "av1"
    assert normalize_video_codec("sidecar") == "sidecar"
    assert normalize_video_codec("h264_native") == "h264_native"
    assert normalize_video_codec("h264-native") == "h264_native"
    assert normalize_video_codec("h264_convert") == "h264_convert"
    assert normalize_video_codec("h264") == "h264_convert"
    assert normalize_video_codec("hevc") == "h264_convert"


def test_compat_format_spec_is_avc_and_capped():
    from app.services.ytdlp_formats import compat_format_spec

    spec = compat_format_spec()
    assert "height<=1080" in spec and "avc1" in spec
    assert "height<=720" in compat_format_spec(720)
    assert "height<=1080" in compat_format_spec(2160)
    vertical = compat_format_spec(1080, vertical=True)
    assert "width<=1080" in vertical and "height<=" not in vertical


def test_quality_formats_prefer_av1_and_aac():
    from app.services.ytdlp_formats import FORMAT_SORT, QUALITY_FORMATS

    assert "vcodec:av01" in FORMAT_SORT
    assert "acodec:mp4a" in FORMAT_SORT
    assert "lang" in FORMAT_SORT
    assert FORMAT_SORT.index("lang") < FORMAT_SORT.index("abr")
    assert "vcodec:h264" not in FORMAT_SORT
    for preset in ("best", "2160p", "1080p", "720p"):
        spec = QUALITY_FORMATS[preset]
        assert "av01" in spec
        assert "mp4a" in spec
        assert "h264" not in spec
    assert QUALITY_FORMATS["best"].startswith("bv*[vcodec~='^(av01|av1)']+ba")


def _audio(format_id: str, acodec: str, abr: float | None, **extra):
    fmt = {
        "format_id": format_id,
        "url": f"https://cdn.example/{format_id}",
        "protocol": "https",
        "ext": "m4a" if acodec.startswith("mp4a") else "webm",
        "vcodec": "none",
        "acodec": acodec,
        "filesize": int((abr or 100) * 1000 / 8 * 60),
        **extra,
    }
    return fmt if abr is None else {**fmt, "abr": abr, "tbr": abr}


def _youtube_audio(lang: str = "en", suffix: str = "", **extra):
    return [
        _audio(f"139{suffix}", "mp4a.40.5", 48.8, language=lang, **extra),
        _audio(f"250{suffix}", "opus", 66.0, language=lang, **extra),
        _audio(f"140{suffix}", "mp4a.40.2", 129.5, language=lang, **extra),
        _audio(f"251{suffix}", "opus", 135.0, language=lang, **extra),
    ]


_VIDEO = {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080}


def test_each_audio_choice_is_a_smaller_file_than_the_one_before():
    # "audio" takes the 129.5 kbps AAC, so 160 and 128 would be the same file.
    assert ytdlp_formats._available_presets(
        {"formats": [_VIDEO, *_youtube_audio()]}
    ) == ["1080p", "audio", "audio-64"]
    # The only smaller track is 64: called what it is, and offered once.
    assert ytdlp_formats._available_presets(
        {
            "formats": [
                _audio("a", "mp4a.40.2", 160),
                _audio("b", "opus", 64),
            ]
        }
    ) == ["audio", "audio-64"]


def test_audio_of_unknown_bitrate_has_no_smaller_choices():
    info = {"formats": [_audio("a", "mp4a.40.2", None)]}
    assert ytdlp_formats._available_presets(info) == ["audio"]


def test_a_site_without_separate_sound_offers_no_audio_choice():
    """Dailymotion: "audio" would save the whole video."""
    muxed = {"vcodec": "avc1.64001f", "acodec": "mp4a.40.2", "height": 1080}
    assert ytdlp_formats._available_presets({"formats": [muxed]}) == ["1080p"]
    # Nothing says there is a picture: a podcast's file.
    podcast = {"vcodec": None, "acodec": "mp3"}
    assert ytdlp_formats._available_presets({"formats": [podcast]}) == ["audio"]


def _taken(preset: str, info: dict, listed: list[dict] | None = None) -> str:
    """The format id yt-dlp downloads for a preset, pinned as a download pins it.

    ``listed``: what YouTube lists by then, when not the formats of ``info``."""
    import yt_dlp

    spec = ytdlp_formats.pin_original_audio(
        ytdlp_formats.format_chain(preset)[0], preset, info
    )
    with yt_dlp.YoutubeDL({"quiet": True}) as ydl:
        select = ydl.build_format_selector(spec)
        context = {
            "formats": listed or info["formats"],
            "has_merged_format": False,
            "incomplete_formats": False,
        }
        return next(iter(select(context)))["format_id"]


def test_a_smaller_audio_choice_downloads_the_smaller_original_track():
    dub = {"format_note": "dubbed"}
    info = {
        "language": "en",
        "formats": [*_youtube_audio(), *_youtube_audio("pt", "-1", **dub)],
    }
    assert _taken("audio", info) == "140"
    assert _taken("audio-128", info) == "140"
    assert _taken("audio-64", info) == "139"
    # Only a dub is small enough: the original wins over the size.
    info["formats"] = [
        _audio("140", "mp4a.40.2", 129.5, language="en"),
        _audio("139-1", "mp4a.40.5", 48.8, language="pt", **dub),
    ]
    assert _taken("audio-64", info) == "140"


def test_a_small_track_missing_at_download_time_is_replaced_by_a_small_one():
    """YouTube's other client, used after a refusal, does not list format 139."""
    info = {"language": "en", "formats": _youtube_audio()}
    left = [f for f in info["formats"] if f["format_id"] != "139"]
    assert _taken("audio-64", info, left) == "250"
    # Never a dub, though it is as small: the original's normal track then.
    dubs = [
        _audio("140", "mp4a.40.2", 129.5, language="en"),
        _audio("250-de", "opus", 61.0, language="de"),
    ]
    assert _taken("audio-64", info, dubs) == "140"


def test_is_intermediate_media():
    assert artifacts.is_intermediate_media("video.f137.mp4")
    assert artifacts.is_intermediate_media("video.part")
    assert artifacts.is_intermediate_media("video.norm.mp4")
    assert artifacts.is_intermediate_media("video.compat.mp4")
    assert artifacts.is_intermediate_media("video.compat.123.mp4")
    assert artifacts.is_intermediate_media("video.xcode.mp4")
    assert artifacts.is_intermediate_media("video.xcode.123.mp4")
    assert not artifacts.is_intermediate_media("video.mp4")


def test_is_recoverable_download_error():
    assert errors.is_recoverable_download_error(Exception("Unable to rename file: ..."))
    assert errors.is_recoverable_download_error(
        Exception("Postprocessing: Error merging formats")
    )
    assert not errors.is_recoverable_download_error(Exception("HTTP Error 403"))


def test_has_audio_needs_a_format_with_an_audio_codec():
    video_only = {"vcodec": "avc1", "acodec": "none", "height": 1080}
    assert not ytdlp_formats._has_audio({"formats": [video_only]})
    assert not ytdlp_formats._has_audio({})
    assert ytdlp_formats._has_audio(
        {"formats": [video_only, {"vcodec": "none", "acodec": "mp4a"}]}
    )


def test_height_to_tier_picks_the_nearest_standard_height():
    assert ytdlp_formats._height_to_tier(1088) == 1080
    assert ytdlp_formats._height_to_tier(800) == 720
    assert ytdlp_formats._height_to_tier(2160) == 2160
    # Halfway between two tiers goes to the higher one.
    assert ytdlp_formats._height_to_tier(900) == 1080


def test_resolve_quality_preset_best_to_highest_tier():
    from app.services.ytdlp_formats import (
        quality_from_preview,
        resolve_quality_preset,
    )

    assert resolve_quality_preset("best", ["720p", "2160p", "1080p"]) == "2160p"
    assert resolve_quality_preset("best", ["audio", "720p"]) == "720p"
    assert resolve_quality_preset("best", ["audio"]) == "audio"
    assert resolve_quality_preset("1080p", ["2160p"]) == "1080p"
    assert resolve_quality_preset("best", []) == "best"

    resolved, encoded = quality_from_preview(
        "best", {"available_presets": ["1440p", "720p", "audio"]}
    )
    assert resolved == "1440p"
    assert encoded is not None
    assert "1440p" in encoded


def test_apply_audio_format_id_pins_ba_not_bestaudio():
    from app.services.ytdlp_formats import apply_audio_format_id

    chain = [
        "bv*+ba/bv*+ba/bestaudio/best",
        "ba/ba/bestaudio/best",
    ]
    pinned = apply_audio_format_id(chain, "140")
    assert pinned[0] == "bv*+140/bv*+140/bestaudio/best"
    assert pinned[1] == "140/140/bestaudio/best"
