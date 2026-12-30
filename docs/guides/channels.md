# Channels

Channels organize your library on disk and in the UI. Every approved video belongs to a channel; the sidebar and channel pages are how you browse by creator.

## Sidebar

On the [Library](library.md) page, the left sidebar lists channels from your collection, each with its profile picture and how many videos you have from it. Channels you subscribe to and have nothing from yet follow them, without a number, so a channel you subscribed to (or turned Ask on for) is one click away before its first download.

### Sort order

Configure in [Settings → Library](../settings/library.md):

| Sort | Behavior |
|------|----------|
| **Recent download** | Channels with the newest downloads first (default) |
| **Video count** | Most library videos first |
| **Alphabetical** | A–Z by channel name |
| **Subscriber count** | Highest subscriber count first; channels without data sort last |

Ascending/descending follows the matching order preference in settings.

### Discovering channels

Type in the sidebar search:

- **Local matches** — channels already in your library
- **Remote YouTube discovery** — when the query is **≥ 2 characters**, Horde can search YouTube for channels you don’t have yet

Pick a remote result to open that channel’s page and start catalog work / downloads.

## Subscriptions

Subscribing is the one way to keep up with a channel. A subscription is yours alone: the channel shows in the sidebar's **Live** list while it streams, and its new uploads land in Recommended. Everything else about a channel is an option on it, set in its **Settings**: automatic downloads, cleanup and Ask indexing (those apply for everyone on the server).

**Subscriptions** in the top bar shows your subscriptions as a grid of cards: the channel's picture and name with its YouTube subscriber count (read from the channel's page along with the picture, at most once a week, and rounded as YouTube shows it), and chips for what is turned on (**Auto 1080p**, **Ask**, a cleanup rule such as **Keeps latest 20**). The **⋯** button on a card opens the channel's settings sheet over the page. Under the grid, **Downloading for everyone** lists channels with automatic downloads or a cleanup rule that you do not subscribe to, each with **Subscribe** and **⋯**.

The box at the top finds the channel: type its name to search YouTube's channels (the results list each one with its subscriber count; pick one), or paste its link or `@handle` to look it up. The channel needs no videos in the library. While it looks, a spinner shows and **Subscribe** waits; once a channel is found the box opens to show it, with two switches. **Download new uploads** (with the `download` permission) turns on automatic downloads for new uploads only, in the quality picked beside it (1080p unless you change it); older videos and livestreams are in the channel's settings. **Index for Ask and search** (on by default, shown when you may use it) turns [Ask](ask.md) on for the channel, which fetches the captions of its newest uploads, up to [its limit](ask.md#how-much-of-a-channel-is-indexed), so the search bar and Ask can find what was said. Subscribing from a channel's header, a suggested channel or a download card does the same.

While you type, the grid narrows to the channels you already have that match (by name, `@handle` or, for a pasted link, the same channel), with a line saying how many; a name you do not have yet leaves the whole grid in view.

Changing your subscriptions needs the **Manage subscriptions** permission (on by default for members).

### New channels from downloads

What a finished download does when you do not subscribe to its channel is the administrator's choice (**Settings → Library → Subscriptions → Subscribe to new channels from downloads**):

- **Ask on the download** (the default): nothing happens unless you want it to. The channel's newest download card in **Recent downloads** shows a **New channel** tag with **Subscribe** and **No thanks**, and the **Download** menu under one of its videos has a small **Subscribe** link. No thanks is remembered, so that channel is not offered again. Only YouTube channels can be subscribed to, so videos from other sites never show either.
- **Always**: you are subscribed to it, and Ask indexing is turned on for it as if you had subscribed by hand (when your account may turn Ask on; Ask indexes the channel's newest videos up to [its limit](ask.md#how-much-of-a-channel-is-indexed)).
- **Never**: nothing happens.

A channel you unsubscribed from is never subscribed again by a download. Videos do not need a subscription to their channel: nothing in the library depends on it. When the server has member accounts, **Include new channels from members** says whether their downloads count too; while it is on, a member's subscriptions may also turn Ask on for channels, even without **Manage channel indexing**.

## Channel pages

Open a channel from the sidebar to see its **feed**:

- Videos already in your library for that channel
- Optionally **undownloaded** catalog entries (titles from the channel's video list)

### Header and channel settings

The header shows who the channel is (its YouTube profile picture, its `@handle`, how many of its videos are downloaded and its subscriber count), how much of the channel [Ask](ask.md) has indexed (**Not indexed**, **500 of 2,310 indexed**: the second number is every video the channel has uploaded; click it to open the **Ask** section and its limit) and three actions:

- **Subscribe** / **Subscribed** (YouTube channels): see [Subscriptions](#subscriptions).
- **Download…** (YouTube channels, needs the `download` permission): opens the [Download](downloads.md) page with the channel's link filled in, so you can pick which of its videos to download.
- The gear, **Channel settings**: everything that sticks to this channel, in one panel (a side sheet on wide screens, a full-height sheet on phones). Its sections are **Automatic downloads**, **Clean up old videos**, **Subscription**, **Search** (whether searching this channel also asks YouTube) and **Manage** (rename the channel, build its search index).

Small chips under the name sum up what is active, for example **Auto-download on · 1080p** or **Keeps latest 20**. Click a chip to open the settings at that section. Sections you lack the permission for are shown read-only: automatic downloads need `download`, cleanup needs `delete_videos`, renaming and the YouTube search choice need `edit_metadata`.

Above the feed, one toolbar holds the quick view controls: the channel search box, **Videos** / **Live**, **Recent** / **Popular** with the ↑/↓ direction, the **Include undownloaded** switch, grid or list layout and **Tags**.

### Feed search

The channel header search box looks across the channel's **listed uploads** (titles, and descriptions for the newest ~200) and **downloaded videos** for that channel.

- Multi-word queries require **all keywords** as whole words (stopwords like *the* / *to* / *his* are ignored). `paint fix` matches *I painted his House to Fix his WiFi*; `car` does not match *graphics card*. Home library search uses the same matcher.
- Natural-language phrasing also uses catalog and library search indexes when those embeddings are ready (including captions on downloads).
- While a query runs, the feed shows **Searching the video list…** then **Finding related matches…**. If the list is still being built, results may be incomplete.
- With the **YT** control in the channel search box on (default from Settings → Library **YouTube results in channel search**; **Channel settings → Search** sets it per channel or back to the server default), Horde also queries YouTube for extra matches from that channel. Local and YouTube cards are then sorted together by **Recent / Popular** (and the ↑/↓ direction) at the top of the page. A quiet **Loading YouTube results…** line appears until that call finishes.

See [Search](search.md).

### Show undownloaded

Videos you watched on YouTube (from an [imported history](youtube-history.md)) carry a **Watched** badge on their thumbnail, for your account only.

More of a long feed loads as you scroll down. Back from a video returns to the place you left, with the same tab, sort and search.

Toggle **Include undownloaded** in the channel page toolbar (also available under [Playback / Library settings](../settings/playback.md) as `showUndownloadedOnChannel`). When on, catalog-only uploads appear so you can download or preview them without leaving the feed. Cards show views when Horde has them. When yt-dlp has a real upload date, the publish time reads as relative time (`3h ago`, `2d ago`, `2y ago`) with the date in its tooltip; otherwise the card keeps YouTube’s wording (`3 years ago`) or a year (`2013`) — Horde does not invent a month and day from that. A broadcast that is live now says `live` in place of its date.

### Feed layout

Switch between **grid** and **list** layouts for the channel feed. The preference is stored in the browser.

### Downloading from a channel's feed

Click the download arrow on a video in a channel's feed and a small toast appears in the bottom-left corner (clear of Ask, the mini player and other toasts, which open bottom-right; above the mini player if you dragged that to the left). It shows the video, counts down a few seconds and lets you pick the resolution, **Edit** the details, start it **Now** or **Cancel**. Nothing floats on the page while no download is waiting. A resolution you pick there is remembered for the next downloads from a feed. Leaving the page (for example opening Downloads) **confirms** anything still counting down instead of dropping it. **Best available** still fetches the highest source tier; once the job is in the download queue it is labeled with that actual resolution (for example 4K), which you can change mid-download.

### Autodownload

On a YouTube channel, **Channel settings → Automatic downloads** turns automatic library downloads on or off for that channel: switch on **Download new uploads automatically**, choose the options and **Save automatic downloads**. Switching it off takes effect right away.

| Setting | Behavior |
|---------|----------|
| **Older videos: None, only new uploads** | New uploads discovered after you enable autodownload |
| **Older videos: The latest N** | Also queue the newest **N** listed uploads that are not already in the library (N is 1–500) |
| **Older videos: All listed videos** | Queue every listed upload still missing from the library, then keep downloading new ones |
| **Resolution** | Quality preset used for autodownloaded jobs (default **1080p**) |
| **Include finished livestreams** | Off by default. Livestreams are **never** downloaded while live or upcoming. When on, finished stream recordings are included |

The section always warns that this can use a lot of storage. **All listed videos** is limited by the [catalog max videos](#max-videos-per-channel) cap (default 1000) and says so.

While autodownload is on, the header shows an **Auto-download on · 1080p** chip that opens this section. Switching it off does **not** cancel jobs already in the download queue.

Horde finds new uploads from the channel catalog (opening the feed, periodic catalog refresh, and a dedicated autodownload poll every 15 minutes). YouTube Shorts are not autodownloaded.

## Cleaning up old videos { #retention }

News and daily channels pile up. A channel can have a **retention rule** that moves its old videos to the [trash](library.md#trash) on its own, so a removal can be undone for 7 days (`HORDE_TRASH_DAYS`). Use any mix of three limits:

| Limit | What it removes |
|-------|-----------------|
| **Keep the newest N** | Everything but the newest N videos of the channel (by publish date; a video without one, such as a local import, counts as published when it was added) |
| **Older than D days** | Videos added to Horde more than D days ago |
| **Finished more than D days ago** | Videos someone watched to the end more than D days ago, on any account, provided nobody has watched it since (videos finished before cleanup rules existed do not count) |

A video that matches any limit goes. Whatever the limits say, these **stay**:

- videos in any playlist;
- videos with notes;
- videos someone is partway through right now (watched in the last 7 days, not finished);
- videos added in the last 24 hours;
- videos you restored from the trash (they are never taken again, even if the rule would match).
- videos that someone without the `delete_videos` permission moved into the channel, re-dated, cleared the notes of or took out of review while the rule was on (removing videos needs that permission, so such an edit cannot hand a video to the rule).

These last two kinds of kept video also do not count toward **Keep the newest N**, so keeping one never pushes another video out.

Set a rule under **Channel settings → Clean up old videos**: tick the limits you want, enter the numbers, switch on **Clean up this channel automatically** and **Save cleanup rule**. The exceptions are listed in small print under the limits. Before you save, a line under the limits says how much the rule would remove and updates as you type ("Right now this would move 12 videos (4.3 GB) to the trash.") and how many videos the exceptions keep. A channel with an enabled rule shows a chip such as **Keeps latest 20** in its header. A saved, enabled rule runs at once and then about every hour. Each removal shows in **Settings → Library → Trash** with the reason ("Retention: keep latest 20"), no name under "deleted by", and **Restore**. Retention does not free disk by itself: the trash still counts toward the [library size limit](../settings/system.md) until it is erased.

A removed video is not downloaded again by [autodownload](#autodownload), just like a video you delete by hand. The rule follows the channel when you rename it (if the new name already has a rule, that one stays). Renaming onto a name that already has videos merges two channels, so the rules involved are **turned off** instead of applying to videos they were not written for; review and switch them on again. With `HORDE_TRASH_DAYS=0` no rule removes anything, because an unattended permanent delete is never the fallback.

Watched videos count from the update that introduced retention: the date a video was finished was not recorded before, so earlier views do not make a video removable. Only playing a video to its end counts as finishing it: opening it, seeking back to the start or leaving at 90 % does not. A finish saved late by a device that was offline counts as at most one day old.

Anyone may see a channel's rule; saving one needs the `delete_videos` permission. The API is `GET` / `PUT /api/channels/retention` and `POST /api/channels/retention/preview`.

## Subscriptions and live streams

Subscribe to a channel to see when it is live (the API and older versions call this following). A download you queued can subscribe you, as the administrator chose (see [New channels from downloads](#new-channels-from-downloads)), and with Subscribe to new channels from downloads on **Always** an administrator starts out subscribed to every channel in the library. To subscribe by hand, even to a channel with no videos on the server, use **Subscribe** in the channel's header (or **Channel settings → Subscription**), or add its URL or `@handle` on the [Subscriptions](#subscriptions) page. Unsubscribing sticks: a later download from that channel does not subscribe you again.

A YouTube channel's page has two tabs. **Videos** lists its uploads. **Live** lists its live streams, newest first: past broadcasts are ordinary videos you can watch or download, and the **Filter streams** box filters the loaded list by title. When the channel is live right now, its broadcast is the first card on either tab, with a red **LIVE** badge, the viewer count beside the channel name and no download button. A channel live with several broadcasts at once (a tournament on two stages) leads with all of them.

Downloading a past livestream longer than two hours asks first, because a recording that long can take a while and use a lot of storage (the watch page shows the estimated size at the chosen quality). **Download anyway** queues it as usual.

When subscribed channels are live, a small **Live** list appears at the top of the sidebar, with each channel, the stream title, the game and the viewer count. It is not there when nobody is live. Click a stream to watch it. The seek bar covers the whole stream so far (up to the last 24 hours by default), so you can scrub back to its start. The **LIVE** readout shows how far behind you are; click it to jump back to live. Turn the list off with **Settings → Library → Show live streams**. Live broadcasts of subscribed channels also lead **Recommended**: first when you watched the channel in the last two weeks, a few cards in otherwise (up to three of each).

A channel that is live also has a **Live** link on its card on the **Subscriptions** page, on a phone too. An account with [parental controls](../ops/authentication.md) sees every channel it may watch there.

To stop seeing one channel's live streams without unsubscribing, open the **⋯** menu on its live card and choose **Hide live streams from …** (with Undo), or turn off **Show its live streams** under **Channel settings → Subscription**. Its broadcasts leave the Live list and Recommended; the channel's own page still shows when it is live.

Leave a live stream (lock the screen, switch apps) and come back a minute or more later, and it reconnects and plays on from where you left it in the live timeline, as if you had paused it there; if that part is older than the seek bar reaches, it starts at the oldest part. Pressing play after a long pause with the page hidden does the same. How it works: [Live streams](../design/live-streams.md).

## Channel video lists

The channel catalog (each channel's **video list**) is **YouTube only**. When you open a YouTube channel feed or download from a YouTube channel, Horde lists that channel’s uploads in the background so feed search and “Available to stream” work without paging YouTube live every time. Non-YouTube sources are not listed. What Ask indexes is separate: see [Ask](ask.md).

Progress shows under **Channel settings → Manage → Video list** (for example **All 1000 listed**). **List videos** there appears only when this catalog is missing, incomplete, or failed — a complete catalog does not need a manual re-walk. Age-restricted, members-only, and private uploads are skipped so the rest of the channel can still be listed; the channel page shows a toast when that happens.

### Phases

Listing runs in phases:

| Phase | What happens |
|-------|----------------|
| **flat** | Flat upload list (ids, titles, basic metadata) up to the max-videos cap |
| **descriptions** | Fetch descriptions for the newest uploads (used for richer search / chapters later) |
| **embed** | Queue catalog video embeddings when AI embed is available |

Progress appears in status UI / AI queue breakdown as catalog listing jobs.

When YouTube refuses a request (a bot check or a rate limit), the **descriptions** phase stops at once and waits: 30 minutes, doubling up to 12 hours while the refusals go on. Channels you add meanwhile are still listed, and the missing descriptions follow when the wait is over.

!!! warning "YouTube rate limits"
    Large catalogs and high concurrency can trigger bot checks. Prefer modest [max videos](#max-videos-per-channel) and low [`MAX_DOWNLOAD_CONCURRENCY`](../ops/environment.md) if you see access issues. See [YouTube access](../ops/youtube-access.md).

### Max videos per channel

| Setting | Range | Default |
|---------|-------|---------|
| `channel_catalog_max_videos` | **100–5000** | **1000** |

Shown as **Max listed videos per channel** under [Settings → Library](../settings/library.md). It caps the video list (feed search and auto-download backfill), not how many videos you can download or how many Ask indexes. Values above 1000 take longer and can slow other YouTube work while listing.

### Maintenance

[Settings → System](../settings/system.md) (and related library tools) can **refresh catalogs** (catch new channels / uploads) or **full relist** (re-walk every channel). Details also appear in the catalog tips in the settings UI.

## Related

- [Library](library.md) — sidebar and home grid
- [Search](search.md) — “Available to stream” catalog hits
- [Downloads](downloads.md) — queueing quality presets
- [Watching](watching.md) — stream preview vs library playback
- [Storage layout](../ops/storage-layout.md) — channel/year on disk
