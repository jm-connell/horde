# Model tests on your own library

Approved in conversation on 2026-12-06 (approach A).

## Why

Horde's AI evals (`backend/evals/`, `docs/development/ai-evals.md`) score
models on a made-up library with known answers, and the docs' tables come from
them. An admin choosing models for their own server wants the same comparison
on their own videos, through their own provider, and wants to read what each
model actually wrote: one admin will pay more for a writing style they like,
another wants the cheapest model that gets the facts right.

## Goals

- Settings → AI → **Model tests**: compare several models, side by side, for
  each model setting: Embedding, Background (the chat model) and Assistant.
- The comparison runs on a **test set written from a sample of the user's
  library** by a strong model the admin picks (the *test writer*), once, and
  reused by every run until the admin regenerates it.
- The admin can **view the test set** (the sampled videos and every question
  and key written for them) and **regenerate** it.
- Each setting can be tested **on its own or all three together**; each
  setting gets **its own report**, because the jobs differ.
- A report shows, per model: the score of each job, cost, time, and every
  output (summary, tags, chapters, answer, search results) next to the other
  models' outputs and the key, marked right or wrong. A **Use this model**
  button applies a model to its setting.
- While the admin picks settings and models, an **estimated cost** of the run
  updates with each choice, priced from the provider's own prices when it
  publishes them.

## Non-goals

- Grading the jobs that have no ground truth on a real library (the duplicate
  check, categories, Recommended's searches, questions about Horde). They run on
  the built-in test set in the same report, labeled as such.
- Members running tests or reading reports: admin only.
- Scheduled runs, switching models automatically, exporting reports.
- Testing a provider other than the configured connections: chat and Assistant
  models are tested on the chat connection, embedding models on the embedding
  connection (as the app uses them).

## Anti-goals

- A right answer marked wrong because the key was wrong. Keys are checked
  mechanically against the captions; what fails the check is dropped, not
  kept.
- Spending the user did not see coming: the cost estimate shows before a start,
  and every run's cost is in the report and in the AI cost ledger.
- A test run that touches the live library, its settings or its AI data.

## Approaches

- **A. A strong model writes a test set once; the eval engine compares models
  against it; the report is a page in the app** (chosen). Writing costs about
  $0.20 to $0.60 once per library (30 videos, `gpt-6.1-terra` to
  `claude-sonnet-5.5`); each run then costs cents, is repeatable, and reuses the
  scoring the docs' numbers come from.
- B. As A, with a generated HTML file as the report. Less frontend work, but it
  does not follow Horde's themes, cannot apply a model, and puts untrusted model
  output in a standalone page.
- C. No key: a strong model grades every output directly. No writing step, but
  every run pays the strong model for every output of every model, scores
  drift between runs, and search cannot be scored.

## Design

### The test set

- **Sample.** N library videos (default 30, 10 to 100) that have a caption
  track of at least 300 words, spread across channels (one per channel in
  turn, newest first), so one large channel does not fill it. The sample's ids
  are saved.
- **Writing.** One request to the test writer per video: its title, channel,
  description and captions (capped in length). It returns JSON:
  - summary facts: 3 to 6, each with the wordings that count as stating it;
  - tag subjects: 2 to 4, each with wordings;
  - chapter changes, for videos of 8 minutes or more: the opening words of
    each new part, quoted from the captions, and what it is about (the golden
    set keys chapters the same way, and the scratch library times the captions
    itself);
  - two searches: one that describes the video without its title's words, one
    that only its captions answer;
  - two Ask questions, each with a reference answer and its facts.
- **Checks** (no model calls). A fact's or subject's wordings must appear in
  the captions (`dataset.stated`); the describing search shares no content word
  with the title; the captions-only search's key words are not in the title,
  description or tags; a chapter's quoted opening is in the captions exactly
  once. What fails is dropped, with the reason; a video left with nothing is
  dropped.
- **Format.** The golden set's own files (`corpus/`, `queries.toml`,
  `tags.toml`, `chapters.toml`, `ask/questions.toml`, with each video's
  captions) in `DATA_DIR/model-tests/test-set/`, plus
  `about.json` (writer model, date, sample, cost, what was dropped).
  `evals.dataset.load(dir)` reads it with the same validation as the golden
  set. Each Ask question is asked once from its video's page and once over its
  channel (the channel holding the sampled videos of that channel, which the
  evals already build from the library's videos, so no channel file is
  written), so both of Ask's routes are tested. A test set holds its own copy of the captions: it
  keeps working when a sampled video is deleted, and regenerating refreshes it.
- **Regenerating** writes a new set beside the old one and swaps it in when
  done. A report keeps a copy of the keys it was scored against, so reports made
  on an older set stay whole.

### Runs and reports

- **A run tests one setting** with 1 to 4 models, prefilled with the current
  model and the recommended one, picked with the existing model picker. **Run
  all** queues one run per setting. Runs need a test set: until one exists the
  section offers to write one first.
- What each setting runs:
  - **Embedding:** search on the test set (where the right video ranks; top 1,
    3 and 10), each search's first results kept for the report.
  - **Background:** summaries, tags and chapters on the test set; the duplicate
    check and Recommended's searches on the built-in set.
  - **Assistant:** Ask on the test set, graded by the judge; questions about
    Horde and about the asker's own data, and categories, on the built-in set.
- **The judge** for Ask defaults to `openai/gpt-6-luna` on OpenRouter (the
  model the evals calibrated, ADR 0049) and to the test writer elsewhere; the
  Assistant run form can change it.
- **The report** (a page in the app, one per run): a summary table with a column
  per model (each job's score, cost per 1,000, median seconds, **Use this
  model**), then one table per job whose rows are its test items. A row expands
  to every model's output side by side, with the key, what was found or missed,
  the verdict, cost and seconds. Model output is shown as plain text.
- **Use this model** saves the setting the way Settings does today, so a new
  embedding model goes through the existing re-embed step.

### The cost estimate

- Shown in the run form and before writing a test set, updated as settings,
  models, the judge, the writer or the sample size change: a total, a line per
  setting and a line per model, as a range ("about $0.04, up to $0.07"),
  because a model that reasons writes more than it shows.
- **Tokens** come from what the test set holds: each job's requests are counted
  from the test set's items and caption lengths (characters / 4) plus that
  job's fixed prompt, with its usual reply length measured on the evals' own
  recordings. The numbers live in the app's estimate (the app never imports
  the engine), and a test checks them against the recordings. The built-in jobs add their measured
  totals. The judge and the test writer are counted like any model.
- **Prices** come from the provider when it publishes them: OpenRouter's
  catalog (`parse_openrouter_catalog_row`, already read for the model picker,
  cached briefly). A local provider (Ollama) costs nothing and says so. A
  provider whose prices Horde cannot read shows no amount for its models, with
  why ("this provider does not publish prices"), and the rest still adds up.
- A report shows the actual cost beside the estimate.

### Running

- `backend/evals` ships in the image without `cassettes/`, `baselines/` and
  `.cache/`. The app never imports it: the evals replace the process's app
  context and patch clocks while they run, so they run in a **child process**.
- New engine entry points: `python -m evals library write --spec FILE`
  (write a test set from a sample) and `python -m evals library run --spec FILE`
  (test models on a test set and the built-in set, writing one JSON report with
  every record). The worker copies the sample (titles, channels, descriptions,
  captions from the video's caption file, a manual track before an automatic
  one) into the job's folder, so the child never opens the live database; a run
  touches only the test set and a scratch library. The child reads the provider
  keys from its environment, never its arguments, and prints progress as JSON
  lines.
- The engine learns **separate chat and embedding endpoints** (today one
  `base_url` serves both), since a server may embed on Ollama and chat on
  OpenRouter.
- A **model-tests worker** (in `WorkerRegistry`, skipped under `HORDE_E2E`)
  runs one job at a time, oldest first, records progress, cost and errors, adds
  the cost to the AI cost ledger (usage kind `model_test`), and stops the child
  on cancel or shutdown. A job left running at startup is marked failed.

### Storage and API

- Table `model_test_runs` (Alembic revision): kind (`test_set`, `embedding`,
  `background`, `assistant`), status, models, judge, writer, sample size,
  progress, cost, error, timestamps. Reports are files in
  `DATA_DIR/model-tests/runs/<id>.json`; deleting a run deletes its file.
- Routes, all `require_admin`, with response models and the error envelope:
  `GET /api/model-tests` (test set summary, runs as `{items, next_cursor}`),
  `GET /api/model-tests/test-set`, `POST /api/model-tests/test-set` (writer
  model, sample size), `POST /api/model-tests/estimate` (the same choices as a
  run or a test set; changes nothing), `POST /api/model-tests/runs` (setting or
  all, models, judge), `GET /api/model-tests/runs/{id}`, `POST .../{id}/cancel`,
  `DELETE .../{id}`. **Use this model** saves through the existing AI settings
  route. `openapi.json` and `schema.d.ts` regenerate.

### Interface

- Settings → AI → **Model tests**: the test set (date, writer, videos, cost;
  **View**, **Regenerate**); one row per setting with its model pickers and
  **Run**; **Run all**; the estimated cost beside the buttons; the runs with
  status and progress, each opening its report. Before writing a test set the
  section says that it sends the captions of N sampled videos to the provider,
  with the estimated cost.
- Pages: the test set viewer, and the report. Both follow `DESIGN.md`, work on
  a phone (the side-by-side outputs stack), and are admin-only. They are views
  of the Model tests pane addressed by its URL (`?pane=tests&run=<id>`,
  `?pane=tests&view=test-set`), so **Use this model** saves through the pane's
  existing model saving and re-embed prompt.

### Docs and records

`docs/settings/ai.md` (the section and how to read a report),
`docs/guides/ai-features.md` (choosing models), `docs/development/ai-evals.md`
(the library entry points), an ADR (a written key over a grading model; a child
process; shipping the engine), CHANGELOG.

## Calls I made (correct any)

- The test writer defaults to `openai/gpt-6.1-terra` on OpenRouter and to the
  Assistant model elsewhere; the sample to 30 videos; up to 4 models per run.
- The judge as above; reports kept until deleted.
- Chapters only for videos of 8 minutes or more; the generated set has no
  "nothing in the library answers this" searches (they cannot be checked
  mechanically), so *results when nothing matches* comes only from the
  built-in set.

## Left to the builder

The writer's prompt and JSON schema, caps on caption length, the measured
reply lengths behind the estimate, the progress steps, the report's exact layout within `DESIGN.md`, and the
tests (evals unit tests with a fake model, `TestClient` tests with a fake
child, a Playwright spec over a seeded report).
