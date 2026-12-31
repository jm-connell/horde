# 0067: Horde remembers YouTube's addresses for five minutes

Status: Accepted

## Context

Somebody saw Horde send lookups for YouTube to their DNS server without a pause, also with Horde closed (#275). The live checks they had caught were one cause ([ADR 0064](0064-live-checks-only-while-somebody-looks.md)). The others are wanted: captions for Ask and the lists of new subscriptions are read in the background, a video every few seconds, for hours or days after subscribing. yt-dlp opens new connections for each video, and every connection looks the same few names up again, for IPv4 and IPv6. Python keeps no answers, and neither does a container's resolver.

## Decision

- `services/dns_cache.py` replaces `socket.getaddrinfo` while the server runs and keeps the answers for `youtube.com` and the names under it, `manifest.googlevideo.com` and `sponsor.ajay.app` (SponsorBlock) for five minutes, about as long as YouTube says its own are good.
- Only those names: they are few and asked for all the time. Every other name, and a lookup that failed, goes to the system as before.
- A channel somebody only subscribed to is read up to its ten newest videos (`channel_catalog.runtime.NEWEST`). The details of up to 190 older ones, a request each, wait until somebody opens the channel.
- Looking for new uploads once a day reads the newest page of a channel, not its whole list: Ask reads its lists in one pass (it began at the first video again for every hundred) and stops at the videos it knows, and a channel nobody has opened is refreshed the same way.

## Consequences

- An address YouTube stops using can be tried for up to five minutes.
- What does not ask through Python is not covered: curl, which yt-dlp uses for the caption file itself (one look-up of `www.youtube.com` for each video), and ffmpeg, which fetches media.
