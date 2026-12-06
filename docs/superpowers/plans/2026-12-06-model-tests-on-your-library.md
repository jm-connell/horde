# Model tests on your own library: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Settings → AI → Model tests: a strong model writes a test set from a
sample of the admin's library once, then the admin compares up to four models
per setting (Embedding, Background, Assistant) on it, with a live cost estimate
before the run and a side-by-side report after it.

**Architecture:** The eval engine (`backend/evals/`) gains a `library` package
and two CLI entry points (`python -m evals library write|run --spec FILE`) that
run in a **child process** started by a new model-tests worker, because the
engine swaps the process's app context and patches clocks. The app copies the
sample out of the live database for the child, keeps runs in a new
`model_test_runs` table and reports as JSON files under
`DATA_DIR/model-tests/`, and prices runs from the provider's catalog without
importing the engine. The UI is a new pane of the AI settings tab whose report
and test-set views are addressed by query parameters.

**Tech Stack:** Python 3.14, FastAPI, SQLModel + Alembic, httpx, the existing
evals engine; React 18 + TypeScript + TanStack Query + Tailwind; Playwright.

**Spec:** `docs/superpowers/specs/2026-12-06-model-tests-on-your-library-design.md`

## Global Constraints

- Admin only: every route `dependencies=[Depends(require_admin)]`; members never see the pane.
- Sample: default 30 videos, 10 to 100; a video qualifies with a caption track of at least 300 words; one per channel in turn, newest first.
- Test writer default `openai/gpt-6.1-terra` on OpenRouter, else the Assistant model. Judge default `openai/gpt-6-luna` on OpenRouter, else the test writer.
- 1 to 4 models per run. Chapters only for videos of 8 minutes or more.
- Usage kind in the AI cost ledger: `model_test`.
- Table `model_test_runs`; kinds `test_set`, `embedding`, `background`, `assistant`.
- Files: `DATA_DIR/model-tests/test-set/` (the live set), `DATA_DIR/model-tests/runs/<id>.json` (reports), `DATA_DIR/model-tests/jobs/<id>/` (a job's working folder, removed when it ends).
- Routes exactly: `GET /api/model-tests`, `GET /api/model-tests/test-set`, `POST /api/model-tests/test-set`, `POST /api/model-tests/estimate`, `POST /api/model-tests/runs`, `GET /api/model-tests/runs/{id}`, `POST /api/model-tests/runs/{id}/cancel`, `DELETE /api/model-tests/runs/{id}`.
- The app never imports `evals`. Provider keys reach the child only through its environment (`HORDE_EVAL_API_KEY`, `HORDE_EVAL_EMBED_API_KEY`), never its arguments or spec file.
- Model output is shown as plain text (no `dangerouslySetInnerHTML`, no markdown rendering).
- Interface wording (CLAUDE.md): the library's AI search data is "embeddings"/"re-embed"; "indexed" is Ask's caption index only.
- Repo gates: mypy zero errors, ruff, response models and the `{detail, code}` envelope, `openapi.json` and `schema.d.ts` regenerated, Alembic revision for the table, no new module-level mutable state (state lives on `AppContext`), broad `except` logs with `exc_info=True`, docs/CHANGELOG/ADR in the same change.
- Never edit a baseline or recording by hand: an intended record change goes through `PYTHONPATH=. python -m evals check --update`.

## Review Focus

1. **The provider fails mid-run** (unreachable, bad key, unknown model id, rate limit): the run ends `failed` with the provider's own message, the cost spent so far is on the run and in the ledger, and no half report is shown as a result. → Task 7, `test_failed_child_records_partial_cost_and_error`.
2. **Too few captioned videos:** fewer than the sample size gives a smaller set; none refuses with `409 model_tests_no_captions` before any model call; a writer that yields nothing usable fails the job and keeps the old set. → Task 3 `test_write_fails_when_no_video_survives`, Task 8 `test_write_test_set_without_captions_is_refused`.
3. **Restart, shutdown or cancel during a run:** the child is killed (no orphan process), a run left `running` at startup becomes `failed` ("Interrupted by a restart"), cancel ends a running child within seconds. → Task 7 `test_cancel_kills_the_child`, `test_recover_marks_running_as_failed`.
4. **Hostile or huge model output** (HTML, `<script>`, markdown, 20 kB answers): shown as text, long text clipped behind "Show all". → Task 12 e2e `report shows model output as text`.
5. **Prices Horde cannot read** (a custom provider, a model missing from the catalog, Ollama): that model shows "no price" with the reason (Ollama: "free, runs locally"), the total adds up the rest. → Task 5 `test_unknown_price_is_left_out_with_a_reason`, `test_ollama_is_free`.

---

### Task 1: TOML writer for test sets

**Files:**
- Create: `backend/evals/tomlw.py`
- Test: `backend/tests/test_evals_tomlw.py`

**Interfaces:**
- Produces: `dumps(doc: Mapping[str, Any]) -> str`. Supports str (multi-line strings as `"""` blocks with `\` and `"""` escaped), int, float, bool, lists of scalars, nested lists of scalars, tables and arrays of tables nested to any depth (`[[video]]`, `[[video.part]]`). Raises `TypeError` on anything else (None included).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("path", sorted(DATA_DIR.rglob("*.toml")), ids=str)
def test_every_golden_file_round_trips(path):
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    assert tomllib.loads(tomlw.dumps(doc)) == doc

def test_hostile_strings_round_trip():
    doc = {"video": [{"captions": 'a """ b \\ c\n"quoted"\n\ttab', "t": "x\u0000y"}]}
    assert tomllib.loads(tomlw.dumps(doc)) == doc

def test_none_is_refused():
    with pytest.raises(TypeError):
        tomlw.dumps({"a": None})
```

- [ ] **Step 2: Run** `cd backend && pytest tests/test_evals_tomlw.py -q` → FAIL (no module).
- [ ] **Step 3: Implement `dumps`.** Control characters other than `\n` and `\t` are written as `\uXXXX` escapes in basic strings; multi-line values use basic multi-line strings.
- [ ] **Step 4: Run** the test file → PASS. `ruff check evals tests/test_evals_tomlw.py && mypy evals/tomlw.py` clean.
- [ ] **Step 5: Commit** `Add a TOML writer for generated eval sets`.

---

### Task 2: Separate embedding endpoint; search keeps its first results

**Files:**
- Modify: `backend/evals/cassette.py` (`Cassette.__init__`, `_post`; `Deck.__init__`, `Deck.of`)
- Modify: `backend/evals/harness.py` (`Setup`, `use_models`)
- Modify: `backend/evals/metrics.py:34` (`query_record`)
- Modify: `backend/evals/dataset.py` (`_word_at` → public `word_at`, callers updated)
- Modify: `backend/evals/baselines/search.openai-text-embedding-3-small.json` (only through `check --update`)
- Test: `backend/tests/test_evals_cassette.py` (or the existing evals test file that covers `Deck`), `backend/tests/test_evals_features.py`

**Interfaces:**
- Produces: `Deck(directory, model, *, live=None, embed_live: httpx.Client | None = None, sample=0)`; `Cassette(..., embed_live=None)`: a `/embeddings` request goes to `embed_live` when given, else `live`.
- Produces: `Setup.embed_base_url: str = ""`; `use_models(base_url, *, embed_base_url: str = "", **models)` saves `embed_base_url` in the `ai` settings.
- Produces: `query_record(...)` adds `"first": list(ranked[:5])` (golden ids of the first five results).
- Produces: `dataset.word_at(captions: str, at: str) -> int | None` (the word index where `at` begins, `None` unless it occurs exactly once).

- [ ] **Step 1: Write the failing tests**

```python
def test_embeddings_go_to_their_own_endpoint(tmp_path):
    chat_calls, embed_calls = [], []
    chat = httpx.Client(base_url="https://chat.test", transport=httpx.MockTransport(lambda r: chat_calls.append(r) or httpx.Response(500)))
    embed = httpx.Client(base_url="https://embed.test", transport=httpx.MockTransport(lambda r: embed_calls.append(r) or httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}], "usage": {}})))
    deck = Deck(tmp_path, "m", live=chat, embed_live=embed)
    deck.of("m").answer("/embeddings", {"model": "m", "input": ["hi"]})
    assert len(embed_calls) == 1 and not chat_calls

def test_query_record_keeps_the_first_five():
    assert metrics.query_record(list("abcdefg"), ["c"])["first"] == list("abcde")
```

- [ ] **Step 2: Run** them → FAIL.
- [ ] **Step 3: Implement** the four interface changes above. `Deck` passes `embed_live` to every cassette.
- [ ] **Step 4: Run** `PYTHONPATH=. python -m evals check` → the search baseline differs only by the new `first` fields; run `PYTHONPATH=. python -m evals check --update`, confirm with `git diff --stat backend/evals/baselines` that only the search baseline changed and no score moved, then `pytest tests/test_evals*.py tests/test_ai_quality.py -q` → PASS.
- [ ] **Step 5: Commit** `Let the evals embed on their own endpoint` (cassette, harness, word_at) and `Keep each search's first results in its record` (metrics + baseline), separately.

---

### Task 3: Write a test set from a library sample

**Files:**
- Create: `backend/evals/library/__init__.py`, `spec.py`, `writer.py`
- Modify: `backend/evals/__main__.py` (subcommand `library write`)
- Test: `backend/tests/test_evals_library_writer.py`

**Interfaces:**
- Produces (`spec.py`):
  - `SampleVideo` (frozen dataclass): `id: str` (`"v<row id>"`), `title`, `channel`, `description`, `tags: tuple[str, ...]`, `captions: str`, `duration_sec: float`, `published: str` (ISO date).
  - `WriteSpec`: `kind: Literal["write"]`, `chat_base_url: str`, `writer_model: str`, `sample: Path` (JSON list of `SampleVideo`), `out_dir: Path`. `RunSpec` is Task 4's.
  - `read_spec(path: Path) -> WriteSpec | RunSpec`, `read_sample(path: Path) -> list[SampleVideo]`; both raise `ValueError` on malformed input.
- Produces (`writer.py`):
  - `WRITER_SYSTEM: str` and `writer_prompt(video: SampleVideo) -> str` (captions capped at `CAPTION_CAP_CHARS = 24_000`).
  - `VideoKeys` (dataclass): `facts: list[list[str]]`, `subjects: list[list[str]]`, `parts: list[tuple[str, list[str]]]` (opening words, about-wordings), `searches: list[tuple[str, str]]` (query, kind `paraphrase` | `caption`), `questions: list[WrittenQuestion]` (`q`, `reference`, `facts: list[tuple[str, list[str]]]` as says/any).
  - `check_keys(video: SampleVideo, raw: Any) -> tuple[VideoKeys | None, list[str]]`: pure; drops what fails and says why.
  - `tables_for(kept: Sequence[tuple[SampleVideo, VideoKeys]]) -> dict[str, dict[str, Any]]`: relative path → TOML document (`corpus/library.toml`, `queries.toml`, `tags.toml`, `chapters.toml`, `ask/questions.toml`).
  - `write_test_set(spec: WriteSpec, emit: Callable[[dict[str, Any]], None]) -> dict[str, Any]`: returns the `about` dict, written as `about.json`.
- Produces (CLI): `python -m evals library write --spec FILE`, stdout JSON lines `{"event": "progress", "step": str, "done": int, "total": int}`, `{"event": "cost", "model": str, "cost_usd": float}`, `{"event": "done", "cost_usd": float}`, or `{"event": "error", "detail": str}` with exit code 1.

The writer's JSON (one request per video, `format="json"`, `think=False`, `usage_kind="model_test"`):
`{"facts": [[wording, ...], ...], "subjects": [[wording, ...], ...], "parts": [{"at": "...", "about": [...]}], "searches": {"describes": "...", "captions_only": "..."}, "questions": [{"q": "...", "reference": "...", "facts": [{"says": "...", "any": [...]}]}]}`.

`check_keys` rules (from the spec; each failure is a reason string naming the video):
- a fact, subject or question fact is kept with only the wordings for which `dataset.stated(w, captions)` holds; it is dropped when none remain; facts keep 3 to 6, subjects 2 to 4 (extra are cut, too few drops that key);
- `describes` shares no content word with the title (lower-cased words of 4+ letters, a small stop list);
- `captions_only`: none of its content words are in the title, description or tags;
- a part is kept when `dataset.word_at(captions, at)` is not None; `parts` only for `duration_sec >= 480`; under 2 kept parts drops the chapter key;
- a question needs a reference and at least one kept fact;
- a video with no kept key at all returns `(None, reasons)`.

`tables_for` writes every Ask question twice: `"<id>-q<n>-page"` with `route = "video"`, `video = id`, `type = "watching"`, and `"<id>-q<n>-channel"` with `route = [channel]`, `type = "lookup"`; both with `sources = [id]`, `reference`, `fact`. No `ask/channels.toml`: Ask already serves the corpus as channels (`ask._library_channels`). The summary key is `summary.facts` on the corpus video; tags go in `tags.toml` (`topics`); parts in `chapters.toml` (`at`, `about`, `main = true`).

`write_test_set` runs inside `harness.scratch_library()` with a `Deck` over a temporary folder and the live client for `chat_base_url` (key from `HORDE_EVAL_API_KEY`), calls `get_llm_provider().chat(...)` once per video inside `deck.serving()`, retries a reply that is not JSON once, writes the tables to a sibling temp folder, validates with `dataset.load(tmp)`, then renames it to `out_dir`. `about` holds `writer_model`, `written_at`, `videos` (id, title, channel), `dropped` (reasons), `cost_usd`, `counts` (`summary`, `tags`, `chapters`, `search`, `ask`) and `caption_chars` (sum over kept videos), which Task 5 prices from.

- [ ] **Step 1: Write the failing tests** (a fake writer reply per video; no network)

```python
def test_check_keeps_only_wordings_in_the_captions(): ...
    # facts [["poke test"], ["purple dragon"]] -> one fact kept; reason names "purple dragon"
def test_describing_search_sharing_a_title_word_is_dropped(): ...
def test_chapter_part_must_open_exactly_once(): ...  # an `at` said twice is dropped
def test_short_video_gets_no_chapter_key(): ...      # duration_sec=300 -> parts == []
def test_tables_load_as_a_dataset(tmp_path):
    # tables_for(kept) written with tomlw.dumps -> dataset.load(tmp_path) succeeds;
    # each question appears as -page (route "video") and -channel (route [channel])
def test_write_fails_when_no_video_survives(tmp_path):
    # every reply unusable -> write_test_set raises ValueError("no video kept a checked key"),
    # out_dir untouched (an existing set stays)
def test_cli_prints_progress_and_done(tmp_path, capsys): ...  # with the provider served by a MockTransport
```

- [ ] **Step 2: Run** `pytest tests/test_evals_library_writer.py -q` → FAIL.
- [ ] **Step 3: Implement** `spec.py`, `writer.py`, the CLI subcommand.
- [ ] **Step 4: Run** the tests → PASS; `ruff check evals && mypy evals` clean.
- [ ] **Step 5: Commit** `Write an eval test set from a sample of the library`.

---

### Task 4: Test models on a test set

**Files:**
- Create: `backend/evals/library/run.py`
- Modify: `backend/evals/library/spec.py` (`RunSpec`), `backend/evals/__main__.py` (`library run`)
- Test: `backend/tests/test_evals_library_run.py`

**Interfaces:**
- Consumes: `Deck(..., embed_live=)`, `Setup.embed_base_url`, `tasks.TASKS`, `dataset.load(dir)` (Tasks 2, 3).
- Produces: `RunSpec`: `kind: Literal["run"]`, `setting: Literal["embedding", "background", "assistant"]`, `models: list[str]` (1 to 4), `chat_base_url`, `embed_base_url`, `embed_model: str` (the app's, for chat and Assistant runs), `judge_model: str | None`, `summary_length: str | None`, `test_set: Path`, `out: Path`.
- Produces: `SETTING_TASKS: dict[str, tuple[tuple[str, str], ...]]` = `embedding: (("search", "library"),)`, `background: (("summary", "library"), ("tags", "library"), ("chapters", "library"), ("duplicates", "builtin"), ("discovery", "builtin"))`, `assistant: (("ask", "library"), ("help", "builtin"), ("categories", "builtin"))`.
- Produces: `run_tests(spec: RunSpec, emit: Callable[[dict[str, Any]], None]) -> dict[str, Any]`, the report: `{"setting", "models", "judge_model", "test_set": <about.json>, "keys": <the test set's TOML files as text, by path>, "results": {model: {task: <the task's result dict>}}, "cost_usd": {model: float}, "seconds": {model: float}, "started_at", "finished_at"}`. Written to `spec.out` atomically.
- Produces: CLI `python -m evals library run --spec FILE` with the event lines of Task 3, a `cost` event after each model (and the judge) finishes and in a `finally` for a failed one.

Each model gets its own `Deck` over a temporary folder with the live chat client and, when `embed_base_url` differs, the live embedding client (key `HORDE_EVAL_EMBED_API_KEY`, else `HORDE_EVAL_API_KEY`); each task runs in its own `harness.scratch_library()` like `__main__._run`, on `dataset.load(spec.test_set)` or `dataset.load()` per `SETTING_TASKS`. A task that raises records `{"error": str(exc)}` for that model and task and the run goes on; a provider failure on every task of every model fails the run (exit 1, `error` event with the first message).

- [ ] **Step 1: Write the failing tests** (a small written test set from Task 3's fixtures; the provider answered by a `MockTransport` handler that returns canned summaries/tags/vectors)

```python
def test_background_run_reports_every_task_per_model(tmp_path): ...
    # report["results"]["m1"].keys() == {"summary", "tags", "chapters", "duplicates", "discovery"}
def test_report_keeps_a_copy_of_the_keys(tmp_path): ...
    # deleting the test set after the run leaves report["keys"]["queries.toml"] intact
def test_a_failing_task_does_not_stop_the_others(tmp_path): ...
def test_cost_events_are_printed_even_when_a_model_fails(tmp_path, capsys): ...
def test_keys_come_from_the_environment_only(tmp_path, monkeypatch): ...
    # the spec file holds no key; the live client sends HORDE_EVAL_API_KEY
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; ruff, mypy clean.
- [ ] **Step 5: Commit** `Test several models on a written test set`.

---

### Task 5: The cost estimate

**Files:**
- Create: `backend/app/services/model_tests/__init__.py`, `backend/app/services/model_tests/estimate.py`
- Modify: `backend/app/context.py` (`ModelTestsRuntime` on `AppContext`)
- Test: `backend/tests/test_model_tests_estimate.py`

**Interfaces:**
- Produces (`context.py`): `ModelTestsRuntime`: `wake: threading.Event`, `lock: threading.Lock`, `child: subprocess.Popen[bytes] | None = None`, `prices: dict[str, tuple[float, PriceBook]]` (by connection URL: fetched-at monotonic time, book); `AppContext.model_tests` with a `field(default_factory=...)` like the other runtimes.
- Produces: `Price(prompt_per_million: float, completion_per_million: float)`; `PriceBook = dict[str, Price | None]`.
- Produces: `Counts` (dataclass): `summary`, `tags`, `chapters`, `search`, `ask`: int; `caption_chars: int` (from a test set's `about.json`; for writing, from the sample).
- Produces: `estimate_run(setting: str, models: Sequence[str], counts: Counts, prices: PriceBook, *, judge: str | None, free: bool) -> RunEstimate`; `estimate_write(writer: str, sample_chars: int, videos: int, prices: PriceBook, *, free: bool) -> RunEstimate`.
- Produces: `RunEstimate`: `low_usd: float`, `high_usd: float`, `lines: list[EstimateLine]` (`model`, `role` = `"tested"` | `"judge"` | `"writer"`, `low_usd: float | None`, `high_usd: float | None`, `reason: str | None`).
- Produces: `prices_for(ctx: AppContext, *, embedding: bool) -> tuple[PriceBook | None, str | None]`: the provider's catalog through `provider.list_models()` / `list_embedding_models()`, cached 10 minutes on `ctx.model_tests.prices`; `(None, reason)` when the provider publishes no prices.

Tokens are characters / 4. Constants (module level, immutable) hold each job's fixed prompt tokens and usual reply tokens, measured from the evals' recordings: `PROMPT_TOKENS`, `REPLY_TOKENS` per job (`summary`, `tags`, `chapters`, `ask_route`, `ask_answer`, `judge`, `writer`), `BUILTIN_TOKENS` per built-in job (`duplicates`, `discovery`, `help`, `categories`) as (input, output) totals. Range: `low` uses them as they are; `high` multiplies input by `1.2` and output by `3.0` (a model that reasons writes more than it shows). An Ollama connection (`free=True`) is `$0` with reason "free: runs on your server". A model missing from the price book gets `None` amounts and reason "no price from this provider for this model"; `low_usd`/`high_usd` add up only the priced lines.

- [ ] **Step 1: Write the failing tests**

```python
def test_two_models_cost_twice_one(): ...
def test_judge_is_counted_once_for_assistant_runs(): ...
def test_unknown_price_is_left_out_with_a_reason(): ...
def test_ollama_is_free(): ...
def test_high_is_at_least_low(): ...
def test_reply_lengths_match_the_recordings():
    # for summary, tags, chapters, ask: median completion tokens per reply in
    # backend/evals/cassettes/<kind>/*.chat.json is within 30% of REPLY_TOKENS[kind]
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**; measure the constants with a one-off script over `evals/cassettes` (not committed) and the comparison numbers in `docs/development/ai-evals.md` for the built-in jobs without recordings. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `Estimate what a model test will cost`.

---

### Task 6: The `model_test_runs` table

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/app/migrations/versions/0040_model_test_runs.py` (autogenerated, reviewed)
- Test: `backend/tests/test_database_migrate.py` (existing; must stay green)

**Interfaces:**
- Produces: `ModelTestKind(StrEnum)`: `test_set`, `embedding`, `background`, `assistant`. `ModelTestStatus(StrEnum)`: `queued`, `running`, `done`, `failed`, `cancelled`.
- Produces: `ModelTestRun(SQLModel, table=True)`, `__tablename__ = "model_test_runs"`: `id: int | None` (pk), `kind: ModelTestKind`, `status: ModelTestStatus` (indexed), `models: str` (JSON list), `judge_model: str | None`, `writer_model: str | None`, `sample_size: int | None`, `progress_step: str = ""`, `progress_done: int = 0`, `progress_total: int = 0`, `cost_usd: float = 0.0`, `estimate_low_usd: float | None`, `estimate_high_usd: float | None`, `error: str | None`, `created_at: datetime`, `started_at: datetime | None`, `finished_at: datetime | None`.

- [ ] **Step 1:** Add the model; `cd backend && DATA_DIR=$(mktemp -d) alembic revision --autogenerate -m "model test runs" --rev-id 0040_model_test_runs`; review it (batch mode, the index, no unrelated drift).
- [ ] **Step 2: Run** `pytest tests/test_database_migrate.py -q` → PASS.
- [ ] **Step 3: Commit** `Add the model_test_runs table`.

---

### Task 7: The model-tests worker

**Files:**
- Create: `backend/app/services/model_tests/store.py`, `sample.py`, `runner.py`
- Test: `backend/tests/test_model_tests_runner.py`

**Interfaces:**
- Consumes: `ModelTestRun` (Task 6), the CLI of Tasks 3 and 4, `ctx.model_tests` (Task 5).
- Produces (`store.py`): `root() -> Path` (`get_paths().data / "model-tests"`), `test_set_dir()`, `report_path(run_id: int)`, `job_dir(run_id: int)`, `read_about() -> dict[str, Any] | None`, `read_report(run_id: int) -> dict[str, Any] | None`, `read_test_set() -> dict[str, Any] | None` (videos with their keys, for the viewer).
- Produces (`sample.py`): `MIN_CAPTION_WORDS = 300`; `pick_sample(session: Session, size: int) -> list[dict[str, Any]]` (the `SampleVideo` fields; captions through `ai_text.load_subtitle_text`, a manual track before an automatic one; round-robin over channels, newest first; skips videos whose caption file is missing or unreadable, logging at debug).
- Produces (`runner.py`): `queue_test_set(session, *, writer: str, sample_size: int, estimate: RunEstimate | None) -> ModelTestRun`, `queue_runs(session, choices: Sequence[tuple[ModelTestKind, list[str], RunEstimate | None]], *, judge: str | None) -> list[ModelTestRun]` (each run keeps its estimate's `low_usd`/`high_usd`, so the report can show actual beside estimate), `cancel(session, run_id: int) -> ModelTestRun`, `run_next(ctx: AppContext) -> bool` (runs the oldest queued job; False when none), `recover_model_tests() -> None`, `create_worker() -> BackgroundWorker` (loops `run_next`, waits on `ctx.model_tests.wake`, `on_stop` kills the child).

`run_next` marks the job `running`, writes `job_dir/spec.json` (and `sample.json` for a test set, picked at start, not at queue time), starts `[sys.executable, "-m", "evals", "library", <write|run>, "--spec", spec]` with `cwd` = the backend root (the folder holding `app/` and `evals/`), `stdout=PIPE`, `stderr` to `job_dir/stderr.log`, and an environment of `os.environ` plus the keys from the AI settings (`HORDE_EVAL_API_KEY` for chat, `HORDE_EVAL_EMBED_API_KEY` for the embedding connection, through `provider.env_key_for` and the saved keys). It reads the event lines: `progress` updates the row, `cost` adds to `cost_usd` and calls `cost_ledger.record_cost(cost=..., kind="model_test", model=...)`, `done` marks `done` (a test set is swapped in: rename the new folder over `test_set_dir()` through a `.old` folder), `error` stores `detail`. A child that exits non-zero without an `error` line stores the last 2,000 characters of `stderr.log`. The job folder is removed at the end. A run whose kind needs a test set and finds none fails with "Write a test set first".

- [ ] **Step 1: Write the failing tests** (the child is a small fake script set through a `ctx`-level override of the command, or by monkeypatching `runner.child_command`; no network)

```python
def test_run_next_marks_done_and_stores_the_report(ctx, session): ...
def test_failed_child_records_partial_cost_and_error(ctx, session): ...
    # fake child prints a cost event then exits 1 with "401 invalid key" on stderr:
    # status failed, cost_usd == event cost, a ledger row of kind "model_test", error mentions 401
def test_cancel_kills_the_child(ctx, session): ...      # fake child sleeps; cancel -> process gone within 5 s, status cancelled
def test_recover_marks_running_as_failed(ctx, session): ...
def test_jobs_run_one_at_a_time_oldest_first(ctx, session): ...
def test_keys_are_passed_in_the_environment_not_the_spec(ctx, session, tmp_path): ...
def test_pick_sample_spreads_channels_and_skips_short_captions(ctx, session): ...
def test_new_test_set_replaces_the_old_only_when_done(ctx, session): ...
```

- [ ] **Step 2: Run** `pytest tests/test_model_tests_runner.py -q` → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; every thread and child a test starts is joined or killed before it ends (conftest's autouse check).
- [ ] **Step 5: Commit** `Run model tests in a child process, one at a time`.

---

### Task 8: The API

**Files:**
- Create: `backend/app/api/model_tests.py`
- Modify: `backend/app/schemas.py`, `backend/app/main.py` (router list), `backend/openapi.json` (regenerated)
- Test: `backend/tests/test_model_tests_api.py`; `backend/tests/test_permissions.py` stays green

**Interfaces:**
- Consumes: Tasks 5 and 7.
- Produces (schemas): `ModelTestRunRead` (the row, `models: list[str]`), `ModelTestsOverview` (`test_set: TestSetSummary | None`, `defaults: ModelTestDefaults` (writer, judge, the current model and the recommended one per setting), `runs: ModelTestRunPage` with `items` and `next_cursor` through `services/pagination.py`), `TestSetSummary` (`written_at`, `writer_model`, `videos: int`, `cost_usd`, `dropped: int`), `TestSetRead` (summary + `videos: list[TestSetVideo]` with each key), `WriteTestSetRequest` (`writer_model: str`, `sample_size: int = Field(30, ge=10, le=100)`), `RunChoice` (`setting: Literal["embedding", "background", "assistant"]`, `models: list[str] = Field(min_length=1, max_length=4)`), `StartRunsRequest` (`runs: list[RunChoice] = Field(min_length=1, max_length=3)`, `judge_model: str | None`), `EstimateRequest` (`write: WriteTestSetRequest | None`, `runs: list[RunChoice]`, `judge_model: str | None`), `EstimateRead` (`low_usd`, `high_usd`, `lines: list[EstimateLineRead]` with `setting`), `ModelTestReport` (`run: ModelTestRunRead`, `report: dict[str, Any] | None`).
- Produces: the eight routes of Global Constraints, all `require_admin`. Errors: `409 model_tests_no_captions` (no qualifying video), `409 model_tests_no_test_set` (a run before any set), `409 model_tests_running` (delete of a running job), `404 model_test_not_found`, `400 model_tests_ai_off` (AI disabled or no connection), the budget guard's existing error when `cost_ledger.assert_budget_allows()` refuses (as the AI routes map `OpenRouterBudgetExceeded`). Starting a job computes its estimate (as `POST /estimate` does) and stores it on the run, then wakes the worker.

- [ ] **Step 1: Write the failing tests** (`TestClient`, the `client` fixture, a member client for 403s)

```python
def test_member_gets_403_everywhere(member_client): ...
def test_write_test_set_without_captions_is_refused(client): ...   # 409, code model_tests_no_captions, no job queued
def test_run_before_a_test_set_is_refused(client): ...             # 409 model_tests_no_test_set
def test_five_models_are_refused(client): ...                      # 422
def test_estimate_changes_nothing(client, session): ...            # no row, no file
def test_estimate_prices_from_the_catalog(client, serve_ai): ...   # OpenRouter rows with pricing -> amounts
def test_delete_running_is_refused_and_done_is_removed_with_its_file(client, session): ...
def test_report_of_a_done_run(client): ...                         # a stored report file is returned
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**; `cd backend && PYTHONPATH=. python -m app.export_openapi openapi.json`. **Step 4: Run** the file and `tests/test_permissions.py` → PASS.
- [ ] **Step 5: Commit** `Add the model tests API`.

---

### Task 9: Start the worker; ship the engine

**Files:**
- Modify: `backend/app/main.py` (`_start_workers`: `recover_model_tests()` beside the other recoveries, `registry.start(model_tests_runner.create_worker())` after the AI workers; nothing under `HORDE_E2E`, like the others)
- Modify: `Dockerfile` (`COPY backend/evals ./evals` next to `COPY backend/app ./app`), `.dockerignore` (`backend/evals/cassettes`, `backend/evals/baselines`, `backend/evals/.cache`)
- Test: `backend/tests/test_workers.py` (or the test that lists registered workers)

- [ ] **Step 1:** Extend the worker-list test to expect `model-tests`; run → FAIL. **Step 2:** Wire it; run → PASS.
- [ ] **Step 3:** The engine must run a library job without its recordings: copy `backend/app` and `backend/evals` minus `cassettes/`, `baselines/`, `.cache/` into a temporary folder and run `python -m evals library run --help` there → exit 0.
- [ ] **Step 4: Commit** `Start the model-tests worker and ship the eval engine`.

---

### Task 10: Frontend data layer

**Files:**
- Create: `frontend/src/api/modelTests.ts`, `frontend/src/queries/modelTests.ts`
- Modify: `frontend/src/api.ts` (assemble), `frontend/src/api/schema.d.ts` (`npm run gen:api`), `frontend/src/types.ts` (aliases), `frontend/src/queries/keys.ts` (or where keys live)

**Interfaces:**
- Produces: `api.modelTests.overview()`, `.testSet()`, `.writeTestSet(body)`, `.estimate(body)`, `.startRuns(body)`, `.report(id)`, `.cancel(id)`, `.remove(id)`.
- Produces: `useModelTests()` (refetches every 2 s while a job is queued or running), `useTestSet()`, `useModelTestReport(id)`, `useModelTestEstimate(body | null)` (a query keyed on the body, 400 ms debounce, `placeholderData: keepPreviousData`), mutations `useWriteTestSet`, `useStartModelTests`, `useCancelModelTest`, `useDeleteModelTest` invalidating `useModelTests`.

- [ ] **Step 1:** `npm run gen:api`; add the module and hooks; a vitest for the debounce-keyed estimate hook (`queries/modelTests.test.ts`: two quick changes make one request).
- [ ] **Step 2:** `npm run typecheck && npm test -- modelTests` → PASS.
- [ ] **Step 3: Commit** `Add the model tests client`.

---

### Task 11: The Model tests pane

**Files:**
- Create: `frontend/src/pages/settings/ai/TestsPane.tsx`
- Modify: `frontend/src/pages/settings/ai/AiTab.tsx` (`PANES` gains `{ id: "tests", label: "Model tests" }`), `frontend/src/pages/settings/types.ts` (`AiPane` adds `"tests"`), `frontend/src/pages/settings/search.ts` (+ `search.test.ts`: `firstMatchingAiPane("model tests")` → `"tests"`)

Layout (`DESIGN.md` components and spacing): a **Test set** card (written date, writer, videos, cost; **View** opens `?pane=tests&view=test-set`; **Regenerate**/**Write a test set** with a writer `ModelField`, a sample-size number field 10–100, the estimate and the sentence "Sends the captions of N sampled videos to <provider host>"); three **setting rows** (Embedding, Background, Assistant), each with up to four `ModelField` pickers (local state via `onSave`, prefilled with the current model and the recommended one from `defaults`), an **Add model** button, and **Run**; the Assistant row adds the judge picker; **Run all**; the estimate beside the buttons ("about $0.04, up to $0.07", a line per setting and per model on expand, reasons for unpriced models); the **runs list** (kind, models, status, progress `step done/total`, cost, actual vs estimate, **Open**, **Cancel** while queued/running, **Delete** when ended). Runs and writing are disabled with a reason while AI is off.

- [ ] **Step 1:** Build the pane; `npm run lint && npm run typecheck && npm test -- search` → PASS.
- [ ] **Step 2: Commit** `Add the Model tests pane to AI settings`.

---

### Task 12: The report and the test-set viewer

**Files:**
- Create: `frontend/src/pages/settings/ai/ModelTestReport.tsx`, `frontend/src/pages/settings/ai/TestSetView.tsx`
- Modify: `frontend/src/pages/settings/ai/TestsPane.tsx` (renders one of them when `?run=<id>` or `?view=test-set` is set, with a back link)

**Interfaces:**
- Consumes: `useModelTestReport(id)`, `useTestSet()`, `useAiPanes().saveModels` (through `AiPageContext`, so a new embedding model shows the existing re-embed prompt).

Report: a summary table, one column per model: each job's headline score (search: hybrid top-1/3/10; summary: facts stated; tags: subjects covered; chapters: parts found; Ask: right by the judge; built-in jobs labeled "built-in test set"), cost per 1,000 items, median seconds, total cost (and the run's estimate beside the actual), and **Use this model** (`saveModels({embed_model | chat_model | help_model: m})` by setting). Then one table per job, rows = its items (the video title or the question); a row expands to every model's output side by side (stacked under 640 px), with the key, what was found or missed, the verdict, cost and seconds. Long output clips to 12 lines with **Show all**. Outputs render as text nodes only. Viewer: each sampled video with its facts, subjects, parts, searches and questions, and the dropped list with reasons.

- [ ] **Step 1:** Build both; `npm run lint && npm run typecheck` → PASS.
- [ ] **Step 2: Commit** `Show model test reports side by side`.

---

### Task 13: End-to-end

**Files:**
- Modify: `backend/app/e2e_seed.py` (`_seed_model_tests`: an `about.json` + tables test set of two videos, one `done` background run with a two-model report whose outputs include `<b>bold</b><script>window.__pwned=1</script>` and a 20 kB answer, one `failed` run with an error)
- Create: `frontend/e2e/model-tests.spec.ts`

- [ ] **Step 1: Write the specs**: the pane lists the seeded runs; the estimate updates when a model is added (the route is answered by a `page.route` stub, since e2e has no provider); the report opens, shows both models' columns, a row expands to side-by-side outputs, `report shows model output as text` (the literal `<b>` is visible and `window.__pwned` is undefined), "Show all" reveals the long answer; the test-set view lists the dropped reasons; a member does not see the pane.
- [ ] **Step 2: Run** `cd frontend && npx playwright test e2e/model-tests.spec.ts` (with this container's wrapper config, video off) → PASS.
- [ ] **Step 3: Commit** `Cover model tests end to end`.

---

### Task 14: Docs and records

**Files:**
- Modify: `docs/settings/ai.md` (the Model tests section: what a test set is and what writing it sends, running, reading a report, costs), `docs/guides/ai-features.md` (choosing models: point at Model tests), `docs/development/ai-evals.md` (`library write|run`, the spec files, the events), `CHANGELOG.md`, `DESIGN.md` (only if the side-by-side output block is a new component), `docs/design/architecture.md` (the worker), `CLAUDE.md` (the worker list and `backend/evals` shipping in the image)
- Create: `docs/adr/0052-model-tests-on-the-users-library.md` (a written key over a grading model; a child process; shipping the engine), listed in `docs/adr/index.md` and `mkdocs.yml`

- [ ] **Step 1:** Write them; `mkdocs build --strict` → PASS.
- [ ] **Step 2: Commit** `Document model tests`.

---

### Finish

- [ ] Full gate: `E2E_SHARDS=4 scripts/check.sh --e2e` → every gate green.
- [ ] One independent review of the whole branch by an Opus reviewer that assumes it is broken, given the spec, this plan and the Review Focus; fix its findings.
- [ ] Push `claude/elegant-maxwell-g3r5mn`.
