# AI

Controls under **Settings → AI** (`?tab=ai`). Deep-link panes with `?pane=providers`, `?pane=features`, `?pane=jobs`, or `?pane=tests`.

All AI preferences live in the top-level **`ai`** object in `app_settings.json` (see [All settings](all-settings.md#ai_defaults)). They are **not** part of the client `ui` blob.

!!! tip "Setup guide"
    For install, models, and networking, see [AI setup](../ops/ai-setup.md) and [Local vs cloud AI](../design/local-vs-cloud-ai.md).

## Providers (`?pane=providers`)

One connection to any OpenAI-compatible endpoint serves chat, and embeddings unless they get their own. See [AI setup](../ops/ai-setup.md#which-url-do-i-type-docker-networking) for which URL to type.

### General

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Workload | `workload_profile` | `"normal"` | `light` \| `normal` \| `heavy` — how hard Horde works (sample sizes, batches); on Ollama it also picks GPU-sized models |

### Provider

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Enable AI | `enabled` | `true` | Master switch; AI also needs a URL |
| API key or server URL | `base_url` | `""` | One field. A key from OpenRouter, OpenAI, Gemini or Groq fills in its provider's URL; anything else is an OpenAI-compatible base URL (a bare `host:port` gets `http://` and `/v1`; no port means Ollama's 11434). Connecting shows the provider found (by host, or Ollama by probe) |
| API key | `api_key` | `""` | Shown for a URL (for servers that need one). Stored server-side; read back masked (`api_key_set`). Dropped when the URL changes without a new key, so it never goes to another host |
| Connect / Test | — | — | Lists the server's models and saves the URL and key |
| Find a server on this machine | — | — | Probes the bundled Ollama and ports 11434 / 1234 / 8080 on the Docker host |

### Models

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Assistant model (Ask) | `help_model` | `""` | The model Ask answers with (channels, a video, Horde), and the one that invents the library's AI categories (one request per refresh, which must keep to its format: the cheap per-video models are worst at that). Pick any model from the list; summaries and tags stay on the background model, so a stronger one here costs more only when someone asks. Empty = the background model, except on OpenRouter while the background model is a preset (Budget, Best, or the former Budget `google/gemini-2.5-flash-lite`): then Ask uses `z-ai/glm-5.3-flash`, the cheap model that answered best from dozens of passages with a correct reference for each ([AI evals](../development/ai-evals.md)). A background model you picked yourself is used for Ask too |
| Background model | `chat_model` | `""` | The jobs that run for every video: summaries, chapters, tags, duplicates (named **Chat model** before; the key is unchanged). A list when the server lists its models (OpenRouter rows show USD per 1M tokens and Budget / Best presets), otherwise typed. **Budget** (`deepseek/deepseek-v4.1-flash`) is what a new OpenRouter setup starts with; **Best** is `openai/gpt-5.6-luna`, which places chapters a little more accurately for about a third more. An install set up earlier keeps the model it has saved (`google/gemini-2.5-flash-lite` was Budget then) until someone picks another. These jobs run with the model's thinking off on OpenRouter (minimal for a model that cannot switch it off), so a reasoning model such as `deepseek/deepseek-v4.1-flash` works here and costs no more than its answer |
| Embedding model | `embed_model` | `""` | Semantic search, related videos, category shelves. Empty = those stay off. Changing it offers to re-embed the library |
| Use a different server for embeddings | `embed_base_url`, `embed_api_key` | `""` | Empty = embeddings use the chat connection. For providers without `/v1/embeddings` (Groq, DeepSeek, Anthropic) |
| Show costs in Watch | `show_costs` | `false` | Only shown when the provider reports cost (OpenRouter) |

### Choosing models

What Horde's [AI evals](../development/ai-evals.md#results-6-december-2026) measured on OpenRouter in December 2026, on a made-up library with known answers. Costs are what OpenRouter charged that day.

| Setting | Model | How it did | Cost |
|---|---|---|---|
| Embedding model | `openai/text-embedding-3-small` (recommended) | Search finds the right video in the top 3 for 96% of searches (keywords alone: 37%), and returns nothing when nothing matches | $0.02 per 1M tokens |
| Background model | `deepseek/deepseek-v4.1-flash` (**Budget**) | 98% to 100% of summary facts, 97% of tag subjects, every change of subject in chapters, every duplicate | $0.18 per 1,000 summaries |
| Background model | `openai/gpt-5.6-luna` (**Best**) | 98% to 100% on every job, and reuses the library's tag spellings every time | $0.47 per 1,000 summaries |
| Assistant model | `z-ai/glm-5.3-flash` (the default on OpenRouter) | Ask: 94% as graded by a stronger model (a point for a good answer, half for a partly good one), wrong on 1%. Questions about Horde: all twelve, and seven of eight about your own things. Categories: 84% of the library filed | $0.45 per 1,000 questions |
| Assistant model | `tencent/hy4-flash` | Ask as good (95%, wrong on 1%) for about a third of the price, but categories swing from 38% to 91% of the library filed, and asked for something Horde cannot do it hedges | $0.17 per 1,000 questions |
| Assistant model | `anthropic/claude-haiku-5.5` | Ask 94%, always says so when the videos do not cover a question, and answers every question about Horde and your own things | $0.63 per 1,000 questions |

Dearer models were not better: `gpt-6.1-terra` and `gemini-3.8-flash` cost six to twelve times as much, scored lower at Ask and no better on the background jobs. The full tables, with 26 chat models, 16 embedding models and the failures they found, are in [AI evals → Results](../development/ai-evals.md#results-6-december-2026).

### Ollama

Shown when the chat or embeddings URL is an Ollama server.

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Download recommended models | — | — | Applies the workload: picks models for the GPU and downloads them |
| Download missing models | `auto_pull_models` | `true` | Download configured models Ollama does not have |
| Ollama VRAM (GB) | `vram_gb` | `null` | Optional; clamp ~0.5–256. Blank = autodetect on the Ollama host |

### Costs

Shown when the provider reports a cost per call (OpenRouter).

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Weekly budget (USD) | `weekly_budget_usd` | `null` | Warns over rolling 7 days; `null` = off (~$0.01–$100000) |
| Stop AI calls when exceeded | `budget_hard_limit` | `false` | Blocks further calls and pauses the AI queue when spend ≥ budget |

Backend-only: `connection_version` (settings shape, for the one-time upgrade) and `autodetect_ollama` (an upgraded install still looking for its Ollama; cleared when you set a URL).

## Features (`?pane=features`)

| Setting | Key | Default | Range / values |
|---------|-----|---------|----------------|
| Use subtitles for search and categories | `use_subtitles` | `true` | Include captions in embeds: search matches single passages; related videos and categories weigh them below the metadata |
| AI video summaries | `ai_summaries` | `true` | After download when captions exist; regenerate on Watch |
| AI video chapters | `ai_chapters` | `true` | Enable caption-based chapter markers |
| Generate chapters | `ai_chapters_mode` | `"on_download"` | `on_download` queues after download; `on_watch` is a Watch-page button |
| AI video chat | `ai_chat` | `true` | Lets [Ask](../guides/ask.md#asking-about-a-video) answer questions about a video (Ask on its watch page); off, they go to Horde |
| Summary length | `summary_length` | `"short"` | `short` (about 75 to 120 words) \| `medium` (200 to 280) \| `long` (300 to 400) |
| Category match strictness | `category_min_score` | `0.55` | 0.2–0.9; a video must also fit the category nearly as well as its best one |
| Add tags with AI | `enrich_tags` | `true` | Suggest tags after download (skipped if you edit tags manually) |
| Re-check tags after (days) | `tag_rescan_days` | `90` | 7–365 |
| Check for duplicates with AI | `ai_duplicates` | `true` | LLM assist when reviewing import duplicates |

Summary length guide: short ≈75–120 words, medium ≈200–280, long ≈300–400. Medium/long pull more caption context.

## Jobs (`?pane=jobs`)

### Queue

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| Paused | `paused` | `false` | Pause/resume from the Jobs pane or System background activity |

Live queue status appears here and on System:

- Embedded count and **runnable / deferred / waiting / failed** breakdown
- **Blocked** state + reason when jobs cannot run (provider down, paused, budget hard limit)
- Current job (with attempt number when retrying)
- **Failed jobs** list with Retry, Retry all, Clear failed
- **Provider** kind and background model, and, when the provider reports cost, **Spend** (24h / 7-day totals from the local usage ledger, weekly budget if set, 24h call count)

### Automatic schedule

| Setting | Key | Default | Notes |
|---------|-----|---------|--------|
| When to process new videos | `schedule` | `"on_download"` | When Horde queues AI work on its own |
| Timer hours | `timer_hours` | `6` | Used when schedule is `timer` |
| Schedule time | `schedule_time` | `"03:00"` | Local `HH:MM` when schedule is `set_time` |

| Schedule value | Behavior |
|----------------|----------|
| `on_download` | Embed and enrich tags when a download finishes; also queues missing embeddings when the GPU job queue is idle |
| `on_request` | No automatic work — use Run now / process actions |
| `timer` | Periodically embed videos that have no embeddings |
| `set_time` | Run once per day at `schedule_time` |

Without a provider nothing is queued, and nothing is lost: once an embedding model is set, videos and channel lists that have no embeddings yet are found within a minute (with `timer` and `set_time`, library videos at the next run; with `on_request`, when you run it).

Backend-only bookkeeping: `last_daily_run` (`YYYY-MM-DD` when `set_time` last ran) — not shown as an editable control.

### Catch-up & process actions

| Action | Label | What it queues |
|--------|--------|----------------|
| `all_recent` | Process recent | Missing embeddings + AI tags for videos watched/added in the last 30 days, then refresh categories |
| `all_full` | Process full library | Same across the whole library, then categories |
| `embeds` | Embed missing videos | Embeddings for missing/stale/wrong-model videos |
| `reindex_embeds` | Re-embed everything | Queue every video for embedding again; use after changing the embedding model |
| `missing_tags` | Enrich missing tags | Background model tags only where AI tags are absent |
| `full_tags` | Re-tag entire library | Re-run enrichment for every unlocked video |
| `categories` | Refresh categories | Invent browse categories, rematch shelves using embeddings |

`pending_category_refresh` is a backend flag set when a category refresh should run after embedding — not a Settings toggle.

Duplicate LLM scoring is **on-demand** during Import when `ai_duplicates` is enabled — there is no batch Settings job for duplicates.

## Compare models (`?pane=tests`)

Admin only. Compares models on your own library, with your provider, before you switch to one. It runs the same scoring as Horde's [AI evals](../development/ai-evals.md), on a sample of your videos instead of the made-up set. Nothing it does touches the library, its AI data or your settings, unless you press **Use**.

### Basic and Advanced

The pane opens in **Basic**; the **Advanced** switch at the top shows every choice, and the browser remembers which you left it on.

**Basic** lists the three settings (Embedding, Background, Assistant), each with its models as chips: the model you use now and Horde's recommended one, marked **In use** and **Recommended**. Remove a chip with **×**, or add one (up to four) with **+ Add**, which lists Horde's recommended models first. **Start** tests every setting that has a model, with the estimated cost beside it. With no test set yet, Start writes one first, from 30 videos with the default writer, and says so (the captions of those videos go to your provider); the estimate includes it. If the write fails, the tests fail with its reason; **Cancel** stops the newest job first. The judge is the default one; Advanced changes the writer, the sample and the judge. While the tests run, their progress shows in place of Start, with **Cancel**.

Each setting then gets a card from its latest finished test:

- **Which model to use**, and why: "Best score.", or "About as good as X (81% vs 84%), for $0.04 instead of $0.12." A failed test shows its error instead.
- **Each model's score and cost**, best first, with **Use** beside each (for an embedding model, it offers to re-embed the library as Providers does). **Full report →** opens the report.

A model's score is the mean of its job scores (each job's headline score below, 0 to 100%). A job a model failed counts as 0; a job some model has no score for (Ask and categories without an embedding model) is left out, so every model is scored on the same jobs. The card recommends the **cheapest model within 5 points of the best score**: a small loss on a sample of 30 videos is within its noise, and the price is not. Costs within 10% of the cheapest count as the same, since models priced alike cost a little more or less from run to run, and then the better score wins. When a model's cost is unknown, the best score wins; a tie goes to the model in use.

**Advanced** is the test set, a run per setting with its own models and judge, and the list of every run, described below. Its model fields carry the same **In use** and **Recommended** marks.

### The test set

A strong model reads the captions of a sample of your library once and writes down what each feature should find in each video:

- the facts a summary should state, and the subjects its tags should cover;
- where a new part begins, quoted from the captions, for videos of 8 minutes or more;
- two searches that should find the video: one that describes it without its title's words, and one that only its captions answer;
- two questions it answers, each with a reference answer. Ask is asked each one from the video's page and over its channel.

Every key is then checked against the captions, with no model call: a fact must be worded in the part of the captions its feature reads (a summary's facts in the first 10,000 characters, a tag's subject in the title, the description or the first 1,500 characters), a quoted opening must appear there exactly once, and the searches must not just repeat the title. Whatever fails a check is **dropped** with the reason, so a model is never marked wrong against a wrong key. **View** shows each video's keys and what was dropped.

| Choice | Default | Notes |
|---|---|---|
| Test writer | `openai/gpt-6.1-terra` on OpenRouter; the Assistant model elsewhere | Any chat model; a strong one writes better keys |
| Videos to sample | 30 | 10 to 100 videos with a caption track of at least 300 words, one channel at a time (newest first), so one big channel does not fill it |

Writing sends the captions of the sampled videos (up to 24,000 characters each) to your provider, which the form says before you start, with the estimated cost: about $0.20 to $0.60 on OpenRouter for 30 videos. In Advanced, **Regenerate** writes a new set from a new sample and swaps it in when done; reports made on the old set keep their own copy of its keys.

### Running a test

In Advanced, there is a run for each setting, with up to four models each, prefilled with the model you use now and the recommended one:

| Run | Tests | On |
|---|---|---|
| Embedding | Search: where the right video ranks (first, top 3, top 10) | Your test set |
| Background | Summaries, tags and chapters | Your test set |
| Background | The duplicate check and Recommended's searches | Horde's built-in test set, which needs no library |
| Assistant | Ask, graded by the judge | Your test set |
| Assistant | Questions about Horde, graded by the judge, and the library's categories | Horde's built-in test set |

Chat and Assistant models are tested on your chat connection, embedding models on your embedding connection. The **Judge** grades each of the Assistant's answers by what it says, not by its wording: an Ask answer against the test set's reference, an answer about Horde against Horde's own key. A good answer earns a point, a partly good one half, a wrong one none, and the score is the average; an answer about Horde that offers a button that does not work earns none. The judge defaults to `openai/gpt-6-luna` on OpenRouter (the judge the evals calibrated) and to the test writer elsewhere. The pane warns when the judge is also one of the models tested, since it would grade its own answers; the judge is named on the report's Ask and Horde sections. Ask and categories need an embedding model: without one, an Assistant test runs only the questions about Horde (still graded by the judge), and its estimate counts only those. **Run all** queues one run per setting that has models. Runs go one at a time, in the background; the list shows their progress, and a queued or running one can be cancelled.

The **estimated cost** updates as you pick models, the judge, the writer or the sample size: a total, a line per setting and per model (under **Details**). When a start writes the test set first, each run is estimated on the sample as if every key the writer is asked for passed its checks, the most that set can hold. It is a range, because a model that reasons writes more than it shows, and comes from your provider's published prices. On OpenRouter, a model is priced as its routing charges: OpenRouter lists a model's cheapest provider, but spreads requests over all of them, the cheaper ones more often, so a model with many providers usually costs 1.5 to 3 times its listed price. A provider that publishes none shows "no price" instead of a guess. On OpenRouter, a model name its catalog does not list is marked as such, and the run is refused until you correct it. What a run actually cost is in its report and counts toward the spend under [Costs](#costs); a provider that reports no cost (anything but OpenRouter) shows "cost not reported" rather than $0. With **Stop AI calls when exceeded** on, writing a test set or starting a run is refused once the budget is spent, and a queued job that reaches its turn after that fails with the budget's message. A job already running is stopped at the request that reaches the limit, and fails with the same message.

### Reading a report

**Open** on a finished run (or **Full report →** in Basic) shows its report:

- **The model to use**, as Basic's card says it, with each model's overall score and cost.
- **A score per model for each job**, with cost per 1,000 items and seconds per item; the best score is highlighted. Jobs on the built-in test set are marked "built-in". Then each model's cost (its own requests: the judge and the embedding model count only in the run's total; – when the provider reports no cost), its time, and **Use**, which saves that model for the setting (for an embedding model, it offers to re-embed the library as Providers does).
- **One list per job**, one row per item (a video, a search, a question). A row opens to every model's output side by side, stacked on a phone: what was expected, what it found or missed, cost and seconds; the row shows the verdict. For an answer the judge graded, it shows the points (100%, 50% or 0%) and, for an answer about Horde that lost some, the judge's reason. Long output is clipped behind **Show all**. Model output is shown as plain text.

Reports are kept until you delete the run. A failed run shows its error; the runs list keeps it so you can see what went wrong.

## See also

- [Settings overview](index.md) — `?tab` / `?pane` deep links
- [System](system.md) — AI provider status, AI queue in background activity
- [AI features (guide)](../guides/ai-features.md)
- [Workload profiles](../design/workload-profiles.md)
- [All settings](all-settings.md#ai_defaults)
