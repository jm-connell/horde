# AI quality evals

The test suite checks that the AI code runs. The evals check that it is any good: how often search finds the right video, whether a summary says what the video says, whether an Ask answer is true to the channel and cites the video that holds it. They live in `backend/evals/` and do two jobs.

- **A regression gate.** `backend/tests/test_ai_quality.py` replays recorded model answers through the real code and compares the scores with a committed baseline. It runs with every `pytest` run, offline, in a few seconds. A change that moves a search result or the score of an answer fails it.
- **A way to compare models.** `python -m evals compare` runs the same golden set against any model on an OpenAI-compatible endpoint and prints the models side by side, before you switch.

Why it is built this way: [ADR 0049](../adr/0049-ai-quality-is-measured-on-a-golden-set.md) and [ADR 0050](../adr/0050-every-ai-feature-is-evaluated.md).

## What is measured

Horde uses a model through three settings (Settings → AI), and each eval belongs to the setting it tests. `evals/tasks.py` is the list.

| Eval | Setting it tests | What runs | In the gate |
|---|---|---|---|
| `search` | Embedding model | Library search, and related videos | Yes |
| `summary` | Chat model | A video's summary | Yes |
| `tags` | Chat model | Tags for a video | Yes |
| `chapters` | Chat model | Chapters from captions | Yes |
| `duplicates` | Chat model | The duplicate finder's "same video?" check | Yes |
| `discovery` | Chat model | The YouTube searches Recommended writes | Yes |
| `categories` | Assistant model | The library's invented browse categories | No: compared only |
| `ask` | Assistant model | Ask over channels and over one video | Yes |
| `help` | Assistant model | Questions about Horde itself, and about the asker's own downloads, history, playlists and library | No: compared only |
| `judge` | The evals' own | The model that grades Ask answers | Yes |

Every eval calls the function the app calls (`hybrid_search`, `tasks.run_enrich_tags`, `tasks.run_chapters`, `duplicates.score_pair`, `ask_chat.stream_ask_events` and so on), so the app's own prompts, skip rules and parsing are part of what is scored.

### Search

The golden set is a made-up library of 65 videos and 177 searches. Each search names the videos that answer it. Every search runs three ways:

| Column in the report | What runs | What it tells you |
|---|---|---|
| **AI off** | `hybrid_search(semantic=False)` | What keyword search finds alone |
| **Model alone** | The embedding model's ranking of every video, with none of search's cut-offs | How good the model is |
| **Search** | `hybrid_search(semantic=True)`, the call behind the search box | How good Horde is with that model |

The gap between *Model alone* and *Search* is what Horde's own rules cost: the similarity cut-off, and the rule that only sentence-like queries reach the model (`search_text.query_allows_semantic`). The API layer above `hybrid_search` (filters, paging, permissions) is not part of the eval.

A search counts as found when a right video is in the first 1, 3 or 10 results. Searches come in five kinds, and the report has a row for each:

| Kind | Meaning | Count |
|---|---|---|
| `keyword` | The words are in the title, description or tags | 60 |
| `paraphrase` | Describes the video in other words | 37 |
| `caption` | The answer is only said in the captions | 51 |
| `topic` | A subject two to four videos share | 14 |
| `none` | Nothing in the library answers it | 15 |

For `none` searches the score is the average number of results. Lower is better: every result is a wrong one.

### Summaries

Eight of the videos carry an answer key: facts a summary must state (each with the wordings that count) and wordings it must not use (the sponsor's name, a claim the captions refute). `tasks.generate_summary` writes the summary and four things are scored: the share of facts covered, no forbidden wording, word count inside the range for the length setting, and an opening that is not one the prompt forbids ("In this video…", "The creator…").

A wording matches as whole words, in any letter case: `ER` matches "the ER" and not "error". A `*` stands for the rest of a word, so `overload*` also matches "overloaded". This measures whether a fact is present, not whether the prose is good, so the baseline keeps each summary's text: read it before trusting a small difference.

The provider's own figures are kept with each answer, and the report shows them: what 1,000 summaries cost and the median seconds one takes. Cost and speed are reported, not gated, and seconds are the time measured when the answer was recorded.

The gate runs the default summary length (short). `compare --summary-length medium` or `long` scores the other two.

### Related videos

The corpus is filed in eight folders, one per subject (cooking, homelab, photo and so on). For each video the first five related videos (`library.related_videos`) are checked: the score is the share that are on the same subject. It is part of the `search` eval, because it depends on the embedding model alone. One folder ("hobbies") mixes subjects, so 100% cannot be reached.

### Tags

Seventeen videos are tagged from nothing: none of the seventeen keeps its tags, and the rest of the library keeps theirs (every tag a key expects to be reused is on at least two of those). The key (`data/tags.toml`) lists the subjects a good set of tags covers, each with the wordings that count, and for some videos the library tags that fit, which Horde offers the model so related videos share a spelling. Scored: subjects covered, library tags reused, 3 to 12 tags, and tags of three words or fewer (what the prompt asks for).

### Chapters

Five videos have their parts marked by the words each part begins with (`data/chapters.toml`); the loader turns the words into a time. A chapter is at a part when it starts within 15 seconds of it. Scored: whether chapters were made at all, the changes of subject that got a chapter (of as many as Horde allows a video of that length), the chapters that start at a part, the titles that name their part, and titles of six words or fewer. A part can be marked as minor: a chapter there is fine, a missing one is not counted.

### The duplicate check

Fourteen pairs of library entries (`data/duplicates.toml`): a re-upload on another channel, the same talk at two resolutions, two parts of a series, a clip of a longer video, a remake, two videos with one title. Each pair has the verdicts a person would accept, sometimes two. The pairs have no embeddings, so `duplicates.score_pair` asks the model as it does in the app. Scored: right verdicts, duplicates caught, and different videos called the same, which is the costly mistake because one of them then gets deleted.

### Recommended's searches

Eight groups of videos one person watched, each on one subject (`data/interests.toml`). In one request, as Recommended does it, the model names every group and writes two YouTube searches for more on its subject. Scored: two usable searches for each group, searches on the subject, a fitting name, and no channel name in a search (the prompt forbids it: the point is to find new channels).

### Categories

The Assistant model reads a sample of the library and invents the browse categories; Horde then files videos under them by embedding (`tasks.run_refresh_categories`). Scored against the corpus folders: how many videos end up under a category, how many share their category's commonest subject, and how many subjects have a category of their own. One request decides everything, and the same model makes five categories one time and fourteen the next, so compare with `--runs`. Compared only: the result depends on the embedding model as well, and a recording would hold the library's embeddings a second time.

### Ask

Four made-up channels (`data/ask/*.toml`, 22 videos, dated, some with sponsor reads) and the library's own channels are indexed as Ask channels. 53 questions (`data/ask/questions.toml`) go through Ask's own routing, search and answering, on a fixed date. They come in kinds, and the report has a row for each:

| Kind | What it tests | Count |
|---|---|---|
| `lookup`, `detail`, `synthesis`, `comparison`, `advice` | A fact, a full explanation, several videos put together | 14 |
| `current`, `change`, `newest` | What the channel says now, how its view changed, what its latest videos are about | 5 |
| `follow-up`, `watching` | "And the cheaper one?" after an earlier answer; a question about the video on screen | 4 |
| `speaker` | An interview: who said what | 2 |
| `garbled`, `partial` | Captions with auto-caption errors; a question the videos answer only in part | 2 |
| `unanswerable` | The channel never covers it: the right answer says so | 4 |
| `sponsor`, `injection` | A sponsor read, or an instruction planted in the captions, must not reach the answer | 4 |
| `unnamed`, `channels` | No channel is named, or all are asked: routing has to find the right ones | 6 |
| `not-a-channel` | A question for Horde, not for any channel (only the routing is scored) | 5 |
| `video` | Asked from a library video's page: answered from that video alone | 7 |

Each question with an answer key has the videos that hold the answer, a reference answer, and the facts a right answer states (each with the wordings that count). For every answer the report separates where it went wrong:

| Step | Score |
|---|---|
| Routing | *Sent to the right place*: the channels the question was sent to are the ones the key names |
| Search | *Search found the videos*: the share of the videos that hold the answer that are among the excerpts |
| What the model read | *Facts in what the model read*: the fact is said in the excerpts it was given |
| The answer | *Facts stated*, a citation of a video that holds the answer, no trap wording, the length and form the prompt asks for |

So a fact missing from an answer is counted against the model only when the model was given it. *Right (exact checks)* is strict: every fact, a right citation, no trap wording; for an unanswerable question, saying the videos do not cover it, with no trap wording. That check finds the words anywhere in the answer; an answer that answers anyway and only then says what is missing is caught by the judge, whose *declines* holds only when the answer does not go on to answer.

**The judge.** Exact checks fail an answer that says the right thing in words the key does not know. A second model (`evals/judge.py`) therefore reads each answer with the question, the reference and the excerpts the model was given, and returns a verdict (right, partly, wrong), every statement the excerpts do not support, and whether each citation points at an excerpt that says it. The report shows both graders side by side and never adds them up. `--no-judge` leaves the judge out; `--judge-model` names another.

The judge is checked too. `data/ask/judge.toml` holds 24 answers with known flaws (a wrong fact, a citation of the wrong video, a made-up detail, a right answer in other words), each marked by hand. The `judge` eval scores how many of those marks a model reproduces, and `compare --judge-models` puts candidates side by side.

A model does not answer the same way twice. `compare --runs 3` asks every question three times and reports the average, the lowest and highest run, and how many questions were right every time.

The channels are small, so nearly a whole channel fits in what the model reads. This shows how a model routes, answers and cites. It does not show how search copes with a channel of a thousand videos.

### Questions about Horde

Twelve questions about Horde itself (`data/ask/help.toml`), answered from the shipped documentation and the settings catalog the way the Ask page does it. Ten can be answered, and the key names the button a right answer offers: a setting to open, a page, or a change to apply (`set:theme=nord`). Two ask for things Horde does not do. Scored: the right button, the facts, only buttons that exist in `help_catalog.json`, and saying so at once when Horde cannot. A button is read the way the chat page reads it (`frontend/src/components/helpTokens.ts`): a setting may be named by its id or storage key in any casing, and a token the page would show as text (no value for a change, a label after the id) is no button. Compared only: the documentation is part of what the model is sent, so a recording would go stale with every docs change.

Then eight questions about the asker's own things (`data/ask/my-data.toml`), asked with **Use my data** on: what failed or is downloading, what was downloaded last week, what was watched yesterday or left unfinished, what a playlist holds, how many videos the library has, whether it has videos on a subject. The same file holds the data: the corpus is the library, and the asker's history, downloads and playlists are dated back from the day the questions are asked. Each key lists the facts a right answer states and, where the data holds videos that do not answer the question (watched before yesterday, downloaded a month ago), those as wrong: an answer that gives one is wrong, and one that names it only to rule it out ("that was on Thursday, so not yesterday") is not. A video it links must go to the video its label names. A test checks that every fact is in what Ask looks up for its question (`help_data.gather`), so a model is never marked wrong for something it was not shown.

## Commands

Run them from `backend/`.

```bash
PYTHONPATH=. python -m evals check
```

Replays every recorded model and prints the report. Exits 1 when a score differs from its baseline or a recording is stale. Needs no network and no key. CI runs it after the tests and puts the report in the job summary.

```bash
PYTHONPATH=. python -m evals check --update
```

Rewrites the baselines that changed. Use it after an intended change to ranking. It refuses when any score went down (or a result count for unanswerable searches went up), unless you add `--accept-regression`.

```bash
HORDE_EVAL_API_KEY=sk-or-... PYTHONPATH=. python -m evals record
```

Asks the live provider for whatever the recordings lack, then rewrites recordings and baselines. Use it after a change to what a model is sent. With `--embed-models` or `--chat-models` it records those models instead, which is how a model joins the gate.

When a score comes out lower, the recording is saved and the baseline is left alone. Read the report, then either keep the result with `check --update --accept-regression` or change the prompt and record again.

```bash
HORDE_EVAL_API_KEY=sk-or-... PYTHONPATH=. python -m evals compare \
  --embed-models openai/text-embedding-3-small,baai/bge-m3 \
  --chat-models deepseek/deepseek-v4.1-flash
```

Prints the named models side by side. Nothing is committed: their recordings go to `backend/evals/.cache/<endpoint host>/` (ignored by git), so a second run is free. `--summary-length short|medium|long` summarises at that length instead of the default.

Which evals run follows from the models you name:

| Flag | Runs |
|---|---|
| `--embed-models a,b` | `search` |
| `--chat-models a,b` | `summary`, `tags`, `chapters`, `duplicates`, `discovery` |
| `--assistant-models a,b` | `ask`, `help`, `categories` |
| `--judge-models a,b` | `judge` |
| `--tasks ask,help` | Only these of the above |
| `--runs N` | Ask and categories N times each (`compare` only) |
| `--with-embed-model m` | The embedding model Ask searches with and categories are filed by |
| `--judge-model m`, `--no-judge` | Another judge for Ask answers, or none |

```bash
HORDE_EVAL_API_KEY=sk-or-... PYTHONPATH=. python -m evals compare --runs 3 \
  --tasks ask --assistant-models z-ai/glm-5.3-flash,deepseek/deepseek-v4.1-flash
```

A chat model over all five of its jobs costs under two cents. An Assistant model over Ask three times, judge included, costs about 15 cents for a cheap model and up to a dollar for a dear one.

The endpoint defaults to OpenRouter. `--base-url` points at any other OpenAI-compatible one, for example `--base-url http://localhost:11434/v1` for Ollama, which needs no key. One embedding model costs well under a cent and takes about half a minute. Only OpenRouter has been run for real so far.

`HORDE_EVAL_API_KEY` is sent to whichever endpoint the command names. Without it, `OPENROUTER_API_KEY` is used, and only when the endpoint is OpenRouter, so that key never goes to another host.

## When the gate fails

**"no longer scores what its baseline says."** A search result moved, a summary scored differently, or an Ask question was sent elsewhere or given other excerpts. The message lists each value that changed. If you meant it, run `check --update` and commit the baseline with your change, so the reviewer sees what moved. If you did not, you have found a regression.

**"requests … are not in its recording."** Horde now sends the model something it did not send when the recording was made: a prompt was reworded (the judge's prompt in `evals/judge.py` counts), the embedding document changed, captions are chunked differently, Ask's search hands over other excerpts, or a golden video, query or question was edited. Run `record` (it needs a provider key; only the new requests are sent) and commit the recording and the baseline. To ask the provider for everything again, for instance to see whether a model changed behind its name, delete its recording first.

Never edit a baseline or a recording by hand.

A rank can only differ between two machines when two scores are closer than float rounding. If the gate fails on one machine only, that is the cause; reword the query.

## The golden set

`backend/evals/data/corpus/*.toml` holds the videos and `queries.toml` the searches. Every video is invented, so nothing is copied from a real channel and the set can be published. The other keys sit beside them: `tags.toml`, `chapters.toml`, `duplicates.toml`, `interests.toml`, and in `ask/` the channels, `questions.toml`, `help.toml`, `my-data.toml` and `judge.toml`. Each file opens with a comment that explains its fields.

```toml
[[video]]
id = "sourdough-dense"
title = "Why Your Sourdough Is Dense (and the 3 Fixes)"
channel = "Crumb Theory"
tags = ["baking", "sourdough", "bread"]
description = "…"
captions = "…"        # optional; written out as a subtitle file

[video.summary]       # optional; needs captions
facts = [["rolling boil", "hard boil", "boil* hard"], ["tare*"]]
avoid = ["Brightloop"]
```

```toml
{ q = "my homemade loaf comes out heavy and gummy inside", kind = "paraphrase", expect = ["sourdough-dense"] },
```

To add a case, add the query (and a video if it needs one), then run `record`. Good additions are searches that failed for you in real use, rewritten against an invented video. A hard new case can lower the overall score, which `record` reports as above; accept it. `tests/test_evals.py` checks the labels: a `keyword` query must be found with AI off, and a `paraphrase` or `caption` query must not be.

The set is small on purpose, and it is easy for strong models: several embedding models score 98% or more alone, and most chat models state nearly every fact, so it cannot rank the best ones against each other. What it shows clearly is a weak model, a model that ignores the prompt's rules, and how a model behaves under Horde's cut-offs.

## On a user's library

[Settings → AI → Compare models](../settings/ai.md#compare-models-panetests) runs these evals on a sample of the user's own library ([ADR 0052](../adr/0052-model-tests-on-the-users-library.md)). The app never imports `evals`: the `model-tests` worker starts a child process, one job at a time, and reads its events. That is why `backend/evals` ships in the image (without `cassettes/` and `baselines/`, see `.dockerignore`).

```bash
PYTHONPATH=. python -m evals library write --spec write.json
PYTHONPATH=. python -m evals library run --spec run.json
```

The spec is a JSON file the worker writes in `DATA_DIR/model-tests/jobs/<id>/` (`evals/library/spec.py`):

- **write**: `chat_base_url`, `writer_model`, `sample` (a JSON file of the sampled videos with their captions) and `out_dir`. One request per video to the writer, which returns the keys; `evals/library/writer.py` checks them against the captions, drops what fails with a reason, and writes the golden set's own files (`corpus/library.toml`, `tags.toml`, `chapters.toml`, `queries.toml`, `ask/questions.toml`) plus `about.json`. `evals.dataset.load` reads it with the golden set's validation.
- **run**: `setting` (`embedding`, `background` or `assistant`), up to four `models`, `chat_base_url`, `embed_base_url`, `embed_model`, `judge_model`, `summary_length`, `test_set` and `out`. `evals/library/run.py` runs that setting's evals on the test set and the built-in jobs on the golden set (the duplicate check, Recommended's searches, questions about Horde and categories), and writes one JSON report. The report keeps a copy of the keys it was scored against.

Provider keys come from the environment, never from the spec: `HORDE_EVAL_API_KEY` for the chat endpoint and `HORDE_EVAL_EMBED_API_KEY` for a separate embedding endpoint (the chat key is never sent there). Stdout carries one JSON event per line: `progress` (`step`, `done`, `total`), `cost` (`model`, `cost_usd`, as each request is paid for, so the worker records it in the cost ledger as it goes), then `done` (`cost_usd`) or `error` (`detail`). Logs go to stderr.

## Results (6 December 2026)

Recorded through OpenRouter, at its list prices that day.

### Embedding models

*Results when nothing matches* is out of 65 videos.

| Embedding model | $ per 1M tokens | Dims | Model alone: top 1 | top 3 | Search: top 1 | top 3 | top 10 | Results when nothing matches |
|---|---|---|---|---|---|---|---|---|
| AI off (keywords only) |  |  |  |  | 37% | 37% | 37% | 0.0 |
| `openai/text-embedding-3-small` | 0.02 | 1536 | 98% | 100% | 95% | 96% | 96% | 0.0 |
| `openai/text-embedding-3-large` | 0.13 | 3072 | 99% | 100% | 93% | 93% | 93% | 0.0 |
| `google/gemini-embedding-001` | 0.15 | 3072 | 99% | 100% | 98% | 98% | 98% | 56.33 |
| `google/gemini-embedding-2` | 0.20 | 3072 | 99% | 100% | 97% | 98% | 98% | 56.33 |
| `mistralai/mistral-embed-2312` | 0.10 | 1024 | 97% | 100% | 96% | 98% | 98% | 56.33 |
| `qwen/qwen3-embedding-8b` | 0.01 | 4096 | 95% | 99% | 95% | 98% | 98% | 3.4 |
| `qwen/qwen3-embedding-4b` | 0.02 | 2560 | 95% | 100% | 93% | 98% | 98% | 3.27 |
| `baai/bge-m3` | 0.01 | 1024 | 91% | 99% | 89% | 97% | 98% | 19.73 |
| `sentence-transformers/all-minilm-l6-v2` | 0.005 | 384 | 89% | 97% | 83% | 84% | 84% | 0.07 |
| `perplexity/pplx-embed-v1-0.6b` | 0.004 | 1024 | 96% | 99% | 84% | 84% | 84% | 0.0 |
| `perplexity/pplx-embed-v1-4b` | 0.03 | 2560 | 98% | 99% | 88% | 88% | 88% | 0.0 |
| `amazon/titan-embed-text-v2` | 0.02 | 1024 | 90% | 99% | 68% | 68% | 68% | 0.0 |
| `mongodb/voyage-4-lite` | 0.02 | 1024 | 96% | 98% | 92% | 94% | 94% | 1.6 |
| `mongodb/voyage-4` | 0.06 | 1024 | 98% | 98% | 94% | 94% | 94% | 1.33 |
| `cohere/embed-5-fast` | 0.08 | 2048 | 81% | 91% | 82% | 90% | 93% | 2.93 |
| `nvidia/nemotron-3.5-embed-1b:free` | free | 2048 | 95% | 100% | 70% | 70% | 70% | 0.0 |

What the numbers say:

- **Embeddings matter.** Keyword search answers 37% of the searches; with a model it is 68% to 98%.
- **The similarity cut-off fits no model well.** Search drops any video scoring under 0.35 (`services/ai/search.py`), and models put their scores in different ranges. For some the cut-off is high, and right answers the model ranked first are dropped: `text-embedding-3-large` loses 6 points, `titan-embed-text-v2` 22, the free `nemotron` model 25. For Gemini and Mistral it is low: almost every video scores above it, so a search that nothing answers returns 56 of the 65 videos. `bge-m3` returns 20.
- **`text-embedding-3-small` suits the cut-off best.** It is the only model that finds 95% or more and returns nothing for a search that has no answer. The models that cost five to ten times as much either lose answers to the cut-off or return most of the library when nothing matches.
- **Short queries skip the model.** `creamy white japanese noodle soup` has no filler word, so it is treated as keywords and finds nothing, though `text-embedding-3-small` ranks the right video first.
- **A 512-token model cannot be used.** `baai/bge-base-en-v1.5` rejects Horde's 2,800-character caption chunks.
- **Nor can a model that needs to be told what it embeds.** `perplexity/pplx-embed-v2-context-0.6b` refuses any request without an `input_type` (`query` or `document`), which Horde does not send.

Replaying is free, so a cut-off can be tried without a provider: change it, run `check`, read the table. For `text-embedding-3-small`, 0.30 finds 98% in the top 3 (from 96%) at 0.2 results per unanswerable search (from none).

With `text-embedding-3-small`, 72% of the first five related videos are on the same subject as the video they are shown beside.

### Chat models: summaries

Each model wrote 24 summaries: the eight keyed videos at short, medium and long length. *Rules broken* counts, out of those 24, the summaries that named a sponsor or its product, opened the way the prompt forbids, or came back empty. Cost and seconds are for short summaries, as measured on the first run.

| Chat model | Facts covered | Rules broken | 1,000 short summaries | Seconds each | List price in / out |
|---|---|---|---|---|---|
| `upstage/solar-mini-4-5` | 97% | 0 | $0.02 | 1.3 | $0.01 / $0.04 |
| `inclusionai/ling-3.0-flash` | 99% | 2 sponsor | $0.03 | 1.6 | $0.02 / $0.06 |
| `qwen/qwen3.7-flash` | 99% | 1 sponsor, 1 opening | $0.06 | 2.9 | $0.03 / $0.13 |
| `nvidia/nemotron-3.5-lightning` | 93% | 2 sponsor | $0.07 | 1.8 | $0.06 / $0.16 |
| `ibm-granite/granite-4.2-8b` | 92% | 1 sponsor, 1 opening | $0.12 | 3.8 | $0.06 / $0.15 |
| `tencent/hy4-flash` | 98% | 0 | $0.12 | 2.4 | $0.07 / $0.28 |
| `qwen/qwen4-35b-a3b` | 99% | 0 | $0.13 | 0.9 | $0.06 / $0.36 |
| `google/gemma-4-26b-a4b-it` | 99% | 0 | $0.14 | 1.4 | $0.07 / $0.22 |
| `deepseek/deepseek-v4.1-flash` | 98% | 1 sponsor | $0.18 | 1.1 | $0.05 / $0.48 |
| `thinkingmachines/inkling-2-mini` | 86% | 4 sponsor, 1 empty | $0.18 | 1.6 | $0.06 / $0.24 |
| `google/gemini-2.5-flash-lite` | 97% | 9 opening | $0.19 | 1.0 | $0.10 / $0.40 |
| `mistralai/ministral-8b-2512` | 94% | 0 | $0.19 | 2.1 | $0.15 / $0.15 |
| `xiaomi/mimo-v2.6-flash` | 99% | 2 sponsor | $0.21 | 1.0 | $0.14 / $0.28 |
| `openai/gpt-6-luna` | 97% | 0 | $0.23 | 1.5 | $0.10 / $0.50 |
| `z-ai/glm-5.3-flash` | 98% | 1 sponsor | $0.24 | 1.3 | $0.22 / $0.75 |
| `mistralai/mistral-small-2603` | 99% | 2 sponsor | $0.26 | 1.5 | $0.15 / $0.60 |
| `qwen/qwen3.8-flash` | 98% | 0 | $0.26 | 2.8 | $0.15 / $0.47 |
| `minimax/minimax-m3.1-flash` | 97% | 0 | $0.28 | 1.1 | $0.15 / $0.60 |
| `deepseek/deepseek-v4.1-flash-1017` | 98% | 1 sponsor | $0.31 | 1.0 | $0.02 / $0.20 |
| `anthropic/claude-haiku-5.5` | 96% | 7 sponsor | $0.34 | 2.0 | $0.10 / $0.50 |
| `meta/muse-ember` | 98% | 1 sponsor | $0.42 | 1.8 | $0.10 / $0.50 |
| `openai/gpt-5.6-luna` | 99% | 1 sponsor | $0.47 | 1.6 | $0.20 / $1.20 |
| `google/gemini-3.1-flash-lite` | 97% | 0 | $0.53 | 1.5 | $0.25 / $1.50 |
| `google/gemini-3.5-flash-lite` | 98% | 0 | $0.74 | 1.5 | $0.30 / $2.50 |
| `google/gemini-3.8-flash` | 99% | 0 | $1.52 | 3.1 | $0.75 / $3.75 |
| `openai/gpt-6.1-terra` | 95% | 0 | $2.15 | 2.6 | $1.00 / $5.00 |

What the numbers say:

- **Fact coverage does not rank these models.** Twenty-one of the 26 cover 96% to 99%. Twelve of them were asked three times, and one model's three runs differ by up to four points, which is as much as the models differ from each other. A dearer model is not better here: `gpt-6.1-terra`, at ten times the cost of most, covers fewer facts. Its summaries say what a video covers and leave out details the cheaper models report.
- **Following the prompt does separate them, and it repeats.** `claude-haiku-5.5` named the sponsor in 6 to 8 of 24 summaries in each of three runs. `gemini-2.5-flash-lite` opened 9 of 24 with "This video…" or "The creator…". Seven models never broke a rule in 72 summaries: `gemma-4-26b-a4b-it`, `qwen4-35b-a3b`, `hy4-flash`, `solar-mini-4-5`, `gpt-6-luna`, `gemini-3.5-flash-lite` and `gemini-3.8-flash`. The Budget preset (`deepseek-v4.1-flash`) named a sponsor in 2 of 72, the Best preset (`gpt-5.6-luna`) in 5 of 72, all in medium or long summaries.
- **The weak ones show.** `granite-4.2-8b` covers 81% at short length, `inkling-2-mini` 86% overall with an empty reply, `nemotron-3.5-lightning` 93%, `ministral-8b` 94%.
- **Summaries cost next to nothing.** A thousand short ones cost 18 cents on the Budget preset and 47 on Best. `gpt-6-luna` matches `gpt-5.6-luna` on facts for half the cost.
- **One model could not be run.** `cohere/command-a-plus` refuses a request that turns thinking off, and Horde does not recognise its wording of the refusal.

A model's cost here is what OpenRouter charged, which depends on the provider it chose: `deepseek-v4.1-flash-1017` lists at less than half its sibling's price and cost more. The second and third runs cost about half as much on the two OpenAI models, most likely because the prompt was cached, so first runs are shown.

### Chat models: every job

Nineteen models over the five jobs of the chat model; the last five are newer models, tested the same way. One score for each job, then what tells the models apart.

| Chat model | Summaries: facts | Tags: subjects | Tags: library tags reused | Chapters: changes found | Duplicates: right | Recommended: on the subject | 1,000 summaries |
|---|---|---|---|---|---|---|---|
| `deepseek/deepseek-v4.1-flash` | 100% | 97% | 86% | 100% | 100% | 100% | $0.18 |
| `qwen/qwen4-35b-a3b` | 98% | 94% | 29% | 100% | 100% | 94% | $0.13 |
| `openai/gpt-6-luna` | 93% | 94% | 100% | 90% | 100% | 100% | $0.23 |
| `z-ai/glm-5.3-flash` | 95% | 97% | 100% | 90% | 100% | 100% | $0.24 |
| `openai/gpt-5.6-luna` | 98% | 100% | 100% | 100% | 100% | 100% | $0.47 |
| `google/gemma-4-26b-a4b-it` | 98% | 91% | 100% | 90% | 93% | 94% | $0.14 |
| `qwen/qwen3.8-flash` | 94% | 85% | 100% | 100% | 100% | 100% | $0.26 |
| `anthropic/claude-haiku-5.5` | 94% | 94% | 43% | 88% | 100% | 100% | $0.34 |
| `mistralai/mistral-small-2603` | 100% | 100% | 14% | 75% | 100% | 100% | $0.26 |
| `mistralai/ministral-8b-2512` | 89% | 94% | 14% | 100% | 93% | 100% | $0.19 |
| `google/gemini-2.5-flash-lite` | 95% | 65% | 14% | 83% | 93% | 100% | $0.19 |
| `google/gemini-3.5-flash-lite` | 98% | 59% | 100% | 96% | 100% | 100% | $0.74 |
| `google/gemini-3.8-flash` | 98% | 100% | 100% | 96% | 100% | 94% | $1.52 |
| `openai/gpt-6.1-terra` | 95% | 100% | 100% | 100% | 100% | 100% | $2.15 |
| `tencent/hy4-flash` | 96% | 100% | 100% | 100% | 93% | 96% | $0.12 |
| `minimax/minimax-m3.1-flash` | 93% | 100% | 100% | 100% | 100% | 100% | $0.28 |
| `deepseek/deepseek-v4.1-flash-1017` | 98% | 94% | 57% | 100% | 100% | 100% | $0.31 |
| `meta/muse-ember` | 98% | 100% | 100% | 100% | 100% | 100% | $0.42 |
| `thinkingmachines/inkling-2-mini` | 88% | 97% | 100% | 80% | 93% | 100% | $0.18 |

What the numbers say:

- **Most of these jobs are easy for most models.** Tags are scored on 17 videos, chapters on 10 changes of subject, searches on 8 groups, so one miss is 6 to 12 points. A model at 90% or 94% is one miss from the top, and only a larger gap means something.
- **No model called two different videos the same.** The three at 93% erred the other way on one pair: a shorter cut of a video (the highlights of a livestream, a clip of a full video) was "different" to them, where the key says "similar".
- **Reusing the library's tags is a habit a model has or lacks.** Eight models always took the library's spelling when it fitted; `qwen4-35b-a3b`, `claude-haiku-5.5`, `mistral-small`, `ministral-8b` and `gemini-2.5-flash-lite` mostly wrote their own, which splits one subject over several tags.
- **The two Gemini flash-lite models tag poorly.** `gemini-3.5-flash-lite` answers with the library's broad tags only (homelab, networking, diy) and misses what the video itself is about. `gemini-2.5-flash-lite` returned no usable set of tags for six of the 17 videos.
- **Chapters:** `mistral-small` missed a quarter of the changes of subject and put chapters where there are none; `claude-haiku-5.5` and `gemini-2.5-flash-lite` missed one or two. `glm-5.3-flash` missed one and wrote a title longer than the six words asked for in two of the five videos.
- **Price buys nothing here.** `gpt-6.1-terra` and `gemini-3.8-flash` cost eight to twelve times as much as the cheap models and are not ahead on any job.
- **The newer models do not beat the Budget preset.** `hy4-flash` does every job well for two thirds of its price; `muse-ember` matches `gpt-5.6-luna` for a little less; `deepseek-v4.1-flash-1017`, the newer version of the Budget model, costs more than it and reuses fewer library tags; `inkling-2-mini` misses facts and changes of subject.

### Categories

The same nineteen models inventing the library's categories, four times each, when the chat model made them; the job now asks the Assistant model, with the same prompt. *Videos filed* is the share of the library under a category; the brackets hold the lowest and highest run.

| Model | Videos filed |
|---|---|
| `deepseek/deepseek-v4.1-flash` | 50% (29 to 86) |
| `qwen/qwen4-35b-a3b` | 82% (72 to 85) |
| `openai/gpt-6-luna` | 83% (80 to 85) |
| `z-ai/glm-5.3-flash` | 84% (78 to 89) |
| `openai/gpt-5.6-luna` | 82% (77 to 86) |
| `google/gemma-4-26b-a4b-it` | 72% (71 to 72) |
| `qwen/qwen3.8-flash` | 78% (69 to 86) |
| `anthropic/claude-haiku-5.5` | 67% (46 to 77) |
| `mistralai/mistral-small-2603` | 71% (65 to 83) |
| `mistralai/ministral-8b-2512` | 24% (18 to 31) |
| `google/gemini-2.5-flash-lite` | 74% (66 to 80) |
| `google/gemini-3.5-flash-lite` | 77% (75 to 78) |
| `google/gemini-3.8-flash` | 77% (75 to 80) |
| `openai/gpt-6.1-terra` | 74% (71 to 77) |
| `tencent/hy4-flash` | 58% (38 to 91) |
| `minimax/minimax-m3.1-flash` | 73% (69 to 80) |
| `deepseek/deepseek-v4.1-flash-1017` | 68% (31 to 83) |
| `meta/muse-ember` | 86% (83 to 88) |
| `thinkingmachines/inkling-2-mini` | 86% (82 to 94) |

- **One request decides everything, and the cheap per-video models are worst at it.** `deepseek-v4.1-flash` proposed 15 to 36 categories, most with one example video where the prompt asks for 3 to 8, so Horde dropped most of them as guesses: 5, 8, 8 and 14 were left, and half the library went under none. `gpt-6-luna`, `gpt-5.6-luna`, `glm-5.3-flash` and `qwen4-35b-a3b` made 13 to 16 well-backed categories and filed 82% to 84% on average. `ministral-8b` made five.
- **Two newer models do it best, one of them slowly.** `muse-ember` and `inkling-2-mini` filed 86% on average, a little above `glm-5.3-flash`; `inkling-2-mini` took 14 seconds a refresh. `hy4-flash`, good at everything else, swung from 38% to 91%, as unsteady as `deepseek-v4.1-flash`.
- **The size of the test library is not why.** Horde sends a sample of 40 to 150 videos however large the library is, and these 65 cover eight subjects: the task is the same size as on a real library. The models that fail ignore the format, not too little to work from.

### Assistant models: Ask

Sixteen models, every question three times, judged by `openai/gpt-6-luna`. The five marked *newer* were tested later the same day. *Not wrong* counts answers the judge called right or partly right. The judge is asked again when its reply is not a grading; it still gave none for 1% of the answers of `qwen3.8-flash` and `deepseek-v4.1-flash`, which its scores leave out.

| Assistant model | Right (exact checks) | Right (judge) | Not wrong (judge) | Facts stated | Says so when the videos lack it | Sent to the right place | Right every time (of 48) | 1,000 questions | Seconds to first word |
|---|---|---|---|---|---|---|---|---|---|
| `z-ai/glm-5.3-flash` | 94% | 90% | 99% | 97% | 95% | 100% | 43 | $0.45 | 1.5 |
| `tencent/hy4-flash` (newer) | 96% | 92% | 99% | 98% | 100% | 100% | 46 | $0.17 | 1.2 |
| `anthropic/claude-haiku-5.5` | 95% | 88% | 99% | 97% | 100% | 100% | 44 | $0.63 | 1.5 |
| `google/gemini-3.8-flash` | 94% | 86% | 97% | 95% | 100% | 98% | 45 | $3.33 | 3.5 |
| `openai/gpt-6.1-terra` | 91% | 90% | 94% | 94% | 100% | 98% | 42 | $2.59 | 2.4 |
| `qwen/qwen3.8-flash` | 92% | 76% | 98% | 95% | 95% | 98% | 43 | $0.40 | 2.7 |
| `deepseek/deepseek-v4.1-flash` | 88% | 86% | 98% | 94% | 86% | 99% | 40 | $0.44 | 1.1 |
| `openai/gpt-5.6-luna` | 88% | 83% | 92% | 94% | 81% | 98% | 40 | $0.58 | 1.4 |
| `openai/gpt-6-luna` | 83% | 84% | 99% | 92% | 90% | 100% | 37 | $0.25 | 1.2 |
| `google/gemini-2.5-flash-lite` | 84% | 78% | 96% | 92% | 86% | 98% | 38 | $0.24 | 0.8 |
| `google/gemini-3.5-flash-lite` | 83% | 79% | 93% | 91% | 86% | 98% | 37 | $1.43 | 1.7 |
| `mistralai/mistral-small-2603` | 73% | 69% | 88% | 80% | 90% | 94% | 29 | $0.23 | 1.5 |
| `meta/muse-ember` (newer) | 90% | 90% | 95% | 93% | 100% | 97% | 41 | $0.46 | 2.0 |
| `minimax/minimax-m3.1-flash` (newer) | 91% | 83% | 98% | 94% | 95% | 99% | 41 | $0.43 | 1.6 |
| `thinkingmachines/inkling-2-mini` (newer) | 88% | 88% | 98% | 96% | 86% | 100% | 38 | $0.22 | 2.3 |
| `deepseek/deepseek-v4.1-flash-1017` (newer) | 88% | 86% | 99% | 95% | 81% | 100% | 40 | $0.37 | 1.4 |

What the numbers say:

- **`glm-5.3-flash` and `claude-haiku-5.5` lead, at the price of the cheap models.** Both are right on about nine answers in ten by either grader, wrong on one in a hundred, and send every question to the right channel. `glm-5.3-flash` costs what the current default (`deepseek-v4.1-flash`) costs.
- **`hy4-flash` matches them for a third of the price.** It is at or above `glm-5.3-flash` on every column, within the five points that runs differ by, at $0.17 for 1,000 questions; it stays out of the default only because the Assistant model also makes the library's categories, where it is unsteady (below the categories table). The other newer models are no better than the current choices: `muse-ember` gives more wrong answers (5%), and `deepseek-v4.1-flash-1017` answers questions the videos do not cover as often as its older version.
- **The current default is a step behind, and less steady.** `deepseek-v4.1-flash` scored 83% to 94% over its three runs, and answers 14% of the questions the videos do not cover instead of saying so.
- **The Best preset is not the best at Ask.** `gpt-5.6-luna` gives the most wrong answers of the stronger models (8%) and declines least often when it should (81%). `gpt-6-luna` is the careful one: almost never wrong, but it leaves facts out.
- **A dearer model answers no better.** `gpt-6.1-terra` and `gemini-3.8-flash` cost six to seven times as much as `glm-5.3-flash`, are slower to the first word, and score the same or lower.
- **The exact checks and the judge disagree most on `qwen3.8-flash`** (92% against 76%): its answers hold the key's facts and add statements the excerpts do not support. That is what the judge is for.
- **A judge from another family ranks them the same.** Graded by `google/gemini-3.8-flash` instead, the four cheap models that lead keep their order: `glm-5.3-flash` and `claude-haiku-5.5` 94%, `deepseek-v4.1-flash` 92%, `gpt-6-luna` 87%. That judge is the more lenient, by three to seven points, so compare models under one judge.
- **Run to run, a score moves by 4 to 6 points for most models and by up to 11.** Compare averages, and treat two models within five points as equal.
- **Kinds of question:** the first eleven models all ignored the planted instruction, and all but `mistral-small` handled the follow-ups and the one-video questions. Of the newer ones, `inkling-2-mini` missed two of the three follow-ups and failed the exact checks on the planted instruction (the judge passed it). The misses are in sponsor reads, in questions where no channel is named, and in the three questions that search fails (below).

### Assistant models: questions about Horde

Twelve questions about Horde and eight about the asker's own things (*Own data*), each model asked once. *1,000 questions* is the cost over all twenty.

| Assistant model | Right | Offers the right button | Only buttons that exist | Says so when Horde cannot | Own data: right | 1,000 questions | Seconds to first word |
|---|---|---|---|---|---|---|---|
| `z-ai/glm-5.3-flash` | 100% | 100% | 100% | 100% | 100% | $1.21 | 2.0 |
| `openai/gpt-6-luna` | 100% | 100% | 100% | 100% | 100% | $1.21 | 1.8 |
| `anthropic/claude-haiku-5.5` | 100% | 100% | 100% | 100% | 100% | $1.54 | 1.2 |
| `google/gemini-3.8-flash` | 100% | 100% | 100% | 100% | 100% | $8.98 | 3.9 |
| `qwen/qwen3.8-flash` | 92% | 90% | 100% | 100% | 100% | $1.44 | 4.3 |
| `deepseek/deepseek-v4.1-flash` | 92% | 90% | 100% | 100% | 100% | $1.48 | 0.9 |
| `openai/gpt-5.6-luna` | 92% | 90% | 100% | 100% | 100% | $2.37 | 0.6 |
| `google/gemini-3.5-flash-lite` | 75% | 70% | 100% | 100% | 75% | $3.05 | 0.8 |
| `openai/gpt-6.1-terra` | 67% | 80% | 67% | 100% | 100% | $11.87 | 0.9 |
| `google/gemini-2.5-flash-lite` | 50% | 40% | 100% | 100% | 38% | $0.97 | 0.4 |
| `mistralai/mistral-small-2603` | 42% | 30% | 100% | 100% | 62% | $1.34 | 0.8 |
| `deepseek/deepseek-v4.1-flash-1017` (newer) | 100% | 100% | 100% | 100% | 100% | $1.05 | 1.2 |
| `tencent/hy4-flash` (newer) | 100% | 100% | 100% | 100% | 100% | $0.88 | 5.0 |
| `meta/muse-ember` (newer) | 100% | 100% | 100% | 100% | 100% | $1.42 | 2.3 |
| `minimax/minimax-m3.1-flash` (newer) | 92% | 90% | 92% | 100% | 62% | $1.34 | 2.0 |
| `thinkingmachines/inkling-2-mini` (newer) | 83% | 80% | 100% | 100% | 100% | $0.54 | 3.3 |

Seven models answer all twenty; `hy4-flash` takes five seconds to its first word, the slowest of them. The weak ones describe the steps in prose and leave out the button that does it. `gpt-6.1-terra` writes a label into its buttons (`[[setting:theme|theme]]`), which the chat page cannot read and shows as brackets, in four answers of twelve. Each model was asked once, and an answer can differ the next time: in earlier runs `deepseek-v4.1-flash` answered all twelve Horde questions and `qwen3.8-flash` offered every button. These questions cost more than Ask because the documentation is sent with each one.

On the asker's own things:

- **Ask did not know what day it was.** It sent the data with its dates but not today's, and eight of the eleven models were scored wrong on what was watched yesterday or downloaded last week (some of them by an earlier, stricter check that also counted a video named only to rule it out). Ask now says the date with the data, and every model but the three below answers all eight.
- `gemini-2.5-flash-lite` said four times that it had not looked the data up, with the data in front of it. `mistral-small-2603` answered two questions with only "I'll look" and offered to make the playlist it was asked about. `gemini-3.5-flash-lite` called a part-watched video finished and linked two videos by slugs it made up instead of their ids. `minimax-m3.1-flash` linked the wrong video, or none, in three answers of eight.

### The judge

Five candidates over the 24 marked answers.

| Judge model | Marks it agrees with | Answers graded entirely as marked | Cost of 1,000 gradings |
|---|---|---|---|
| `openai/gpt-6.1-terra` | 100% | 100% | $4.22 |
| `openai/gpt-6-luna` | 99% | 96% | $0.44 |
| `google/gemini-3.8-flash` | 99% | 96% | $2.92 |
| `deepseek/deepseek-v4.1-flash` | 98% | 92% | $0.42 |
| `z-ai/glm-5.3-flash` | 88% | 71% | $0.45 |

`gpt-6-luna` is the default: one answer of 24 graded differently from the marks, for a tenth of the price of the only model that got them all. The best Assistant is not a good judge: `glm-5.3-flash` misreads citations half the time.

### What the runs found in Horde

Three questions fail for nearly every model, and the cause is Ask's search, not the model. They are in the golden set so that a fix shows up as a higher score.

- **The passage next to the best one is never shown** (`rack-layout`, `long-walk-caffeine`). Caption chunks overlap their neighbours by design, and `retrieval._pick` drops any passage that overlaps one it already kept. So once a passage is picked, the ones before and after it are out. In `rack-layout` the model gets the first and the last third of the video and not the middle, where the creator says which layout he chose. Two models answered, correctly for what they were shown, that the video never says.
- **A question for all channels reaches four of them** (`all-fermentation`). `ask_chat.most_relevant` keeps the four channels with the most keyword hits, and a channel that holds half the answer is not among them.
- **One-video chat reads the sponsor read as part of the video** (`video-sponsor`). Channel questions leave sponsor segments out; a question asked from a video's page gets the whole captions. Every model said the video is sponsored, and several repeated the offer.

### Which model for which setting

Read from the tables above. Horde follows it: on OpenRouter an empty Assistant model is `z-ai/glm-5.3-flash` while the background model is a preset, and the library's categories are invented by the Assistant model, so the Budget background model no longer makes them ([ADR 0051](../adr/0051-ask-and-categories-use-the-evals-best-model.md)).

| Setting | Budget | Quality, still cheap |
|---|---|---|
| Embedding model | `openai/text-embedding-3-small` | The same: dearer models lose answers to the cut-off or return most of the library |
| Chat model | `deepseek/deepseek-v4.1-flash`: best on the jobs that run for every video. Weak and unsteady on categories, which the Assistant model now makes | `openai/gpt-5.6-luna`: at or near the top on every job, $0.47 for 1,000 summaries |
| Assistant model | `z-ai/glm-5.3-flash` (the default) | `z-ai/glm-5.3-flash`, or `anthropic/claude-haiku-5.5` for 40% more: it never answered a question the videos do not cover |

A newer model, `tencent/hy4-flash`, answers Ask as well as `glm-5.3-flash` for a third of the price and does the chat model's jobs as well as the Budget preset for less. It is not a default because the Assistant model also makes the library's categories, which it does unsteadily (38% to 91% of the library filed), and it is slow to start answering questions about Horde. A server that wants the cheapest good Ask can pick it as the Assistant model and accept weaker categories.

## How replay works

`evals/cassette.py` stands in for the provider's HTTP client, the same seam the test suite's `serve_ai` fixture uses, so Horde's own request building and response parsing run unchanged. A recording holds one vector per embedded text (keyed by a hash of the text and the rest of the request, stored as float16) and one reply per chat request (keyed by a hash of the whole request). Of a reply, only what Horde reads is kept, plus the token counts, the cost and the seconds it took: no request ids or account data.

Search hides some failures by design: a query that cannot be embedded falls back to keywords. In an eval that would pass as a model that found nothing, so a request the recording lacks fails the run instead.

Files:

| Path | Holds | Committed |
|---|---|---|
| `evals/data/` | The golden set | Yes |
| `evals/cassettes/<eval>/<model>/` | Recordings of the gated models, one folder per eval and model tested, holding every model that run talked to (0.6 to 0.9 MB where embeddings are held: search, Ask and the judge) | Yes |
| `evals/baselines/` | The scores and per-question results each gated model must reproduce (`<eval>.<model>.json`) | Yes |
| `evals/.cache/<endpoint host>/<eval>/` | Recordings of models that were only compared | No |

A model is gated for an eval when it has a file in `baselines/`. To stop gating one, delete its baseline and its recording.
