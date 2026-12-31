# Monitoring

Horde has three probe endpoints, a stats summary for dashboards and a Prometheus endpoint. None of them forks a process or waits on the network, so polling them every few seconds is fine.

| Endpoint | Answers | Use it for |
|----------|---------|-----------|
| `GET /api/ping` | `{"ok": true, "boot": "…"}` | Liveness and the app's connectivity check. No database or disk work. `boot` is random per process, so a page waiting for a restart (after a restore) can tell the new process from the old one. |
| `GET /api/ready` | `200` or `503` | Readiness: can this instance serve? |
| `GET /api/health` | Status snapshot | The Settings → System panel, `update.sh`, dashboards. |
| `GET /api/stats/summary` | Library, queue and system numbers | Homepage and other dashboards ([Stats summary](#summary)). |
| `GET /api/metrics` | Prometheus text | Prometheus and Grafana ([Metrics](#metrics)). |

`/api/ping` and `/api/ready` are open to anyone who can reach Horde. An anonymous `/api/health` answers only `status`, `setup_required` and `auth_required`. The full health snapshot, the summary and the metrics need an administrator's session or the [monitoring token](#token).

## Monitoring token { #token }

Dashboards and Prometheus have no browser session. Give them the monitoring token instead: an administrator makes it in **Settings → System → Monitoring** (**Create token**).

- It looks like `hrd_mon_` followed by 43 random characters. Horde shows it once, when it is made, and keeps only its SHA-256 hash, so copy it then. The full addresses of the summary and the metrics are shown with it, as your browser reaches them; a dashboard in a container may need another host name for the same server. Settings shows its first characters, when it was made and when it was last used.
- Send it as a header, `Authorization: Bearer hrd_mon_...`. It is never read from a query string, so it does not end up in access logs or browser history.
- It reads `GET /api/stats/summary`, `GET /api/health` (the full snapshot, trimmed the way a member sees it: no video titles, channel names, addresses or error text) and `GET /api/metrics`. Anywhere else, and for any method other than GET, the header is ignored: the request is answered as if it carried no credentials (`401 auth_required`).
- With Horde at a [path of a shared address](remote-access.md#base-path), put the path first: `https://example.com/horde/api/metrics`. On Horde's own port both forms work.
- It is not an account. It gets no session or cookie and cannot play media, read titles, change settings or reach any other route.
- **Rotate** replaces it (the old token stops working at once) and **Revoke** deletes it. The same actions are `POST /api/system/monitoring-token`, `POST /api/system/monitoring-token/rotate` and `DELETE /api/system/monitoring-token`, administrators only.
- A wrong or revoked token on those three routes is answered `401 invalid_token` and logged as a warning with the path and the client address, never the token. After five wrong tokens from one address, further wrong tokens from it are answered `429 rate_limited` (with `Retry-After`) for a while, as failed sign-ins are. The right token is always accepted, so a forgotten old token on the same host never locks out a dashboard that has the new one.
- An `Authorization: Bearer` value that does not start with `hrd_mon_` (an auth proxy passing its own token on) is ignored, as if it were absent.
- A browser signed in as a member stays a member: its session wins over a token in the same request.
- The [host check](security.md#allowed-hosts) still applies: a request whose `Host` is not allowed is refused with `400` whatever token it carries.
- Host tools can use it too: with `HORDE_MONITORING_TOKEN` set (in the shell or the stack's `.env`), `update.sh` sends it and the health summary it prints after an update shows the version, yt-dlp and library counts. A wrong or rotated token is answered `401` and ignored, so it never affects the update or its rollback decision.

Treat the token like a read-only password for your stats. Anyone who has it can see how big your library is and how busy the server is, nothing more.

## Stats summary { #summary }

`GET /api/stats/summary` (token or administrator) answers flat groups of numbers. It holds aggregates only: no video titles, channel names or user names.

```json
{
  "library": {
    "video_count": 1824, "review_pending": 2, "channel_count": 96, "total_duration_seconds": 3417200,
    "video_bytes": 2349841203200, "total_bytes": 2361100553011, "trash_bytes": 4096000000,
    "added_24h": 3, "added_7d": 41
  },
  "disk": {
    "downloads_free_bytes": 1730000000000, "downloads_total_bytes": 7990000000000,
    "data_free_bytes": 310000000000
  },
  "downloads": {
    "active": 1, "queued": 4, "failed": 2, "completed_24h": 3,
    "paused": false, "held_code": null
  },
  "live": { "followed_channels": 23, "live_now": 2, "recording_now": 1 },
  "watch": { "watch_seconds_7d": 51840, "videos_finished_7d": 27 },
  "ai": { "jobs_queued": 12, "jobs_running": 1, "videos_indexed": 5310 },
  "youtube": {
    "paused": false, "paused_seconds_left": 0, "last_failure_kind": "rate_limit",
    "last_failure_age_seconds": 9300, "cookies_configured": true, "pot_provider_up": true
  },
  "system": {
    "version": "1.9.0", "update_available": false, "uptime_seconds": 86400,
    "ready": true, "workers_down": 0, "last_backup_age_seconds": 20160,
    "memory_rss_bytes": 412000000, "storage_warning": false
  },
  "generated_at": "2026-12-09T14:00:00Z"
}
```

| Field | Meaning |
|-------|---------|
| `library.video_count` | Videos in the library (not counting those waiting in Review). |
| `library.review_pending` | Downloaded videos waiting in Review (not in `video_count`). |
| `library.channel_count` | Channels those videos come from. |
| `library.total_duration_seconds` | Their running time. |
| `library.video_bytes` | Size of the video files. |
| `library.total_bytes` | Everything the library keeps on disk: videos, H.264 copies, thumbnails and the trash (the Storage panel's total). |
| `library.trash_bytes` | Deleted videos still in the [trash](../guides/library.md#trash). |
| `library.added_24h`, `library.added_7d` | Videos added in the last 24 hours and 7 days. |
| `disk.downloads_free_bytes`, `disk.downloads_total_bytes` | The volume holding the downloads folder. |
| `disk.data_free_bytes` | Free space on the volume holding the data folder (database, thumbnails). |
| `downloads.active`, `downloads.queued` | Downloads running and waiting. |
| `downloads.failed` | Failed jobs still listed on the Downloads page. |
| `downloads.completed_24h` | Library downloads whose video arrived in the last 24 hours. |
| `downloads.paused` | The queue is paused. |
| `downloads.held_code` | Why queued downloads wait for disk space (`library_full`, `would_exceed`, `low_disk` or `disk_full`), `null` when they do not. |
| `live.followed_channels` | Channels anyone follows, each counted once. |
| `live.live_now` | Followed channels live at their last check. Horde only checks while somebody has it open or wants "Subscribed channel went live" [notifications](notifications.md), so without either this drops to 0 after 20 minutes. |
| `live.recording_now` | Live broadcasts Horde is relaying right now (someone is watching them through Horde, which buffers them for rewind). Horde does not record whole broadcasts. |
| `watch.watch_seconds_7d`, `watch.videos_finished_7d` | Time watched and videos played to the end in the last 7 days, every account together. |
| `ai.jobs_queued`, `ai.jobs_running` | The AI queue. |
| `ai.videos_indexed` | Videos whose captions are in Ask's index. |
| `youtube.paused` | Horde's YouTube work (comments, captions, chat replay, channel video lists, Recommended, live checks) is backing off after a rate limit or bot check. Downloads keep trying. |
| `youtube.paused_seconds_left` | Seconds until that work resumes, `0` when it is not paused. |
| `youtube.last_failure_kind` | What the last failed YouTube request ran into: `rate_limit`, `bot`, `pot`, `cookies`, `unavailable`, `members`, `network` ...; `null` until one fails. |
| `youtube.last_failure_age_seconds` | How long ago that was. |
| `youtube.cookies_configured` | YouTube cookies are set up ([YouTube access](youtube-access.md)). |
| `youtube.pot_provider_up` | The PO-token provider answered its last probe; `null` when there is none or before the first probe. |
| `system.version` | The release (or the short commit of a development build). |
| `system.update_available` | The last update check's answer; `null` until a check has succeeded. Reading the summary never starts a check. |
| `system.uptime_seconds` | Seconds since the Horde process started. |
| `system.ready` | What [`/api/ready`](#ready) would answer. |
| `system.workers_down` | Background workers that are not running. |
| `system.last_backup_age_seconds` | Age of the newest [scheduled backup](backup-restore.md#nightly) in the backup folder, `null` when there is none. |
| `system.memory_rss_bytes` | Resident memory of the Horde process. |
| `system.storage_warning` | The data folder is on a network filesystem, where the database can be corrupted ([Storage safety](#storage)). |

The numbers come from a few `COUNT` and `SUM` queries and are kept for 20 seconds, so a dashboard that polls every 10 seconds costs one build per 20 seconds. The thumbnail folder (part of `total_bytes`) is measured at most every 10 minutes.

### Homepage { #homepage }

A [Homepage](https://gethomepage.dev) `customapi` widget shows up to four values. Put the token in Homepage's environment, not in `services.yaml`:

```yaml
# services.yaml
- Media:
    - Horde:
        href: http://horde.lan:8686
        icon: mdi-youtube
        widget:
          type: customapi
          url: http://host.docker.internal:8686/api/stats/summary
          refreshInterval: 30000
          headers:
            Authorization: Bearer {{HOMEPAGE_VAR_HORDE_TOKEN}}
          mappings:
            - field: library.video_count
              label: Videos
              format: number
            - field: library.total_bytes
              label: Library
              format: bytes
            - field: downloads.queued
              label: Queued
              format: number
            - field: live.live_now
              label: Live
              format: number
```

```yaml
# Homepage's compose file
environment:
  HOMEPAGE_VAR_HORDE_TOKEN: hrd_mon_...
extra_hosts:
  - "host.docker.internal:host-gateway"
```

`host.docker.internal` is not on Horde's default host list. Add it to [`HORDE_ALLOWED_HOSTS`](security.md#allowed-hosts) (`HORDE_ALLOWED_HOSTS=host.docker.internal`) or the widget gets `400`. A second widget can show other fields, for example `downloads.failed`, `system.update_available`, `disk.downloads_free_bytes` (`format: bytes`) and `watch.watch_seconds_7d` (`format: duration`).

## Ready { #ready }

`GET /api/ready` returns `200` when the database answers, the schema is at the latest migration and every background worker is running, and `503` otherwise:

```json
{
  "ready": false,
  "database": true,
  "migrations": true,
  "workers": { "scanner-poller": true, "horde-ai-worker": false },
  "problems": ["worker horde-ai-worker is not running"]
}
```

`/api/ready` answers `503` with the problem `shutting down` as soon as a stop signal arrives, so a proxy stops sending traffic while the workers wind down. It reads the stored migration revision with one cheap query and compares it with the head revision cached at startup.

A worker that finished its job on purpose (the codec probe backfill ends when nothing is left to probe) counts as running; one that crashed does not. Use `/api/ping` for the container healthcheck and `/api/ready` for "has it finished starting".

## Health { #health }

`GET /api/health` is built from values computed once at startup or refreshed in the background, plus three `COUNT` queries:

* `yt_dlp_version` is the library the app imports, read once at startup.
* `pot_provider` is refreshed every 30 s by a background probe of the PO-token sidecar; `status` is `pending` until the first probe lands.
* `ffmpeg` reports `flavor` (`jellyfin` or `debian`) and `version` as recorded in `/app/BUILD_INFO` when the image was built. It is `null` outside the image.
* `storage_warning` is a message when `DATA_DIR` sits on a network filesystem and `null` otherwise. See [Storage safety](#storage).

## Storage safety { #storage }

At startup Horde reads `/proc/self/mountinfo` to find the filesystem under `DATA_DIR`. If it is `nfs`, `nfs4`, `cifs`, `smb3`, `smbfs`, `9p` or `fuse.sshfs`, it logs an `ERROR` and reports `storage_warning` on `/api/health`.

SQLite's write-ahead log needs shared memory and file locks that network filesystems do not provide reliably, so a database there can be corrupted silently. Keep `DATA_DIR` on local disk (an SSD dataset on the host); only the downloads folder should live on network storage. The check is Linux only.

## Metrics { #metrics }

`GET /api/metrics` returns the [Prometheus text format](https://prometheus.io/docs/instrumenting/exposition_formats/) with no extra dependency. It is cheap (a few `GROUP BY` queries, `stat` calls and the cached [stats summary](#summary)), so scraping every 15 s is fine. It needs the [monitoring token](#token) or an administrator's session, and sits behind the same host check as the rest of `/api`.

| Metric | Type | Meaning |
|--------|------|---------|
| `horde_download_jobs{status}` | gauge | Download jobs per status (`queued` and `downloading` are the live queue). |
| `horde_download_queue_paused` | gauge | `1` while the queue is paused. |
| `horde_ai_jobs{status}` | gauge | AI jobs per status. |
| `horde_catalog_channels{status}` | gauge | Channel catalogs per status (`queued` + `indexing` is the catalog queue). |
| `horde_library_videos` | gauge | Videos in the library. |
| `horde_worker_up{worker}` | gauge | `1` when the background worker is running (or finished its one-shot job). |
| `horde_db_size_bytes{file}` | gauge | Size of `horde.db` and its `-wal` file. |
| `horde_last_backup_timestamp_seconds` | gauge | Modification time of the newest [scheduled backup](backup-restore.md) in the backup folder; `0` when there is none. |
| `horde_disk_bytes{volume,kind}` | gauge | Free and total bytes of the downloads and data volumes. |
| `horde_http_requests_total{status_class}` | counter | Responses by `2xx`, `4xx`, ... since start. |
| `horde_http_request_seconds_total` | counter | Total request handling time since start. |
| `horde_library_channels` | gauge | Channels in the library. |
| `horde_library_duration_seconds` | gauge | Running time of the library. |
| `horde_library_bytes{kind}` | gauge | `videos`, `total` (the Storage panel's total) and `trash`. |
| `horde_library_videos_added{window}` | gauge | Videos added in the last `24h` and `7d`. |
| `horde_download_queue_held` | gauge | `1` while queued downloads wait for disk space. |
| `horde_downloads_completed_24h` | gauge | Library downloads whose video arrived in the last 24 hours. |
| `horde_live_followed_channels` | gauge | Channels anyone follows. |
| `horde_live_channels_live` | gauge | Followed channels live at their last check. |
| `horde_live_recording` | gauge | Live broadcasts Horde is relaying and buffering right now. |
| `horde_watch_seconds_7d` | gauge | Seconds watched in the last 7 days, every account together. |
| `horde_watch_videos_finished_7d` | gauge | Videos played to the end in the last 7 days. |
| `horde_ask_videos_indexed` | gauge | Videos whose captions are in Ask's index. |
| `horde_build_info{version}` | gauge | Always `1`; the label is the running version. |
| `horde_update_available` | gauge | `1` when the last update check found a newer version (absent until a check succeeded). |
| `horde_uptime_seconds` | gauge | Seconds since the Horde process started. |
| `horde_ready` | gauge | `1` when `/api/ready` would answer ready. |
| `horde_review_pending_videos` | gauge | Downloaded videos waiting in Review. |
| `horde_youtube_paused` | gauge | `1` while Horde's YouTube work backs off after a rate limit or bot check. |
| `horde_youtube_paused_seconds` | gauge | Seconds until it resumes (`0` when not paused). |
| `horde_youtube_last_failure_timestamp_seconds{kind}` | gauge | When the last YouTube request failed, labelled with what it ran into (absent until one fails). |
| `horde_youtube_cookies_configured` | gauge | `1` when YouTube cookies are set up. |
| `horde_pot_provider_up` | gauge | `1` when the PO-token provider answered its last probe (absent without one). |
| `horde_process_resident_memory_bytes` | gauge | Resident memory of the Horde process. |
| `horde_storage_warning` | gauge | `1` when the data folder is on a network filesystem. |
| `horde_downloads_finished_total{outcome}` | counter | Download jobs that ended `completed` or `error` since Horde started. Unlike `horde_download_jobs`, dismissing finished jobs does not lower it. |

The numbers from `horde_library_channels` down come from the [stats summary](#summary) and change at most every 20 seconds.

Example alert rules:

```yaml
groups:
  - name: horde
    rules:
      - alert: HordeYouTubeBlocked
        expr: horde_youtube_paused == 1
        for: 30m
        annotations:
          summary: YouTube is rate-limiting Horde or asking for a bot check
      - alert: HordeDownloadsFailing
        expr: increase(horde_downloads_finished_total{outcome="error"}[1h]) >= 5
        annotations:
          summary: Five or more downloads failed in the last hour
      - alert: HordeNotReady
        expr: horde_ready == 0
        for: 10m
```

`horde_library_videos` counts every video, including those waiting in Review; the summary's `library.video_count` and the `horde_library_*` byte and channel gauges leave those out, like the Storage panel.

A Prometheus scrape job for a Compose install, with the [monitoring token](#token) in a file next to the Prometheus config:

```yaml
scrape_configs:
  - job_name: horde
    metrics_path: /api/metrics
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/horde_token
    static_configs:
      - targets: ["horde:8080"]
```

`credentials: hrd_mon_...` in place of `credentials_file` works too, but keeps the token in the config.

If you reach Horde under a hostname that is not on the LAN default list, add it to `HORDE_ALLOWED_HOSTS` or the scrape is answered with `400`.
