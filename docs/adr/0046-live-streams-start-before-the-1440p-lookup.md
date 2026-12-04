# 0046: A live stream starts before its 1440p and 2160p formats are found

Status: Accepted

## Context

Opening a live broadcast ran two YouTube lookups before the first playlist: the stream's own, and the one that finds its 1440p and 2160p formats ([ADR 0038](0038-live-1440p-and-2160p-need-deno.md)). Measured against real broadcasts, the second took 1.5 to 1.7 seconds on every start, although most broadcasts have nothing above 1080p, and when a YouTube request stalled it held the stream for a minute or more for formats the stream plays without.

A player reads an HLS master playlist once, so the variants have to be listed when it loads. Two ways to start earlier were weighed:

- **List 1440p and 2160p before they are known**, and let the player use them once they exist. The playlist would name variants that may never exist, with a size, frame rate and codec level that are guesses, and every part of the player that lists or picks qualities would have to know which ones are not real yet.
- **Start from the HLS ladder and load the playlist again** once the lookup has found more.

Testing the second also showed why some live streams never started. Shaka cannot read a WebM segment's timestamp, and in HLS sequence mode it holds every audio segment back until it has the first video timestamp. A stream whose first video segment is VP9 (a quality setting above 1080p, or Auto on a fast connection where VP9 decodes in hardware) buffered video and never played. Switching to VP9 after a TS segment has played works.

## Decision

- **The session opens from the stream's own lookup.** The master playlist lists the HLS ladder at once. The 1440p/2160p lookup runs behind it (`LiveSession.begin`) and adds its variants when it finds them; a URL refresh runs both lookups as before. Opening also fetches the first playlists and runs the DVR probe, before a player asks for them.
- **`GET /api/live/{id}/variants` says when that lookup is over.** It answers once it is (or after 20 seconds, with `settled: false`) with the video qualities the master playlist now lists.
- **The player loads the stream again, once, when the playlist gained qualities it can use** (`useLiveLadder`): on Auto only qualities the device decodes well, with a picked quality any the browser can decode. It compares the server's list with what the master playlist listed when the player loaded it, not with the player's own tracks, so a quality the browser drops cannot ask for the reload again. The reload keeps the quality the viewer asked for, and puts a viewer who had gone back in the DVR window or paused back where they were.
- **Every live stream starts on H.264.** Until the first frame plays, Auto may pick nothing above the HLS ladder, and a picked VP9 quality starts on the best H.264 track. After that Auto is free again and the picked quality is switched to.

## Consequences

- A cold start no longer includes the 1440p/2160p lookup: measured, 2.7 to 3.4 seconds to the first frame, from 3.6 to 4.2. A stalled lookup delays only the taller qualities.
- A broadcast with 1440p or 2160p shows them a moment later. Where the player can use them it reloads about 1.6 seconds after the stream's lookup; measured, the picture was gone for 0.14 seconds, or not at all when the reload came before the first frame. Auto then moves up at its next switch, a few seconds on.
- A viewer whose device cannot use them on Auto sees no reload. They are not in that player's quality menu, as before.
- A live stream whose first quality would have been VP9 now plays. It shows H.264 for the first seconds.
- One more request per stream open, held open until the lookup is over.
- The master playlist a viewer loads depends on when they open the stream. A second viewer of an open session gets the full ladder at once.

Detail: [Live streams → 1440p and 2160p](../design/live-streams.md#1440p-and-2160p).
