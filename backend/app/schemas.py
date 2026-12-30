import re
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from .models import (
    DownloadDestination,
    JobStatus,
    ModelTestKind,
    ModelTestStatus,
    PlaylistSource,
    PlaylistVisibility,
    VideoStatus,
)
from .services import app_settings
from .services.discovery.tuning import Tuning

#: Largest list a bulk endpoint accepts (video ids, pasted URLs).
MAX_BULK_ITEMS = 1000
#: Playlist-sized lists (entries, ordering) can legitimately be much longer.
MAX_PLAYLIST_ITEMS = 5000
#: Videos of one YouTube playlist or channel; YouTube lists no more than this.
MAX_IMPORT_ITEMS = 20_000


def _http_url(value: str | None) -> str | None:
    """Links stored from user input are rendered as <a href>: http(s) only.

    An empty string is kept (the UI sends it to clear a field).
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return text
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise ValueError("Not a valid URL") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("A link must start with http:// or https://")
    return text


HttpUrl = Annotated[str, AfterValidator(_http_url)]


class SubtitleTrack(BaseModel):
    lang: str
    auto: bool = False


class SearchMatchReason(BaseModel):
    source: Literal[
        "title",
        "description",
        "tags",
        "notes",
        "captions",
        "comments",
        "related",
        "youtube",
    ]
    snippet: str | None = None


class ChapterRead(BaseModel):
    start_sec: float
    title: str


class CompatState(BaseModel):
    kind: str = "compat"
    status: str  # none | queued | running | ready | error
    stage: str | None = None
    progress: float = 0.0
    error: str | None = None


class VideoRead(BaseModel):
    id: int
    title: str
    channel: str | None
    channel_url: str | None
    tags: list[str]
    ai_tags: list[str] = []
    user_tags: list[str] = []
    description: str | None
    notes: str | None
    source_url: str | None
    has_thumbnail: bool
    has_sprites: bool = False
    subtitles: list[SubtitleTrack]
    file_path: str
    duration_sec: float | None
    file_size: int | None
    width_px: int | None
    height_px: int | None
    frame_rate: float | None
    # Actual on-disk stream (ffprobe), for client decode checks.
    vcodec: str | None = None
    acodec: str | None = None
    codec_string: str | None = None
    bit_depth: int | None = None
    is_hdr: bool = False
    # ≤1080p H.264 sidecar: compact lists only report has_compat.
    has_compat: bool = False
    compat_size: int | None = None
    compat: CompatState | None = None
    view_count: int | None
    channel_subscriber_count: int | None
    published_at: datetime | None
    added_at: datetime
    last_position_sec: float
    last_watched_at: datetime | None
    needs_review: bool
    platform: str | None
    #: yt-dlp live_status: ``was_live`` for a past stream (chat replay); None until known.
    live_status: str | None = None
    #: A YouTube Short: in the library, but not listed on its channel's page.
    is_short: bool = False
    status: VideoStatus
    metadata_synced_at: datetime | None
    source_title: str | None
    source_description: str | None = None
    #: The source's changed after somebody wrote their own here, and nobody has
    #: chosen between the two yet (full reads only).
    source_title_changed: bool = False
    source_description_changed: bool = False
    title_is_custom: bool
    description_is_custom: bool = False
    subtitles_pending: bool = False
    ai_summary: str | None = None
    ai_summary_length: str | None = None
    ai_summary_cost: float | None = None
    ai_summary_model: str | None = None
    embed_status: str | None = None
    embed_error: str | None = None
    tags_enriched_at: datetime | None = None
    processing_summary: bool = False
    processing_sprites: bool = False
    processing_chapters: bool = False
    chapters: list[ChapterRead] = []
    chapters_source: Literal["description", "source", "ai"] | None = None
    match_reason: SearchMatchReason | None = None


class VideoUpdate(BaseModel):
    title: str | None = None
    channel: str | None = None
    channel_url: HttpUrl | None = None
    tags: list[str] | None = None
    user_tag: str | None = None  # mark a newly added tag as user-defined
    description: str | None = None
    notes: str | None = None
    source_url: HttpUrl | None = None
    published_at: datetime | None = None
    # Setting a remote URL fetches and caches the image server-side.
    thumbnail_url: HttpUrl | None = None
    # Explicit clear/set for "Use source" / keep-custom flows.
    title_is_custom: bool | None = None
    description_is_custom: bool | None = None


class WatchProgressUpdate(BaseModel):
    # 1e7 s is about 115 days: beyond any video, and finite so it can be stored.
    position_sec: float = Field(ge=0, le=1e7, allow_inf_nan=False)
    watched_at: datetime | None = Field(
        default=None,
        description=(
            "When the position was reached, for a save sent late (queued on a "
            "device while the server was unreachable). It is applied only if "
            "the account has saved nothing newer since, from any device. "
            "Omitted: the position is current."
        ),
    )
    finished: bool = Field(
        default=False,
        description=(
            "The video played to its end. The position is then saved as 0 and "
            "the finish is recorded (channel retention's watched rule reads "
            "it). A plain save of 0 is not a finish."
        ),
    )


HistoryStatsRange = Literal["7d", "30d", "365d", "all"]


class HistoryStatsTotals(BaseModel):
    watch_seconds: float
    #: The same number of days just before the range (``None`` for ``all``).
    previous_watch_seconds: float | None
    #: Distinct videos watched in the range (including history from before watch
    #: time was recorded).
    videos_started: int
    videos_finished: int
    #: Days in the range with any watch time.
    active_days: int
    #: Consecutive days with watch time, ending today (or yesterday when nothing
    #: has been watched yet today). Not limited to the range.
    current_streak_days: int
    #: Views in the imported YouTube history in the range (``include_youtube``).
    youtube_views: int = 0


class HistoryStatsDay(BaseModel):
    day: str = Field(description="Local date, YYYY-MM-DD.")
    seconds: float
    finished: int
    #: YouTube views that day (``include_youtube``; they add no watch time).
    youtube_views: int = 0


class HistoryStatsChannel(BaseModel):
    name: str
    seconds: float
    #: Distinct videos watched (in Horde, plus on YouTube with ``include_youtube``).
    videos: int
    youtube_views: int = 0


class HistoryStatsTag(BaseModel):
    tag: str
    seconds: float
    videos: int


class HistoryStatsLibrary(BaseModel):
    total_videos: int
    total_size_bytes: int
    added_in_range: int
    #: Library videos this user has opened at least once (their History).
    watched_videos: int
    #: ``watched_videos / total_videos`` (0 for an empty library).
    watched_share: float


class HistoryStats(BaseModel):
    range: HistoryStatsRange
    tz: str
    #: First and last local day of the range (``all`` starts at the first day
    #: with watch time, or today).
    start_day: str
    end_day: str
    totals: HistoryStatsTotals
    #: One entry per day of the range, oldest first.
    days: list[HistoryStatsDay]
    #: The day in the range with the most watch time.
    best_day: HistoryStatsDay | None
    channels: list[HistoryStatsChannel]
    tags: list[HistoryStatsTag]
    #: Watch seconds by local weekday (0 = Monday) and hour; ``None`` when the
    #: range has no watch time.
    hours: list[list[float]] | None
    #: Whether the imported YouTube history is counted (views, never time).
    includes_youtube: bool = False
    #: YouTube views by local weekday and hour; ``None`` without any.
    youtube_hours: list[list[int]] | None = None
    library: HistoryStatsLibrary


class DownloadCreate(BaseModel):
    url: str
    quality_preset: str = "best"
    title_override: str | None = None
    channel_override: str | None = None
    notes_pending: str | None = None
    normalize_volume: bool = False
    destination: DownloadDestination = DownloadDestination.library
    video_codec: str | None = None
    playlist_id: int | None = None


class ClipCreate(BaseModel):
    """Save part of a video (a live or finished stream) as its own library video.

    A finished stream gives ``start_sec`` / ``end_sec`` (its own timeline). A
    stream that is still live gives how far behind the live edge each end is
    (``start_behind_live_sec`` > ``end_behind_live_sec``), measured when the
    request is sent; the server turns those into broadcast times.
    """

    url: str = Field(min_length=1, max_length=4000)
    title: str | None = Field(default=None, max_length=500)
    quality_preset: str = "best"
    start_sec: float | None = Field(default=None, ge=0, le=1e7, allow_inf_nan=False)
    end_sec: float | None = Field(default=None, ge=0, le=1e7, allow_inf_nan=False)
    start_behind_live_sec: float | None = Field(
        default=None, ge=0, le=1e7, allow_inf_nan=False
    )
    end_behind_live_sec: float | None = Field(
        default=None, ge=0, le=1e7, allow_inf_nan=False
    )


class DownloadBulkCreate(BaseModel):
    urls: list[str] = Field(max_length=MAX_BULK_ITEMS)
    quality_preset: str = "best"
    destination: DownloadDestination = DownloadDestination.library
    normalize_volume: bool = False
    video_codec: str | None = None


class DownloadBulkSkip(BaseModel):
    url: str
    reason: str


class DownloadPreview(BaseModel):
    is_playlist: bool
    title: str | None
    channel: str | None
    channel_url: str | None
    thumbnail_url: str | None = None
    entry_count: int | None
    view_count: int | None = None
    published_at: str | None = None
    published_label: str | None = None
    available_presets: list[str] = []
    preset_sizes: dict[str, int] = {}


class StoryboardRead(BaseModel):
    """Seek-preview sprite sheets hosted by YouTube (a finished video only).

    Tile ``i`` (``floor(t / interval_sec)``, up to ``count - 1``) is on sheet
    ``i // (columns * rows)``, row-major within it.
    """

    tile_width: int
    tile_height: int
    columns: int
    rows: int
    interval_sec: float
    count: int
    sheets: list[str]


class StreamPreviewMeta(BaseModel):
    id: str | None = None
    title: str | None = None
    channel: str | None = None
    channel_url: str | None = None
    thumbnail_url: str | None = None
    description: str | None = None
    duration: float | None = None
    view_count: int | None = None
    #: When the video was published (UTC); None when the source does not say.
    published_at: datetime | None = None
    source_url: str | None = None
    preview_height: int | None = None
    library_video_id: int | None = None
    available_presets: list[str] = []
    subtitles: list[SubtitleTrack] = []
    #: Live right now: play it through ``/api/live/{id}/master.m3u8``.
    is_live: bool = False
    #: A recording of a finished live stream (often hours long).
    was_live: bool = False
    #: yt-dlp live_status. ``was_live`` above is also true for ``post_live`` (still
    #: processing, on a timeline of its own); this tells the two apart.
    live_status: str | None = None
    #: YouTube's thumbnails for scrubbing; None for live or when there are none.
    storyboard: StoryboardRead | None = None
    #: Where this user left the stream (seconds); 0 plays from the start.
    resume_sec: float = 0.0


class StreamAiRead(BaseModel):
    """AI results saved for a streamed (not downloaded) video."""

    #: The YouTube id the results are kept under; None when the URL has none.
    youtube_id: str | None = None
    #: False for a source Horde cannot key (not a YouTube video).
    supported: bool = True
    summary: str | None = None
    summary_model: str | None = None
    summary_cost: float | None = None
    chapters: list[ChapterRead] = []
    #: Whether captions were found; None until something needed them.
    has_captions: bool | None = None
    #: When the saved results are deleted unless the stream is opened again or
    #: the video is downloaded (which moves them onto it). None: nothing saved.
    expires_at: datetime | None = None


class StreamAiAction(BaseModel):
    url: str = Field(..., min_length=1, max_length=4000)
    force: bool = False


class SubscribePrompt(BaseModel):
    """A finished download from a channel its requester does not subscribe to."""

    channel_url: str
    channel_name: str | None = None


class DownloadJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    quality_preset: str
    available_presets: list[str] = []
    status: JobStatus
    #: The caller asked for it (a finished one is then saved on their device).
    mine: bool = False
    #: The other account that asked for it. For administrators only.
    requested_by: str | None = None
    #: Finished, the caller may take it off the list, which everybody sees.
    may_remove: bool = True
    progress: float
    title: str | None
    title_override: str | None
    channel: str | None
    channel_override: str | None
    thumbnail_url: str | None
    notes_pending: str | None
    paused: bool
    error: str | None
    error_kind: str | None = None
    destination: DownloadDestination = DownloadDestination.library
    device_file_path: str | None = None
    #: Of a finished download to a device, kept with its file. A library video has
    #: its own.
    subtitles: list[SubtitleTrack] = []
    video_id: int | None
    replace_video_id: int | None = None
    file_size: int | None
    height_px: int | None = None
    video_codec: str = "av1"
    created_at: datetime
    #: Place in the queue, lowest first. None: the job's id.
    queue_rank: int | None = None
    #: Its details were read from YouTube, or could not be. A long queue is looked
    #: up slowly.
    looked_up: bool = False
    view_count: int | None = None
    duration_sec: int | None = None
    #: May be approximate (from "3 years ago").
    posted_at: datetime | None = None
    video_missing: bool = False
    superseded: bool = False
    playlist_id: int | None = None
    #: Why a queued job is not starting: it is waiting for disk space.
    held_reason: str | None = None
    #: A clip: the part of the video kept, in seconds from its start.
    clip_start_sec: float | None = None
    clip_end_sec: float | None = None
    #: Offer the caller to subscribe to the video's channel (new to them, and the
    #: administrator chose to ask about new channels).
    subscribe_prompt: SubscribePrompt | None = None

    @field_validator("destination", mode="before")
    @classmethod
    def _known_destination(cls, value: object) -> DownloadDestination:
        # Rows from older versions may hold a value that is no longer valid;
        # list the job as a library download instead of failing the whole list.
        try:
            return DownloadDestination(value)
        except ValueError:
            return DownloadDestination.library

    @field_validator("video_codec", mode="before")
    @classmethod
    def _normalize_video_codec(cls, value: object) -> str:
        from .services.ytdlp_formats import normalize_video_codec

        return normalize_video_codec(value)


class DownloadBulkResult(BaseModel):
    jobs: list[DownloadJobRead]
    skipped: int = 0
    skips: list[DownloadBulkSkip] = []
    #: All waiting downloads were cancelled meanwhile: the rest was not queued.
    cancelled: bool = False


class DownloadJobUpdate(BaseModel):
    title_override: str | None = None
    channel_override: str | None = None
    notes_pending: str | None = None


class DownloadQualityUpdate(BaseModel):
    quality_preset: str


class DownloadsCancelled(BaseModel):
    cancelled: int


class DownloadsChanged(BaseModel):
    changed: int


class DownloadsCleared(BaseModel):
    cleared: int
    #: Finished ones of other people, which stay. Only counted for an administrator,
    #: who may clear them too (``everyone=true``).
    others: int = 0


class DownloadMove(BaseModel):
    #: The waiting job to follow; None puts it first.
    after_id: int | None


class DownloadQueueStatus(BaseModel):
    paused: bool
    active_count: int
    queued_count: int
    #: Set while queued jobs wait for disk space: ``library_full``, ``would_exceed``,
    #: ``low_disk`` or ``disk_full``, with the sentence to show.
    held_code: str | None = None
    held_reason: str | None = None


class VideoRedownload(BaseModel):
    quality_preset: str = "best"
    normalize_volume: bool = False
    video_codec: str | None = None


class RetentionLimits(BaseModel):
    """The three optional limits of a retention rule (at most one of each)."""

    #: Keep only the newest N videos of the channel (publish date, else added date).
    keep_latest: int | None = Field(default=None, ge=1, le=100_000)
    #: Remove videos added more than this many days ago.
    max_age_days: int | None = Field(default=None, ge=1, le=3650)
    #: Remove videos someone finished more than this many days ago.
    remove_watched_after_days: int | None = Field(default=None, ge=1, le=3650)


class ChannelRetentionSummary(RetentionLimits):
    """The enabled rule, as shown on a channel's header."""

    enabled: bool = True


class ChannelStat(BaseModel):
    channel: str
    count: int
    last_download_at: datetime | None = None
    subscriber_count: int | None = None
    channel_url: str | None = None
    #: Set while the channel has an enabled retention rule.
    retention: ChannelRetentionSummary | None = None


class ChannelAvatarRead(BaseModel):
    """A channel's profile picture on YouTube's image host, and its subscribers as
    YouTube rounds them (null when unknown)."""

    url: str | None = None
    subscriber_count: int | None = None


class ChannelSearchHit(BaseModel):
    name: str
    url: str
    thumbnail_url: str | None = None
    subscriber_count: int | None = None


class ChannelSearchResponse(BaseModel):
    results: list[ChannelSearchHit] = []


class ChannelFeedEntry(BaseModel):
    id: str | None = None
    url: str
    title: str | None = None
    duration: float | None = None
    thumbnail_url: str | None = None
    view_count: int | None = None
    like_count: int | None = None
    dislike_count: int | None = None
    published_at: str | None = None
    # Honest UI string when the calendar day is unknown ("3 years ago", "2013").
    published_label: str | None = None
    # Channel display name (set for global catalog search).
    channel: str | None = None
    channel_url: str | None = None
    in_library: bool = False
    video_id: int | None = None
    library_height_px: int | None = None
    max_height: int | None = None
    match_reason: SearchMatchReason | None = None
    #: yt-dlp live_status: ``is_live`` (live now), ``was_live`` (a past stream), ...
    live_status: str | None = None
    #: People watching a broadcast live now, when known.
    concurrent_view_count: int | None = None
    #: The viewer watched it on YouTube (their imported Takeout history).
    youtube_watched: bool = False


class NextPartRead(BaseModel):
    """The upload that clearly continues a video (same series), if there is one.

    ``entry`` is None when the channel's next upload is not clearly the next
    part, or the channel is unknown; ``reason`` says why it matched. ``numbered``:
    the titles count ("Part 3", "Part 4"), so it may be called the next part;
    one that only shares a series tag is a suggestion like any other.
    """

    entry: ChannelFeedEntry | None = None
    reason: str | None = None
    numbered: bool = False


class StreamRelatedPage(BaseModel):
    """Related videos for a stream: library and not-downloaded ones, marked."""

    items: list[ChannelFeedEntry]
    next_cursor: str | None = None


class ChannelFeedPage(BaseModel):
    channel: str | None = None
    channel_url: str | None = None
    entries: list[ChannelFeedEntry] = []
    has_more: bool = False
    indexing: bool = False
    from_catalog: bool = False
    catalog_indexed: int = 0
    catalog_total: int | None = None
    catalog_complete: bool = False
    catalog_status: str | None = None
    direct_youtube_search_effective: bool | None = None
    youtube_video_search_effective: bool | None = None


# --- Google Takeout (YouTube history) -------------------------------------------

_YT_ID = r"^[A-Za-z0-9_-]{11}$"


class TakeoutHistorySummary(BaseModel):
    """The signed-in user's imported YouTube watch history."""

    total_views: int
    distinct_videos: int
    first_watched_at: datetime | None
    last_watched_at: datetime | None
    last_imported_at: datetime | None


class TakeoutSubscription(BaseModel):
    channel_url: str
    channel_name: str | None
    #: ``following`` already, ``unfollowed`` on purpose before, or ``new``.
    status: Literal["new", "following", "unfollowed"]


class TakeoutPlaylistRead(BaseModel):
    title: str
    playlist_id: str | None
    visibility: str | None
    video_ids: list[str]
    #: The user's playlist from an earlier import of this one, if any.
    existing_playlist_id: int | None
    #: Videos that playlist does not hold yet (all of them for a new one).
    new_videos: int


class TakeoutImportResult(BaseModel):
    #: The export had a watch history file (it may still hold no views).
    found_history: bool
    views_in_file: int
    #: Views not imported before (re-importing an export adds only these).
    new_views: int
    #: Views left out because their time could not be read (HTML exports in
    #: an unknown date format or time zone).
    views_skipped: int = 0
    history: TakeoutHistorySummary
    subscriptions: list[TakeoutSubscription]
    playlists: list[TakeoutPlaylistRead]


class TakeoutSubscriptionChoice(BaseModel):
    channel_url: str = Field(min_length=1, max_length=500)
    channel_name: str | None = Field(default=None, max_length=300)


class TakeoutPlaylistChoice(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    playlist_id: str | None = Field(default=None, max_length=100)
    video_ids: list[Annotated[str, Field(pattern=_YT_ID)]] = Field(max_length=20_000)


class TakeoutApplyRequest(BaseModel):
    subscriptions: list[TakeoutSubscriptionChoice] = Field(
        default_factory=list, max_length=10_000
    )
    playlists: list[TakeoutPlaylistChoice] = Field(
        default_factory=list, max_length=1_000
    )


class TakeoutApplyResult(BaseModel):
    #: Channels followed that were not followed before.
    followed: int
    playlists_created: int
    playlists_updated: int
    videos_added: int


class TakeoutClearResult(BaseModel):
    removed_views: int


class RewatchedVideo(BaseModel):
    """A video watched several times on YouTube that the library does not hold."""

    entry: ChannelFeedEntry
    views: int
    last_watched_at: datetime


class RewatchedPage(BaseModel):
    items: list[RewatchedVideo]
    next_cursor: str | None = None


class ChannelCatalogStatusItem(BaseModel):
    id: int | None = None
    channel_url: str
    channel_name: str | None = None
    status: str
    indexed_count: int = 0
    channel_total: int | None = None
    complete: bool = False
    max_videos: int = 1000
    phase: str | None = None
    last_error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    updated_at: str | None = None
    # None = inherit system default.
    direct_youtube_search: bool | None = None
    direct_youtube_search_effective: bool = True


class ChannelCatalogStatusResponse(BaseModel):
    enabled: bool = True
    running: bool = False
    current_channel: str | None = None
    current_channel_url: str | None = None
    current_phase: str | None = None
    done: int = 0
    total: int = 0
    catalog_id: int | None = None
    queue_depth: int = 0
    catalogs: list[ChannelCatalogStatusItem] = []
    # The row for the channel_url query parameter, when one was given and matched.
    channel_catalog: ChannelCatalogStatusItem | None = None
    direct_youtube_search: bool = True


class ChannelCatalogIndexRequest(BaseModel):
    channel: str | None = None
    url: str | None = None
    force: bool = False
    mode: Literal["incremental", "full"] = "incremental"


class ChannelCatalogIndexResult(BaseModel):
    queued: int = 0
    skipped: int = 0
    refreshed: int = 0
    catalog_id: int | None = None
    detail: str = ""


class ChannelCatalogYoutubeSearchUpdate(BaseModel):
    channel: str | None = None
    url: str | None = None
    # null = inherit the system Direct YouTube search default.
    direct_youtube_search: bool | None = None


class ChannelCatalogYoutubeSearchPref(BaseModel):
    channel_url: str
    direct_youtube_search: bool | None = None
    direct_youtube_search_effective: bool = True


class ChannelAutodownloadRead(BaseModel):
    configured: bool = False
    enabled: bool = False
    previous_mode: Literal["none", "count", "all"] = "none"
    previous_count: int | None = 10
    quality_preset: str = "1080p"
    include_completed_streams: bool = False
    channel_url: str | None = None
    channel_name: str | None = None
    pending_estimate: int = 0
    catalog_max_videos: int = 1000


class ChannelAutodownloadUpdate(BaseModel):
    channel: str | None = None
    url: str | None = None
    enabled: bool = False
    previous_mode: Literal["none", "count", "all"] = "none"
    previous_count: int | None = None
    quality_preset: str = "1080p"
    include_completed_streams: bool = False


class RetentionException(BaseModel):
    #: playlist, notes, in_progress, new or restored.
    code: str
    label: str


class ChannelRetentionRead(RetentionLimits):
    channel: str
    enabled: bool = False
    #: False when the rule has never been saved (the limits are then all unset).
    configured: bool = False
    last_run_at: datetime | None = None
    #: How many videos the latest run that removed any moved to the trash, and when.
    last_removed_count: int = 0
    last_removed_at: datetime | None = None
    #: False with ``HORDE_TRASH_DAYS=0``: the rules then remove nothing.
    trash_enabled: bool = True
    #: Videos that stay whatever the limits say.
    always_kept: list[RetentionException] = []


class ChannelRetentionUpdate(RetentionLimits):
    channel: str = Field(min_length=1)
    enabled: bool = False


class ChannelRetentionPreviewRequest(RetentionLimits):
    channel: str = Field(min_length=1)


class RetentionPreviewItem(BaseModel):
    id: int
    title: str
    size_bytes: int
    reason: str


class ChannelRetentionPreview(BaseModel):
    #: At most the first 200 (oldest first); ``count`` and ``total_bytes`` cover all.
    would_remove: list[RetentionPreviewItem]
    count: int
    total_bytes: int
    #: Videos a limit matched that an exception keeps.
    kept_by_exception: int


class TagStat(BaseModel):
    tag: str
    count: int


class StorageStats(BaseModel):
    total_bytes: int
    video_bytes: int
    thumbnail_bytes: int
    video_count: int
    # H.264 sidecars (counted in total_bytes, not video_bytes).
    compat_bytes: int = 0
    # Deleted videos waiting in the trash (counted in total_bytes: they still use disk).
    trash_bytes: int = 0


class ChannelRename(BaseModel):
    old_name: str
    new_name: str


class PlaylistCreate(BaseModel):
    name: str
    description: str | None = None
    #: Omitted: public for holders of manage_playlists, private for everyone else.
    visibility: PlaylistVisibility | None = None


class PlaylistUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    subscribed: bool | None = None
    quality_preset: str | None = None
    cover_video_id: int | None = None
    #: Owner only; making a playlist public takes manage_playlists.
    visibility: PlaylistVisibility | None = None


class PlaylistOwner(BaseModel):
    id: int
    username: str


class PlaylistRead(BaseModel):
    id: int
    name: str
    description: str | None
    source_type: PlaylistSource
    source_url: str | None
    subscribed: bool = False
    quality_preset: str | None = None
    last_synced_at: datetime | None = None
    sync_error: str | None = None
    created_at: datetime
    item_count: int
    position: int = 0
    cover_video_id: int | None = None
    has_custom_cover: bool = False
    thumbnail_video_id: int | None = None
    has_thumbnail: bool = False
    visibility: PlaylistVisibility = PlaylistVisibility.public
    #: None for a playlist that predates accounts and has no owner yet.
    owner: PlaylistOwner | None = None
    #: Whether the requesting user may rename, change or delete it.
    can_edit: bool = False
    #: Entries whose video is in the library; the other entries are streamed.
    downloaded_count: int = 0
    #: When no library video gives a cover: the YouTube id of the first streamed
    #: entry, whose YouTube thumbnail stands in.
    cover_youtube_id: str | None = None


class PlaylistEntry(BaseModel):
    """One playlist entry: a library video, or a video that is streamed."""

    #: The entry's own id (for removing and reordering it).
    id: int
    #: The library video; None when the entry is streamed.
    video: VideoRead | None = None
    youtube_id: str | None = None
    url: str | None = None
    title: str | None = None
    channel: str | None = None
    channel_url: str | None = None
    duration_sec: float | None = None


class PlaylistDetail(PlaylistRead):
    #: The downloaded entries' videos, in playlist order.
    videos: list[VideoRead]
    #: Every entry in playlist order, downloaded or streamed.
    entries: list[PlaylistEntry] = []


class PlaylistItemAdd(BaseModel):
    video_id: int | None = None
    url: str | None = None
    #: For a ``url`` not in the library: download it into the playlist (needs the
    #: download permission) instead of adding it to be streamed.
    download: bool = False


class PlaylistReorder(BaseModel):
    #: Entry ids in their new order (``item_ids``), or, from older clients,
    #: library video ids (``video_ids``).
    item_ids: list[int] = Field(default=[], max_length=MAX_PLAYLIST_ITEMS)
    video_ids: list[int] = Field(default=[], max_length=MAX_PLAYLIST_ITEMS)


class PlaylistServerCopies(BaseModel):
    """What the bulk download and remove actions would do to a playlist."""

    #: Streamed entries that "Download all" would queue.
    missing: int
    #: Library videos that "Remove from server" deletes (with
    #: ``POST /api/videos/bulk-delete``): those no other playlist has.
    removable_video_ids: list[int]
    #: Library videos it keeps because another playlist has them too.
    shared: int
    #: Disk space the removable videos use.
    removable_bytes: int


class PlaylistDownloadResult(BaseModel):
    queued: int
    #: Entries that could not be queued (already downloading, a bad link, ...).
    skipped: int


class PlaylistListReorder(BaseModel):
    playlist_ids: list[int] = Field(max_length=MAX_BULK_ITEMS)


class PlaylistImport(BaseModel):
    url: str
    quality_preset: str = "best"
    name: str | None = None
    entries: list[str] = Field(default=[], max_length=MAX_IMPORT_ITEMS)
    subscribe: bool = False
    #: Omitted: public for holders of manage_playlists, private for everyone else.
    visibility: PlaylistVisibility | None = None


class PlaylistPreviewEntry(BaseModel):
    id: str | None = None
    url: str
    title: str | None = None
    channel: str | None = None
    duration: float | None = None
    thumbnail_url: str | None = None
    view_count: int | None = None
    #: May be approximate (from "3 years ago").
    published_at: str | None = None


class PlaylistPreview(BaseModel):
    title: str | None = None
    channel: str | None = None
    entries: list[PlaylistPreviewEntry] = []
    #: The list is still being read: ask again for the same URL.
    reading: bool = False


class PlaylistSizeEstimateRequest(BaseModel):
    urls: list[str] = Field(max_length=MAX_BULK_ITEMS)


class PlaylistSizeEstimate(BaseModel):
    sizes: dict[str, dict[str, int]] = {}


class BulkVideoDelete(BaseModel):
    video_ids: list[int] = Field(max_length=MAX_BULK_ITEMS)
    delete_files: bool = False


class BulkVideoNotes(BaseModel):
    video_ids: list[int] = Field(max_length=MAX_BULK_ITEMS)
    notes: str


class BulkMetadataRefresh(BaseModel):
    video_ids: list[int] = Field(default=[], max_length=MAX_BULK_ITEMS)
    fields: list[str] = []  # views | thumbnails | captions | titles_descriptions | all


class MetadataRefreshResult(BaseModel):
    refreshed: int = 0
    failed: int = 0
    skipped: int = 0
    started: bool = False
    detail: str = ""
    total: int = 0


class MetadataSyncStatus(BaseModel):
    running: bool = False
    total: int = 0
    done: int = 0
    failed: int = 0
    skipped: int = 0
    current_title: str | None = None
    current_video_id: int | None = None
    fields: list[str] = []
    last_error: str | None = None
    #: What kind of failure that was, as on a download (``bot``, ``network``, ...).
    last_error_kind: str | None = None
    finished_at: str | None = None


class ActivityTaskRead(BaseModel):
    id: str
    kind: str
    group: str
    label: str
    reason: str | None = None
    engine: str | None = None
    detail: str | None = None
    video_id: int | None = None
    done: int | None = None
    total: int | None = None
    status: str
    started_at: float
    finished_at: float | None = None
    error: str | None = None


class SystemActivityRead(BaseModel):
    running: list[ActivityTaskRead] = []
    recent: list[ActivityTaskRead] = []
    queued: dict[str, int] = {}
    cpu_percent: float | None = None


class ServerLogEntryRead(BaseModel):
    """One line of the server log (``services/server_log``)."""

    #: Grows by one per line, across restarts; orders the lines.
    seq: int
    #: ISO 8601, UTC, milliseconds.
    ts: str
    level: str
    logger: str
    thread: str | None = None
    message: str
    request_id: str | None = None
    job_id: str | None = None
    #: The traceback, when the line was logged with one.
    exc_info: str | None = None


class ServerLogPage(BaseModel):
    """Server log lines, newest first; ``next_cursor`` reads further back."""

    items: list[ServerLogEntryRead]
    next_cursor: str | None = None
    #: The newest line in the whole log, filters aside (0 when it is empty): pass
    #: it as ``after`` to read only what is logged from now on.
    latest_seq: int = 0


class BulkPlaylistAdd(BaseModel):
    video_ids: list[int] = Field(max_length=MAX_BULK_ITEMS)


class ReadyResponse(BaseModel):
    """``GET /api/ready``: 200 when ``ready``, 503 otherwise."""

    ready: bool
    database: bool
    migrations: bool
    workers: dict[str, bool]
    problems: list[str]


# --- Accounts ---------------------------------------------------------------


class AllowedChannelRead(BaseModel):
    """A channel a restricted member may watch (parental controls)."""

    url: str | None = Field(default=None, max_length=2048)
    name: str | None = Field(default=None, max_length=300)
    #: The channel's other YouTube address, once a video of it has shown that both
    #: are one channel. Horde adds it; ignored when it is sent.
    also: str | None = Field(default=None, max_length=2048)


class AllowedChannelsWrite(BaseModel):
    """The channels a member may watch; ``null`` lifts the restriction."""

    channels: list[AllowedChannelRead] | None = Field(default=None, max_length=500)
    #: Hide YouTube comments, live chat and chat replay. Omitted: left as it is.
    hide_comments: bool | None = None
    #: Hide links to YouTube. Omitted: left as it is.
    hide_youtube_links: bool | None = None


class AuthUserRead(BaseModel):
    """The signed-in user. ``permissions`` is effective: all of them for an admin."""

    id: int
    username: str
    is_admin: bool
    permissions: list[str]
    #: Profile picture cache key; None when there is none.
    avatar_version: int | None = None
    #: Other accounts on a device may see this account's offline downloads there.
    share_downloads: bool = True
    #: Signs in with a code from an authenticator app (or a recovery code) as well.
    two_factor_enabled: bool = False
    #: An administrator requires two-factor authentication and this account has not set it up:
    #: until it does, the server answers everything but the setup routes with 403.
    two_factor_enrollment_required: bool = False
    #: Parental controls: the only channels this account may watch (null: any).
    allowed_channels: list[AllowedChannelRead] | None = None
    #: In force for this account (false while it has no limits): no comments or
    #: live chat, no links to YouTube.
    hide_comments: bool = False
    hide_youtube_links: bool = False


class AuthState(BaseModel):
    users_exist: bool
    authenticated: bool
    user: AuthUserRead | None = None
    setup_completed: bool


class RemovedAccounts(BaseModel):
    removed: list[int]


class LoginRequest(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=2000)


class SecurityCheckItem(BaseModel):
    id: str
    status: Literal["ok", "warn"]
    title: str
    detail: str
    #: Path under the wiki (`/wiki/<docs>`) that explains it.
    docs: str


class SecurityChecklistRead(BaseModel):
    #: A public host name is allowed, so Horde is (or is about to be) reachable from outside.
    exposed: bool
    items: list[SecurityCheckItem]


class TotpLoginRequest(BaseModel):
    """The second step of a two-factor sign-in."""

    #: The ``extra.pending_token`` of the ``totp_required`` answer.
    pending_token: str = Field(max_length=400)
    #: A code from the authenticator app, or a recovery code.
    code: str = Field(max_length=64)


class TwoFactorStatus(BaseModel):
    enabled: bool
    enabled_at: datetime | None = None
    recovery_codes_left: int = 0
    #: An administrator requires two-factor authentication of this account.
    required: bool = False


class TwoFactorSetupRequest(BaseModel):
    current_password: str = Field(max_length=2000)


class TwoFactorSetup(BaseModel):
    """What the person adds to their authenticator app (shown once, never stored in the client)."""

    #: The key in groups of four, for typing it in by hand.
    secret: str
    otpauth_uri: str
    #: The ``otpauth_uri`` as a QR code (SVG markup, drawn on the server).
    qr_svg: str


class TwoFactorConfirm(BaseModel):
    code: str = Field(max_length=64)


class TwoFactorProof(BaseModel):
    """Turning two-factor authentication off, or replacing its recovery codes."""

    current_password: str = Field(max_length=2000)
    #: A code from the authenticator app (or an unused recovery code).
    code: str = Field(max_length=64)


class TwoFactorRecoveryCodes(BaseModel):
    """Shown once: the server keeps only a keyed hash of each."""

    recovery_codes: list[str]


class BootstrapRequest(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=2000)
    share_downloads: bool = True


class MeUpdate(BaseModel):
    """Changes to your own account preferences."""

    share_downloads: bool
    #: Required to stop sharing: that password also unlocks your downloads offline.
    current_password: str | None = Field(default=None, max_length=2000)


class AuthLoginResult(BaseModel):
    user: AuthUserRead


class ForgotPasswordRequest(BaseModel):
    username: str = Field(max_length=200)


class PasswordResetRequest(BaseModel):
    username: str = Field(max_length=200)
    #: The code from the server log; case, spaces and dashes do not matter.
    code: str = Field(max_length=64)
    new_password: str = Field(max_length=2000)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=2000)
    new_password: str = Field(max_length=2000)


class PasswordVerify(BaseModel):
    password: str = Field(max_length=2000)


class ReauthRequest(BaseModel):
    """Prove the password again (and a code, if the account has two-factor authentication)."""

    password: str = Field(max_length=2000)
    #: An authenticator code or recovery code; needed when two-factor authentication is on.
    code: str = Field(default="", max_length=64)


class SessionRead(BaseModel):
    """One signed-in browser of an account."""

    id: int
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip: str | None = None
    user_agent: str | None = None
    #: "Safari on iPhone", parsed from ``user_agent``.
    device: str
    #: The browser making this request.
    current: bool


class SessionList(BaseModel):
    items: list[SessionRead]


class MediaTokenRead(BaseModel):
    token: str
    expires_at: datetime


class PermissionInfo(BaseModel):
    name: str
    label: str
    description: str
    default: bool


class UserRead(BaseModel):
    id: int
    username: str
    is_admin: bool
    disabled: bool
    #: Granted permissions (all of them for an admin). Parental controls
    #: (``allowed_channels``) withhold some while they are on.
    permissions: list[str]
    created_at: datetime
    last_login_at: datetime | None = None
    #: Profile picture cache key; None when there is none.
    avatar_version: int | None = None
    share_downloads: bool = True
    two_factor_enabled: bool = False
    #: Parental controls: the only channels this member may watch (null: any).
    allowed_channels: list[AllowedChannelRead] | None = None
    #: While there are no limits: the channels chosen when they were last lifted,
    #: to offer again.
    last_allowed_channels: list[AllowedChannelRead] | None = None
    #: What an administrator chose to hide from this member while it is limited;
    #: null: never chosen (nothing is hidden).
    hide_comments: bool | None = None
    hide_youtube_links: bool | None = None


class UserCreate(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=2000)
    is_admin: bool = False
    #: Members only. Omitted = the default grants (see /api/users/permissions).
    permissions: list[str] | None = None
    share_downloads: bool = True


class InviteCreate(BaseModel):
    """A one-time link for a new member to create their own account."""

    #: Who it is for ("Mum"); shown on the join page.
    label: str | None = Field(default=None, max_length=60)
    #: Omitted = the default grants (see /api/users/permissions).
    permissions: list[str] | None = None
    days: int = Field(default=7, ge=1, le=30)


class InviteRead(BaseModel):
    id: int
    label: str | None = None
    permissions: list[str]
    created_at: datetime
    expires_at: datetime


class InviteCreated(BaseModel):
    invite: InviteRead
    #: Shown only now: the link is ``<this server>/join?token=<token>``.
    token: str


class InviteCheckRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class InviteInfo(BaseModel):
    """What the join page shows about a valid invite."""

    label: str | None = None
    expires_at: datetime


class InviteAcceptRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    username: str = Field(max_length=200)
    password: str = Field(max_length=2000)


class UserUpdate(BaseModel):
    is_admin: bool | None = None
    disabled: bool | None = None
    password: str | None = Field(default=None, max_length=2000)
    permissions: list[str] | None = None
    share_downloads: bool | None = None


class FollowedChannelRead(BaseModel):
    channel_url: str
    channel_name: str | None = None
    #: download | manual | library | ask
    source: str
    created_at: datetime
    #: Its live streams are left out of the Live list and the feeds.
    hide_live: bool = False


class FollowListResponse(BaseModel):
    """Every channel the signed-in user follows (one page; ``next_cursor`` is null)."""

    items: list[FollowedChannelRead] = []
    next_cursor: str | None = None
    #: Channels unfollowed, or turned down when offered: not offered again.
    declined: list[str] = []


class FollowRequest(BaseModel):
    #: A channel URL or an ``@handle``.
    channel_url: str = Field(min_length=1, max_length=500)
    channel_name: str | None = Field(default=None, max_length=300)


class FollowUpdate(BaseModel):
    """Change how a followed channel shows (it stays followed)."""

    channel_url: str = Field(min_length=1, max_length=500)
    #: Leave its live streams out of the Live list and the feeds.
    hide_live: bool


class UnfollowResult(BaseModel):
    channel_url: str
    following: bool = False


class FollowPreviewRead(BaseModel):
    """A channel looked up by link or ``@handle`` before subscribing to it."""

    channel_url: str
    channel_name: str | None = None
    #: Its profile picture on YouTube's image host (None when unknown).
    avatar_url: str | None = None


class SubscribeAskIndexRequest(BaseModel):
    """Turn Ask indexing on for a channel the caller subscribes to."""

    channel_url: str = Field(min_length=1, max_length=500)


class SubscribeAskIndexResult(BaseModel):
    channel_url: str
    channel_name: str | None = None
    #: Uploads on the channel, as YouTube reports them (None: unknown).
    video_count: int | None = None
    #: Ask indexes it now (it was just turned on, or was on already).
    indexed: bool = False
    #: It was on already.
    already: bool = False


class LiveChannelRead(BaseModel):
    channel_url: str
    channel_name: str | None = None
    video_id: str
    title: str | None = None
    #: The game card YouTube shows for Gaming streams, when there is one.
    game: str | None = None
    viewers: int | None = None
    started_at: datetime | None = None
    thumbnail_url: str
    watch_url: str


class ChannelLiveResponse(BaseModel):
    """The broadcasts a channel is live with right now (``live: null`` when none).

    ``live`` is the one its ``/live`` page plays; ``broadcasts`` lists every one
    live at the same time (a tournament on several stages), that one first.
    """

    live: LiveChannelRead | None = None
    broadcasts: list[LiveChannelRead] = []


class LiveListResponse(BaseModel):
    """Followed channels that are live now (one page; ``next_cursor`` is null)."""

    items: list[LiveChannelRead] = []
    next_cursor: str | None = None
    #: False when the server's live checks are turned off (``HORDE_LIVE_POLL_SEC=0``).
    enabled: bool = True
    #: Channels that may be live are still being looked at: ask again in a moment.
    checking: bool = False


class LiveViewersRead(BaseModel):
    """How many are watching a live broadcast now (``viewers: null`` once it is
    not live, or while no count is known)."""

    viewers: int | None = None


class LiveVariantRead(BaseModel):
    """One video quality of a live broadcast."""

    width: int | None = None
    height: int | None = None


class LiveVariantsRead(BaseModel):
    """The video qualities a live broadcast's master playlist lists right now.

    A stream starts from YouTube's HLS ladder (up to 1080p) while the 1440p and
    2160p formats are still being looked up. ``settled`` is true once that
    lookup is over; a player that loaded the playlist before then loads it
    again to get the qualities it did not list yet.
    """

    settled: bool
    variants: list[LiveVariantRead] = []


class TrashItemRead(BaseModel):
    """A deleted video in the trash."""

    id: int
    video_id: int
    youtube_id: str | None = None
    title: str
    channel: str | None = None
    size_bytes: int
    trashed_at: datetime
    #: When it is erased for good (``trashed_at`` plus ``HORDE_TRASH_DAYS``).
    expires_at: datetime
    #: Username of who deleted it (None when that account is gone).
    trashed_by: str | None = None
    #: Served by ``GET /api/trash/{id}/thumbnail``; None when it had none.
    thumbnail_url: str | None = None
    #: Why it is here when nobody deleted it by hand, e.g. "Retention: keep latest 20".
    reason: str | None = None


class TrashPage(BaseModel):
    items: list[TrashItemRead]
    next_cursor: str | None = None


class TrashSummary(BaseModel):
    count: int
    total_bytes: int
    #: ``HORDE_TRASH_DAYS``: 0 means new deletes are immediate (entries already in the
    #: trash still expire after the default 7 days).
    retention_days: int


class TrashRestored(BaseModel):
    video_id: int
    title: str


class TrashEmptied(BaseModel):
    deleted: int
    freed_bytes: int


# --- Notifications (ntfy, webhook, Discord) ----------------------------------

NotificationKind = Literal["ntfy", "webhook", "discord"]


class NotificationEventOptionRead(BaseModel):
    key: str
    label: str
    description: str
    default: bool


class NotificationEventRead(BaseModel):
    """An event a target can subscribe to (the registry in ``services/notifications/events.py``)."""

    name: str
    label: str
    description: str
    #: On for a newly added target.
    default: bool
    options: list[NotificationEventOptionRead] = Field(default_factory=list)


class NotificationTargetRead(BaseModel):
    id: str
    name: str
    kind: NotificationKind
    url: str
    #: ntfy only.
    topic: str | None = None
    #: The last four characters of the access token (``••••abcd``); the token itself never leaves the server.
    token: str = ""
    token_set: bool = False
    enabled: bool
    events: list[str]
    options: dict[str, bool]


class NotificationsRead(BaseModel):
    targets: list[NotificationTargetRead]
    events: list[NotificationEventRead]
    max_targets: int
    #: Whether ``HORDE_PUBLIC_URL`` is set, so messages can link back to Horde.
    public_url_set: bool


class NotificationTargetCreate(BaseModel):
    name: str = Field(max_length=200)
    kind: NotificationKind
    url: str = Field(max_length=4096)
    topic: str | None = Field(default=None, max_length=200)
    #: An ntfy access token, or the bearer token a webhook expects.
    token: str | None = Field(default=None, max_length=1024)
    enabled: bool = True
    #: Event names; omitted means the registry's defaults.
    events: list[str] | None = Field(default=None, max_length=50)
    options: dict[str, bool] | None = None


class NotificationTargetUpdate(BaseModel):
    """Only the fields sent change. ``token``: omit or send the mask to keep it, "" to remove it."""

    name: str | None = Field(default=None, max_length=200)
    kind: NotificationKind | None = None
    url: str | None = Field(default=None, max_length=4096)
    topic: str | None = Field(default=None, max_length=200)
    token: str | None = Field(default=None, max_length=1024)
    enabled: bool | None = None
    events: list[str] | None = Field(default=None, max_length=50)
    options: dict[str, bool] | None = None


class NotificationTargetTest(NotificationTargetCreate):
    """A target to try before saving it. ``id`` borrows the stored token of a saved one."""

    id: str | None = Field(default=None, max_length=64)


class NotificationTestResult(BaseModel):
    ok: bool
    status_code: int | None = None
    #: A short fixed sentence, never the raw exception.
    error: str | None = None


class HelpChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=8000)


class HelpSource(BaseModel):
    path: str
    title: str
    url: str


class HelpSearchResult(BaseModel):
    """Ask about Horde without AI: the best documentation matches, as Markdown
    with ``[[setting:id]]`` links, and the pages they came from."""

    answer: str
    sources: list[HelpSource] = []


class HelpChatRequest(BaseModel):
    """One Ask-about-Horde question and the conversation before it."""

    message: str = Field(..., min_length=1, max_length=4000)
    #: Earlier turns, oldest first; the server keeps none.
    history: list[HelpChatTurn] = Field(default_factory=list, max_length=24)
    #: Where the user is in the app, e.g. "Settings, AI tab (/settings?tab=ai)".
    page: str | None = Field(default=None, max_length=300)
    #: What the user allowed the assistant to read of their downloads, library,
    #: history and playlists: nothing, only while the AI is on the local
    #: network (the server checks), or also with a cloud provider.
    data_consent: Literal["off", "local", "cloud"] = "off"


class HelpCatalogOption(BaseModel):
    value: str | float
    label: str


class HelpCatalogPage(BaseModel):
    """A page of the app the assistant can link to as ``[[page:id]]``."""

    id: str
    label: str
    path: str
    about: str
    #: Who sees it beyond everyone: ``admin`` or a permission name.
    access: str | None = None


class HelpCatalogSetting(BaseModel):
    """A setting the assistant can link to (``[[setting:id]]``) and, when
    ``chat`` is ``change``, offer to change (``[[set:id=value]]``)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    about: str
    keywords: str = ""
    #: Settings tab (``path`` is then /settings) or another page's path.
    tab: Literal["appearance", "library", "playback", "ai", "system"] | None = None
    pane: Literal["providers", "features", "jobs"] | None = None
    path: str = "/settings"
    #: ``data-setting`` element on that page to scroll to and flash (default: id).
    anchor: str | None = None
    access: str | None = None
    #: ``change``: the chat may offer an Apply card. ``link``: only point to it.
    chat: Literal["change", "link"]
    #: Where a change is saved: the user's own preferences, the server-wide
    #: settings or the AI settings (both administrator only).
    scope: Literal["personal", "server", "ai"] | None = None
    #: Settings key (personal: camelCase, may be ``a.b`` for a nested field).
    key: str | None = None
    type: Literal["bool", "enum", "number", "color"] | None = None
    options: list[HelpCatalogOption] | None = None
    min: float | None = None
    max: float | None = None
    #: How a number reads: ``percent`` (0-1 shown as %) or ``times`` (1 = 1×).
    format: Literal["percent", "times"] | None = None
    #: Other keys set along with this one (picking an accent color selects
    #: the Custom theme).
    implies: dict[str, str | bool] | None = None


class HelpCatalog(BaseModel):
    pages: list[HelpCatalogPage]
    settings: list[HelpCatalogSetting]


class HelpAssistantInfo(BaseModel):
    """What the assistant runs on, for the chat panel's notices."""

    #: The model's name (administrators only; members see null).
    model: str | None = None
    #: Rough strength: ``small`` local models struggle with CSS and long answers.
    tier: Literal["small", "medium", "large"] = "medium"
    #: Where questions (and any library data) are sent, in words.
    provider_label: str = ""
    #: True when the AI runs on this server or the local network.
    local: bool = False
    #: Whether the AI is configured and switched on at all.
    available: bool = False


class StreamWatchWrite(BaseModel):
    """How far the user got in a video they streamed without downloading it."""

    url: str = Field(min_length=1, max_length=500)
    title: str | None = Field(default=None, max_length=500)
    channel: str | None = Field(default=None, max_length=200)
    channel_url: str | None = Field(default=None, max_length=500)
    position_sec: float = Field(ge=0, le=7 * 86400)
    duration_sec: float | None = Field(default=None, ge=0, le=7 * 86400)
    finished: bool = False
    #: This playback began on the broadcast while it was live and is going on
    #: with its recording: saved, but not offered in Continue watching.
    began_live: bool = False


class HistoryKeysWrite(BaseModel):
    """History entries by key (a YouTube id, or ``video:<id>``)."""

    keys: list[str] = Field(min_length=1, max_length=MAX_BULK_ITEMS)

    @field_validator("keys")
    @classmethod
    def _short_keys(cls, keys: list[str]) -> list[str]:
        if any(not k or len(k) > 64 for k in keys):
            raise ValueError("Each key must be 1 to 64 characters")
        return keys


class HistoryTasteWrite(HistoryKeysWrite):
    """Let these watches shape recommendations (``use``), or stop them."""

    use: bool


def _topic_text(text: str) -> str:
    text = " ".join(text.split())
    if not any(ch.isalnum() for ch in text):
        raise ValueError("A topic needs at least one word")
    if not any(len(w) > 1 for w in re.findall(r"\w+", text)):
        raise ValueError("Use a word of two letters or more")
    return text


def _aware(when: datetime | None) -> datetime | None:
    if when is not None and when.tzinfo is None:
        raise ValueError("Give the expiry with a time zone (UTC)")
    return when


class RecTopicWrite(BaseModel):
    """An interest (shown more, searched for) or a blocked topic, typed in."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["interest", "block"]
    text: Annotated[str, AfterValidator(_topic_text)] = Field(
        min_length=1, max_length=80
    )
    #: Blocks: ``words`` (the words themselves) or ``similar`` (close in meaning).
    match: Literal["words", "similar"] = "words"
    #: Interests: how much of the feed they get.
    strength: Literal["low", "normal", "high"] = "normal"
    #: When it switches off by itself (null: never).
    expires_at: Annotated[datetime | None, AfterValidator(_aware)] = None


class RecTopicUpdate(BaseModel):
    """Change a topic; send only what changes (``expires_at`` null: never)."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, AfterValidator(_topic_text)] | None = Field(
        default=None, min_length=1, max_length=80
    )
    match: Literal["words", "similar"] | None = None
    strength: Literal["low", "normal", "high"] | None = None
    expires_at: Annotated[datetime | None, AfterValidator(_aware)] = None


def _algorithm_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Give the algorithm a name")
    return name


class RecAlgorithmWrite(BaseModel):
    """Save values as a named algorithm (picked at once)."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, AfterValidator(_algorithm_name)] = Field(
        min_length=1, max_length=60
    )
    #: Offered to every account in their algorithm picker.
    shared: bool = False
    values: Tuning


class RecAlgorithmUpdate(BaseModel):
    """Rename, share or unshare, or overwrite one of your algorithms."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, AfterValidator(_algorithm_name)] | None = Field(
        default=None, min_length=1, max_length=60
    )
    shared: bool | None = None
    #: New values ("Save"); you then rank with the algorithm again.
    values: Tuning | None = None


class RecTuningWrite(BaseModel):
    """Rank Recommended with a preset, a saved algorithm, or your own values."""

    #: A preset id, "custom" (then ``custom`` holds the values) or "algo:<id>".
    active: str = Field(min_length=1, max_length=40)
    custom: Tuning | None = None


class RecFeedbackWrite(BaseModel):
    """``video``: leave this video out. ``channel``: leave the channel out.
    ``suggestion``: stop suggesting the channel (its videos may still show)."""

    kind: Literal["video", "channel", "suggestion"]
    #: The video's key, or the channel's URL (may be empty when only its name,
    #: ``label``, is known).
    key: str = Field(default="", max_length=500)
    label: str | None = Field(default=None, max_length=300)


# --- Ask (channel knowledge) ---------------------------------------------------


class AskChannelRead(BaseModel):
    id: int
    channel_url: str
    channel_name: str | None = None
    #: queued | listing | indexing | ready | paused | error
    status: str
    include_streams: bool = False
    #: The channel's own limit on how many of its newest uploads are indexed
    #: (null: it follows the app-wide ``ask_max_videos``), and the one in force.
    max_videos: int | None = None
    limit: int
    #: Uploads the channel has on YouTube, when known (null: unknown).
    channel_total: int | None = None
    #: Uploads listed; captions fetched; still to fetch; without captions;
    #: unavailable (members-only or failed); searchable passages.
    videos: int = 0
    fetched: int = 0
    pending: int = 0
    no_captions: int = 0
    unavailable: int = 0
    passages: int = 0
    last_listed_at: datetime | None = None
    #: The administrator sees the YouTube error; members a generic one.
    last_error: str | None = None
    created_at: datetime


class AskChannelList(BaseModel):
    items: list[AskChannelRead]
    next_cursor: str | None = None
    #: False on a SQLite without FTS5: Ask cannot index or search.
    available: bool = True
    #: False while an administrator has turned fetching captions off.
    reading: bool = True


class AskChannelPreview(BaseModel):
    channel_url: str
    channel_name: str | None = None
    video_count: int | None = None
    has_streams: bool = False
    #: Set when Ask is already on for this channel.
    existing_id: int | None = None


class AskChannelCreate(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    include_streams: bool = False


class AskChannelUpdate(BaseModel):
    """Only the fields sent change. ``max_videos`` null returns the channel to
    the app-wide limit."""

    include_streams: bool | None = None
    max_videos: int | None = Field(
        default=None,
        ge=app_settings.ASK_MAX_VIDEOS_MIN,
        le=app_settings.ASK_MAX_VIDEOS_MAX,
    )


class AskSearchHit(BaseModel):
    channel_id: int
    channel_name: str | None = None
    #: So a result's channel name can open the channel's page.
    channel_url: str | None = None
    yt_id: str
    title: str | None = None
    published_at: str | None = None
    #: The library copy, when downloaded (links open it instead of the stream).
    library_video_id: int | None = None
    start_sec: float
    end_sec: float
    #: The matching text; matched words are wrapped in \u0002 … \u0003.
    snippet: str
    #: True for a hit in the title or description rather than the captions.
    in_description: bool = False


class AskSearchPage(BaseModel):
    items: list[AskSearchHit]
    next_cursor: str | None = None


class AskVideoRef(BaseModel):
    """A video Ask can answer from: a library video, or a stream by its URL."""

    library_id: int | None = None
    url: str | None = Field(default=None, max_length=4000)


class AskChatRequest(BaseModel):
    """One turn of Ask: answered from Horde (docs, settings, the user's data), channels or a video."""

    message: str = Field(..., min_length=1, max_length=4000)
    #: Continue this saved conversation; a new one is started when empty.
    thread_id: int | None = None
    #: Channels the chat is about when the question names none: the channel page
    #: it was opened on, or the previous answer's channels.
    channel_ids: list[int] = Field(default_factory=list, max_length=8)
    #: The Ask channel of the page the user is on (a channel page, or the
    #: channel of the video being watched): answered from when the question
    #: names no channel and is not about Horde itself.
    page_channel_id: int | None = None
    #: The YouTube id of the video being watched: its passages come first.
    page_video_id: str | None = Field(default=None, max_length=32)
    #: "Ask … instead" under a reply: answer this turn from Horde, or from the
    #: video (``video``), whatever the question names or the page is about.
    answer_from: Literal["horde", "video"] | None = None
    #: The video the user picked: answered from unless the question names
    #: Horde, asks how to do something in it or about the user's own things,
    #: names a channel or is about the page channel as a whole.
    video: AskVideoRef | None = None
    #: The watch page's video, when nothing is picked: as ``video``, and also
    #: left for a question about Horde's features that is not about the video.
    page_video: AskVideoRef | None = None
    #: Where the user is in the app (Horde answers only).
    page: str | None = Field(default=None, max_length=300)
    data_consent: Literal["off", "local", "cloud"] = "off"


class AskThreadSummary(BaseModel):
    id: int
    title: str
    updated_at: datetime


class AskThreadList(BaseModel):
    items: list[AskThreadSummary]
    next_cursor: str | None = None


class AskThreadMessage(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    #: Channel answers: ``{"kind": "channels", "channels", "references"}``;
    #: Ask about Horde answers: ``{"kind": "help", "sources"}``.
    sources: dict | None = None
    cost: float | None = None
    model: str | None = None
    created_at: datetime


class AskThreadRead(BaseModel):
    id: int
    title: str
    #: ``{"channels": [{id, name}]}`` or ``{"help": true}``: the last turn's source.
    scope: dict
    messages: list[AskThreadMessage]


class CommentRead(BaseModel):
    """A YouTube comment. ``replies`` holds the ones saved with it (top threads only)."""

    id: str
    author: str | None = None
    author_is_uploader: bool = False
    is_pinned: bool = False
    #: Hearted by the creator.
    is_hearted: bool = False
    like_count: int | None = None
    text: str
    #: Approximate: YouTube only says "3 years ago".
    published_at: datetime | None = None
    replies: list[CommentRead] = []


class VideoCommentsRead(BaseModel):
    """A library video's saved comments, in YouTube's "top" order.

    ``status``: ``saved``; ``pending`` (not fetched yet); ``disabled`` (turned off on
    YouTube); ``unavailable`` (private, removed or members-only); ``failed``;
    ``off`` (comments are turned off: nothing is listed); ``not_youtube``. Comments saved earlier
    are still listed when a later fetch finds them disabled or unavailable.
    """

    status: Literal[
        "saved", "pending", "disabled", "unavailable", "failed", "off", "not_youtube"
    ]
    youtube_id: str | None = None
    fetched_at: datetime | None = None
    #: YouTube's count of all the video's comments when they were fetched.
    total_count: int | None = None
    items: list[CommentRead] = []
    #: ``limit`` for ``GET /api/comments/youtube/{youtube_id}`` to read more.
    next_limit: int | None = None


class LiveCommentsRead(BaseModel):
    """The top ``limit`` comments of a YouTube video, read now (not saved)."""

    status: Literal["ok", "disabled", "unavailable"]
    total_count: int | None = None
    items: list[CommentRead] = []
    #: The next, larger ``limit``; null when there are no more comments to read.
    next_limit: int | None = None


class ChatReplayRun(BaseModel):
    """A piece of a chat message: text, or a custom emoji image with its shortcut."""

    text: str | None = None
    emoji_url: str | None = None
    emoji_alt: str | None = None


class ChatReplayItem(BaseModel):
    """One chat replay message, at ``offset_ms`` into the video."""

    id: str
    offset_ms: int
    kind: Literal["text", "paid", "sticker", "membership", "gift"]
    author: str | None = None
    badges: list[Literal["owner", "moderator", "member", "verified"]] = []
    runs: list[ChatReplayRun] = []
    #: Super Chat / Super Sticker amount as YouTube shows it ("$5.00").
    amount: str | None = None
    #: YouTube's tier colour, ``#rrggbb``.
    color: str | None = None
    sticker_url: str | None = None
    sticker_alt: str | None = None
    #: Membership or gift line ("Member for 6 months", "Gifted 5 memberships").
    header: str | None = None


class ChatReplayRead(BaseModel):
    """A stretch of a past stream's chat, read from YouTube now (never saved).

    ``status``: ``ok``; ``none`` (the video has no chat replay); ``unavailable``
    (private, removed, members-only or age-restricted without cookies). Pass
    ``next_cursor`` back as ``cursor`` for the stretch after this one; null at
    the end of the chat.
    """

    status: Literal["ok", "none", "unavailable"]
    items: list[ChatReplayItem] = []
    next_cursor: str | None = None


class LiveChatRead(BaseModel):
    """A live broadcast's chat at the viewer's moment, read from Horde's buffer.

    ``items`` were sent at or before ``cutoff_ms`` (the moment being watched,
    epoch ms) plus the ``ahead_ms`` asked for, and arrived after ``after``; pass
    ``next_after`` back as ``after``.
    ``removed`` lists messages YouTube deleted since ``after``. ``earliest_ms``
    is the send time of the oldest message Horde holds: chat from before it is
    not available. ``status``: ``ok``; ``none`` (no chat, or not live);
    ``unavailable`` (private, members-only or age-restricted without cookies).
    """

    status: Literal["ok", "none", "unavailable"]
    items: list[ChatReplayItem] = []
    removed: list[str] = []
    next_after: int = 0
    earliest_ms: int | None = None
    cutoff_ms: int


class ImportSuggestion(BaseModel):
    """Fields Horde can fill in for a review item. Only blanks are suggested."""

    title: str | None = None
    channel: str | None = None
    channel_url: str | None = None
    description: str | None = None
    published_at: datetime | None = None
    source_url: str | None = None
    tags: list[str] = []
    thumbnail_url: str | None = None
    # Where the suggestion came from: info_json, nfo, path or youtube.
    sources: list[str] = []

    def is_empty(self) -> bool:
        return not any(
            (
                self.title,
                self.channel,
                self.channel_url,
                self.description,
                self.published_at,
                self.source_url,
                self.tags,
                self.thumbnail_url,
            )
        )


class ReviewItemRead(VideoRead):
    """A video waiting in the import queue, with what its files suggest."""

    suggestion: ImportSuggestion | None = None


class ApproveSuggestedResult(BaseModel):
    approved: int = Field(description="Review items moved into the library.")
    remaining: int = Field(description="Review items still waiting.")


class SubscriptionRead(BaseModel):
    """A channel the user keeps up with, and how."""

    channel_url: str
    channel_name: str | None = None
    #: The signed-in user follows it (live list, new uploads in Recommended).
    following: bool = False
    #: New uploads download by themselves (server-wide).
    autodownload: bool = False
    quality_preset: str | None = None
    #: The enabled cleanup rule, if any (server-wide).
    retention: ChannelRetentionSummary | None = None
    #: Videos of the channel in the library.
    video_count: int = 0
    #: Its YouTube subscriber count, as last read from its page or for a library
    #: video (None: neither has one).
    subscriber_count: int | None = None
    #: Its profile picture, when that was read lately (None: ``/channels/avatar``
    #: reads it, and the count).
    avatar_url: str | None = None
    #: When Horde last finished reading the channel's uploads.
    checked_at: datetime | None = None
    #: What Ask is doing with its captions (``AskChannelRead.status``; None: off).
    ask_status: str | None = None


class SubscriptionList(BaseModel):
    items: list[SubscriptionRead] = []
    next_cursor: str | None = None


# --- Backup and restore ------------------------------------------------------

BackupMode = Literal["none", "unrecoverable", "all"]
RestoreReason = Literal["unrecoverable", "not_queued", "downloading", "failed"]
ServerPath = Annotated[str, Field(min_length=1, max_length=4096)]
#: Never logged or returned.
Passphrase = Annotated[str, Field(max_length=1024)]


class ModeEstimateRead(BaseModel):
    bytes: int = Field(description="Rough size of the backup file.")
    videos: int = Field(description="Video files it would include.")


class BackupEstimateRead(BaseModel):
    """How large a backup would be in each mode."""

    none: ModeEstimateRead
    unrecoverable: ModeEstimateRead
    all: ModeEstimateRead


class BackupSettingsRead(BaseModel):
    enabled: bool
    dir: str
    frequency: Literal["daily", "weekly"]
    hour: int
    keep: int
    media: BackupMode
    #: The passphrase itself is never returned.
    passphrase_set: bool
    #: The folder is inside Horde's data folder (so on the same disk).
    dir_inside_data: bool


class BackupSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    dir: ServerPath
    frequency: Literal["daily", "weekly"]
    hour: int = Field(ge=0, le=23)
    keep: int = Field(ge=1, le=3650)
    media: BackupMode
    passphrase: Passphrase | None = Field(
        default=None,
        description="None keeps the stored passphrase; an empty string removes it.",
    )


class BackupRunRead(BaseModel):
    at: datetime
    ok: bool
    path: str | None = None
    size: int | None = None
    error: str | None = None


class MediaRestoreRead(BaseModel):
    """Copying a restored backup's video files back into the library."""

    total: int
    done: int
    failed: int
    current: str | None = None
    #: Why the copy stopped early (it runs again at the next start).
    error: str | None = None
    #: Still copying: Queue all waits until it ends.
    running: bool = False


class BackupStatusRead(BaseModel):
    running: Literal["scheduled", "manual"] | None = None
    last: BackupRunRead | None = None
    media_restore: MediaRestoreRead | None = None


class DownloadTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media: BackupMode
    passphrase: Passphrase | None = None


class DownloadTokenRead(BaseModel):
    #: Single use, valid for a minute: open it as an ordinary link.
    url: str


class BackupCountsRead(BaseModel):
    videos: int = 0
    users: int = 0
    playlists: int = 0
    #: Videos that can't be downloaded again (no source link).
    unrecoverable: int = 0


class RestoreScanRequest(BaseModel):
    folder: ServerPath


class FoundBackupRead(BaseModel):
    path: str
    created_at: datetime
    horde_version: str
    mode: BackupMode
    encrypted: bool
    size: int
    counts: BackupCountsRead


class RestorePrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: ServerPath
    passphrase: Passphrase | None = None


class PreparedRead(BaseModel):
    """A checked backup, ready to restore with ``POST .../start``."""

    id: str
    created_at: datetime
    horde_version: str
    mode: BackupMode
    encrypted: bool
    counts: BackupCountsRead
    #: Video files the backup lists that were found (in it or its mirror).
    media_found: int
    media_missing: int
    size: int


class RestoreStartRequest(BaseModel):
    id: str = Field(min_length=1, max_length=64)


class RestoreStartedRead(BaseModel):
    #: Horde stops now; it is started again by Docker or the desktop app.
    restarting: bool = True


class LastRestoreRead(BaseModel):
    at: datetime
    backup_created_at: datetime
    horde_version: str
    counts: BackupCountsRead
    #: Videos left "not on disk" once the data was in place.
    missing: int
    #: Files still to be copied back from the backup.
    media_pending: int
    error: str | None = None
    #: The administrator has seen the Restore finished dialog.
    answered: bool


class RestoreReasonCounts(BaseModel):
    unrecoverable: int = 0
    not_queued: int = 0
    downloading: int = 0
    failed: int = 0


class RestoreReportItemRead(BaseModel):
    video_id: int
    title: str
    channel: str | None = None
    reason: RestoreReason
    error: str | None = None
    error_kind: str | None = None
    size: int | None = None


class RestoreReportPage(BaseModel):
    """Restored videos that are not on disk, and why."""

    items: list[RestoreReportItemRead]
    next_cursor: str | None = None
    counts: RestoreReasonCounts
    #: Known file sizes added up per reason.
    sizes: RestoreReasonCounts


class RestoreQueueRequest(BaseModel):
    #: Only videos whose last download failed (else every one not queued yet).
    only_failed: bool = False


class RestoreQueueRead(BaseModel):
    queued: int


# --- Model tests (Settings -> AI -> Model tests) ---

ModelTestSetting = Literal["embedding", "background", "assistant"]
#: A setting's run, or writing the test set.
ModelTestJob = Literal["test_set", "embedding", "background", "assistant"]


class ModelTestRunRead(BaseModel):
    """A model-test job: writing the test set, or testing models for one
    setting. ``progress_*`` follow the job while it runs; ``cost_usd`` is what
    the provider reported so far, beside the estimate made when it started."""

    id: int
    kind: ModelTestKind
    status: ModelTestStatus
    models: list[str]
    judge_model: str | None = None
    writer_model: str | None = None
    sample_size: int | None = None
    progress_step: str = ""
    progress_done: int = 0
    progress_total: int = 0
    cost_usd: float = 0.0
    estimate_low_usd: float | None = None
    estimate_high_usd: float | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ModelTestRunPage(BaseModel):
    """Newest first. Pass ``next_cursor`` back as ``cursor``."""

    items: list[ModelTestRunRead]
    next_cursor: str | None = None


class TestSetSummary(BaseModel):
    written_at: str
    writer_model: str
    #: Videos the set holds keys for.
    videos: int
    cost_usd: float
    #: Keys the checks dropped (a video can lose several).
    dropped: int


class TestSetDropped(BaseModel):
    video: str
    title: str
    reason: str


class TestSetPart(BaseModel):
    at: str
    about: list[str]


class TestSetSearch(BaseModel):
    q: str
    kind: str


class TestSetQuestion(BaseModel):
    q: str
    reference: str
    facts: list[str]


class TestSetVideo(BaseModel):
    """One video's keys: what its summary must say (each group's wordings are
    alternatives), the subjects its tags must cover, where its chapters begin,
    the searches that must find it and the questions it answers."""

    id: str
    title: str
    channel: str
    facts: list[list[str]]
    topics: list[list[str]]
    parts: list[TestSetPart]
    searches: list[TestSetSearch]
    questions: list[TestSetQuestion]


class TestSetRead(TestSetSummary):
    items: list[TestSetVideo]
    dropped_videos: list[TestSetDropped]


class ModelTestSettingModels(BaseModel):
    current: str
    #: "" where Horde has no recommendation for this provider.
    recommended: str


class ModelTestDefaults(BaseModel):
    writer: str
    judge: str
    settings: dict[ModelTestSetting, ModelTestSettingModels]


class ModelTestsOverview(BaseModel):
    test_set: TestSetSummary | None = None
    defaults: ModelTestDefaults
    runs: ModelTestRunPage


def _model_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("A model name is required")
    return name


ModelName = Annotated[
    str, Field(min_length=1, max_length=200), AfterValidator(_model_name)
]


class WriteTestSetRequest(BaseModel):
    writer_model: ModelName
    sample_size: int = Field(30, ge=10, le=100)


class RunChoice(BaseModel):
    setting: ModelTestSetting
    models: list[ModelName] = Field(min_length=1, max_length=4)

    @field_validator("models")
    @classmethod
    def _each_model_once(cls, models: list[str]) -> list[str]:
        if len(set(models)) != len(models):
            raise ValueError("Each model is tested once per run")
        return models


class StartRunsRequest(BaseModel):
    #: Write a new test set first; the runs are tested on it.
    write: WriteTestSetRequest | None = None
    runs: list[RunChoice] = Field(min_length=1, max_length=3)
    #: The Assistant run's judge; its default when left out.
    judge_model: str | None = Field(None, max_length=200)


class EstimateRequest(BaseModel):
    write: WriteTestSetRequest | None = None
    runs: list[RunChoice] = Field(default_factory=list, max_length=3)
    judge_model: str | None = Field(None, max_length=200)


class EstimateLineRead(BaseModel):
    setting: ModelTestJob
    model: str
    role: Literal["tested", "judge", "writer"]
    #: None when the model has no price (``reason`` says why).
    low_usd: float | None = None
    high_usd: float | None = None
    reason: str | None = None


class EstimateRead(BaseModel):
    """The priced lines added up; a range because a model that reasons
    writes more than it shows."""

    low_usd: float
    high_usd: float
    lines: list[EstimateLineRead]


class ReportQuestion(TestSetQuestion):
    """An Ask question as it was asked: from its video's page, or over its
    channel."""

    id: str
    video: str


class ModelTestReport(BaseModel):
    run: ModelTestRunRead
    #: The run's report, once it is done, without its copy of the keys
    #: (every caption): ``items`` and ``questions`` carry what it shows.
    report: dict[str, Any] | None = None
    #: The keys the run was scored against (the report's own copy), by video.
    items: list[TestSetVideo] = []
    #: Every Ask question in that copy, as asked.
    questions: list[ReportQuestion] = []
