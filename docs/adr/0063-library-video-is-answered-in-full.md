# 0063: A library video's range is answered in full

Status: Accepted.

## Context

A downloaded video opened at a timestamp on an iPhone took 14 to 48 s to start away from home. Safari asks for everything up to the last byte and drops the answer, several times, before it plays from the middle. Through an HTTP/2 proxy (`tailscale serve`) all answers share one connection, so megabytes that were already sent for a dropped answer have to arrive before the next one can.

This was measured with a client that asks and drops in that way, a Go HTTP/2 proxy and a line of 7 Mbit/s, on a 40 minute video of 4 Mbit/s opened in the middle:

| What the server does | Starts after | A seek takes |
|---|---|---|
| Answers in full, HTTP/2 | 25 s | 6 to 7 s |
| Answers at most 2 MiB, HTTP/2 | 15 s | 2 to 3 s |
| Answers in full, held to 1.2 to 4 times the video's bitrate, HTTP/2 | 19 to 24 s | 3 to 7 s |
| Answers in full, HTTP/1.1 | 5 s | 2 s |

## Decision

- **Every range is answered in full.** A shorter `206` is valid, but a player has to ask for the rest, and not every one does: WebKitGTK froze within a second of a resume or a seek when it was given 2 MiB, in 3 of 3 tries, and in none with the full answer. How an iPhone takes it is not known.
- **The answer is not held back either.** The server cannot see how far behind the phone is. A pace above the line's speed refills the backlog, and one below it starves a video played at 2 or 3 times the speed.
- **The connection is what to change.** Over HTTP/1.1 a dropped answer takes its connection, and what was on it, with it. [Offline](../guides/offline.md#slow-starts) tells how to have `tailscale serve` do that.

## Consequences

- Behind an HTTP/2 proxy that is left as it is, starts on a slow line stay as slow as they were.
- The numbers come from a model of what Safari does, not from an iPhone.
