"""What YouTube tells yt-dlp about a video and yt-dlp leaves out.

**The title in English.** YouTube translates titles in its lists and on a
video's page. yt-dlp takes a video's title from the player's answer, which is
never translated, so a video changed its language when it was opened. The page it
has read by then has the title as the lists show it.

**The byte ranges of each format**, kept on yt-dlp's formats. A DASH manifest needs to know where a file's init segment and index are.
YouTube's answer says so for every format (``initRange``, ``indexRange``), and
yt-dlp leaves it out. Without it each file has to be asked for its first bytes
before a stream can start (``stream_preview._probe_representations``).
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger(__name__)

#: Where a yt-dlp format keeps what YouTube listed:
#: ``{"init": "0-740", "index": "741-1229", "duration": 213.04}``.
LISTED_KEY = "horde_listed_ranges"


def _media_key(url: Any) -> tuple[str, ...] | None:
    """What tells one of a video's files from the others in its address.

    The itag alone does not: every dub of a video shares one (``xtags`` differs).
    """
    if not isinstance(url, str):
        return None
    query = parse_qs(urlsplit(url).query)
    if "itag" not in query:
        return None
    return tuple(query.get(name, [""])[0] for name in ("itag", "xtags", "lmt", "clen"))


def _listed(raw: dict[str, Any]) -> dict[str, Any] | None:
    """One raw format's ranges and duration, None unless they make sense."""
    try:
        init_start, init_end = (int(raw["initRange"][k]) for k in ("start", "end"))
        index_start, index_end = (int(raw["indexRange"][k]) for k in ("start", "end"))
        duration = int(raw["approxDurationMs"]) / 1000
    except KeyError, TypeError, ValueError:
        return None
    if not 0 <= init_start < init_end < index_start < index_end or duration <= 0:
        return None
    return {
        "init": f"{init_start}-{init_end}",
        "index": f"{index_start}-{index_end}",
        "duration": duration,
    }


def _by_media_key(player_responses: Any) -> dict[tuple[str, ...], dict[str, Any]]:
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for response in player_responses:
        streaming = (response or {}).get("streamingData") or {}
        for raw in streaming.get("adaptiveFormats") or []:
            key = _media_key(raw.get("url"))
            listed = _listed(raw)
            if key is not None and listed is not None:
                found[key] = listed
    return found


def _title_on_page(page: Any) -> str | None:
    """The title a video's page shows, from the page's data."""
    try:
        parts = page["contents"]["twoColumnWatchNextResults"]["results"]["results"]
        for part in parts["contents"]:
            title = (part.get("videoPrimaryInfoRenderer") or {}).get("title")
            if title:
                text = title.get("simpleText") or "".join(
                    run["text"] for run in title["runs"]
                )
                return text.strip() or None
    except AttributeError, KeyError, TypeError:
        logger.debug("No title in a YouTube page's data", exc_info=True)
    return None


@functools.cache
def _extractor() -> type:
    from yt_dlp.extractor.youtube import YoutubeIE as YtdlpYoutubeIE

    # The class name is the extractor's key in yt-dlp: it must stay "Youtube"
    # to take the place of yt-dlp's own and to read its extractor_args.
    class YoutubeIE(YtdlpYoutubeIE):
        _page_title: str | None = None

        def _download_initial_data(self, *args: Any, **kwargs: Any) -> Any:
            page = super()._download_initial_data(*args, **kwargs)
            self._page_title = _title_on_page(page)
            return page

        def _real_extract(self, url: str) -> Any:
            self._page_title = None
            info = super()._real_extract(url)
            if self._page_title and info.get("title"):
                info["title"] = self._page_title
            return info

        def _extract_formats_and_subtitles(
            self, video_id: str, player_responses: Any, *args: Any, **kwargs: Any
        ) -> Iterator[Any]:
            try:
                listed = _by_media_key(player_responses)
            except Exception:
                logger.warning(
                    "Could not read the byte ranges YouTube lists for %s",
                    video_id,
                    exc_info=True,
                )
                listed = {}
            # Its formats, then (last) the subtitles by language.
            for item in super()._extract_formats_and_subtitles(
                video_id, player_responses, *args, **kwargs
            ):
                key = _media_key(item.get("url"))
                if key in listed:
                    item[LISTED_KEY] = listed[key]
                yield item

    return YoutubeIE


def read_more_from_youtube(ydl: Any) -> None:
    """Have ``ydl`` keep the English title and the listed ranges (``LISTED_KEY``).

    A yt-dlp this cannot be added to works as it does without it: titles stay
    in their own language, and streams are probed for their ranges.
    """
    try:
        ydl.add_info_extractor(_extractor()())
    except Exception:
        logger.warning(
            "Could not have yt-dlp keep more of YouTube's answer", exc_info=True
        )
