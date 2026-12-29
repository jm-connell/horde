# 0066: Ask reads captions only once there is AI to answer from them

Status: Accepted. Changes when [ADR 0035](0035-ask-indexes-subscriptions-up-to-a-limit.md)'s indexing runs.

## Context

Subscribing turns Ask on for a channel, and Ask then fetches the captions of its newest 500 videos from YouTube, one every 15 seconds: some 5,700 requests a day, for three to four days with 40 channels and three months with 1,000. It did so on every server, also where no AI was set up and Ask could not answer anything. There, only **Said in videos** in the search bar used the captions, and nobody had asked for that.

## Decision

- **The Ask worker asks nothing of YouTube or SponsorBlock until a chat model is set up** (`channels.waiting_for_ai`, `provider.llm_configured`): no listing, no captions, no daily check for new uploads. Channels are still added as people subscribe, so all of them are there when AI is.
- **An administrator can have captions read without AI**, for the search bar: `ask_without_ai`, off by default, a switch above the channel list that shows only while no AI is set up (or it is on).
- What is indexed already stays searchable. A provider that is set up but down for a while changes nothing: the worker goes by the settings.

## Consequences

- A server without AI that had been indexing stops at the update. Its search finds what was indexed until then, and not newer uploads, until the switch is turned on.
- The first captions come after AI is set up, not before: the newest video of every channel first, then each one's next, so each channel can answer within minutes with few channels, and within hours with many.
- The budget test for the background workers (`tests/test_background_requests.py`) holds the worker to no request at all without AI.
