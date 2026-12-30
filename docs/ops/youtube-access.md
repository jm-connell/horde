# YouTube access

YouTube frequently challenges automated clients (bot checks, PO tokens, cookies). Horde ships a POT sidecar by default and adds rate-limited extracts so browsing a channel feed does not open dozens of parallel sessions.

## bgutil POT sidecar

Compose includes:

```yaml
bgutil-pot:
  image: brainicism/bgutil-ytdlp-pot-provider:2.0.2
```

Horde is configured with:

```text
YTDLP_POT_BASE_URL=http://bgutil-pot:4416
```

The sidecar is reachable only on the Compose network; do not publish port 4416 on the host. Since 2.0 the provider binds to localhost unless started with `--host 0.0.0.0` (the Docker image passes this by default), so a provider run natively on another machine needs that flag.

The [bgutil yt-dlp POT provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) supplies Proof-of-Origin tokens over HTTP. Horde wires this into yt-dlp extractor args when `YTDLP_POT_BASE_URL` is set. YouTube player clients follow yt-dlp’s current defaults (minus `android_vr`, whose media URLs now 403 after about a minute of playback).

!!! tip "Health"
    `GET /api/health` includes a `pot_provider` block (`ok` / `error`, URL, version) from a background ping of `{YTDLP_POT_BASE_URL}/ping` every 30 seconds (`pending` until the first one lands), plus `youtube.cookies_configured` and `youtube.last_extract_failure` (kind/message/timestamp of the most recent classified extract error, plus the video or channel it targeted and, after a rate limit, bot check or PO token failure, `retry_at`: when Horde's paused YouTube work resumes). Download pause and AI/catalog queue depths are under `downloads` and `workers`.

If the sidecar is down, downloads and previews may fail with bot-check style errors (UI `error_kind` of `bot` or `pot`). Restart `bgutil-pot` and confirm the URL from inside the Horde container.

The error says which it is, by the last ping: "the PO token provider is not answering" when the sidecar is the problem, or "YouTube is refusing this server for now" when it answers and YouTube turns the server away all the same. Nothing is broken then: wait a while and press **Retry** (on the watch page, under the link on the Download page, or on the failed download's card). Cookies do not help with a bot check; Horde does not send them for one.

## Cookie fallbacks

Cookies identify a signed-in YouTube account, so Horde **does not send them on ordinary requests** (channel feeds, search, public downloads, public video-list extracts). When cookies are configured they are a **per-video fallback**:

1. Try the download or per-video extract anonymously (PO token still applies).
2. If YouTube blocks that one video as **age-restricted**, **members-only**, or similar login-required, retry **that action only** with cookies.
3. Bot checks still go through the POT sidecar — cookies are not attached to clear a bot challenge.

| Variable | Behavior |
|----------|----------|
| `YTDLP_COOKIE_FILE` | Netscape cookie file path, as the Horde process sees it. Used when the file exists. |
| `YTDLP_COOKIES_FROM_BROWSER` | yt-dlp browser cookies (`chrome`, `firefox`, or `browser:profile`). Used only if the cookie file is unset or missing. Works only where Horde runs on the same machine as the browser (the desktop app or a local run), not in Docker. |

Cookie file takes precedence over browser cookies.

### Cookies in Docker

The container cannot see files elsewhere on the host, and `YTDLP_COOKIE_FILE` is passed in as a path inside the container. The data folder is already mounted at `/app/data`, so put the cookies there:

1. Export your cookies in Netscape format and save the file as `cookies.txt` inside your `DATA_PATH` folder.
2. Add `YTDLP_COOKIE_FILE=/app/data/cookies.txt` to `.env`.
3. Run `docker compose up -d` to recreate the container with the new setting.

The cookie file is as sensitive as a password for that Google account, so keep the data folder private.

## Gated videos

Channel **listings** (feeds, search, playlist pages) stay anonymous. Members-only / age-restricted entries are skipped on those lists unless cookies are configured (so you can try a download). A **full video list** keeps gated rows when cookies exist so the per-video description pass can retry with cookies after an anonymous block. Casual feed-head sync still skips them so browsing a channel does not attach cookies.

Downloads, stream preview, metadata refresh, and that description pass try anonymously first, then retry **that video** once with cookies. If the account still cannot watch it, the video is skipped (`channel_catalog_skips`) and listing continues; the channel page shows a toast (and the video list's `last_error`) instead of failing the whole job.

You will not get those videos without valid cookies for an entitled account. After an anonymous block, Horde retries **that video** once with cookies (if configured) and then records a skip so listing does not hammer YouTube.

## Made-for-kids videos

YouTube answers "This video is not available" to the JS-less client Horde normally uses (`visionos`) for made-for-kids videos; only its clients that run YouTube's player JavaScript may play them. With `YTDLP_JS_RUNTIME` set (the Docker image sets it to its bundled Deno), a download, stream preview or metadata lookup that gets exactly that answer is retried once with yt-dlp's `tv_samsung` client in Deno (`ytdlp_common.with_js_client`). Every other video keeps the JS-less path; running Deno for everything was measured and rejected ([ADR 0039](../adr/0039-deno-only-as-a-fallback.md)).

That client's media URLs answer 403 until the pre-roll ads YouTube would have shown are over (about 4 seconds in tests; yt-dlp reports the time as `available_at`). yt-dlp waits that out for downloads; stream preview waits for it too, up to a minute, before reading a new URL (`stream_preview.seconds_until_available`), so such a preview starts that much later. If the Deno retry itself fails, the error shown is still YouTube's "not available".

Subtitles of a made-for-kids video are not fetched yet: that path does not retry with the JS client.

## Extract gate (bot-check hygiene)

All metadata `extract_info` calls (feed cards, download preview, stream preview, video lists) share a global gate:

| Control | Value | Purpose |
|---------|-------|---------|
| Semaphore | **1**, plus **1** for a video being opened | One extract at a time. A video somebody is opening (interactive priority) runs in a lane of its own, one at a time, so it does not wait for a badge lookup or a warm-up that happens to be running ([ADR 0050](../adr/0050-streams-start-from-a-light-lookup.md)); when that lookup is of the same video, it waits for its answer instead |
| Priority | interactive **0**, download-meta **1**, background **2** | Preview/stream-preview jump job-metadata fills |
| Min interval | **1.25 s** | Spacing between extracts; videos being opened keep it among themselves. One exception: a live broadcast's 1440p/2160p lookup starts straight after the stream's own lookup, so the taller qualities are found before the stream shows its first frame |
| Result cache | **20 min** for a finished video, **180 s** for lists, searches and anything live (max 48 entries) | Shared by preview, download-meta, and stream preview (`cache_key=url`). A finished video's media addresses last about six hours, so a card's badge lookup still serves a click minutes later |

Queued downloads are looked up for their title and qualities through the same gate: the first **20** in the queue at once, the rest one every **30 seconds** in queue order, so that queueing a whole channel does not look like a robot. After a rate limit or a bot check these lookups pause for 15 minutes.

Downloads themselves stay limited by `MAX_DOWNLOAD_CONCURRENCY` (default **2**). The extract gate is specifically for metadata bursts when scrolling feeds or opening many previews. Caption fetches after download share a separate timedtext cooldown so a 429 does not drop subtitles forever — see [subtitle retry](../architecture/workers.md#subtitle-retry). [Ask](../guides/ask.md) fetches captions for whole channels through the same gate at background priority, about one video every 15 seconds, and only while no library caption retry is due; a 429 it hits pushes every caption fetch back five minutes (`services/timedtext.py`, held on the `AppContext`).

`force=True` bypasses cache reads (used when refreshing CDN URLs for DASH/progressive preview).

A stream preview reads a YouTube video without its HLS and DASH manifests (`skip=hls,dash`), which a finished video's stream does not use. A live or just-ended broadcast, or a video that comes back without separate video and audio files, is read again in full under the same turn at the gate, and only that answer is cached; a video Horde already knows is live skips the first try. Each interactive lookup logs how long it waited and ran (`YouTube request (interactive): waited …, ran …`), a stream's lookup when yt-dlp began each of its steps (`Stream lookup steps for …`), and each manifest how long it took to build and how many of its formats YouTube had listed the byte ranges of (`Preview manifest has …`; the others are probed), in the [server log](logging.md#the-server-log-in-the-app).

Resting the mouse on a not-downloaded video also asks for its stream preview ahead of the click (a **hover warm-up**, see [Watching](../guides/watching.md#starting-a-stream-sooner)). These go through the same gate as background lookups (`background=true`, like a feed card's resolution badge), so a video someone is opening goes ahead of any still waiting: one at a time per browser tab, each video at most once every 3 minutes, never on touch, and only after the pointer rests 400 ms, so sweeping across cards adds no lookups.

## Related

- [Environment variables](environment.md)
- [Troubleshooting](troubleshooting.md) — bot checks
- [Bumping yt-dlp](maintenance.md#bumping-yt-dlp) — pin and rebuild when extractors break
- [Download pipeline](../architecture/downloads-pipeline.md)
