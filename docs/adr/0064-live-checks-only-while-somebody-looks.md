# 0064: Live checks run only while somebody looks

Status: Accepted. Changes how often [ADR 0009](0009-live-streams-hls-proxy.md) checks.

## Context

Horde asked YouTube about every followed channel every five minutes, day and night, whether or not anybody had it open. YouTube has no way to ask about many channels at once without signing in, so each check is a page of its own, about 0.1 MB. With 10 channels that was some 2,800 requests a day; with 1,000 the checks never stopped, some 37,000 a day and 4 GB, and each channel still had its turn only every 38 minutes. Most followed channels never stream.

## Decision

- **No checks without a reader.** They run for the channels of users who looked at the live list or Recommended in the last five minutes, and for all followed channels while a "Subscribed channel went live" notification is on. An open page asks every minute, so having Horde open is enough.
- **Channels that stream come first.** The page that says a channel is not live also says when it last was. Streamed in the last 30 days: every `HORDE_LIVE_POLL_SEC`. Otherwise: every 6 hours. This is read again at every check; what Horde saw itself counts more than a page that says less (a past stream taken down). `live_channels.json` keeps it over a restart, and losing that file only costs one round of checks.
- **What is live is confirmed** at least every 10 minutes, however long `HORDE_LIVE_POLL_SEC` is, so it neither drops off the list nor stays on it once it is over.
- **The budget is tested.** `tests/test_background_requests.py` runs the poller, like every other worker, through a simulated day and counts its requests: none with nobody there.

## Consequences

- 1,000 followed channels, 50 of which stream, and Horde open three hours a day: about 2,300 requests a day.
- Opening Horde after a while shows no live channels for the first seconds; the channels that stream are checked first.
- A channel's first stream in over a month can show up to 6 hours late. Opening the channel's page checks it at once. With the notification on, a stream like that is announced late, or not at all when it is over before the next check. Checking every channel every five minutes for its sake would bring back the 37,000 requests.
- The first time Horde is opened after this update, every channel is new to it. With 1,000 of them that round takes about 40 minutes; the page asks again every few seconds meanwhile.
- `live.live_now` in the statistics summary is only current while somebody looks or the notification is on.
