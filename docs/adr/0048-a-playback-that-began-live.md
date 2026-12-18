# 0048: A playback that began live does not feed Continue watching

Status: Accepted

## Context

A broadcast watched live has no position to resume, so the player never reports it: nothing in `user_stream_state`, nothing in History. The same YouTube video goes on as a recording once the broadcast ends. The player shows **Stream ended** and does not switch by itself, but the stream's details are read again while that playback is still open (the mini player is expanded onto the watch page, the connection comes back, the page is reloaded, the browser restores a discarded tab), and the page then loads the recording and plays it from the start. Thirty seconds of that put a stream the user had only tuned into live in Continue watching as a video left part-way. This can happen hours after the broadcast: a tab left open overnight does it in the morning.

What the row should hold is a finished stream the user opened themselves, to catch up on a broadcast they missed or saw part of. What it should not hold is a broadcast they tuned into while it was on. The difference is how the playback began, which the server cannot see: both arrive as the same progress reports for the same video.

Ways that were weighed:

- **Leave every past stream out of the row.** A finished stream started as a recording is a video like any other, and long streams are what the row is most useful for.
- **Mark the video for good once it was watched live.** Someone who tunes in live and catches up on the rest the next day would never find it in the row.
- **Keep the time of the live watch and leave out a recording played within 30 minutes of it.** Built first and dropped: a tab can load the recording any time later, and a stream opened on purpose right after the broadcast was hidden.
- **Do not report the recording at all while the playback began live.** Someone who keeps watching the recording in that same playback would lose their place.
- **Do not start the recording by itself.** The player starts whatever it is given in several places; changing that for one case touches all of them.
- **Have the page say how the playback began, and mark what is saved.**

## Decision

- **The page remembers the stream whose playback began as a live broadcast** (`StreamWatchReporter`), until that stream is closed or something else plays. The tab's `sessionStorage` keeps it across a reload, and it is taken up again only when the page that loads is that stream's watch page.
- **While it holds, the recording's progress is reported with `began_live: true`** (`POST /api/discover/history`).
- **The server saves such a report as usual and sets `user_stream_state.began_live`.** Resume, History and watch time work; `watch_history.continue_streams` leaves marked rows out.
- **A report without the flag clears the mark.** The finished stream opened afresh counts like any other watch.
- **A `began_live` report does not replace a watch made by opening the finished stream.** The handler returns what is saved and writes nothing, so a page left on the broadcast cannot move the place reached on another device.
- **The watch page does not move to the library copy while the playback began live.** That copy would start playing and count as a watch of the library video, which has no such mark.
- **Opening the stream from a link ends a playback that began live**, when the details read for that visit say it is finished. The ended broadcast may still sit in the mini player when the user clicks the finished stream on a channel page: that is a watch of the recording. Expanding the mini player, Back and a reload are not: they return to the playback that is there.

## Consequences

- Tuning into a broadcast and leaving saves nothing, whatever the page does afterwards.
- Opening a finished stream is a normal watch, also right after its broadcast and also for a stream the user had tuned into live.
- Someone who deliberately keeps watching the recording in the playback that began live keeps their place and sees it in History, but not in the row until they open the stream again (from a card or a link, or after closing the player).
- A recording opened afresh after the live playback was closed counts as a normal watch, even by mistake (a sidebar entry that still lists the channel as live).
- The mark is kept per browser tab. A reload is recognised only when it reloads that stream's watch page in the same tab; a broadcast left in the mini player on another page starts afresh after a reload.
- A playback that began live and whose recording has been downloaded since stays on the stream until it is closed.
- Revision `0038` (the 30-minute design) created `user_live_watch`; `0039` drops it and adds the column.
