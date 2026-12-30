# Storage layout

Horde splits **media** and **app state** into two roots: `DOWNLOADS_DIR` and `DATA_DIR`. Paths are configurable; see [Environment variables](environment.md).

!!! warning "Local disk for `DATA_DIR`"
    `DATA_DIR` contains `horde.db`, a SQLite database in WAL mode. It must live on a local filesystem. SQLite WAL is unsafe on SMB/NFS and other network mounts and can corrupt the database. `DOWNLOADS_DIR` may be a network share.

## Downloads (`DOWNLOADS_DIR`)

Primary media library. Default in Docker: `/downloads` (host: `DOWNLOADS_PATH`).

### Downloaded videos

yt-dlp writes (into a [staging dir](#download-staging), then moved here) with this layout:

```text
<channel>/%(upload_date>%Y|Unknown year)s/%(title).150B [%(id).64B].%(ext)s
```

Free-text fields are truncated by **bytes** (Linux limits a name to 255 bytes, so emoji-heavy titles plus yt-dlp's `.f137.mp4.part` suffixes would otherwise fail), and yt-dlp's Windows filename rules are on because the library is often browsed over SMB (no trailing dots/spaces, no `: ? " < > | *`; reserved names like `CON` get a `_` prefix). Leading dots are dropped from channel and title names, so no video lands in a hidden folder or in Horde's own `.horde-staging` / `.horde-trash`. Files downloaded before this layout keep their names.

Example:

```text
downloads/
  Some Channel/
    2024/
      Interesting Talk [dQw4w9wgxcq].mp4
      Interesting Talk [dQw4w9wgxcq].en.vtt
```

| Piece | Meaning |
|-------|---------|
| Channel folder | The channel the library row carries: your channel override, else the uploader / channel from yt-dlp (max 80 bytes), else `Unknown channel` |
| Year | Upload year (`upload_date`) |
| Filename | Title + YouTube (or source) id in brackets + extension |

Supported library extensions: `.mp4`, `.mkv`, `.webm`, `.m4v`, `.mov` (the last two are served as MP4; they play when they hold H.264 or HEVC with AAC, as phones and cameras write them).

### Imports

```text
downloads/imports/
```

Files dropped or uploaded for the [import / review](../guides/import-review.md) queue land here (or anywhere under downloads that the scanner sees). After approval they are moved into the channel/year layout.

### Download staging

```text
downloads/.horde-staging/{job_id}/
downloads/.horde-staging/restore/     # an uploaded backup waiting to be restored
```

Every library download (new, re-download, change quality, replace) runs in its own staging dir with the same folder layout. Only after the file is validated and post-processed is it moved into the library (a same-path replace is atomic and the old copy is restored if the database write fails), so cancelling or failing a re-download never damages the file a library row points at. Paused jobs keep their staging dir so partial files resume. If restoring a replaced file ever fails, its previous copy is kept under `.horde-staging/<job>/.displaced/` (mirroring its library path) and logged at ERROR; boot restores it when its place is empty and never deletes it. The scanner ignores it. At boot, staging dirs of finished or missing jobs are removed (a loose file there that a library video points at is kept), and stale `.part` / `.ytdl` / ffmpeg temp files older than `HORDE_TEMP_SWEEP_HOURS` (default 6) that nothing references are swept.

### Trash { #trash }

```text
downloads/.horde-trash/{folder}/<path the file had under downloads/>
data/trash/{folder}/<path the file had under data/>          (thumbnails, seek sprites)
```

A video the user deletes with its file is moved here (a rename on the same filesystem, so it costs nothing and needs no extra space; if `.horde-trash` were on another filesystem the delete is refused, never copied) and kept for `HORDE_TRASH_DAYS` (default 7) before the hourly purge erases it. `{folder}` is a random token, not a number. Each folder holds a small `.horde-trash-manifest.json` that lets Horde move the files back after a crash. The database keeps one `trash_entries` row per video with what a restore needs. The scanner, the import queue, the temp sweep and orphan cleanup ignore the folder. It counts toward the library size limit.

!!! note "Visible over SMB"
    `.horde-trash` is a dot-folder, but a network share exports it like any other: someone browsing `DOWNLOADS_DIR` over SMB can see it (and the staging folder) unless the share hides dot-files. Do not move files in or out by hand; use the trash view in Horde, and delete the folder only after emptying the trash there. Folders in it that no database row owns are never deleted by Horde: if their video is still in the library the files are moved back, otherwise they are left (and logged once) for you to look at.

### Device staging (ephemeral)

```text
downloads/_device/{job_id}/
```

Temporary output for downloads to **This phone / tablet / computer**. Not indexed into the library; removed when the job card is dismissed (or by startup GC for orphaned dirs).

### Sidecars and temps

| Pattern | Role |
|---------|------|
| `*.vtt` | Subtitles (FFmpegSubtitlesConvertor post-process) |
| `*.nfo`, `*-thumb.jpg`, `tvshow.nfo` | Optional [media-server files](#media-server-files) |
| `*.part` | In-progress yt-dlp download |
| `.fNNN.*` | Per-format fragments before merge (e.g. `.f401.mp4`) |
| `.norm.*` / `*.norm.mp4` | Intermediate loudnorm output |
| `.compat.*` / `*.compat.mp4` | Intermediate AAC/faststart remux |
| `*.horde-h264.*` | H.264 compatibility copy and its temps ([below](#h264-sidecars)) |

### Media-server files { #media-server-files }

With **Media-server files** turned on (Settings → Library, off by default), Horde also writes files for Jellyfin, Kodi and Plex beside the media:

| Pattern | Role |
|---------|------|
| `<stem>.nfo` | Kodi episode metadata of the video |
| `<stem>-thumb.jpg` | Copy of the video's thumbnail |
| `<channel>/tvshow.nfo` | Kodi show metadata of the channel folder |

The scanner only looks at video extensions, so none of them is ever imported. Deleting a video with its file, trashing it and renaming a manual import take the first two along. Turning the setting off keeps them; **Remove sidecar files** deletes them. Contents and set-up: [Media servers](../guides/media-servers.md).

### H.264 sidecars { #h264-sidecars }

Next to a video, Horde can keep an H.264 compatibility copy (see [Playback compatibility](../guides/downloads.md#compatibility-codecs)):

| Pattern | Role |
|---------|------|
| `<stem>.horde-h264.mp4` | The finished copy (≤1080p, 8-bit H.264, AAC, faststart). Counted in storage stats (`compat_bytes`) |
| `<stem>.horde-h264.dl.*` | Temp while YouTube's H.264 stream downloads |
| `<stem>.horde-h264.enc.mp4` | Temp while a local encode runs |

The scanner ignores any name containing `.horde-h264.`, so copies never appear as separate videos. Deleting a video deletes its copy; renaming a manual import moves it. Temps are safe to delete when no job is running. Back up copies only if you want to skip regenerating them; they are rebuildable.

The scanner and cleanup logic ignore intermediate fragments so partial downloads do not appear as library videos.

!!! note "What to back up"
    Back up the whole downloads tree if you care about media. Temps can be deleted safely if a job is not running. See [Backup & restore](backup-restore.md).

## Data (`DATA_DIR`)

App state. Default in Docker: `/app/data` (host: `DATA_PATH`). The [desktop app](../getting-started/install-desktop.md#where-things-are-kept) keeps it in your user folder (for example `%LOCALAPPDATA%\Horde\data` on Windows), with the logs and the videos in their own places.

```text
data/
  horde.db                 # SQLite library + jobs + AI tables
  app_settings.json        # Settings UI persistence
  feed_meta_cache.json     # Channel feed metadata cache
  live_channels.json       # When subscribed channels were last checked and last live
  channel_faces.json       # Channels' profile pictures (addresses) and subscriber counts
  thumbnails/              # Cached poster images (`{id}.jpg`, `{id}_sm.jpg`, `playlist_{id}.jpg`)
  sprites/                 # Seek-preview sprite sheets (+ JSON sidecars)
  backgrounds/             # Custom UI backgrounds
  fonts/                   # Uploaded UI fonts
  avatars/                 # Profile pictures (`{user_id}_{version}.jpg`)
  backups/                 # Default folder for scheduled backups, and the
                           #   `horde-pre-*.db` copies taken before a migration
  restore/                 # A restore in progress and the last one's report
```

`backups/` holds scheduled backups (`horde-backup-*.zip`) unless Settings → System → Backup names another folder, plus a `media/` mirror of video files when they include videos ([Backup & restore](backup-restore.md#nightly)). `restore/` holds a checked backup waiting to be restored (`prepared.json`, `pending.json`, `staged-*/`), the data a restore replaced (`previous/`, deleted after 7 days), the list of video files still to copy back (`pending-media.json`) and the last restore's report (`last-restore.json`). Leave both alone while Horde runs.

| Path | Regenerable? |
|------|----------------|
| `horde.db` | **No** — source of truth for library rows, progress, playlists, AI meta |
| `app_settings.json` | Prefer keep; otherwise reconfigure in Settings |
| `feed_meta_cache.json` | Yes — rebuilt as feeds are browsed |
| `live_channels.json` | Yes — rebuilt by the next live checks |
| `channel_faces.json` | Yes — read again from YouTube as the channels are shown |
| `thumbnails/` | Yes — regenerate from media / source |
| `sprites/` | Yes — regenerate on demand |
| `backgrounds/`, `fonts/` | User uploads — keep if you customized appearance |
| `avatars/` | User uploads — profile pictures; lost pictures just show initials |
| `backups/` | Your backups — move them to another disk rather than delete them |
| `restore/` | Only during and shortly after a [restore](backup-restore.md#restore) |

Embeddings live **inside** `horde.db` (not as loose files). They are regenerable via AI maintenance jobs after a restore of media + DB schema, but wiping the DB loses tags, notes, watch position, and playlists.

## Related

- [Channel/year layout (design)](../design/channel-year-layout.md)
- [Backup & restore](backup-restore.md)
- [Data model](../architecture/data-model.md)
