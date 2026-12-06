# AI quality evals

The test suite checks that the AI code runs. The evals check that it is any good: how often search finds the right video, and whether a summary says what the video says. They live in `backend/evals/` and do two jobs.

- **A regression gate.** `backend/tests/test_ai_quality.py` replays recorded model answers through the real search and summary code and compares the scores with a committed baseline. It runs with every `pytest` run, offline, in about three seconds. A change that moves a search result fails it.
- **A way to compare models.** `python -m evals compare` runs the same queries against any embedding or chat model on an OpenAI-compatible endpoint and prints them side by side, before you switch.

Why it is built this way: [ADR 0048](../adr/0048-ai-quality-is-measured-on-a-golden-set.md).

## What is measured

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

### Not measured

Related videos, Ask, chapters and tags. The harness has room for them; nothing scores them yet.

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

The endpoint defaults to OpenRouter. `--base-url` points at any other OpenAI-compatible one, for example `--base-url http://localhost:11434/v1` for Ollama, which needs no key. One embedding model costs well under a cent and takes about half a minute. Only OpenRouter has been run for real so far.

`HORDE_EVAL_API_KEY` is sent to whichever endpoint the command names. Without it, `OPENROUTER_API_KEY` is used, and only when the endpoint is OpenRouter, so that key never goes to another host.

## When the gate fails

**"no longer scores what its baseline says."** A search result moved or a summary scored differently. The message lists each value that changed. If you meant it, run `check --update` and commit the baseline with your change, so the reviewer sees what moved. If you did not, you have found a regression.

**"requests … are not in its recording."** Horde now sends the model something it did not send when the recording was made: a prompt was reworded, the embedding document changed, captions are chunked differently, or a golden video or query was edited. Run `record` (it needs a provider key; only the new requests are sent) and commit the recording and the baseline. To ask the provider for everything again, for instance to see whether a model changed behind its name, delete its recording first.

Never edit a baseline or a recording by hand.

A rank can only differ between two machines when two scores are closer than float rounding. If the gate fails on one machine only, that is the cause; reword the query.

## The golden set

`backend/evals/data/corpus/*.toml` holds the videos and `queries.toml` the searches. Every video is invented, so nothing is copied from a real channel and the set can be published.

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

Replaying is free, so a cut-off can be tried without a provider: change it, run `check`, read the table. For `text-embedding-3-small`, 0.30 finds 98% in the top 3 (from 96%) at 0.2 results per unanswerable search (from none).

### Chat models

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

Nine of the models were also asked for chapters of the five longest videos, outside the eval. On transcripts this short and tidy, 162 of their 167 chapter starts fell on a paragraph break, the 8B model's included, so the golden set does not tell chat models apart on chapters either. That would take long, messy captions.

## How replay works

`evals/cassette.py` stands in for the provider's HTTP client, the same seam the test suite's `serve_ai` fixture uses, so Horde's own request building and response parsing run unchanged. A recording holds one vector per embedded text (keyed by a hash of the text and the rest of the request, stored as float16) and one reply per chat request (keyed by a hash of the whole request). Of a reply, only what Horde reads is kept, plus the token counts, the cost and the seconds it took: no request ids or account data.

Search hides some failures by design: a query that cannot be embedded falls back to keywords. In an eval that would pass as a model that found nothing, so a request the recording lacks fails the run instead.

Files:

| Path | Holds | Committed |
|---|---|---|
| `evals/data/` | The golden set | Yes |
| `evals/cassettes/` | Recordings of the gated models (about 1 MB for a 1,536-dimension model) | Yes |
| `evals/baselines/` | The scores and per-query ranks each gated model must reproduce | Yes |
| `evals/.cache/` | Recordings of models that were only compared | No |

A model is gated when it has a file in `baselines/`. To stop gating one, delete its baseline and its recording.
