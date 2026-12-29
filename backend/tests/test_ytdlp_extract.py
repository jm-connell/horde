"""Preset size estimates from yt-dlp format metadata (no network)."""

from app.services.ytdlp_extract import (
    _best_thumbnail_url,
    _estimate_preset_sizes,
    _format_parts_bytes,
    list_thumbnail_url,
)


def test_format_parts_bytes_sums_components_not_audio_only_approx():
    duration = 1200.0
    fmt = {
        "vcodec": "vp9",
        "acodec": "mp4a.40.2",
        "filesize_approx": 19_000_000,
        "tbr": 12128,
        "requested_formats": [
            {"vcodec": "vp9", "acodec": "none", "tbr": 12000},
            {"vcodec": "none", "acodec": "mp4a.40.2", "filesize": 19_000_000},
        ],
    }
    size = _format_parts_bytes(fmt, duration)
    assert size is not None
    # 12000 kbps * 1200s * 125 + 19 MB audio
    assert size == 12000 * 1200 * 125 + 19_000_000
    assert size > 1_000_000_000


def test_format_parts_bytes_omits_video_merge_when_video_unsized():
    fmt = {
        "requested_formats": [
            {"vcodec": "vp9", "acodec": "none"},
            {"vcodec": "none", "acodec": "mp4a.40.2", "filesize": 19_000_000},
        ],
        "filesize_approx": 19_000_000,
    }
    assert _format_parts_bytes(fmt, 1200.0) is None


def test_estimate_2160p_uses_dash_tbr_not_progressive_mux():
    duration = 1200
    info = {
        "duration": duration,
        "formats": [
            {
                "format_id": "401",
                "url": "https://example.com/v",
                "ext": "webm",
                "height": 2160,
                "width": 3840,
                "fps": 60,
                "vcodec": "vp9",
                "acodec": "none",
                "tbr": 12000,
                "vbr": 12000,
            },
            {
                "format_id": "140",
                "url": "https://example.com/a",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 128,
                "tbr": 128,
                "filesize": 19_200_000,
            },
            {
                "format_id": "22",
                "url": "https://example.com/p",
                "ext": "mp4",
                "height": 720,
                "width": 1280,
                "fps": 30,
                "vcodec": "avc1.64001F",
                "acodec": "mp4a.40.2",
                "filesize": 300_000_000,
                "tbr": 2000,
            },
        ],
    }
    sizes = _estimate_preset_sizes(info, ["2160p", "720p"])
    assert "2160p" in sizes
    # DASH 4K from tbr, not the 300 MB progressive 720p mux.
    assert sizes["2160p"] > 1_000_000_000
    assert sizes["2160p"] != 300_000_000
    if "720p" in sizes:
        assert sizes["720p"] < sizes["2160p"]


def _fmt(**kwargs):
    base = {
        "url": "https://example.com/x",
        "protocol": "https",
        "ext": "mp4",
        "fps": 30,
    }
    base.update(kwargs)
    return base


def test_estimate_1080p_prefers_av1_aac_over_higher_vbr_vp9():
    info = {
        "duration": 100,
        "formats": [
            _fmt(
                format_id="399",
                height=1080,
                width=1920,
                vcodec="av01.0.08M.08",
                acodec="none",
                tbr=2000,
                vbr=2000,
                filesize=25_000_000,
            ),
            _fmt(
                format_id="303",
                ext="webm",
                height=1080,
                width=1920,
                vcodec="vp9",
                acodec="none",
                tbr=5000,
                vbr=5000,
                filesize=62_500_000,
            ),
            _fmt(
                format_id="137",
                height=1080,
                width=1920,
                vcodec="avc1.640028",
                acodec="none",
                tbr=4000,
                vbr=4000,
                filesize=50_000_000,
            ),
            _fmt(
                format_id="140",
                ext="m4a",
                vcodec="none",
                acodec="mp4a.40.2",
                abr=128,
                tbr=128,
                filesize=1_600_000,
            ),
            _fmt(
                format_id="251",
                ext="webm",
                vcodec="none",
                acodec="opus",
                abr=160,
                tbr=160,
                filesize=2_000_000,
            ),
        ],
    }
    sizes = _estimate_preset_sizes(info, ["1080p", "best"])
    expected = 25_000_000 + 1_600_000
    assert sizes.get("1080p") == expected
    assert sizes.get("best") == expected


def test_estimate_falls_back_when_no_av1():
    info = {
        "duration": 100,
        "formats": [
            _fmt(
                format_id="303",
                ext="webm",
                height=1080,
                width=1920,
                vcodec="vp9",
                acodec="none",
                tbr=5000,
                vbr=5000,
                filesize=62_500_000,
            ),
            _fmt(
                format_id="140",
                ext="m4a",
                vcodec="none",
                acodec="mp4a.40.2",
                abr=128,
                tbr=128,
                filesize=1_600_000,
            ),
        ],
    }
    sizes = _estimate_preset_sizes(info, ["1080p"])
    assert sizes.get("1080p") == 62_500_000 + 1_600_000


def _yt_thumbs(vid: str = "dQw4w9WgXcQ") -> dict:
    return {
        "id": vid,
        "thumbnails": [
            {
                "url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                "width": 480,
                "height": 360,
            },
            {
                "url": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                "width": 320,
                "height": 180,
            },
            {
                "url": f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg",
                "width": 1280,
                "height": 720,
            },
        ],
    }


def test_list_thumbnail_prefers_mq_not_maxres_or_letterboxed_hq():
    info = _yt_thumbs()
    assert list_thumbnail_url(info) == (
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg"
    )
    assert "maxresdefault" in (_best_thumbnail_url(info) or "")


def test_list_thumbnail_uses_mqdefault_when_only_letterboxed_hq_exists():
    vid = "dQw4w9WgXcQ"
    info = {
        "id": vid,
        "thumbnails": [
            {
                "url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                "width": 480,
                "height": 360,
            }
        ],
    }
    assert list_thumbnail_url(info) == f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"


def test_list_thumbnail_rewrites_ytimg_webp_url():
    info = {"thumbnail": "https://i.ytimg.com/vi_webp/pgW-BapPWHM/maxresdefault.webp"}
    assert list_thumbnail_url(info) == (
        "https://i.ytimg.com/vi/pgW-BapPWHM/mqdefault.jpg"
    )


def test_list_thumbnail_non_youtube_picks_closest_widescreen():
    info = {
        "id": "clip-1",
        "thumbnails": [
            {"url": "https://cdn.example/small.jpg", "width": 120, "height": 90},
            {"url": "https://cdn.example/mid.jpg", "width": 640, "height": 360},
            {"url": "https://cdn.example/big.jpg", "width": 1920, "height": 1080},
        ],
    }
    assert list_thumbnail_url(info) == "https://cdn.example/mid.jpg"


def test_audio_sizes_are_those_of_the_original_track():
    def audio(format_id: str, abr: float, size: int, lang: str, note: str = ""):
        return _fmt(
            format_id=format_id,
            ext="m4a",
            vcodec="none",
            acodec="mp4a.40.2",
            abr=abr,
            tbr=abr,
            filesize=size,
            language=lang,
            format_note=note,
        )

    info = {
        "duration": 60,
        "language": "en",
        "formats": [
            audio("139", 48.8, 366_000, "en"),
            audio("139-1", 60.0, 450_000, "pt", "dubbed"),
            audio("140", 129.5, 971_000, "en"),
            audio("140-1", 192.0, 1_440_000, "pt", "dubbed"),
        ],
    }
    sizes = _estimate_preset_sizes(info, ["audio", "audio-64"])
    assert sizes == {"audio": 971_000, "audio-64": 366_000}
