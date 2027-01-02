# Automated testing

Horde’s regression safety net is **fast, offline, and GitHub-hosted**. The goal is to catch breaks in library/API contracts, download-queue state, settings persistence, and the production image **before a merge**, and again whenever you push a large change.

This is not a substitute for playing a real video on your LAN. The player still has a short [manual smoke checklist](../reference/video-player-smoke.md).

## What to automate (and what not to)

| Layer | Tool | Runs in CI? | Protects |
|-------|------|-------------|----------|
| **Lint, format & types** | `ruff check`, `ruff format --check`, `mypy` (backend); ESLint, Prettier, `tsc --noEmit` (frontend) | Yes | Unused code, unsafe patterns, type errors (optional ids, wrong return types), hook-dependency and accessibility mistakes, style drift |
| **Backend unit** | pytest against services (paths, URL clean, queue, settings clamps, yt-dlp error kinds, migrations, `update.sh` env/mount helpers) | Yes | Logic that used to regress without an HTTP server |
| **Backend API** | pytest + FastAPI `TestClient` on a temp SQLite + temp `DOWNLOADS_DIR` | Yes | Library, review, playlists, settings, download enqueue (yt-dlp stubbed), Range streaming |
| **AI quality** | pytest replaying recorded model answers over a golden set (`backend/evals/`) | Yes | Search finding the right video, summaries stating the facts, tags, chapters, the duplicate check, Recommended's searches and Ask answers; fails when a result moves ([AI quality evals](../development/ai-evals.md)) |
| **Frontend unit** | Vitest (node) | Yes | Formatters, presets, catalog progress copy, URL helpers |
| **Frontend build** | `tsc -b && vite build` | Yes | Type errors and a broken production bundle |
| **Browser UI** | Playwright (Chromium) against the built SPA + FastAPI | Yes | Nav, library, history, download form, playlists, import, watch chrome, Shaka DASH and HLS playback and captions (tiny inline media), settings, setup wizard, 404 and error boundary, service-worker update prompt, axe accessibility scan of every main page |
| **Wiki** | `mkdocs build --strict` | Yes | Broken nav / missing Markdown pages |
| **Container** | `docker build` of the repo `Dockerfile` | Yes | The TrueNAS/Dockge artifact (frontend + wiki + Python image) |
| **Player decode / Cast** | Manual | No | Real YouTube DASH/HLS in Shaka, mini-player reparenting, Cast, iOS — still [manual](../reference/video-player-smoke.md) |
| **Live YouTube / Ollama** | Not in CI | No | Bot checks, cookies, GPU models — flaky and network-bound |

CI **must not** call YouTube, OpenRouter, or a real Ollama. Download tests stub `extract_preview`; AI enqueue is a no-op; the AI quality gate replays answers recorded from a model earlier. Playwright sets `HORDE_E2E=1`, which skips background workers, returns a synthetic download preview, and refuses to dispatch yt-dlp. That keeps the suite deterministic and offline.

!!! tip "Write a test when you fix a bug"
    If something broke in production (queue pause, device downloads, progress expiry, settings merge, update wiping host paths), add a pytest or Vitest case next to the fix. The existing files under `backend/tests/` and `frontend/src/**/*.test.ts` are the pattern.

## Quality gates (`scripts/check.sh`) { #quality-gates-scriptscheck-sh }

CI runs every gate on each pull request, so you do not have to run them all first. Before you push, run the lint, format and type checks of each side you touched and the tests your change affects ([commands](#local-commands)), then let CI run the rest.

To run everything yourself (a change that reaches everywhere, or a failure that only shows in a full run), one script runs the gates in the order CI does and prints a summary:

```bash
scripts/check.sh          # backend + frontend + docs gates
scripts/check.sh --e2e    # also run the Playwright suite
E2E_SHARDS=4 scripts/check.sh --e2e   # ...as four parallel shards (much faster)
```

| # | Gate | Command (run by the script) |
|---|------|-----------------------------|
| 1 | Backend lint | `ruff check .` in `backend/` |
| 2 | Backend format | `ruff format --check .` in `backend/` |
| 2b | Backend types | `python -m mypy` in `backend/` (configuration in `pyproject.toml`; zero errors) |
| 2c | Python lock file | `python scripts/check_requirements_lock.py` (`backend/requirements.lock` satisfies `requirements.txt`; see [Dependencies](../development/dependencies.md)) |
| 3a | API schema | `python -m app.export_openapi --check openapi.json` in `backend/` (regenerate with `... openapi.json` when you change the API) |
| 3 | Backend tests | `PYTHONPATH=. pytest -q -n auto --durations=20` in `backend/` (pytest-xdist, one worker per CPU; lists the 20 slowest tests) |
| 3b | API types | `npm run gen:api:check` in `frontend/` (regenerate `src/api/schema.d.ts` with `npm run gen:api` after regenerating `openapi.json`) |
| 4 | Frontend lint | `npm run lint` (ESLint, zero warnings) |
| 5 | Frontend format | `npm run format:check` (Prettier) |
| 6 | Types | `npm run typecheck` (`tsc --noEmit`) |
| 7 | Frontend tests | `npm test` (Vitest) |
| 8 | Production bundle | `npm run build` |
| 8b | Desktop shell | `npm run lint`, `npm run format:check`, `npm run typecheck` and `npm test` in `desktop/` (needs `npm ci` there first) |
| 9 | Wiki | `mkdocs build --strict` (skipped when mkdocs is not installed) |
| 10 | Browser UI (`--e2e` only) | `npx playwright test`, or `scripts/e2e-shards.sh` with `E2E_SHARDS` > 1 |

Every gate runs even if an earlier one fails, so you see all problems at once; the exit status is non-zero if any failed. Set `PYTHON=/path/to/venv/bin/python` to choose the interpreter (default: `.venv/bin/python` if present, else `python3`).

Auto-fixers: `ruff check --fix . && ruff format .` in `backend/`, `npm run lint:fix` and `npm run format` in `frontend/`.

Tool configuration lives in `backend/pyproject.toml` (ruff, mypy) and `frontend/eslint.config.js` / `frontend/.prettierrc`. `mypy` is a gate: zero errors, with `check_untyped_defs`, `warn_return_any`, `warn_redundant_casts`, `strict_equality` and `warn_unused_ignores` on. Every `# noqa`, `# type: ignore[code]` and `// eslint-disable` must carry a reason (mypy allows free text only after a second `#`: `# type: ignore[attr-defined]  # why`). Typing notes for SQLModel code: class attributes such as `Video.id` are typed as their Python values, so wrap them in `col()` when building SQL expressions (`col(Video.id).in_(ids)`), and use `require_id(row)` for a primary key that is known to be set.

!!! note "Playwright browser path"
    By default Playwright uses the Chromium that `npx playwright install chromium` fetches (CI does this). On a machine with a preinstalled browser that does not match the pinned Playwright version, set `PW_CHROMIUM_EXECUTABLE=/path/to/chrome`. Set `E2E_APP_PORT` / `E2E_SETUP_PORT` (defaults 8091 / 8092) to run several suites side by side: a run's server data (`e2e/.runtime/<mode>-<port>`) and saved sign-ins (`frontend/e2e/.auth/<port>`) are keyed by port, so runs in one checkout do not collide.

!!! tip "Parallel shards"
    Within one run the suite is serial (one seeded server, reset before every test), which takes about half an hour. `scripts/e2e-shards.sh` splits it into `E2E_SHARDS` (default 4) Playwright `--shard` runs at once, each with its own ports from `E2E_PORT_BASE` (default 8091: shard *i* uses 8091 + 2(*i*−1) and the next port). Logs go to `frontend/test-results/shard-<i>.log`; extra arguments go to Playwright (`scripts/e2e-shards.sh e2e/watch.spec.ts`). Build the SPA first.

## Local commands

Same commands GitHub Actions runs (`scripts/check.sh` wraps them).

Backend (from `backend/`, venv with `requirements.txt` + `requirements-dev.txt`):

```bash
pip install -r requirements.txt -r requirements-dev.txt   # again after it changes: -n needs pytest-xdist
ruff check . && ruff format --check . && mypy
pytest -n auto              # whole suite, one worker process per CPU
pytest tests/test_x.py      # one file: serial is faster than starting workers
```

Frontend:

```bash
cd frontend
npm ci   # or npm install
npm run lint && npm run format:check && npm run typecheck
npm test
npm run build
```

Browser UI (from `frontend/`, after the Python deps above are installed). `npm run e2e` builds the SPA, then Playwright serves it with `e2e/serve.py` on ports 8091 (seeded library) and 8092 (setup wizard). `npm run e2e:run` skips the build when `frontend/dist` is already current.

```bash
cd frontend
npx playwright install chromium
npm run e2e
```

Two Playwright projects run the app specs: `app` (desktop Chrome, every spec) and `mobile` (Pixel 7 profile on Chromium, running the navigation, library, watch and offline specs). The seeded media is VP9 in MP4, which every Chromium build can decode (H.264 needs proprietary codecs, so it is not used). `a11y.spec.ts` runs axe-core over the main pages and fails on serious or critical violations. `a11y-states.spec.ts` does the same for states reached by interaction (an open playlist, the user editor).

`custom-css-network.spec.ts` checks the custom CSS policy in the browser: every vector in `src/customCssSanitize.vectors.json` and the 3000 seeded inputs built from `src/customCssSanitize.corpus.json` (`src/customCssCorpus.ts`, shared with the Vitest property test) are sanitized by the frontend sanitizer and, through `E2E_PYTHON`, the backend one, then applied in iframes as a whole stylesheet, a background image, generated content and a web font. The page comes from a stub origin without the app's CSP and a catch-all route answers every request, so a request to any other host fails the test and names the input; each page of frames also loads an unsanitized canary that must be caught, and a positive-control test feeds raw `url(https://evil.example/...)` through the same harness. When you add a sanitizer vector, it is covered here automatically.

`HORDE_E2E=1` erases the data and media folders at start and on every reset, so Horde only accepts it when both folders hold a `.horde-e2e-runtime` marker file. `e2e/serve.py` writes it into the throwaway folders it creates (a launcher of your own calls `app.e2e_mode.mark_test_runtime(data, downloads)`); without the markers Horde refuses to start and deletes nothing.

Two e2e-only endpoints exist while `HORDE_E2E=1`: `POST /api/e2e/reset` restores the seeded library before every test, and `POST /api/e2e/bulk-videos?count=N` adds filler videos so a spec can cross the library's cursor page boundary (`library-paging.spec.ts`). Specs that sign in or out should do so from a fresh context: the seeded accounts' sessions are shared by every spec and survive resets.

Wiki (from the repo root):

```bash
pip install "mkdocs-material>=9.5,<10"
mkdocs build --strict
```

Desktop shell (from `desktop/`, Node 24 or newer):

```bash
cd desktop
npm ci
npm run lint && npm run format:check && npm run typecheck
npm test                   # Vitest: the shell's own logic
npm run e2e                # builds the shell, then Playwright starts the real Electron app and server
```

`npm run e2e` runs the shell unpackaged against the repository's own Python (`.venv/bin/python`, or `HORDE_DESKTOP_PYTHON`) and a temporary home (`HORDE_DESKTOP_HOME`), so it never touches your real Horde folders. Set `HORDE_DESKTOP_HEADLESS=1` to run Electron with no display on a machine with a desktop session open. To test an installer build instead, point `HORDE_DESKTOP_APP` at the packaged program. Packaging runs in CI, not in `scripts/check.sh`, but you can do what the workflow does on your own system (use your own target: `win32-x64`, `darwin-arm64` or `linux-x64`), after building the web UI (`frontend/dist`) and the wiki:

```bash
python desktop/scripts/fetch_vendor.py --target linux-x64
pip install uv==0.13.1   # the version desktop-build.yml uses
python desktop/scripts/build_runtime.py --target linux-x64 --version 0.0.0-dev --sha "$(git rev-parse HEAD)" --web frontend/dist --wiki <wiki-build-dir>
cd desktop && npm ci && CSC_IDENTITY_AUTO_DISCOVERY=false npm run dist -- --publish never
HORDE_DESKTOP_APP="$PWD/release/linux-unpacked/horde" npx playwright test
```

Optional full image (slow; matches Dockge):

```bash
docker build -t horde:local .
```

`./start.sh` is for interactive UI work, not for this suite. Tests create their own temp data dirs and never touch `./data` or `./downloads`.

## GitHub Actions (runs on pull requests and `main`)

The workflow file is `.github/workflows/ci.yml`. It runs on:

| Event | When |
|-------|------|
| **`push`** | Pushes to `main` only (other branches are tested through their pull request) |
| **`pull_request`** | Opening or updating a PR (including forks) |
| **`workflow_dispatch`** | **Actions → CI → Run workflow** after a large local change if you want a fresh run without a new commit |

Jobs (parallel): **backend** (pytest), **frontend** (Vitest + production build), **e2e** (Playwright against the built SPA, split into four `e2e (n/4)` shard jobs that each start their own servers; the `e2e` job only reports whether all four passed), **docs** (MkDocs `--strict`), **image** (`docker build` of the single-container app).

The **Desktop** workflow (`.github/workflows/desktop.yml`) runs on the same events and has three parts: the backend suite on **Windows and macOS** (CI runs it on Linux), the shell's lint, format, types and unit tests (**Shell checks**), and a full build (`desktop-build.yml`, shared with the Release workflow) that packages the app on Windows, macOS and Linux, starts the bundled server and the YouTube helper, starts the build on a data folder made by the previous release (the upgrade smoke test), and drives the packaged app with Playwright: the window, the tray, a second launch, quitting, and that no server is left behind. On a pull request the macOS jobs are left out: GitHub often has no Mac free for them. They run on `main`. Its other jobs are required checks ([release process](../development/release-process.md#recommended-branch-protection-repository-owner)).

A red X on the commit or PR means “do not merge until it is green.” Open the failed job log; pytest and Vitest names map to files under `backend/tests/` and `frontend/src/`.

### After large changes

1. Push the branch (CI starts automatically).
2. Or, with no new commit, use **Run workflow** on the branch.
3. For player/CSS/Shaka work, also walk through the [video player smoke checklist](../reference/video-player-smoke.md) on your LAN.

### Optional: block merges until CI is green

On GitHub: **Settings → Branches → Add branch protection rule** for `main`.

- Require a pull request before merging (if you want that workflow)
- **Require status checks to pass**: `backend`, `frontend`, `e2e` (the shard roll-up, not the `e2e (n/4)` jobs), `docs`, `image`

Without protection, CI still **runs and reports**; it just will not physically stop a merge. For a homelab repo that is often enough if you glance at the checks.

## Adding coverage

Prefer **API tests** for anything the UI calls (`/api/videos`, playlists, settings, downloads). Use the `client` and `add_video` fixtures in `backend/tests/conftest.py` — they spin a FastAPI app with the real routers, a throwaway SQLite file, and **no** scanner/AI/catalog worker threads. Each test gets a fresh `AppContext` over a temp directory (the `tmp_dirs` fixture activates it); services read paths and the engine through it, so nothing needs patching per module. See [Application context](../design/app-context.md).

```python
def test_example(client, add_video):
    video = add_video(title="Clip", channel="Alpha")
    body = client.get(f"/api/videos/{video.id}").json()
    assert body["title"] == "Clip"
```

Stub outbound work with `monkeypatch` (see `test_api_downloads.py` for `extract_preview`); a test that opens a connection to another machine fails. Do not start uvicorn or Vite inside pytest.

The suite runs under pytest-xdist (`-n auto`), so tests are spread over several worker processes in no fixed order. Each worker has its own process-wide state (queues, caches, the active `AppContext`) and its own `tmp_path` root, so a test must not depend on another having run first, must write only under `tmp_path`, and must not bind a fixed port. A thread a test starts must end before the test does: `tmp_dirs` stops the download and ffmpeg queues and `_join_background_workers` drains the sprite pool, and a thread still running then fails the test. If a test fails only in parallel, rerun its file serially, then the whole suite with `-n 4`, to tell an ordering dependency from a timing one; fix the isolation rather than pinning the test to one worker.

Download tests use a stand-in for yt-dlp (`tests/ytdlp_fakes.py`). Horde runs yt-dlp with `ignoreerrors`, so a failure is **logged and the call returns**; nothing is raised. The stand-in does the same: keep it so, or a test passes on an error handler that never runs. `tests/test_download_real_ytdlp.py` runs the real yt-dlp against a site on the test machine; put anything there that depends on how yt-dlp itself behaves.

`tests/test_background_requests.py` runs every background worker through a simulated day with nobody using Horde, once each while YouTube answers, says everything is gone, and refuses, and counts the requests that would leave the machine. A new worker needs a budget there (or a place in `NO_REQUESTS`). When it fails, look for a retry without a back-off, an item never marked as tried, or a redirect on every read; raise a budget only for requests somebody needs.

What a test should assert: an outcome a user or API client can see (a response, a stored row, a file, a screen), through the highest layer that reaches it: Playwright for UI behaviour, `TestClient` for API behaviour, a unit test for pure logic with edge cases no end-to-end test feeds in and for race regressions. Fake the outside world at its edge (yt-dlp, ffmpeg, the AI provider via `serve_ai`, YouTube pages), not Horde's own services. Avoid tests that only check a mock was called, compare a constant with its own literal, or repeat another test's assertion one layer down. Before keeping a new test, break the line it protects and watch it fail.

Frontend: colocate `*.test.ts` next to the pure helper. Vitest is configured with `environment: "node"` — keep it for formatters, URL parsing, and layout math. Page chrome belongs in `frontend/e2e/` (Playwright), which drives the production bundle and must stay offline.

## Related

- [Local development](local-dev.md)
- [Video player smoke checklist](../reference/video-player-smoke.md)
- [API overview](../architecture/api-overview.md)
- [Architecture overview](../architecture/overview.md)

## Benchmarks

`backend/scripts/bench_library.py` builds a throw-away library (10 000 videos and 60 000 embedding chunks by default) and prints median timings for keyword search, tag filters, tag listings, YouTube id lookup and vector search. Run it from `backend/` with `PYTHONPATH=. python scripts/bench_library.py`; it never touches your real `DATA_DIR`. Use it before and after changing a query in `services/library.py` or the vector search.
