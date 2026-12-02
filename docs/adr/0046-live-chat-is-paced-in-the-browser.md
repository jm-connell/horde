# 0046: Live chat is paced in the browser, one message at a time

Status: Accepted

## Context

Live chat ([ADR 0037](0037-live-chat-follows-the-viewer.md)) showed what each 2-second read returned all at once, so a busy chat moved in clumps and was hard to follow. On low-latency broadcasts it was worse: YouTube's own poll (often every 5 to 10 seconds) is slower than the player's few-second hold-back, so whole batches arrived already due. Reading more often would not help the second case and would multiply requests.

## Decision

- **Read ahead.** The chat route takes `ahead_ms` and also returns what is due that much after the moment being watched; `cutoff_ms` still reports the moment. The page asks for 30 s ahead, every 2 s as before.
- **Release by send time.** The page queues what it reads and shows each message when the picture reaches its send time. Several due at once come out over about a second rather than together; a fresh read (first, or after a scrub back) and messages over 10 s late show at once.
- **Track the moment locally.** Between reads the moment moves with the playback position (it holds while paused); each read moves it part way toward the server's figure, since the player samples its live edge only once a second.
- **Glide the list.** The panel keeps what is on screen in place and eases down to new messages (also for chat replay), and stops following the moment the reader scrolls back.

## Consequences

- Where Horde has a message before the picture reaches it (a viewer behind the live edge, or a broadcast whose hold-back is longer than YouTube's poll), each one shows at its own moment. At the live edge of a low-latency broadcast YouTube's batches arrive already due: they come out over about a second, front-loaded, instead of all at once, so the gain there is smaller.
- The list can trail a very busy chat by up to about a line while it glides.
- A message YouTube delivers late is shown up to a second after it came due instead of at once.
- Each page holds at most 300 messages already due plus at most 300 ahead, so reading ahead never pushes out what is due.
- The request rate to Horde and to YouTube is unchanged.

Detail: [Live streams → Live chat](../design/live-streams.md#live-chat).
