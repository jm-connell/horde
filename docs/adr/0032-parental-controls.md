# 0032. Parental controls are an allowlist enforced on the server

Status: Accepted

## Context

Horde is shared by a household. A parent wanted a child's account to see only some channels. Permissions say what an account may *do* (download, delete, use AI), not what it may *see*: every member saw the whole library, Recommended, YouTube search and any stream. Hiding things in the interface would not do: the API, a pasted link or a related video would still reach the rest.

## Decision

- **An allowlist per member.** `users.allowed_channels` holds the channels a member may watch (JSON; NULL means no restriction). An administrator sets it under Users (`PUT /api/users/{id}/allowed-channels`); an administrator cannot be restricted.
- **Enforced on the server, everywhere a video reaches the member.** `services/parental.py` holds the rules and `app/parental_guard.py` the route guards: lists and searches leave other channels out; any `/api/videos/{id}` route answers 404 for another channel's video; a stream (YouTube id) plays only when it belongs to an allowed channel: a library or indexed-catalog video of one, or one whose metadata read named one (remembered per user and video); YouTube search answers 403.
- **Permissions that reach past the list are withheld**, whatever was granted (downloads, subscriptions, AI and Ask, editing, deleting). Only saving allowed videos to the device stays. The grants are kept, so lifting the list restores them.
- A channel matches by its normalized URL; anything from YouTube (a stream, a catalog, a feed entry, a channel a request names) matches by name only when it has no URL, since anyone can name a channel like an allowed one. A library video was downloaded, so a channel allowed by name only also covers its videos that have a URL. YouTube names a video's channel by both its addresses (`@handle` and `/channel/UC…`), and either may be the one chosen: a subscription found by search has the id, a downloaded video the handle. When a stream, a download or a metadata refresh names both, the list keeps the other one beside the chosen one (`also`, which an older Horde ignores). They are never put together by name. A stream URL the server cannot read a YouTube video id from is refused for a restricted member (a channel URL with `?v=` plays that video in yt-dlp).

- **On a device, the app stands in for the server.** A video saved for offline viewing plays without a request, so the browser keeps each account's limits as the server last gave them (with the accounts it knows, `offline/accounts.ts`) and applies the same rule (`offline/limits.ts`; both sides are tested with `limits.cases.json`) to everything that reads saved videos. The service worker, which answers a video's address from the saved copy, asks the same question: the page notes who uses the device in Cache Storage, and with nobody signed in no copy is handed out. Where the note cannot be kept (a full device), the worker asks the page that wants the video. An address opened by itself always goes to the server, since the note can be older than the session. When the limits are not known (a record from an older version) the account is taken to have none only if it holds a permission a restricted member never has; otherwise it is shown nothing until the server has answered.

- **Comments, live chat and links to YouTube can be hidden, per member** (added in 1.6.1). An allowed channel's page still carried strangers' text and ways out to the rest of YouTube.
    - `PUT /api/users/{id}/allowed-channels` takes `hide_comments` and `hide_youtube_links` (left out: as they are); they apply only while the member is limited. Never chosen is not the same as switched off: the form starts both on for somebody being limited, and off for a member who already was, for whom nothing changes until the administrator saves.
    - They are kept in `app_settings.json` (`parental_options`, by user id). A column would be a migration, and an older Horde does not open a newer database. Inside `users.allowed_channels`, an older Horde would read anything but a list as "allow nothing".
    - This is a safety setting, so it fails towards hiding: it is written before the limits, a failed write is an error with nothing saved (`503 settings_not_saved`), and a choice that cannot be read counts as hidden.
    - **The server withholds the text**, answering as it does when comments are off for everyone (`comments_enabled` false, status `off`, `409 comments_off`), and for chat as for a video without one (`none`), so the page has no panel rather than an error. Search does not match or quote comments for that member either.
    - **Links are left out by the interface only.** A stream is played by its YouTube address, so the API and the page's own address must keep it: hiding links takes away the way out, it is not a block. The device keeps the choice with the account's limits, so links stay hidden offline.

## Consequences

- A restricted member can rely on nothing outside the list working, links included; new routes that serve a video or a list of videos must apply the guard or the filter (`tests/test_parental.py`).
- Two channels with the same name are not told apart for videos that have no channel URL, and a video whose channel URL is written another way (`/channel/UC…` instead of `@handle`) is hidden until Horde has read the details of one of that channel's videos and so knows both, or that form is allowed too.
- Ask, AI summaries and Recommended's new channels are off for a restricted member: Ask reads every indexed channel's captions, and filtering each answer was not worth the risk.
- That rests on `use_ai` staying withheld: Ask and the help chat (`services/ai/help_data`) read the whole library unfiltered, so letting a restricted member keep `use_ai` means filtering them first (`test_ai_stays_withheld_from_a_restricted_member`).
- New places that show comments or chat must ask `AuthUser.hide_comments`; new links to YouTube, `useAuth().user?.hide_youtube_links`.
- Saved copies are hidden from a restricted member, not encrypted, and a device that stays offline keeps the last limits it got.
- Some aggregates still count the whole library for a restricted member, naming no other channel or video: storage totals (`/api/stats/storage`), AI categories, and History's library totals. A channel's avatar and its autodownload and cleanup settings (GET) answer for any channel URL asked for. Preview media tokens are not bound to a user; they are minted only after the stream checks pass.
