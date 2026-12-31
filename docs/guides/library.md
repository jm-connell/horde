# Library

The Library is Horde’s home screen: a video grid (or channel feed), channel sidebar, search, tags, sorting, and bulk actions. Open `/` or click **Library** in the nav.

## Layout

| Region | What it does |
|--------|----------------|
| **Channel sidebar** | Filter by channel; search local + remote channels |
| **Main grid** | Your library videos (home) or a channel feed |
| **Toolbar** | Sort, select mode, layout toggles (search is in the nav bar, on every page; see [Search](search.md)) |
| **Continue watching** | Row of in-progress videos (home only) |
| **Home tabs** | **Library** / **Recommended** (remembered with your account) |

On a channel page, the main area switches to that channel’s feed (downloaded videos, and optionally undownloaded catalog entries). See [Channels](channels.md).

## Sorting

Use the sort control in the toolbar. Options:

| Label | Field |
|-------|--------|
| Recently added | `added_at` |
| Publish date | `published_at` |
| Title | `title` |
| Duration | `duration` |
| File size | `file_size` |
| View count | `view_count` |
| Random | seeded shuffle |

**Title** starts at A, the others with the newest, longest, largest or most viewed. Toggle ascending/descending with the arrow button. For **Random**, that button reshuffles (new seed).

### Session persistence

Your current sort (and random seed) is stored in `localStorage` for **3 hours**. After that, Horde falls back to the default sort from [Settings → Library](../settings/library.md).

!!! tip "Default vs temporary"
    Settings define the long-term default. Changing the toolbar sort only overrides it for the current session window (3h TTL).

## Tags

Tag chips appear above the grid when tags exist with **count &gt; 3** (or the currently active tag). Click a chip to filter; click again to clear.

Tags can come from downloads, manual edits, or [AI enrich](ai-features.md).

## Select mode

Click **Select** in the toolbar to enter multi-select:

1. Click cards to toggle selection.
2. Hold **Shift** and click to select a **range** between the last selected index and the current one.
3. Use the bulk bar at the bottom for actions on the selection.

### Bulk actions

| Action | Effect |
|--------|--------|
| **Add to playlist** | Append selected videos to a playlist |
| **Notes** | Apply the same note text to all selected |
| **Resync metadata** | Refresh titles, thumbnails, captions and so on from the source, in the background; a message then says how many were synced and why others were not (administrators only) |
| **Download** | Queue undownloaded / catalog items for download |
| **Delete** | Remove selected videos from the library and move their files to the [trash](#trash) |

Exit with **Cancel** or Back.

## Trash { #trash }

Deleting a video does not erase it at once. The video disappears from the library, search, playlists and history, and its files move into a **trash** where it stays for **7 days** (`HORDE_TRASH_DAYS`, see [Environment variables](../ops/environment.md)). After that Horde erases it for good. Until then you can:

- **Restore** it: the video comes back under the same id with its tags, summary, chapters, playlist places, everyone's watch progress and AI chats, and its files return to their old folder.
- **Delete forever** or **Empty trash** to free the disk space now.

The trash lists each video with its size, who deleted it (or the reason, for a video a channel's [retention rule](channels.md#retention) removed) and when it will be erased, and shows the total size. Anyone who may delete videos (the `delete_videos` permission, and administrators) can see and use it.

In the app:

1. **Delete** a video (watch page **More actions → Delete**, the library's bulk **Delete**, a finished download's card, or Import & review). The confirm says **Move to trash?** and how many days the trash keeps it.
2. A toast says the video moved to the trash, with **Undo** for about ten seconds. Undo restores it (for a bulk delete, every video that delete moved).
3. Later, open **Settings → Library → Trash**. The summary reads like "12 videos · 8.4 GB · deleted videos are kept for 7 days". **Show videos in the trash** lists them, newest first (**Show more** loads the next page), each with its channel, size, who deleted it and the days left; **Restore** or **Delete forever** acts on one video, **Empty trash** erases them all after a confirm.

With the trash turned off (`HORDE_TRASH_DAYS=0`) the delete confirm warns that the delete is permanent and there is no Undo.

Things to know:

- **Trashed videos still use disk.** They count toward the [library size limit](../settings/system.md), and emptying the trash frees that space (held downloads then start).
- **A restore can be refused** (409 `trash_conflict`) when its original file path is taken, the same YouTube video was downloaded again in the meantime, or it is being downloaded right now. Delete the newer copy first, or erase the trashed one. A thumbnail or preview made again in the meantime is not a conflict: the newer one is kept.
- **Auto-download does not fetch a video you deleted**, now or after the trash is emptied. The video stays in the channel feed as "not downloaded" so you can download it again by hand, which (like a restore) lets auto-download treat it normally again.
- **The trash lives next to the videos** and must be on the same filesystem: a video moves there by renaming, never by copying. If a channel folder is a separate mount, deleting its videos fails with `trash_cross_device` (use `HORDE_TRASH_DAYS=0` for such a setup).
- **A storage outage does not shorten the 7 days.** If the downloads share is not mounted, the purge waits.
- Choosing to **keep the file** when removing a video from the library has nothing to trash; the video is only dropped from the library, as before.
- `HORDE_TRASH_DAYS=0` turns the trash off: new deletes are immediate and permanent. Anything already in the trash stays for its normal 7 days.
- Videos Horde removes by itself stay permanent: a library entry whose file vanished from disk, a re-download replacing the old copy (only ever a fresh copy of the same source; see [Watching](watching.md)), a [factory reset](../settings/system.md) that erases media (it also empties the trash), and deleting an account.

For API clients: the `204` of `DELETE /api/videos/{id}?delete_file=true` and of `POST /api/videos/bulk-delete` carries the entry id in the `X-Horde-Trash-Entry` (bulk: `X-Horde-Trash-Entries`, comma separated) header, which `POST /api/trash/{id}/restore` takes. A bulk delete that moves some videos and fails on others answers `500` `trash_failed` and still sends the header for the ones that moved, so a client can offer Undo for them. See [Trash design](../adr/0013-trash-tombstones.md).

## Not on disk { #not-on-disk }

After a [restore](../ops/backup-restore.md#restore), videos whose file isn't on this server stay in the library as **Not on disk** entries: a muted thumbnail with a **Not on disk** badge. They keep their title, notes, tags, watch history, playlist places and AI data, and they show up in search and playlists like any other video.

- **See only them**: **Settings → System → Backup → Last restore → Show in library** opens the library filtered to them (`/?missing=1`). The **Not on disk** chip beside the title clears the filter.
- **Opening one** shows why there is nothing to play instead of the player. **Download again** gets the file back for anyone who may download videos, when the video has a link to download it from. A video without a link, such as an import, can't be downloaded again; remove it, or put its file back yourself.
- **When the file lands**, downloaded again or copied into its old place under the downloads folder, the entry turns into a normal video.

The [watch page](watching.md) says the same of any video whose file was moved, renamed or deleted outside Horde, with the place the file belongs. Such a video keeps its normal card, because a drive that is only not mounted looks the same: once the file is back in its place, the video plays the next time you open it.

To download them all at once, or remove the ones that can't come back, use **Last restore** in Settings → System → Backup.

## Continue watching

On the home Library tab (not a channel page), Horde shows a **Continue watching** row for library videos with meaningful in-progress playback. The Recommended tab shows the same row and adds what is not in the library: streams you left part-way (ordered with the library's videos, most recently watched first) and, after those, videos watched on YouTube lately (see [History](history.md#continue-watching)). Resuming opens the [watch page](watching.md) at the saved position.

!!! note "Window vs expiry"
    The continue-watching list uses a fixed backend window of **7 days** (not user-configurable). Separate from that, [progress expiry](history.md) (`progress_expiry_days`, default **14**) clears stale saved positions.

## Library and Recommended

The home page has two tabs, and your account remembers the one you were on: come back later, on any device, and you land there again. Searching from the nav always lists library results, then clearing the search takes you back to the tab you were on.

- **Library**: your normal grid, continue watching, and search results. A video's tag links open a tag page.
- **Recommended**: the place to browse when you don't know what to watch. It works without AI (ranked from your watch history). It mixes five kinds of picks: new uploads from channels you subscribe to or watch a lot, more like what you have watched lately, videos from channels you have never watched (found on YouTube in the background, or among listed channels; a video you already downloaded is never one of these and ranks with the familiar picks), the odd throwback to something you used to watch, and now and then a video you finished a while ago (rewatch). Its sources are your library, the uploads of channels you have listed and, while looking on YouTube is on, videos Horde found there; each can be turned off in the algorithm. While you are on Library, Horde loads Recommended in the background, so the tab opens at once (the videos count as shown only once you open it). A **Channels you might like** row, after the first full rows of cards, suggests channels to subscribe to: each card shows the typical views and length of its videos the feed picked, a tag or two on what it is about (the AI categories its videos fall in, else the YouTube searches that found them) and the watch that led to it ("Like …"); subscribing to one also lists its uploads.

Above the feed is a row of chips: **For you**, then your own categories, with **Algorithm** and **Refresh** at the right end. The categories are your interests, made from what you have watched lately, downloaded and streamed alike, the ones you watch most first (they need [embeddings and a chat model](ai-features.md); without either the row has **For you** only). An interest is at least three watches on one subject: a video you watched once on something else is in none of them, and still counts toward **For you**. Each account has its own, and a category keeps its name as your watching shifts (unless it moves away from that name; see below). An interest shows as a category once the chat model has named it, in the background: a new one appears some minutes after your first visit, or within a few hours when you already have others.

Pick a category when you want to browse one subject:

- **It opens at once**, from everything Horde already knows: your library, the videos of listed channels and videos found on YouTube, not only the picks of **For you**. A video shows under the category it fits best, so a hardware review does not turn up under programming because it sits near it.
- **It is about what it is called.** A category lists videos about its subject, whoever made them. When you follow one creator who does many things, a category named for one of them has that one, from them and from others, and not the rest of what they upload.
- **Familiar first.** The top of a category comes from your library, listed channels and channels you watch or subscribe to. Channels new to you appear after the first few cards and more often the further you scroll; how many follows your algorithm (Explorer more, Familiar less) and rises when the category has little that is familiar, or has it from one or two channels only. No channel takes more than one card in four while others have something about as good to show.
- **Age counts where you watch recent videos.** In a category where you watch uploads soon after they come out, old videos move down below **Further afield**; where you have been watching old videos, they stay.
- **Further afield** marks where the close matches end. Before it are videos about the category's subject; past it the matches get looser instead of the list stopping. A category that Horde knows few videos about is not offered until it has found more.
- **Channels you might like** in a category suggests channels for that subject.
- **The end.** Opening a category puts it first in line the next time Horde looks on YouTube in the background. Scrolling near the end starts a search for more of it; a loading mark shows only if you get there first, and **That's everything for now** when YouTube has no more for the moment (or looking on YouTube is off).

A category is named for its broad topic, the sport, game or field, not one person or event in it, and never for a kind of video ("Shorts", "Live streams"): a category of fights, a few of them one fighter's, is UFC. The names are written by the chat model ("Home servers"), and two groups it gives one name are one category. An interest it has not named, or in which it finds no topic, is not shown: the words of titles and tags name nothing, since they cannot tell how broad a subject is. A name changes only when the category has moved on from it: the chat model, shown the name with the category's videos, gives another. While the chat model cannot be reached the categories stay as they are.

Channels you subscribe to that are live right now lead Recommended when you watched them in the last two weeks, and appear a few cards in otherwise (up to three of each). A channel you unsubscribed from is not suggested as a new one.

Hover a Recommended card to see why it is there; its **⋯** menu offers **Why this video?** (the kind of pick, where it was found and every part of its score), **Add to queue** for a video you have downloaded (the way to queue it on a phone, where **+ Queue** only shows on hover), **Not interested** and **Don't recommend** the channel (with Undo). Account settings → **Hidden from recommendations** lists them and can take them back. Each card is outlined in your theme's accent by where it comes from: a solid outline for a video you have downloaded, a faded one for a video from a channel you follow or have indexed, and none for a channel new to you, with a legend beside the home tabs (on a phone, at the top of the **Algorithm** panel). Live cards keep their red ring instead. **Refresh** reshuffles the less certain picks and asks for new videos (at most every 20 minutes); while the new picks load, its ↻ turns and a **Loading new picks…** note (the loading animation, with the words under it) sits over the dimmed cards. On a phone, **Algorithm** and **Refresh** are the sliders and ↻ icons beside the tabs. Back from a video shows the same cards in the same order, at the place you left; picking the tab ranks them anew.

### Tuning Recommended

**Algorithm** above the feed opens the settings that pick it, beside the feed (with Ask open too, the two share the panel as tabs). Start from a preset (**Balanced**, **Catch up**, **Familiar**, **Explorer**, **Nostalgia**) or move anything to make your own (**Custom**, kept while you try a preset). The feed re-ranks a moment after each change. The same settings are in Account settings → **Recommendation algorithm**.

- **Mix**: how much of the feed each kind of pick gets; 0 turns one off. The bar shows what you asked for and, under it, what the top of your feed got: when there are not enough close matches of one kind, the rest goes to the others and the panel says so.
- **Your interests**: type a topic ("Europe travel vlogs") to get more of it: it gets its own part of the feed (**A little**, **Some** or **A lot**; together at most about a third) and Horde searches YouTube for it first on its next look, within its usual number of searches. A video counts when the words are in its title, channel or tags, when it was found by that search, or (with AI embeddings) when it stands out as close to the topic. Keep it **Forever**, or for a week, two weeks, a month or until a date (say, the end of a trip); an expired one stays listed, crossed out, until you turn it on again or delete it. Up to ten at once.
- **Blocked topics**: leave a topic out, for good or for a while. **Exact match** hides videos with those words in the title, channel or tags (whole words) in Recommended and in what Horde finds on YouTube; **Similar topics** (with AI embeddings) also hides videos close to it in meaning, a best guess. Each block says how many videos it hid. A topic needs a word of two letters or more ("c++" alone would match every lone "c").

  Interests and blocks are yours, not part of an algorithm: they stay when you switch presets.
- **Ranking**: match strictness (take chances, or close matches only), freshness (any age, or recent uploads), popularity (hidden gems, or popular) and shuffle.
- **Sources**: your library, channel video lists, videos found on YouTube (off also stops Horde searching YouTube for you), the household lift, and **Prefer downloaded videos**: downloaded videos move up and take more of the mix; at 100% every downloaded video qualifies and they lead the feed.
- **Filters**: hide past live streams (recordings of streams that ended) and an upload age. There is no Shorts filter: Horde leaves Shorts out when it collects videos (a Hide Shorts saved by an older version no longer applies).
- **Advanced** (folded away): strictness per kind of pick (overrides Match strictness for that kind), how far apart the same channel shows, how many videos one new channel may have, after how many visits a video you keep scrolling past moves to the end, how many weeks count as your recent taste, how far back throwbacks reach, how much of a video you must have watched for it to shape your recommendations, how old a finished video must be to come back as a rewatch, and a shortest and longest video length.

Each slider has a small tick under it at the Balanced value, and lists mark it **(default)**; **(?)** beside a setting explains it.

Once you have moved a setting, **Save as preset** names your settings ("Weeknight", "Learning") so you can switch between them from the picker; tick **Share with other accounts** to offer one to everyone here (they see your name beside it). Someone using your shared algorithm gets your later changes; if they move a setting, it becomes their own copy, so nobody changes yours. After moving a setting on one of your own, **Save to “name”** writes the change back. When you delete an algorithm or stop sharing it (or delete your account), everyone else using it gets a private copy, saved as “name (from you)”, so their feed does not change; your own Custom settings are never overwritten. Your interests and blocked topics are never part of a saved algorithm.

Only your own feed changes. How it works: [ADR 0024](../adr/0024-tunable-recommended-plus.md).

Videos you watch without downloading count too: Recommended learns from them and stops suggesting them. Looking on YouTube can be turned off in [Settings → Library](../settings/library.md); Recommended then picks from your library and listed channels only. How it works: [ADR 0019](../adr/0019-recommended-plus.md) and [ADR 0026](../adr/0026-one-recommended-tab.md).

## Channel sidebar

The left sidebar lists channels from your library. Sort order is controlled in [Settings → Library](../settings/library.md) (recent download, video count, alphabetical, subscriber count). Searching the sidebar also discovers remote YouTube channels when the query is long enough — details in [Channels](channels.md).

## Search from the library

The search box on the library **home** page searches your collection (and streamable catalog hits) as you type. **YT** inside the box (also in [Settings → Library](../settings/library.md)) turns live YouTube results on or off after you pause typing, or immediately on Enter. Each result section can be collapsed; **Load more** at the bottom of **On YouTube** fetches another page. On a **channel page**, the header searches that channel’s listed uploads and downloads instead; **YT** in that box queries YouTube for that channel only. Full behavior is documented in [Search](search.md).

## Related settings

- [Library settings](../settings/library.md) — default sort, channel sidebar sort, catalog max videos, show undownloaded
- [Playback settings](../settings/playback.md) — related videos, autoplay, channel feed options
- [Appearance](../settings/appearance.md) — card density and UI chrome
