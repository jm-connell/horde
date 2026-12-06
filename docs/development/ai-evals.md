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
| **Search** | `hybrid_search(semantic=True)`, what a user gets | How good Horde is with that model |

The gap between *Model alone* and *Search* is what Horde's own rules cost: the similarity cut-off, and the rule that only sentence-like queries reach the model (`search_text.query_allows_semantic`).

A search counts as found when a right video is in the first 1, 3 or 10 results. Searches come in five kinds, and the report has a row for each:

| Kind | Meaning | Count |
|---|---|---|
| `keyword` | The words are in the title, description or tags | 60 |
| `paraphrase` | Describes the video in other words | 36 |
| `caption` | The answer is only said in the captions | 52 |
| `topic` | A subject two to four videos share | 14 |
| `none` | Nothing in the library answers it | 15 |

For `none` searches the score is the average number of results. Lower is better: every result is a wrong one.

### Summaries

Eight of the videos carry an answer key: facts a summary must state (each with the wordings that count) and wordings it must not use (the sponsor's name, a claim the captions refute). `tasks.generate_summary` writes the summary and four things are scored: the share of facts covered, no forbidden wording, word count inside the range for the length setting, and an opening that is not one the prompt forbids ("In this video…", "The creator…").

Matching is by substring, so it measures whether a fact is present, not whether the prose is good. Read the summaries themselves before trusting a small difference.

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

Rewrites the baselines that changed. Use it after an intended change to ranking. It refuses when a headline score went down, unless you add `--accept-regression`.

```bash
HORDE_EVAL_API_KEY=sk-or-... PYTHONPATH=. python -m evals record
```

Asks the live provider for whatever the recordings lack, then rewrites recordings and baselines. Use it after a change to what a model is sent. With `--embed-models` or `--chat-models` it records those models instead, which is how a model joins the gate.

When a headline score comes out lower, the recording is saved and the baseline is left alone. Read the report, then either keep the result with `check --update --accept-regression` or change the prompt and record again.

```bash
HORDE_EVAL_API_KEY=sk-or-... PYTHONPATH=. python -m evals compare \
  --embed-models openai/text-embedding-3-small,baai/bge-m3 \
  --chat-models deepseek/deepseek-v4.1-flash
```

Prints the named models side by side. Nothing is committed: their recordings go to `backend/evals/.cache/` (ignored by git), so a second run is free.

The endpoint defaults to OpenRouter. `--base-url` points at any other OpenAI-compatible one, for example `--base-url http://localhost:11434/v1` for Ollama, which needs no key. One embedding model costs well under a cent and takes about half a minute.

## When the gate fails

**"no longer scores what its baseline says."** A search result moved or a summary scored differently. The message lists each value that changed. If you meant it, run `check --update` and commit the baseline with your change, so the reviewer sees what moved. If you did not, you have found a regression.

**"requests … are not in its recording."** Horde now sends the model something it did not send when the recording was made: a prompt was reworded, the embedding document changed, captions are chunked differently, or a golden video or query was edited. Run `record` (it needs a provider key; only the new requests are sent) and commit the recording and the baseline.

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
facts = [["rolling boil", "hard boil"], ["tare"]]
avoid = ["Brightloop"]
```

```toml
{ q = "my homemade loaf comes out heavy and gummy inside", kind = "paraphrase", expect = ["sourdough-dense"] },
```

To add a case, add the query (and a video if it needs one), then run `record`. Good additions are searches that failed for you in real use, rewritten against an invented video. A hard new case can lower the overall score, which `record` reports as above; accept it. `tests/test_evals.py` checks the labels: a `keyword` query must be found with AI off, and a `paraphrase` or `caption` query must not be.

The set is small on purpose, and it is easy for strong models: several score 98% or more alone, so it cannot rank the best ones against each other. What it shows clearly is a weak model, and how a model behaves under Horde's cut-offs.

## Results (6 December 2026)

Recorded through OpenRouter. *Results when nothing matches* is out of 65 videos.

| Embedding model | Dims | Model alone: top 1 | top 3 | Search: top 1 | top 3 | top 10 | Results when nothing matches |
|---|---|---|---|---|---|---|---|
| AI off (keywords only) | | | | 37% | 37% | 37% | 0.0 |
| `openai/text-embedding-3-small` (gated) | 1536 | 98% | 100% | 95% | 96% | 96% | 0.07 |
| `openai/text-embedding-3-large` | 3072 | 99% | 100% | 93% | 93% | 93% | 0.0 |
| `google/gemini-embedding-001` | 3072 | 99% | 100% | 98% | 98% | 98% | 56.33 |
| `mistralai/mistral-embed-2312` | 1024 | 97% | 100% | 96% | 98% | 98% | 56.33 |
| `qwen/qwen3-embedding-8b` | 4096 | 95% | 99% | 95% | 98% | 98% | 4.13 |
| `qwen/qwen3-embedding-4b` | 2560 | 94% | 99% | 93% | 97% | 98% | 3.93 |
| `baai/bge-m3` | 1024 | 91% | 99% | 89% | 97% | 98% | 20.2 |
| `sentence-transformers/all-minilm-l6-v2` | 384 | 88% | 97% | 83% | 83% | 83% | 0.07 |

What the numbers say:

- **Embeddings matter.** Keyword search answers 37% of the searches; with a model it is 83% to 98%.
- **The similarity cut-off fits no model well.** Search drops any video scoring under 0.35 (`services/ai/search.py`). Models put their scores in different ranges. For the OpenAI models 0.35 is high: right answers the model ranked first are dropped (`text-embedding-3-large` loses 6 points). For Gemini and Mistral it is low: almost every video scores above it, so a search that nothing answers returns the whole library. `bge-m3` returns 20 of 65.
- **Short queries skip the model.** `creamy white japanese noodle soup` has no filler word, so it is treated as keywords and finds nothing, though every model ranks the right video first.
- **A 512-token model cannot be used.** `baai/bge-base-en-v1.5` rejects Horde's 2,800-character caption chunks.

Replaying is free, so a cut-off can be tried without a provider: change it, run `check`, read the table. For `text-embedding-3-small`, 0.30 finds 98% in the top 3 (from 96%) at 0.33 results per unanswerable search (from 0.07).

| Chat model | Facts covered | No sponsor or refuted claim | Length in range | Opens with the substance |
|---|---|---|---|---|
| `deepseek/deepseek-v4.1-flash` (gated) | 98% | 100% | 100% | 100% |
| `openai/gpt-5.6-luna` | 95% | 100% | 100% | 100% |
| `google/gemini-2.5-flash-lite` | 98% | 100% | 100% | 62% |
| `meta-llama/llama-3.1-8b-instruct` | 98% | 100% | 100% | 100% |

All four state the facts and leave the sponsor out. `gemini-2.5-flash-lite` opens three of eight summaries with "This video…" or "The creator…", which the prompt forbids.

## How replay works

`evals/cassette.py` stands in for the provider's HTTP client, the same seam the test suite's `serve_ai` fixture uses, so Horde's own request building and response parsing run unchanged. A recording holds one vector per embedded text (keyed by a hash of the text, stored as float16) and one reply per chat request (keyed by a hash of the whole request). Only the parts of a reply Horde reads are kept: no request ids, usage or account data.

Search hides some failures by design: a query that cannot be embedded falls back to keywords. In an eval that would pass as a model that found nothing, so a request the recording lacks fails the run instead.

Files:

| Path | Holds | Committed |
|---|---|---|
| `evals/data/` | The golden set | Yes |
| `evals/cassettes/` | Recordings of the gated models (about 1 MB for a 1,536-dimension model) | Yes |
| `evals/baselines/` | The scores and per-query ranks each gated model must reproduce | Yes |
| `evals/.cache/` | Recordings of models that were only compared | No |

A model is gated when it has a file in `baselines/`. To stop gating one, delete its baseline and its recording.
