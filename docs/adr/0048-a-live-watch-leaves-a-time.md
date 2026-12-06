# 0048: A live watch leaves a time, not a history entry

Status: Accepted

## Context

A broadcast watched live has no position to resume, so the player never reported it: nothing in `user_stream_state`, nothing in History. The same YouTube video goes on as a recording once the broadcast ends. The player shows **Stream ended** and does not switch by itself, but any later load of the page gets the recording and plays it from the start: a reload to see whether the stream is back, a click on a sidebar entry that still lists the channel as live (up to 20 minutes after it ended), or the library copy once the recording is downloaded. Thirty seconds of that put a stream the user had just watched live into Continue watching as a video left part-way. Horde could not tell such a play from a real part-watch, because it kept nothing of the live watch.

Four ways were weighed:

- **Leave every past stream out of the row.** A finished stream started as a recording is a video like any other, and long streams are what the row is most useful for.
- **Mark the video for good once it was watched live.** Someone who watches part of a stream live and the rest later as a recording would never find it in the row.
- **Record the live watch as history.** Every live watch would show in History and count for recommendations and watch time: a larger change than the problem.
- **Keep when it was watched live, and leave out a recording played soon after.**

## Decision

- **The player reports a live watch** (`POST /api/discover/history` with `live: true`) once 20 seconds of the broadcast have played, then at most every 30 seconds while it plays.
- **The server keeps one time per user and broadcast** in `user_live_watch`: when it was last reported. No position, no History entry, no watch time, nothing for recommendations.
- **A watch of that video within 30 minutes of that time is not offered in Continue watching** (`live_watch.FOLLOW_ON`): the stream's saved position, the library copy's and an imported YouTube view alike. The three queries share one SQL condition (`live_watch.followed`). The position is still saved and the watch still shows in History.
- **Thirty minutes** is longer than the 20 minutes a broadcast that ended can stay listed as live.
- **Removing the video from History** deletes the row with the rest.

## Consequences

- A stream watched live and continued later as a recording joins the row as usual.
- A recording started on purpose within half an hour of watching the broadcast live, and left within that time, is not in the row until it is played again. It is in History and resumes when opened.
- A recording opened by mistake later than that counts as a part-watch, as before.
- A live watch of under 20 seconds leaves nothing, and neither do live watches from before this change.
- The rows are a few bytes each and are not expired. They go with the account, or when the video is removed from History.
- The condition compares stored times with SQLite's `julianday`.
