# 0050: A stream starts from a light lookup, in its own lane, with probes that do not wait

Status: Accepted

## Context

Opening a video that is not downloaded took about 4.4 seconds to the first frame on the reference server (eight public videos, cold, from 1.6 to 6.4 s). Measured in the browser and in the server's own timings, the time went to three places:

- **The YouTube lookup** (0.9 to 5.2 s). yt-dlp downloaded the video's HLS and DASH manifests, which a finished video's stream never uses (0.2 to 1.0 s). Every lookup shared one gate with a 1.25 s pause after the last one, so an open queued behind whatever a feed card or hover warm-up happened to be reading, and then waited out the pause.
- **The manifest** (0.4 to 4.0 s). Building it probes every format for its init and index byte ranges. Each probe asked for the first 256 KiB (twenty-odd files, about 6 MB) through six workers, and the build waited for its slowest probe. YouTube's CDN answers the first request for a rarely used format up to a second late, and now and then stalls one answer for seconds.
- **The player** (0.3 to 1.9 s). Shaka sent a HEAD request to learn the manifest's type, and its first requests for a format's index and init segment each went to the CDN and back, the first of them after a new TLS handshake.

Two faster lookups were tried and rejected. Skipping the watch page (`player_skip=webpage`) took a lookup from about 1 s to 0.3 s, and YouTube answered two of three videos with its bot check on the first try. Reusing one yt-dlp session across lookups saved about 0.1 s and would carry cookies and options from one video's lookup into the next.

## Decision

- **A YouTube stream is looked up without its manifests** (`skip=hls,dash`). When that is not enough, the video is read again in full before the gate is let go or anything is cached (`extract_info_gated(full_opts=, needs_full=)`), so no other caller sees the lighter answer for such a video. Not enough means: yt-dlp found no format at all and raised (what a live broadcast gets, since its formats are all in the HLS manifest), the answer is a just-ended broadcast, or it lacks the separate video and audio files a stream is built from. Both answers share the cache key; a finished video's lighter one serves downloads too, which take metadata, sizes and qualities from the same file formats. A video Horde already knows is live (an earlier lookup said so, or the live directory lists it) is read in full straight away.
- **A video somebody is opening has its own lane.** Interactive-priority extracts run one at a time and keep the 1.25 s pause among themselves, but do not queue behind, or pause after, the lookups nobody is waiting on. When the gate's holder is reading the same URL (a hover warm-up of that video), the open waits for it instead of asking twice.
- **A finished video's lookup is kept 20 minutes** instead of 3, and its watch-page details 30. Its media addresses last about six hours. A feed card's badge lookup or a warm-up then serves a click that comes minutes later, and opening a video again asks YouTube nothing. Lists, searches, anything live and the entries a worker keeps for itself keep 3 minutes. With two lifetimes in one cache, a full cache drops what has expired and then the longest-held entry (the soonest to expire would be the short-lived answer just stored).
- **A probe asks for what it needs**: 8 KiB plus 6 bytes per second of video (an index entry is 12 bytes per segment of 2 s or more). An index that runs past the window says how long it is, and is asked for exactly. All probes run at once. A connection that cannot be made or stays silent for 5 s is tried once more; an error answer (403, 404) is not, and ends that probe.
- **The manifest does not wait for stragglers.** Once half the probes have answered (failures do not count), the rest get half as long again (at least 0.1 s). A format a player can do without is then left out of the manifest being served, and joins the session when its probe does answer; every audio track and the tallest video of each codec are asked for twice from the start and once more then, each on its own connection, and the first answer is used (on the reference server a slow answer for one of these was the usual reason a manifest took close to a second). A refresh of a session's addresses waits for every format, since its player may be on any of them.
- **The manifest is built as soon as the lookup ends.** The lookup's caller starts it (two at a time at most) before the details are put together and the library is read, so it runs alongside that and the page's round trip instead of after them.
- **The first bytes come from memory.** A probe has already downloaded a format's init segment and index; up to 64 KiB of them are kept with the session, and the media proxy answers Range requests inside them itself. Serving the manifest also asks the CDN for one byte of a video and an audio format, which leaves the proxy a warm connection for the first segments.
- **The watch page asks for the rest once the stream can play.** Its comments, related videos and download sizes wait until the player has the first frame or has failed (at most 8 s). On the reference server the comments request alone was a second YouTube lookup of 2.4 to 4.8 s starting just as the manifest was built; holding these requests cut the start from 3.59 s to 3.06 s on average (16 videos, alternating).
- **Shaka is told the manifest's type**, so it sends no HEAD request, **and plays the first segment when it has it.** Its rebuffering goal (4 s) starts at 0 and comes back once that much is buffered ahead: YouTube cuts many videos into segments shorter than 4 s, and the first frame waited for a second one.

## Consequences

- Measured on a development machine, to the first frame, each build on videos it had not seen (16 videos, balanced so each set ran on both builds): 3.40 s before, 2.18 s after. With a background lookup under way at the click, which is the usual state while browsing a feed: 6.60 s before, 1.81 s after. A video whose lookup is still cached starts in about half a second. The lookup is what remains of a cold start (about 1.1 s); the manifest's share went from 0.5 to 2.5 s down to about 0.3 s.
- The player that opens a video first may find a quality missing from its menu (one whose probe was late, other than the tallest of its codec) until it loads the video again. Later opens have it.
- The first open of a live broadcast Horde did not know to be live costs one extra, failed lookup (about a second). A followed channel's broadcast, one opened before, and every refresh of a live session's addresses do not.
- Up to two YouTube lookups can run at once (one opened video, one background), where there was one. Background lookups are paced as before.
- Reopening a video within 30 minutes shows the view count and title as they were.
- Probe threads nobody waits for end with their request (seconds); they are not joined on shutdown.
- Each interactive lookup and each manifest build logs how long it took, and a stream's lookup logs when yt-dlp began each step (`Stream lookup steps for …`), so a slow start can be read from the server log.

Detail: [Player architecture](../design/player-architecture.md#shaka-dash-for-stream-preview), [YouTube access](../ops/youtube-access.md#extract-gate-bot-check-hygiene).
