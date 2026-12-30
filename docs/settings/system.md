# System

Controls under **Settings → System** (`?tab=system`). This tab is mostly **status and actions** — it does not own many persisted preference keys (catalog/AI pause reuse settings from [Library](library.md) and [AI](ai.md)).

## Updates

The first section of the tab shows this install's version and, when GitHub reports a newer one, **Update available** with the latest version or commit and a link to its release notes (or the commit). **Check for updates** checks again now; when GitHub does not answer, the section says **Could not check for updates**. With the [update button](../getting-started/updating.md#update-from-the-app) set up, **Update now** installs it; otherwise the section explains how to set the button up or run `bash update.sh` on the server.

See also [Updating](../getting-started/updating.md).

## Notifications

Where Horde sends messages (ntfy, Discord or a webhook) and which events each target wants: a failed download, a paused queue, an update that failed. Administrators add, test, edit, switch off and delete targets here; each target has a **Send test** button and shows the result inline. The list of events comes from the server. Setup for each service, the webhook format and the delivery rules are in [Notifications](../ops/notifications.md).

## Security

Administrators only. **Require two-factor authentication** (*Optional*, *Administrators*, *Everyone*) decides who must use a code from an authenticator app; see [Two-factor authentication](../ops/authentication.md#two-step-sign-in). Below it is a short **checklist**, computed by the server from what it can see: whether this page came over HTTPS, a proxy forwarding without `HORDE_TRUST_PROXY`, `HORDE_ALLOWED_HOSTS=*`, the two-factor requirement, administrators without it, `HORDE_AUTH_DISABLED`, `HORDE_ALLOW_PRIVATE_URLS` and a waiting update (or an update check that failed). A tick is fine, a `!` is worth a look, and *How* opens the [internet exposure checklist](../ops/internet-exposure.md). It is guidance for exposing Horde, not a scanner. API: `GET /api/system/security-checklist`.

## Monitoring

Administrators only. A read-only token for dashboards such as Homepage, and for Prometheus: **Create token** shows it once, with the addresses to use it at (copy it then; Horde keeps only a hash), after which the section shows its first characters, when it was made and when it was last used. **Rotate** replaces it, **Revoke** deletes it. It reads the stats summary, the health snapshot and the metrics and nothing else. Setup examples are in [Monitoring](../ops/monitoring.md#token). API: `GET`, `POST`, `DELETE /api/system/monitoring-token`, `POST /api/system/monitoring-token/rotate`.

## Documentation

When the wiki is bundled (`health.wiki_available`):

| Link | URL | Contents |
|------|-----|----------|
| Open wiki | `/wiki/` on this Horde host | This MkDocs site (product docs) |
| API (Swagger) | `/docs` on this Horde host | Interactive OpenAPI / Swagger UI |

!!! note "Two different `/docs`"
    In the running app, **`/docs`** is the API reference (Swagger UI). The product wiki is **`/wiki/`**. This markdown tree is what MkDocs builds into `/wiki/`.

## Status

Health snapshot from `GET /api/health`:

| Row | Source |
|-----|--------|
| Horde | The release it runs (`horde_version`, for example `v1.5.1`; a `main` follower shows commits past it, `v1.5.1-3-gabc1234`; a build from source without a release tag shows its short commit). Hover for the full commit. Plus update available / up to date when the update check succeeds |
| yt-dlp | `yt_dlp_version` |
| PO token provider | Connected / version, or error detail; **Not set up** when `YTDLP_POT_BASE_URL` is empty |
| AI provider | Disabled / Not set up / Connected (with the kind: OpenRouter, Ollama, OpenAI-compatible) / Not reachable — shows `ai.last_error` when not reachable |
| Cookies | Configured / Not configured (`youtube.cookies_configured`) |
| Library | Video count and library size (same figures as Storage above) |
| Pending import | Review queue depth |
| Active downloads | Count + **paused** when the download queue is paused, and the reason while downloads wait for disk space |
| AI queue | Depth (+ running / failed counts, blocked reason) from `workers` |
| Video list queue | Depth (+ listing) from `workers` |
| Last extract failure | Kind, the video or channel it targeted (a link, with the video's title and channel under it when Horde knows them) and the message, from `youtube.last_extract_failure` (when set). It is the last failure that says something about Horde reaching YouTube: a video's own state (a premiere or live stream not started yet, a removed or geo-blocked video, a members-only one) is not kept here, only logged at DEBUG; every failure that is kept is logged at INFO with the task that hit it (`YouTube lookup failed in feed-enrich (bot): ...`), so the server log says which job it was. Beside the kind, how long ago it happened ("12m ago", kept up to date while the page is open). For a rate limit the message is replaced by a countdown to when Horde's paused YouTube work (comments, chat replay, captions, Recommended, live checks) resumes, then "Retrying now". A bot check or PO token failure keeps its message and adds the countdown; other failures have no set retry, so they show no countdown. Members see the kind and the countdown, not the video |
| Disk free | Free / total bytes on the media volume |

See [Troubleshooting](../ops/troubleshooting.md) for `error_kind` values and restart recovery.

## Server log

**Open server log** opens the `/logs` page: everything Horde logged, newest first, including its debug detail and one line per request with how long it took, kept across restarts (about the last 50 MB). Filter it by level, text or one request, follow new lines as they come, or download the whole log as text. Details: [Logging](../ops/logging.md#the-server-log-in-the-app).

## Storage

Library footprint: total bytes used by videos, their H.264 copies, thumbnails and the [trash](../guides/library.md#trash), plus the video count. When the trash holds anything, its size is shown next to the count (linking to [Library → Trash](library.md#trash)), and in the limit bar below as a lighter segment.

**Max disk usage** caps that footprint (administrators only). Enter a size in GB; leave the field empty (or enter 0) for no limit, the default. While a limit is set, a bar shows the library size against it, turning amber from 90 %. Downloads wait while the library is at the limit and start again by themselves when there is room; see [Disk limits](../guides/downloads.md#disk-limits) for what is counted and how far a running download can overshoot. The limit is stored as `max_library_bytes` in the server settings.

## Backup

Administrators only. Details: [Backup & restore](../ops/backup-restore.md).

- **Create backup…** downloads one `.zip` with the accounts, settings, playlists, subscriptions, watch history, notes, tags and the list of videos. Choose **No videos**, **Only videos that can't be downloaded again** or **All videos** (each with its estimated size; all videos makes the backup about as large as the library), and optionally **Protect with a passphrase**.
- **Automatic backups** writes a backup to a folder on a schedule: on or off, the folder, daily or weekly, the hour, how many to keep, the videos and an optional passphrase. It shows the last result, and **Back up now** runs one at once. The defaults come from `HORDE_BACKUP_ENABLED` / `HORDE_BACKUP_HOUR` / `HORDE_BACKUP_KEEP` until the section is saved.
- **Restore** replaces everything on this Horde with a backup: upload one, or look for backups in a folder the server can see. Horde checks it and shows a preview; type `RESTORE` to confirm, and Horde restarts with the backup's data.
- **Last restore**, after a restore: the videos that aren't back on disk and why, with **Queue all**, **Retry failed**, **Show in library** and **Remove from library…**, and the progress of video files being copied back from the backup.

## Resources

CPU, RAM, disk, and **GPU** as seen from this Horde process (NVIDIA / AMD / Intel when the container can probe them).

The **GPU** card is always shown. **None detected** means the `horde` container has no card — Horde still runs. Deep link: `/wiki/ops/environment/#gpu`. How to pass a device in, and when you actually need one: [GPU](../ops/environment.md#gpu).

!!! tip
    AI workload sizing uses the **Ollama** machine instead — configure VRAM under [AI → Providers](ai.md#ollama).

## Background activity

Live and recent jobs (ffmpeg, downloads, AI, channel video lists, folder scans). **Recent activity** keeps about eight rows visible and scrolls through the last 50 finished jobs.

Also shown:

1. **Channel video lists** — each channel's list of uploads (not what [Ask](../guides/ask.md) has indexed: that is under [Library → Ask](library.md#channels-ask-can-answer-from)): queue depth, current channel/phase, errors, and how many lists are ready. Actions:
    - **Refresh video lists** — incremental: new channels + new uploads on ready lists
    - **Full relist…** — re-walk every channel up to `channel_catalog_max_videos` (can take a long time)
2. **AI** — compact queue status with pause/resume (`ai.paused`). **Embed missing** appears when some library videos have no embeddings and the queue is idle. **Provider** shows the provider kind and chat model. **Ollama GPU** (and host GPU util/temp) only appear when an Ollama server is in use. **Spend** (24h / 7-day totals, weekly budget if set, 24h call count) appears when the provider reports cost (OpenRouter).
3. **Metadata sync** — shown while a Library resync is running (done/failed/total + current title)

The channel video list section only appears when `channel_catalog_enabled` is on ([Library](library.md#channel-catalog)).

## Reset Horde

Last section on the System tab. **Reset Horde…** restores factory settings and sends you through the [setup wizard](../getting-started/first-run.md) again.

| Option | Effect |
|--------|--------|
| Reset (default) | Rewrite `app_settings.json` to defaults (`setup_completed: false`). Clear download job history, the AI job queue, OpenRouter usage ledger, and uploaded fonts/backgrounds. **Keep** library files, videos, playlists, catalogs, and watch progress. |
| **Erase all media** | Also delete every library file under the downloads volume, plus playlists, channel video lists, embeddings, AI meta/chat, thumbs, sprites, and the feed meta cache. Type `RESET` to confirm. |

Docker/env paths (`DOWNLOADS_PATH`, cookies, `OPENROUTER_API_KEY`, `OLLAMA_BASE_URL`) are **not** changed. This is not a substitute for deleting host volumes; see [Backup & restore](../ops/backup-restore.md).

## See also

- [Settings overview](index.md)
- [Library](library.md) — metadata resync, catalog caps
- [AI](ai.md) — providers and jobs
- [Troubleshooting](../ops/troubleshooting.md)
- [All settings](all-settings.md)
