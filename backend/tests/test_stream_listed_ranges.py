"""A stream's manifest is built from the byte ranges YouTube lists for each
format, which yt-dlp drops: no request to the CDN is needed for one."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
import yt_dlp
from yt_dlp.networking import Response

from app.services import stream_preview, ytdlp_common, ytdlp_ranges
from app.services.ytdlp_ranges import LISTED_KEY

VIDEO_ID = "abcdefghijk"
URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"


def _media_url(itag: int, *, xtags: str = "", clen: int = 1000) -> str:
    tags = f"&xtags={xtags}" if xtags else ""
    return (
        f"https://rr1.googlevideo.com/videoplayback?itag={itag}"
        f"&lmt=17&clen={clen}{tags}&sig=x"
    )


def _raw_video(itag: int = 137, height: int = 1080, **extra) -> dict:
    return {
        "itag": itag,
        "url": _media_url(itag),
        "mimeType": 'video/mp4; codecs="avc1.640028"',
        "bitrate": 3_000_000,
        "width": height * 16 // 9,
        "height": height,
        "fps": 30,
        "quality": "hd1080",
        "qualityLabel": f"{height}p",
        "contentLength": "1000",
        "approxDurationMs": "60041",
        "initRange": {"start": "0", "end": "740"},
        "indexRange": {"start": "741", "end": "1229"},
        **extra,
    }


def _raw_audio(language: str, *, default: bool, index_end: int) -> dict:
    """One dub: every dub of a video has the same itag."""
    xtags = f"acont%3D{'original' if default else 'dubbed-auto'}%3Alang%3D{language}"
    return {
        "itag": 140,
        "url": _media_url(140, xtags=xtags, clen=index_end),
        "mimeType": 'audio/mp4; codecs="mp4a.40.2"',
        "bitrate": 130_000,
        "audioQuality": "AUDIO_QUALITY_MEDIUM",
        "audioSampleRate": "44100",
        "audioChannels": 2,
        "contentLength": str(index_end),
        "approxDurationMs": "60100",
        "audioTrack": {
            "id": f"{language}.{4 if default else 3}",
            "displayName": language,
            "audioIsDefault": default,
        },
        "initRange": {"start": "0", "end": "631"},
        "indexRange": {"start": "632", "end": str(index_end)},
    }


@pytest.fixture
def youtube(monkeypatch):
    """The real yt-dlp, answered from here instead of YouTube."""
    formats: list[dict] = [
        _raw_video(),
        _raw_audio("en", default=True, index_end=1018),
        _raw_audio("de", default=False, index_end=1044),
    ]

    def urlopen(_self, req):
        url = req if isinstance(req, str) else req.url
        if "/youtubei/v1/player" in url:
            body = json.dumps(
                {
                    "playabilityStatus": {"status": "OK"},
                    "videoDetails": {
                        "videoId": VIDEO_ID,
                        "title": "A video",
                        "lengthSeconds": "60",
                        "isLiveContent": False,
                    },
                    "streamingData": {"adaptiveFormats": formats},
                }
            )
        else:
            assert "/watch" in url, f"unexpected request: {url}"
            body = (
                '<html><script>ytcfg.set({"VISITOR_DATA": "v"});</script>'
                '<script>var ytInitialData = {"contents": {"a": 1}};</script></html>'
            )
        return Response(
            io.BytesIO(body.encode()), url, {"Content-Type": "text/html"}, status=200
        )

    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)
    return formats


def _page_titled(monkeypatch, title: object) -> None:
    """The video's page shows ``title``; the player still says "A video"."""
    shown = {"videoPrimaryInfoRenderer": {"title": title}}
    page = {"results": {"results": {"contents": [{"other": {}}, shown]}}}
    data = {"contents": {"twoColumnWatchNextResults": page}}
    fake = yt_dlp.YoutubeDL.urlopen

    def urlopen(self, req):
        response = fake(self, req)
        if "/watch" not in response.url:
            return response
        body = response.read().replace(
            b'{"contents": {"a": 1}}', json.dumps(data).encode()
        )
        return Response(
            io.BytesIO(body), response.url, {"Content-Type": "text/html"}, status=200
        )

    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)


def _lookup() -> dict:
    return ytdlp_common._ytdlp_extract(
        URL,
        {
            "quiet": True,
            "no_warnings": True,
            "extractor_args": ytdlp_common.youtube_extractor_args(),
        },
    )


def test_ytdlps_formats_carry_the_ranges_youtube_lists(youtube):
    """Fails when a yt-dlp update moves what this hooks into: streams would
    still play, but every start would go back to probing the CDN."""
    info = _lookup()
    assert info["extractor_key"] == "Youtube"
    by_id = {f["format_id"]: f.get(LISTED_KEY) for f in info["formats"]}
    assert by_id["137"] == {"init": "0-740", "index": "741-1229", "duration": 60.041}


def test_a_video_keeps_the_translated_title_of_youtubes_lists(youtube, monkeypatch):
    _page_titled(monkeypatch, {"runs": [{"text": "Full "}, {"text": "fight"}]})
    assert _lookup()["title"] == "Full fight"


@pytest.mark.parametrize("title", [None, {}, {"runs": []}, {"runs": [{}]}, "x"])
def test_a_page_without_a_title_leaves_the_players(youtube, monkeypatch, title):
    _page_titled(monkeypatch, title)
    assert _lookup()["title"] == "A video"


def test_each_dub_keeps_its_own_ranges(youtube):
    """Dubs share an itag; mixing their indexes up would break their seeking."""
    info = _lookup()
    ends = {
        f["language"]: f[LISTED_KEY]["index"]
        for f in info["formats"]
        if f.get("vcodec") == "none"
    }
    assert ends == {"en": "632-1018", "de": "632-1044"}


@pytest.mark.parametrize(
    "broken",
    [
        {"indexRange": None},
        {"initRange": {"start": "0"}},
        {"indexRange": {"start": "x", "end": "9"}},
        {"indexRange": {"start": "900", "end": "800"}},
        # The index starts inside the init segment.
        {"indexRange": {"start": "700", "end": "1229"}},
        {"approxDurationMs": None},
        {"approxDurationMs": "0"},
    ],
)
def test_ranges_that_make_no_sense_are_left_out(youtube, broken):
    youtube[0].update(broken)
    info = _lookup()
    video = next(f for f in info["formats"] if f["format_id"] == "137")
    assert LISTED_KEY not in video


def test_a_lookup_goes_on_when_the_ranges_cannot_be_hooked_in(youtube, monkeypatch):
    def moved():
        raise ImportError("yt-dlp changed")

    monkeypatch.setattr(ytdlp_ranges, "_extractor", moved)
    info = _lookup()
    assert info["title"] == "A video"
    assert not any(LISTED_KEY in f for f in info["formats"])


# --- the manifest ------------------------------------------------------------


def _fmt(kind: str, **extra) -> dict:
    video = kind == "video"
    return {
        "format_id": "137" if video else "140",
        "url": f"https://rr1.example/{kind}",
        "protocol": "https",
        "ext": "mp4" if video else "m4a",
        "vcodec": "avc1.640028" if video else "none",
        "acodec": "none" if video else "mp4a.40.2",
        **({"height": 1080, "width": 1920} if video else {}),
        LISTED_KEY: {"init": "0-740", "index": "741-1229", "duration": 60.041},
        **extra,
    }


def _info(*formats: dict) -> dict:
    return {"id": VIDEO_ID, "duration": 60, "formats": list(formats)}


@pytest.fixture
def probed(monkeypatch) -> list[str]:
    """The media addresses that were probed; each answers with its own ranges."""
    asked: list[str] = []

    def probe(url, _headers, *, duration=None):
        asked.append(url)
        parsed = {
            "timescale": 1000,
            "earliest_presentation_time": 0,
            "duration_sec": 60.0,
            "boundaries": [0.0, 60.0],
            "head": b"head",
        }
        return "0-99", "100-199", parsed

    monkeypatch.setattr(stream_preview, "_probe_mp4_ranges", probe)
    return asked


def test_a_manifest_from_listed_ranges_asks_the_cdn_nothing(probed):
    entry = stream_preview._build_manifest_entry(
        URL, _info(_fmt("video"), _fmt("audio"))
    )
    assert probed == []
    assert entry["duration"] == 60.041
    mpd = stream_preview.build_dash_manifest(entry)
    assert 'mediaPresentationDuration="PT60.041S"' in mpd
    assert mpd.count('indexRange="741-1229"') == 2
    assert mpd.count('<Initialization range="0-740"/>') == 2


def test_only_a_format_without_listed_ranges_is_probed(probed):
    bare = _fmt("video", format_id="136", height=720, url="https://rr1.example/bare")
    del bare[LISTED_KEY]
    entry = stream_preview._build_manifest_entry(
        URL, _info(_fmt("video"), bare, _fmt("audio"))
    )
    assert set(probed) == {"https://rr1.example/bare"}
    assert entry["formats"]["136"]["index_range"] == "100-199"
    assert entry["formats"]["137"]["index_range"] == "741-1229"


def test_an_address_that_does_not_work_yet_is_still_waited_for(probed, monkeypatch):
    """A made-for-kids video's answers 403 for a few seconds: the probe waits."""
    monkeypatch.setattr(
        stream_preview, "time", SimpleNamespace(**vars(stream_preview.time))
    )
    slept: list[float] = []
    monkeypatch.setattr(stream_preview.time, "sleep", slept.append)
    at = stream_preview.time.time() + 5
    stream_preview._build_manifest_entry(
        URL, _info(_fmt("video", available_at=at), _fmt("audio", available_at=at))
    )
    assert probed and slept


def test_a_refresh_still_checks_the_new_addresses(probed):
    """The CDN has just refused this session's addresses: new ones are probed, so
    a refresh whose addresses do not work either fails instead of looping."""
    stream_preview._build_manifest_entry(
        URL, _info(_fmt("video"), _fmt("audio")), wait_for_all=True
    )
    assert set(probed) == {"https://rr1.example/video", "https://rr1.example/audio"}
