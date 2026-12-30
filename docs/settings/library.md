# Library

Controls under **Settings → Library** (`?tab=library`). Display and download prefs mostly sync via the [`ui` blob](index.md#three-layer-persistence); progress expiry, channel catalog, and metadata interval are **top-level** app settings.

## Display

### Continue watching & cards

| Setting | Key | Default | Storage |
|---------|-----|---------|---------|
| Show continue watching | `showContinueWatching` | `true` | UI blob |
| Progress bar on continue watching | `showProgressOnContinueWatching` | `true` | UI blob |
| Progress bar on all library videos | `showProgressOnAllVideos` | `false` | UI blob |
| Show dates on video cards | `showCardDates` | `true` | UI blob |

### Live streams

| Setting | Key | Default | Storage |
|---------|-----|---------|---------|
| Show live streams | `showLiveStreams` | `true` | UI blob |
| Color-code Recommended | `showRecommendedSources` | `false` | UI blob |

**Show live streams** lists subscribed channels that are live. **Color-code Recommended** outlines each Recommended card by where it is from (a solid accent outline for a video you have downloaded, a faded one for a channel you follow or have listed, none for a channel new to you) and shows the key beside the home tabs; it is off by default. Your subscriptions themselves are on the [Subscriptions](../guides/channels.md#subscriptions) page.

### Forget video progress

| Setting | Key | Default | Range | Storage |
|---------|-----|---------|-------|---------|
| Forget video progress after (days) | `progress_expiry_days` | `14` | 1–365 | Top-level `app_settings.json` (mirrored locally as `progressExpiryDays`) |

Saved watch position resets after this many days of **inactivity**. Server-wide: shown to administrators only.

!!! warning "`continue_watching_days` is backend-only"
    The continue watching **row** hides videos after **7 days**. That value is `continue_watching_days` in server `DEFAULTS` — fixed at 7, **not** editable in the UI, and not part of the client settings object. Do not confuse it with progress expiry.

### Default video sort

`defaultLibrarySort` (**default `added_at`**) is used when you open the library or after a temporary sort expires (3 hours in `horde.library-sort`).

| Value | Label |
|-------|--------|
| `added_at` | Recently added |
| `published_at` | Publish date |
| `title` | Title |
| `duration` | Duration |
| `file_size` | File size |
| `view_count` | View count |

(`random` exists as a live sort option but is not offered as the Settings default.)

### Channel list order (sidebar)

| Key | Default | Values |
|-----|---------|--------|
| `channelSort` | `recent_download` | `recent_download` \| `video_count` \| `alphabetical` \| `subscriber_count` |
| `channelOrder` | `desc` | `asc` \| `desc` |

## Downloads

Formerly the separate Downloads settings tab (legacy `?tab=downloads` → Library). The section is shown to accounts with the `download` permission (every administrator); the three personal rows below are per user.

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Show active download count in navigation | `showDownloadNavBadge` | `true` | Badge on Download while jobs are queued/running, and a ring with their overall progress while any is running |
| Default quality | `defaultDownloadPreset` | `"best"` | Quality of every download you start: the Download page, the watch page, the one-click download buttons (Recommended, Continue watching, search, History), playlist subscriptions and imports, channel pages and Ask. One of `best`, `2160p`, `1440p`, `1080p`, `720p`, `480p`, `audio`, `audio-160`, `audio-128`, `audio-64`. A cap means "up to": a video without that tier gets the best one under it, and a link with no video at all (a podcast) gets its audio. You can still pick another each time; a resolution picked on a channel page applies until you leave it. Not affected: channel auto-download (its own per-channel quality), clips, retries and re-downloads (the job's quality) |
| Normalize volume on download | `normalizeVolumeOnDownload` | `true` | Loudness normalization via ffmpeg on new downloads |
| Playback compatibility | `downloadVideoCodec` | `"av1"` | `av1` \| `h264_native` \| `h264_convert` \| `sidecar` (server key `download_video_codec`). Stamped onto every new download as `video_codec`. Legacy `h264` / `h265` migrate to `h264_convert`. |
| Resolution of compatibility copies (H.264) | `compatCopyResolution` | `"1080p"` | `1080p` \| `source` (server key `compat_copy_resolution`). Short-side cap for H.264 copies: 1080 or full size up to 4K. See [copy resolution](../guides/downloads.md#how-the-sidecar-works). |

The **Playback compatibility** panel (both rows above and the library actions below) is server-wide and shown to administrators only. New downloads use this server-wide choice, so members never see the panel; the API refuses a member's change to `download_video_codec` or `compat_copy_resolution` with 403 `admin_required`, and `GET /api/compat/summary` is for administrators.

The four modes, in the order the picker shows them:

- **AV1 only** (default): YouTube's AV1/VP9, copied. Smallest files, no encode, newest devices only. A device that cannot play a video can still get a one-off H.264 copy from the player.
- **H.264 only, up to 1080p** (`h264_native`): YouTube's own H.264. Every video preset is capped at 1080p, so 1440p/4K downloads are saved at 1080p. No conversion.
- **H.264 only, full resolution** (`h264_convert`): native H.264 up to 1080p; 1440p/4K download AV1, then are re-encoded to H.264 at source resolution and replace the original. Heavy; a GPU is strongly advised.
- **AV1 + H.264 copy** (`sidecar`): keeps the AV1 original and saves a ≤1080p H.264 copy beside it. For YouTube downloads the copy is YouTube's own H.264 (an extra download, not an encode); imports, existing videos, and videos without YouTube H.264 are encoded locally.

Each card shows **Storage** and **Server work** pills. Above the cards, Settings → Library shows the detected GPU, the encoder Horde will use, and whether **this device** can play AV1. Amber warnings appear when a GPU-heavy mode is selected and ffmpeg in the Horde process has no GPU encoder (NVENC/QSV/VAAPI/AMF), or when a GPU is visible but ffmpeg cannot use it. That probe is the Horde container, not Ollama; Settings → System **GPU** / **None detected** is the same device visibility. Setup: [GPU](../ops/environment.md#gpu).

Changing the mode only affects **new** downloads. Library actions appear under the picker:

- **Create N copies**: backfills an H.264 copy for every video that would benefit (with an estimated size), using YouTube's H.264 when available and a local encode otherwise. Shows running/queued counts and a **Cancel**.
- **Convert library to H.264** (only in `h264_convert`): re-encodes every AV1/VP9 original in place after a confirm step. This is destructive; the only way back is to download again.

The summary line shows library size, how many copies exist and their size, and "checking codecs of N" while the one-time background probe of existing videos finishes. Full tradeoffs: [Playback compatibility](../guides/downloads.md#compatibility-codecs).

## Metadata and video lists

These are **top-level** keys (not the `ui` blob). The whole section is server-wide and shown to administrators only; `GET /api/settings` gives members the defaults of `metadata_sync_interval_hours`, `channel_catalog_enabled` and `channel_catalog_max_videos` (the two YouTube search switches and `comments_enabled` keep their real values, because member screens use them).

### Channel catalog

| Setting | Key | Default | Range |
|---------|-----|---------|-------|
| Keep a list of each channel’s uploads | `channel_catalog_enabled` | `true` | boolean |
| Max listed videos per channel | `channel_catalog_max_videos` | `1000` | 100–5000 |
| YouTube results in channel search | `direct_youtube_search` | `true` | boolean |
| YouTube results in library search | `youtube_video_search` | `true` | boolean |
| Recommended looks on YouTube | `discovery_enabled` | `true` | boolean |
| Recommendations learn from the household | `discovery_household` | `true` | boolean |
| Show YouTube comments | `comments_enabled` | `true` | boolean |

The list and its size are under **Advanced**, at the end of the section. When the channel catalog is enabled, Horde lists **YouTube** channel uploads in the background (titles; descriptions for the newest ~200) when you download from a channel or open its feed, so feed search works beyond the loaded page. Non-YouTube channel URLs are skipped.

**Max listed videos per channel** caps how many of each channel's uploads are listed, newest first, for channel feed search and auto-download. It does not limit how many videos you can download, or how many [Ask indexes](#videos-indexed-per-channel).

**YouTube results in channel search** (YouTube-linked channel pages only) also queries YouTube’s in-channel search and adds matches that are not already on screen. Combined results follow the channel page **Recent / Popular** sort. Search text is sent to YouTube. Each channel can override this default with the **YT** control in its search box.

**YouTube results in library search** is the **YT** control inside the main search bar: when it is highlighted, the home search box queries YouTube for videos that are not already in your library or catalogs after you pause typing (or immediately on Enter). The same setting is in Settings → Library. Search text is sent to YouTube. This is not the channel-page setting above.

**Recommended looks on YouTube**: every few hours, for each person who opened Recommended in the last three days, Horde makes up to four YouTube searches built from what they watch and reads the up next list of up to three videos they liked; at most 30 calls an hour for everyone, 20 seconds apart, behind anything you are doing, and it pauses for a while when YouTube pushes back. The search words are sent to YouTube. It also needs **YouTube results in library search**. Off: Recommended picks from your library and listed channels only.

**Recommendations learn from the household**: library videos that people here with similar taste liked get a small lift in Recommended. Nobody is shown who watched what.

**Comments**: for every YouTube video in the library, Horde saves the top 100 comments and replies to the most popular threads, in the background (one video every 30 seconds, new downloads first, pausing for an hour when YouTube pushes back). They show under the video, count in library search and give Ask viewers' reactions when it answers about the video. Off turns all of that off for everyone: nothing is fetched, the watch page has no comments section (for streams too), and search and Ask leave comments out. Comments already saved stay in the database and come back when it is turned on again. Under the switch, Horde shows how much space they take; while comments are off, **Delete saved comments** removes them (`POST /api/settings/comments/delete`; `409 comments_enabled` while on). See [Comments](../guides/comments.md).

!!! tip "Long video lists"
    Values above **1000** can take a long time and may slow other YouTube work while listing. System → Background activity has **Refresh video lists** / **Full relist**.

### Metadata / catalog refresh interval

| Setting | Key | Default | Range |
|---------|-----|---------|-------|
| Refresh automatically every (hours) | `metadata_sync_interval_hours` | `24` | 1–168 |

How often Horde refreshes library video metadata and lists stale channel catalogs again in full.

### Metadata resync action

From Library → Metadata and video lists:

1. Choose fields: **Everything**, **Views**, **Thumbnails**, **Captions**, **Titles & descriptions**.
2. Click **Resync metadata** to pull fresh data from each video’s source URL.

Progress also appears under [System → Background activity](system.md#background-activity). When it is done, a message says how many videos were synced, and why others were not.

### Media-server files

| Setting | Key | Default |
|---------|-----|---------|
| Media-server files | `media_server_sidecars` | `false` |

Writes `.nfo` files and thumbnails next to your videos so Jellyfin, Kodi or Plex show proper titles, descriptions and artwork when pointed at the same folder. Turning it on starts a background backfill of the whole library (progress under Background activity); turning it off leaves the files. **Remove sidecar files** (available once the setting is off) deletes them. Administrators only; a member's `GET /api/settings` shows `false`. What is written and how to set up each server: [Media servers](../guides/media-servers.md).

## YouTube history

Everyone has it, for their own account. The line sums up your imported YouTube history (views, videos, the period it covers and when you last imported). **Import from Google Takeout** (**Import a newer export** once you have one) opens the import dialog; **Forget** deletes the imported views after a confirm. **Include YouTube in History stats** (`historyIncludeYoutube`, off) counts those views in the [History stats](../guides/history.md#youtube-views-in-the-stats). Details: [YouTube history](../guides/youtube-history.md).

## Subscriptions

A link to your [Subscriptions](../guides/channels.md#subscriptions). Administrators also choose:

| Setting | Key | Default | Storage |
|---------|-----|---------|---------|
| Subscribe to new channels from downloads (**Ask on the download** / **Always** / **Never**) | `new_channel_subscribe` (`ask` / `always` / `never`) | `ask` | `app_settings.json` |
| Include other users’ downloads | `new_channel_subscribe_members` | `true` | `app_settings.json` |

The first says what a finished download does when its requester does not subscribe to the channel: subscribe them, offer it (a **New channel** tag on the channel's newest download card, and a line in the **Download** menu of its videos), or nothing. Only YouTube channels can be subscribed to, and a channel somebody said no to is not offered again. The second appears once the server has member accounts and the first is not **Never**: with it on, members' downloads count too, and their subscriptions may turn Ask on for a channel without **Manage channel indexing**. Members read both (their download cards depend on them) but cannot change them. Details: [New channels from downloads](../guides/channels.md#new-channels-from-downloads).

## Ask

Everything about [Ask](../guides/ask.md) that is not the AI provider, in one section (models, video chat and summaries are under **Settings → AI**).

### Use my data

Whether Ask may read your own downloads, library, watch history and playlists (`helpChatData`): **Off**, **AI on my network only** or **Any AI, including cloud**. Only questions about your own things send any of it, and only what the question needs.

### Channels Ask can answer from

Shown to anyone with the `manage_ask` permission (**Manage channel indexing**) and administrators. Subscribing to a channel, by hand or through a download, adds it here by itself (see [Subscriptions](../guides/channels.md#subscriptions)). The YouTube channels whose captions [Ask](../guides/ask.md) indexes, each with its status, a progress bar and how many videos are indexed, have no captions or could not be fetched. **Add channel** looks a channel up by link or `@handle` and starts indexing it (with **Index past live streams** when it has any). Per channel: **Pause** / **Resume**, **Turn off** (deletes everything indexed for it, after a confirm) and **Index past live streams**. A channel's own settings sheet has the same switch in its **Ask** section. What these channels said is searched from the search bar (**Said in videos**) by everyone, and Ask answers from them when a question names one, or from a channel's page.

### Reading captions

On by default (`ask_read_captions`), with or without AI, and not shown while it is on. An administrator can have Ask turn it off for every channel (*"stop reading captions in the background"*); the section then says that it is off and offers **Turn on**. See [Ask](../guides/ask.md#how-much-of-a-channel-is-indexed).

### Videos indexed per channel

Administrators only (`ask_max_videos`, default `500`, 50 to 5000). Ask indexes this many of each channel's newest videos. A channel can have a limit of its own: open its page, click the indexed count in the header (or the gear) and set **Newest videos to index** for **This channel** or, as an administrator, **Every channel**. Lowering a limit deletes what Ask holds beyond it, after a confirm; raising it fetches the older videos' captions. Fetching captions takes about a day per 5,000 videos.

This is not the [channel catalog](#channel-catalog)'s **Max listed videos per channel**: the catalog is each channel's list of uploads, and a channel listed there is not indexed for Ask.

## Trash

Shown to anyone with the `delete_videos` permission (and administrators). The summary line gives the number of videos in the [trash](../guides/library.md#trash), their size and how many days the trash keeps them (`HORDE_TRASH_DAYS`; with `0` it says deletes are permanent). **Empty trash** erases everything after a confirm. **Show videos in the trash** opens the list: thumbnail, title, channel, size, who deleted it and when, and the days left, with **Restore** and **Delete forever** per video. A restore that would collide with the library (the same video downloaded again, or a download of it running) is refused with the reason.

The trash is here rather than under System → Storage because members who may delete videos need it, and the System tab is for administrators. Storage still shows the trash's share of the disk.

## See also

- [Settings overview](index.md)
- [History & continue watching](../guides/history.md)
- [Channels](../guides/channels.md)
- [System](system.md) — catalog refresh / relist
- [All settings](all-settings.md)
