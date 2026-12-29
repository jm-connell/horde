# 0064: Live checks run only while somebody looks

Status: Accepted. Changes how often [ADR 0009](0009-live-streams-hls-proxy.md) checks.

## Context

Horde asked YouTube about every followed channel every five minutes, day and night, whether or not anybody had it open. YouTube has no way to ask about many channels at once without signing in, so each check is a page of its own, about 0.1 MB. With 10 channels that was some 2,800 requests a day; with 1,000 the checks never stopped, some 37,000 a day and 4 GB, and each channel still had its turn only every 38 minutes. Most followed channels never stream.

## Decision

- **No checks without a reader.** They run for the channels of users who looked at the live list or Recommended in the last five minutes, and for all followed channels while a "Subscribed channel went live" notification is on. An open page asks every minute, so having Horde open is enough.
- **Channels that stream come first.** The page that says a channel is not live also says when it last was. Streamed in the last 30 days: every `HORDE_LIVE_POLL_SEC`. Otherwise: every 6 hours. This is read again at every check, so nothing is stored and a restart loses nothing.
- **The budget is tested.** `tests/test_background_requests.py` runs the poller, like every other worker, through a simulated day and counts its requests: none with nobody there.

## Consequences

- 1,000 followed channels, 50 of which stream, and Horde open three hours a day: about 2,300 requests a day.
- Opening Horde after a while shows no live channels for the first seconds; the channels that stream are checked first.
- A channel's first stream in over a month can show up to 6 hours late. Opening the channel's page checks it at once.
- `live.live_now` in the statistics summary is only current while somebody looks or the notification is on.
