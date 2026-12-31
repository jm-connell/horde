# Live streams

Followed channels that are live show up, quietly, at the top of the library sidebar. Clicking one plays the broadcast in the normal player, with a seek bar you can scrub back through and a **LIVE** control that jumps to the edge. This page explains how it works and why it stays up for hours.

## Following

`channel_follows` holds one row per user and channel (`services/follows.py`, `api/follows.py`):

- With `new_channel_subscribe` on `always`, a library download a user queued follows its channel when it finishes; with `ask` (the default) the channel is offered instead. The download API records the requester in `download_requesters`, and `finalize` calls `follows.follow_from_download`. Automatic jobs (auto-download, imports without a user) follow nothing.
- At startup, with `always`, an administrator who has no follow rows yet follows every library channel. Every download before follows existed was theirs.
- Anyone can subscribe to a channel (the code calls this following) by name, URL or `@handle` on the **Subscriptions** page, or with the **Subscribe** button on a channel page. The channel does not need any videos in the library.
- Unfollowing keeps the row with `followed = 0`. A later download from that channel does not follow it again, and the admin seed does not run again.

Follows are YouTube-only, because only YouTube's live pages are checked.

## Who is live

The `live-poller` worker (`services/live/directory.py`) checks followed channels, and only while the answer is of use to somebody ([ADR 0064](../adr/0064-live-checks-only-while-somebody-looks.md)). Each check is one GET of `https://www.youtube.com/<channel>/live`. When the channel is live, that URL serves the broadcast's watch page, and the embedded player response and page data carry the video id, title, viewer count and the game card (`services/live/page.py`). A full yt-dlp extraction per channel would cost seconds and a player download, so it is used only when the page names a watch URL but its JSON cannot be read (a layout change).

`/live` plays one broadcast, but a channel can run several at once (a tournament on two stages). The checks above keep only that one; the others are read when the channel's page asks (below).

- **When:** `GET /api/live` (the sidebar's list, asked for every minute by an open page) and the first page of Recommended mark the user as looking for five minutes (`LiveRuntime.look`). The channels of the users who are looking, without those whose live streams they hide, are the ones that get checked. While a notification target wants **Subscribed channel went live**, every followed channel is checked around the clock. Otherwise nothing is.
- **How often:** a channel that is not live answers `/live` with its Live tab, whose newest entry says "Streamed 3 weeks ago" (`page.last_live_at`). A channel that streamed in the last 30 days is checked every `HORDE_LIVE_POLL_SEC` (300 s); one that did not, or whose page has no Live tab, every 6 hours (`RARE_POLL_SEC`). A page that says nothing Horde can read counts as streaming, and one that says less than Horde saw itself is not believed. `live/memory.py` keeps the dates over a restart.
- **In what order:** `HORDE_LIVE_POLL_SPACING_SEC` (2 s) apart, those that were live first, then new ones, then whichever is most overdue for its own interval. The order is worked out again after every check, so a broadcast is confirmed every few minutes even while a thousand new channels are gone through.
- **Coming back** after a while, the list is empty until the first checks are in, and Recommended loads itself again, once, when a broadcast turns up that it did not know of. `checking` in the answer of `GET /api/live` says so, and the page asks again after 5 seconds instead of a minute.
- A 429 from YouTube pauses all live checks for 30 minutes, so live checks never get the server's IP rate-limited for downloads.
- A failed check keeps the previous answer. A live entry that has not been confirmed for 20 minutes is dropped; one is checked at least every 10 (`CONFIRM_LIVE_SEC`), however long the interval is.
- Following a channel checks it at once, so the list does not wait for the next pass.
- `GET /api/live` reads this directory, filtered to the user's follows. The SPA polls it every 60 s, and only while **Show live streams** is on.
- `GET /api/live/channel?url=` answers for one channel (its channel page): `live` is the `/live` broadcast and `broadcasts` lists every one live at the same time, that one first. It reads the directory when the channel's last check is recent (a followed channel), and otherwise checks the channel's `/live` page once and keeps the answer for two minutes. When the channel is live it also reads the first page of its Live tab (`<channel>/streams`) for the broadcasts it runs at the same time: the same cached channel-feed read the page's own Live tab makes, so an open page reads it at most every five minutes, and a broadcast that ended can stay listed until that read is refreshed. Those other broadcasts carry the tab's title and viewer count (no game card or start time); a failed read loses only them, and a rate limit or bot check on it pauses live checks as a 429 does. It fetches nothing while live checks are off or paused, and a broadcast not confirmed for 20 minutes is not reported. YouTube URLs only. The channel page shows each broadcast as one of its first cards, marked **LIVE**, on the Videos and Live tabs alike.

## Viewer counts

A live card shows how many watch the broadcast beside the channel name ("1.2K watching"), or on its thumbnail when the name is too long: the directory's count from the last check, carried as `concurrent_view_count` on its feed entry (the Recommended live picks, the channel feed's flat listing). The Recommended feed takes fresher counts from `GET /api/live` while it is open.

Under the player, the watch page of a YouTube broadcast shows the exact count (in place of its total views), read every 15 s from `GET /api/live/{id}/viewers` (`services/live/viewers.py`). That asks YouTube's `youtubei/v1/updated_metadata`, the small JSON request YouTube's own watch page polls: about 0.3 s, and `isLive` tells a broadcast that is live from one that ended (whose answer carries only its total views, so the count goes away). Every viewer of a broadcast shares one read per 12 s (just under the page's poll, so a poll that comes a little early still finds a new count), and a request that finds a read in flight gets the last answer instead of waiting. A broadcast that ended is asked again only every 5 minutes, since a page opened while it was live keeps asking. A failed read, or an answer without a count (a YouTube layout change), keeps the last answer for about two minutes; a rate limit or bot check pauses these reads for 15 minutes. While nothing is known (paused, failing, the browser suite, or live checks paused after a 429) the directory's count stands in. Losing the count never touches playback.

## Playing: the HLS proxy

YouTube serves live broadcasts as HLS. Older broadcasts come as MPEG-TS variants with audio and video muxed together; most now come as video-only TS variants plus audio-only formats (itags 233/234) whose segments are packed AAC with an ID3 timestamp. The session uses the muxed variants when there are any, otherwise the video-only variants with the best audio-only format as one shared audio rendition (`EXT-X-MEDIA TYPE=AUDIO` in the master playlist). yt-dlp's PO-token guide notes that live HLS does not need a PO token (the iOS client aside), which is what makes this path more dependable than adaptive playback of normal videos. The browser cannot fetch YouTube's URLs itself, because they are bound to the server's IP and send no CORS headers. So the server proxies everything (`api/live.py`, `services/live/sessions.py`):

| URL | Served from |
|---|---|
| `/api/live/{id}/master.m3u8` | A master playlist Horde writes from yt-dlp's HLS formats, one variant per height, plus the 1440p and 2160p variants once they are found (below) |
| `/api/live/{id}/variants` | The video qualities the master playlist lists now, answered once the 1440p/2160p lookup is over |
| `/api/live/{id}/v/{key}.m3u8` | YouTube's variant playlist, re-rendered with Horde segment URIs and the DVR window |
| `/api/live/{id}/seg/{key}/{sq}.ts` | A video (or muxed) segment, streamed through from googlevideo |
| `/api/live/{id}/seg/{key}/{sq}.aac` | A segment of the separate audio rendition (`audio/aac`) |
| `/api/live/{id}/seg/{key}/{sq}.webm` | A segment of a 1440p or 2160p variant (`video/webm`); HEAD answers the type without fetching it |

One `LiveSession` per broadcast is shared by every viewer. Sessions live on `AppContext.live` and are closed after 10 idle minutes. The player is Shaka's HLS build (`useShakaDash` with `live`), which transmuxes TS and packed AAC in the browser.

Every variant in the master playlist is declared `CLOSED-CAPTIONS=NONE`. Live plays without captions, and without the declaration Shaka downloads one whole segment from the middle of the DVR window before it starts (about 0.9 MB at 1080p, from 12 hours back on a long broadcast), to look for captions embedded in the video.

### 1440p and 2160p

YouTube's live HLS ladder stops at 1080p (H.264). Taller live formats exist only as adaptive VP9 streams in WebM, and YouTube lists those only to clients that run its player JavaScript ([ADR 0038](../adr/0038-live-1440p-and-2160p-need-deno.md)). When `YTDLP_JS_RUNTIME` names a JavaScript runtime (the Docker image ships Deno for this), opening a session runs a second extraction with yt-dlp's `tv_samsung` client, which needs no PO token (`services/live/extract.py`, cached on its own). It queues behind any video somebody is opening (download priority) and skips the 1.25 s pause the lookups otherwise keep between each other, so the taller qualities are usually found before the stream shows its first frame. The session adds its VP9 formats taller than the HLS ladder as extra variants:

- **Behind the start.** The stream does not wait for this lookup ([ADR 0046](../adr/0046-live-streams-start-before-the-1440p-lookup.md)). The session opens from the stream's own lookup, and the master playlist lists the HLS ladder until the taller variants are found. `GET /api/live/{id}/variants` answers when the lookup is over; a player whose master playlist did not list qualities it can use loads the stream again, once (`useLiveLadder`). A live load starts at the live edge and playing, so a viewer who had gone back in the DVR window or paused is put back there. Opening the session also fetches the first playlists and runs the DVR probe, and the hover warm-up (`StreamWarmer`) opens the session of a live broadcast the pointer rests on, so a click finds all of that done.
- **H.264 first.** Shaka cannot read a WebM segment's timestamp, and in sequence mode it holds the audio back until it has the first video timestamp, so a stream whose first video segment is VP9 never starts. Until the first frame plays, Auto may pick nothing above the HLS ladder, and a picked VP9 quality starts on the best H.264 track and is switched to afterwards (`LIVE_START_ABR_RESTRICTIONS`, `liveStartTrack`).

- **No playlist of their own.** Segment `n` of such a format is its signed URL plus `&sq=n`, numbered and timed like the HLS segments. So a VP9 variant's playlist lists the tallest HLS variant's segments (DVR window and discontinuities included) under `.webm` URIs, and the session fetches `url&sq=n`. Past the newest segment YouTube answers 204, which the session reports as a missing segment.
- **Video only.** They play beside the HLS audio rendition, so only broadcasts with split audio get them; a muxed ladder stays as it is.
- **The player.** HLS has no way to name WebM, so Shaka asks for the type with HEAD once. Shaka switches between the H.264 TS and VP9 WebM variants like any others. Live keeps Shaka's default codec preference, since preferring H.264 would drop the VP9 variants. A browser that cannot decode VP9 never sees them.
- **Falling back.** If the extra extraction fails, the stream plays as before, up to 1080p. It gives up quickly: a YouTube request that has not answered in 5 seconds is not retried (yt-dlp's defaults wait 20 seconds and try four times, which held the first playlist for up to 80 seconds). yt-dlp also waits for the JavaScript runtime without a time limit, so Horde stops a runtime process that has run for over 20 seconds (`stop_stuck_js_runtimes`); the lookup then fails like any other. A later URL refresh tries again, but variants found only then reach viewers who open the stream afterwards: a player asks `variants` once, after the first lookup. A VP9 variant that a refresh does not list keeps its old URLs, and a 403 on those no longer starts a refresh of its own. HDR formats are left out. Clips are cut from the HLS variants.

### What keeps it stable

- **The player only sees Horde URLs.** YouTube's URLs expire after about 6 hours and can start answering 403 earlier. When that happens, the session re-extracts the stream, re-reads the playlist and retries the request. One extraction runs at a time and every request that needs fresh URLs shares it; the next can start 8 seconds after it finishes, or longer after failures (doubling up to a minute), so the 403s of requests that used the old URLs meanwhile do not each run yt-dlp again. While it runs, playlist requests get the last good playlist, and a request with nothing to serve waits for it at most 10 seconds (under the player's own request timeouts), then answers 502 for the player to retry. URLs are also refreshed 20 minutes before their `expire` time. The player keeps re-reading the same playlist URL every few seconds and never notices.
- **Stall watchdog.** If the newest segment does not advance for 30 seconds (or 6 target durations), the session re-extracts, which usually lands on a healthy CDN edge.
- **Brief outages are absorbed.** A failed playlist refresh serves the last good playlist for up to 30 seconds. Shaka retries segments and playlists six times with backoff. After a critical error it resumes streaming in place, with growing delays, up to six times before showing an error.
- **Coming back after time away.** With the page hidden (screen locked, app in the background) the browser stops refreshing playlists and the session may close after 10 idle minutes. On return to a stream that was playing, or on Play after a pause that spanned time hidden, the player (`useLiveResume`) reloads the stream once it has been away 60 seconds or more and seeks to `edge - (behind when left + time away)`, clamped to the seek range; a shorter absence just plays on. A stream that kept playing in a background tab is left alone.
- **Sound stays with the picture.** The player appends live segments back to back (Shaka's HLS `sequenceMode`) rather than pinning each one to its playlist time. The playlists give whole seconds (5.0 s, or 1.0 s on low-latency broadcasts), but YouTube's audio segments hold whole AAC frames (at 44.1 kHz, 4.992 or 5.016 s; 0.9985 s). Pinned to the playlist, the short ones leave gaps of a few milliseconds, and Chrome plays through the gaps, so the sound drifted ahead of the picture by about a second every 10 minutes until a seek reset it. After a seek Shaka lines both tracks up with the playlist again, and so it does at an encoder reconnect: when YouTube marks one (`#EXT-X-DISCONTINUITY`), every Horde playlist carries the marker at the same segment, with an `EXT-X-DISCONTINUITY-SEQUENCE` that counts the markers the window has slid past. A quality change on a live stream (from the menu, or the automatic step down when frames drop) keeps what is buffered and takes over where it ends, a few segments ahead: after a manual buffer clear Shaka would append the new segments where the cleared ones ended, away from the playhead, and playback would stall.
- **Shared upstream fetches.** A playlist is fetched from YouTube at most once per half target duration, however many people watch.
- **A clean end.** When the broadcast ends, the playlist gets `EXT-X-ENDLIST` and the player shows **Stream ended**. If a stream is opened after it ended, the API answers 409 `not_live` and the player says so.

### Scrubbing back (DVR)

Every YouTube segment URL carries its sequence number (`/sq/<n>/`), the same number across a broadcast's audio and video formats. Segments of a broadcast stay addressable by number for as long as YouTube keeps them: from the first segment of a broadcast five hours old, and at least 120 hours back on a 24/7 stream. After the first playlist, the session builds a template from the newest segment URL (`hls.segment_template`). The template leaves out `govp/lmt=…` (`goap` on audio): YouTube changes that value every so often during a broadcast, and an earlier segment asked for with the current one is a 404, which once held the window to about 30 minutes; without it, every kept segment is served. It then probes how far back the broadcast still serves segments, trying the full window, then half, a quarter and so on, one request each. Every variant's first playlist waits for that one probe, and all playlists share one start floor: with a separate audio rendition the player reads two playlists at once and lines them up by sequence number, so they must start at the same segment. Once probed, playlists list every segment from that point (capped at `HORDE_LIVE_DVR_HOURS`, default 24 hours, and at 17 280 segments: a day of 5 s segments, about 40 KiB of gzipped playlist per refresh, which the player re-reads without a stall) to the live edge. Earlier segments are fetched through the template, signed with the current extraction's URL. The probe repeats every 30 minutes.

When the probe finds nothing (a broadcast with DVR turned off, or a URL layout without a sequence number), the playlist lists what the session has seen since it opened. The same holds when the probe has not answered within 3 seconds: the first playlist is served without waiting longer. The stream still plays; it just cannot go back further than that.

The seek bar maps onto Shaka's seek range (`useLiveWindow`), so it grows as the broadcast goes on. Hovering shows the time behind live. The readout shows **LIVE** with a red dot at the edge, or `LIVE -12:34` in grey when behind; clicking it jumps back to live.

## Live chat

`GET /api/live/{id}/chat?behind_ms=&after=` serves a broadcast's live chat from a buffer Horde fills while anyone reads it (`services/chat_replay/live.py`, `live_runtime.py`, `AppContext.live_chat`). The first read opens the chat (the watch page, then YouTube's `live_chat` page: about the last 75 messages and a continuation token) and starts one daemon thread per broadcast that posts to `youtubei/v1/live_chat/get_live_chat` at the pace YouTube asks (`timeoutMs`, clamped to 2–30 s). Each message keeps its send time; the buffer holds at most the DVR window of send time and 20 000 messages, with sequence numbers for `after`.

- **Following the viewer.** The cutoff is `now - behind_ms - 3 target durations`: the player's live edge trails the newest segment by the HLS hold-back (`LiveSession.edge_lag_sec`). YouTube's own encoder delay remains as a lead of a few seconds. The browser reads every 2 s and reads afresh (`after=0`) on a rewind: when the picture is more than 2 s before the furthest point it had reached since the last fresh read (so several five-second steps back count as well as one jump), or more than 5 s further behind live than at the last read (the player reloading the stream further back, where positions start over). Pausing is not a rewind: the picture holds while live moves on (`liveModel.rewindCheck`). `earliest_ms` against `cutoff_ms` gives the "not available" note.
- **One message at a time.** Shown as read, a 2-s read lands as a clump, and on a low-latency broadcast YouTube's own poll (often 5–10 s) is slower than the player's hold-back, so its messages arrive already due. So the browser asks for `ahead_ms=30000` too (the route answers up to `cutoff + ahead_ms`; `cutoff_ms` stays the viewer's moment), queues what it gets and, every 100 ms, shows the messages whose send time the picture has reached (`liveModel.releaseDue`). The messages on show sit in a small store that only the chat panel reads (`chatItems.ts`), so each step renders the panel, never the watch page around the player. Several due at once come out over about a second, a few per step; a fresh read (first, or after a scrub back) and anything over 10 s late show at once. The page's estimate of that moment moves with the playback position between reads (so it holds while paused) and each read moves it 30% of the way to the server's `cutoff_ms` (the player samples its live edge once a second, so one read can be a second off); a jump (a seek, or the player reloading the stream) waits for the next read, which is made at once ([ADR 0058](../adr/0058-live-chat-is-paced-in-the-browser.md)).
- **Stopping.** Polling stops 60 s after the last read, when YouTube sends no further token (the broadcast ended), on a rate limit (which pauses every chat read for 30 minutes) and at shutdown. The buffer is still served, and a later read restarts polling with the same sequence; a buffer nobody has read for 10 minutes is dropped. Deleted messages (`removeChatItemAction`) are removed and reported in `removed`.
- Top chat (YouTube's default view), as chat replay. Under `HORDE_E2E` the route answers `none`.

## After the broadcast

Live playback is not history: it has no position to resume, so nothing goes to `user_stream_state` and History does not list it. The same video goes on as a recording once the broadcast ends. The player shows **Stream ended** and does not switch by itself, but the stream's details are read again while the same playback is still open (the mini player is expanded onto the watch page, the connection comes back, the page is reloaded or the browser restores a discarded tab), and then the page loads the recording and plays it from the start. Thirty seconds of that used to put a stream the user had only tuned into live in Continue watching, as a video left part-way.

What tells such a playback from someone opening a finished stream is how it began, and only the page knows that. `StreamWatchReporter` (`hooks/useStreamWatchReporter.ts`) remembers the stream whose playback began as a live broadcast, until that stream is closed or something else plays (`end`, called when `PlaybackContext`'s stream changes). The tab's `sessionStorage` keeps it across a reload, and it is only taken up again when the page that loads is that stream's watch page. While it holds, the recording's progress is reported with `began_live: true`:

- The server saves it as usual (resume position, History, watch time) and sets `user_stream_state.began_live`, and `watch_history.continue_streams` leaves such rows out.
- A report without the flag, from the finished stream opened afresh, clears it: that watch counts like any other.
- A `began_live` report never replaces a watch made by opening the finished stream (on another device, say): the handler returns what is saved and writes nothing.
- The watch page does not move to the library copy while the playback began live (`useWatchVideo`), because that copy would start playing and count as a watch of the library video.
- Opening the stream from a link while the player still holds that playback (the ended broadcast left in the mini player) ends it, when the details read for that visit say the stream is finished: the user opened a finished stream. The mini player's own Expand (navigation state `samePlayback`), Back and a reload go on with the playback instead (`useWatchVideo`).

[ADR 0048](../adr/0048-a-playback-that-began-live.md) has the alternatives.

## Limits

- **Extraction can break.** When YouTube changes something, starting a stream can fail until yt-dlp is updated (the same is true of normal stream previews). Once a stream plays, playback no longer goes through yt-dlp, except for the URL refreshes described above.
- **Members-only and age-restricted** broadcasts need cookies (`YTDLP_COOKIE_FILE`), as for downloads.
- **Bandwidth.** Each viewer pulls the stream through the server: about 3 to 6 Mbit/s at 720p to 1080p, 9 Mbit/s at 1440p60 and 18 Mbit/s at 2160p60.
- **1440p and 2160p** need `YTDLP_JS_RUNTIME`, which the Docker image sets. The extra extraction adds about 2 seconds the first time a broadcast is opened.
- **Casting is off for live streams.** A Chromecast cannot reach the proxied playlist the way it reaches a library file.
- Live playback does not touch watch history.

## Checking a real broadcast

`python -m app.live_probe` (`backend/app/live_probe.py`) runs the same session code against a broadcast that is live now, without a browser. It plays one variant the way a player does for as long as you ask. As it starts it prints how long each step took (the stream lookup, the 1440p/2160p lookup, the first playlist with its DVR probe, the first segment), and at the end it reports failed segments, URL refreshes, the longest stall at the edge and how far back the DVR window reaches:

```bash
docker compose exec horde python -m app.live_probe "https://www.youtube.com/watch?v=VIDEO_ID" --minutes 60
```

Exit status 0 means every segment arrived.

The server's log carries the same start-up times for every stream a viewer opens, at `INFO`: `live stream lookup took 1.3 s`, `live 1440p/2160p lookup took 1.6 s` (each with the time it queued behind other YouTube requests) and `first playlist (270) took 0.4 s, 0.2 s of it waiting for the DVR probe`.

Measured on four broadcasts on an idle server (2026-12-04): the stream lookup takes 1.1 to 1.8 s (the watch page has usually run it already, for the video's details), the 1440p/2160p lookup 1.5 to 1.7 s (about 3 s while it still waited out the pause between two YouTube lookups) and the first playlist 0.2 to 1.3 s (most of it the DVR probe). The first segments then take the player another 0.2 to 0.5 s. Since the stream stopped waiting for the 1440p/2160p lookup, a cold start shows its first frame after 2.7 to 3.4 s.

## Turning it off

- **Per user:** **Settings → Library → Show live streams** off hides the section and stops the polling of `/api/live`.
- **Server-wide:** `HORDE_LIVE_POLL_SEC=0` stops the background checks, and `/api/live` then reports `enabled: false`. A live URL opened by hand still plays.
