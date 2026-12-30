# Decision records

Short records of the decisions that shape Horde and are expensive to reverse. Each one has the same three parts: **Context** (the forces at the time), **Decision** (what the code does now) and **Consequences** (what that costs and what it allows). They describe behaviour that exists in the code; when a decision is replaced, add a new record and mark the old one *Superseded* rather than rewriting history.

For the system as a whole see the [architecture map](../design/architecture.md).

| # | Decision | Status |
|---|----------|--------|
| [0001](0001-sqlite-wal-alembic.md) | SQLite with WAL, Alembic in batch mode, and a frozen legacy migrator | Accepted |
| [0002](0002-single-process-worker-threads.md) | One process with in-process worker threads, not Celery or Redis | Accepted |
| [0003](0003-auth-model.md) | Accounts: sessions, scrypt, admin and member permissions, signed media tokens, trusted-proxy mode | Accepted |
| [0004](0004-csrf-header-policy.md) | CSRF defence by request header and `Sec-Fetch-Site`, with no CSRF tokens | Accepted |
| [0005](0005-error-envelope-and-cursors.md) | One error envelope, cursor pagination, and no `/api/v1` prefix yet | Accepted |
| [0006](0006-downloader-package-split.md) | The downloader becomes the `services/downloads/` package (the temporary facade was removed in 1.1.0) | Accepted |
| [0007](0007-fts5-triggers-and-vector-index.md) | FTS5 and the tag table maintained by triggers; an incremental vector index cache | Accepted |
| [0008](0008-releases-and-rollback.md) | Releases, update channels, and rollback in `update.sh` | Accepted |
| [0009](0009-live-streams-hls-proxy.md) | Live streams through a server-side HLS proxy with a probed DVR window | Accepted |
| [0010](0010-stream-ai-retention.md) | AI results for streamed videos are kept per YouTube id, for a while | Accepted |
| [0011](0011-in-app-updates.md) | In-app updates: a request file in the data folder, run by a host cron job | Accepted |
| [0012](0012-password-reset-through-the-server-log.md) | Forgotten passwords: a one-time code in the server log | Accepted |
| [0013](0013-trash-tombstones.md) | Deleted videos wait in a trash: a tombstone row and moved files, not a soft-delete flag | Accepted |
| [0014](0014-playlist-ownership-and-visibility.md) | Playlists belong to a user and are App-wide or Private; a private one answers 404 to everyone else | Accepted |
| [0015](0015-watch-time-per-hour.md) | Watch time is counted from progress saves, stored per UTC hour, and outlives the video | Accepted |
| [0016](0016-two-step-sign-in.md) | Two-step sign-in: TOTP from the standard library, a signed ticket between the steps, recovery codes | Accepted |
| [0017](0017-openai-compatible-provider.md) | One OpenAI-compatible AI provider instead of Ollama plus OpenRouter | Accepted |
| [0018](0018-help-chat-retrieval.md) | Ask about Horde answers from shipped docs and source by keyword retrieval | Accepted |
| [0019](0019-recommended-plus.md) | Recommended+: a mixed feed of four kinds of picks, fed by a slow YouTube gatherer | Accepted |
| [0020](0020-youtube-history-from-takeout.md) | YouTube history comes from Takeout and is kept apart from Horde's own | Accepted |
| [0021](0021-help-chat-acts-through-confirmed-tokens.md) | Ask about Horde links and acts through tokens the user confirms | Accepted |
| [0022](0022-ask-channel-knowledge.md) | Ask: channels' captions as a knowledge base in SQLite, cited to the moment | Accepted |
| [0023](0023-saved-comments.md) | Saved comments: the top threads per video, fetched slowly, read live past that | Accepted |
| [0024](0024-tunable-recommended-plus.md) | Recommended+ is tuned per user, with every value on show | Accepted |
| [0025](0025-one-history.md) | History shows every watch, and each can be removed or kept out of recommendations | Accepted |
| [0026](0026-one-recommended-tab.md) | One Recommended tab: the Recommended+ feed, the old "For you" ranker removed | Accepted |
| [0027](0027-invite-links.md) | Invite links let new members choose their own password | Accepted |
| [0028](0028-one-ask.md) | One Ask: a single name, with the source on show and pickable | Accepted |
| [0029](0029-video-questions-in-ask.md) | Questions about a video go to Ask | Accepted |
| [0030](0030-ask-routes-on-its-own.md) | Ask routes each question itself; no source menu | Accepted |
| [0031](0031-published-image-by-default.md) | Published release image by default; building is opt-in | Accepted |
| [0032](0032-parental-controls.md) | Parental controls are an allowlist enforced on the server | Accepted |
| [0033](0033-ask-answers-unnamed-questions-from-channels.md) | Ask sends a question that names no channel to the channels that cover it | Accepted |
| [0034](0034-ask-skips-sponsor-reads.md) | Ask leaves sponsor reads out of answers using SponsorBlock | Accepted |
| [0035](0035-ask-indexes-subscriptions-up-to-a-limit.md) | Ask indexes every subscription, up to a limit; only Ask is called indexed (the catalog is listed, the library embedded) | Accepted |
| [0036](0036-chat-replay-read-around-the-position.md) | Chat replay is read from YouTube around the playback position and never saved | Accepted |
| [0037](0037-live-chat-follows-the-viewer.md) | Live chat is polled once per broadcast into a buffer and follows the viewer's position | Accepted |
| [0038](0038-live-1440p-and-2160p-need-deno.md) | Live 1440p and 2160p come from a separate extraction that runs Deno | Accepted |
| [0039](0039-deno-only-as-a-fallback.md) | Deno runs only as a fallback for videos the JS-less clients cannot open, not for all of yt-dlp | Accepted |
| [0040](0040-streams-choose-a-codec-by-hardware-decoding.md) | A stream plays AV1, then VP9, then H.264 by what the device decodes in hardware | Accepted |
| [0041](0041-related-lists-keep-other-interests.md) | A related list keeps one place in four for the viewer's other interests | Superseded by [0043](0043-related-lists-adapt-to-the-topic.md) |
| [0042](0042-desktop-apps.md) | Desktop apps: an Electron shell around the same server, with a real bundled Python | Accepted |
| [0043](0043-related-lists-adapt-to-the-topic.md) | A related list mixes in other interests by how crowded the topic is, as far as the viewer's algorithm says | Superseded by [0060](0060-related-lists-are-not-one-channel-deep.md) |
| [0044](0044-personal-categories.md) | Recommended's categories are each user's own interests, listed from everything Horde knows and topped up in the background | Accepted |
| [0045](0045-agpl-license.md) | Horde is licensed under the AGPL-3.0, from the next release | Accepted |
| [0046](0046-live-streams-start-before-the-1440p-lookup.md) | A live stream starts from the HLS ladder and on H.264; 1440p and 2160p are added when found | Accepted |
| [0047](0047-server-log-in-the-app.md) | The server log is kept in a file and read in the app; reset codes stay on the console | Accepted |
| [0048](0048-a-playback-that-began-live.md) | A recording that plays on from a live watch is saved, but marked and left out of Continue watching | Accepted |
| [0049](0049-monitoring-token.md) | Dashboards read stats with one read-only monitoring token, not an account's API key | Accepted |
| [0050](0050-streams-start-from-a-light-lookup.md) | A stream starts from a lookup without manifests, in its own lane, with small probes that do not wait for stragglers | Accepted |
| [0051](0051-ai-quality-is-measured-on-a-golden-set.md) | Search and summary quality are measured on a golden set, replayed from recorded model answers and gated on an exact baseline | Accepted |
| [0052](0052-every-ai-feature-is-evaluated.md) | Every AI feature has an eval under the model setting it tests; Ask answers are scored by exact checks and by a judge model that is itself checked against marked answers | Accepted; the two graders are superseded by [0056](0056-the-judge-alone-scores-the-assistants-answers.md) |
| [0053](0053-ask-and-categories-use-the-evals-best-model.md) | On OpenRouter an empty Assistant model is `z-ai/glm-5.3-flash` while the background model is a preset, and the library's categories are invented by the Assistant model | Accepted |
| [0054](0054-model-tests-on-the-users-library.md) | Model tests score models on the user's own library against keys a strong model writes once and the captions confirm, with the eval engine as a child process shipped in the image | Accepted |
| [0055](0055-compare-models-recommends-the-cheapest-near-the-best.md) | Compare models opens in a Basic view that recommends, per setting, the cheapest model within 5 points of the best score; Start writes the test set first when there is none | Accepted |
| [0056](0056-the-judge-alone-scores-the-assistants-answers.md) | The judge model alone scores the Assistant's answers (Ask, questions about Horde and the asker's own things): 1 point for good, ½ for partly, 0 for wrong; wording checks stay as diagnostics, and a button that does not work costs every point | Accepted |
| [0057](0057-backups-are-snapshots-restored-at-startup.md) | Backups are database snapshots in a zip; a restore is checked and staged, then swapped in at the next start | Accepted |
| [0058](0058-live-chat-is-paced-in-the-browser.md) | Live chat is read ahead and shown one message at a time, as the picture reaches it | Accepted |
| [0059](0059-interests-are-groups-that-share-a-subject.md) | An interest is a group of watches that share a subject (the rest are in none), a category once a chat model has named it, and closeness is measured without what all videos share | Accepted |
| [0060](0060-related-lists-are-not-one-channel-deep.md) | A related list has three parts: the video's channel, by how much the viewer watches it, the same topic on other channels, and the viewer's other interests | Accepted |
| [0061](0061-a-category-is-about-what-it-is-called.md) | A category lists videos about its name and searches, from any channel, not whatever is like the watches it was made from | Accepted |
| [0062](0062-streams-start-from-what-youtube-already-said.md) | A stream's manifest is built from the byte ranges YouTube lists, a first segment is not thrown away for a change of quality, and its first bytes are asked for before the player asks | Accepted |
| [0063](0063-library-video-is-answered-in-full.md) | A library video's range is always answered in full; slow starts behind an HTTP/2 proxy are solved by HTTP/1.1, not by shorter or slower answers | Accepted |
| [0064](0064-live-checks-only-while-somebody-looks.md) | YouTube is asked who is live only while somebody looks or wants to be told, and mostly about channels that stream | Accepted |
| [0065](0065-back-closes-what-is-open.md) | Back closes the topmost open dialog, sheet or panel, through history entries of their own that the router does not see | Accepted |
| [0066](0066-base-path.md) | `HORDE_BASE_PATH` serves Horde under a path of a shared address; the server takes it off requests, the frontend puts it on what the browser asks for | Accepted |
| [0067](0067-remember-youtubes-addresses.md) | YouTube's addresses are looked up once in five minutes, and a mere subscription reads only a channel's newest videos | Accepted |

## Writing a new record

Copy the shape of an existing one: a number one higher than the last, a short title, `Status`, then Context, Decision, Consequences. Link the code or the page that carries the detail instead of repeating it, and add the record to the table above and to the nav in `mkdocs.yml`.
