# Contributing to Horde

Thanks for helping. Horde is maintained by one person, and outside help is welcome.

## Ways to help

- **Bugs and ideas**: open an [issue](https://github.com/jm-connell/horde/issues/new/choose). The templates ask for what is needed to reproduce a bug.
- **Questions**: ask in [Discussions](https://github.com/jm-connell/horde/discussions). The [FAQ](docs/reference/faq.md) and [troubleshooting](docs/ops/troubleshooting.md) may already answer it.
- **Security problems**: do not open a public issue. Follow [SECURITY.md](SECURITY.md).
- **Pull requests**: welcome. For anything bigger than a small fix, open an issue first so we agree on the approach and your effort is not wasted. The maintainer decides what is merged and may decline a change that does not fit the direction of the project, however well it is made.

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

AI-assisted contributions are fine; Horde is itself built that way ([how Horde is built](docs/design/vibecoded.md)). They are held to the same tests and review as any other change, and you are responsible for what you submit.

## Licensing of contributions

Horde is released under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). By submitting a contribution (a pull request, a patch or anything else sent to the project), you confirm that:

1. You wrote it, or you otherwise have the right to submit it.
2. You license it to the project under the project's licence, the AGPL-3.0.
3. You grant the maintainer (jm-connell) a perpetual, worldwide, non-exclusive, royalty-free, irrevocable licence to use, modify, sublicense and relicense your contribution under any licence terms, including a future change of the project's licence.

You keep the copyright in your contribution. The reason for the last point is practical: it lets the project change its licence later without having to track down every contributor to ask for permission.

## Quality gates are mandatory

CI runs every gate on your pull request, and a red gate blocks the merge. Before you push, run the lint, format and type checks of each side you touched and the tests your change affects (`pytest` files, Playwright specs). You do not need to run the whole suite locally as well; when you want to, one script does it:

```bash
scripts/check.sh          # ruff, mypy, lock check, pytest, eslint, prettier, tsc, vitest, vite build, mkdocs
scripts/check.sh --e2e    # ...plus the Playwright browser suite
```

Setup and per-gate commands are in [docs/getting-started/testing.md](docs/getting-started/testing.md); the local environment is described in [docs/getting-started/local-dev.md](docs/getting-started/local-dev.md).

Auto-fix helpers: `ruff check --fix . && ruff format .` (in `backend/`) and `npm run lint:fix && npm run format` (in `frontend/`).

## Commit style

- Small, logical commits, one concern each.
- Imperative subject under 72 characters (`Fix queue pause restore`), body explains why.
- Keep mechanical reformatting separate from behaviour changes, and add its commit to `.git-blame-ignore-revs`.

## Tests

- Prefer end-to-end coverage: Playwright specs in `frontend/e2e/` and FastAPI `TestClient` tests in `backend/tests/` exercise real behaviour. Add narrow unit tests for bug regressions and pure logic. Every bug fix updates or adds a test that fails without it.
- Tests must pass in any order. Do not skip or weaken tests; fix the isolation problem instead.
- The suite must stay offline: no calls to YouTube, OpenRouter or Ollama.

## Code

- No silent `except: pass`. Log the exception (`logger.debug` / `logger.warning` with `exc_info=True`), or catch the narrowest type and handle it. `tests/test_code_conventions.py` enforces this.
- Every `noqa` / `eslint-disable` needs a reason.
- New API endpoints declare response models. Schema changes are Alembic revisions in `backend/app/migrations/versions/` (see [docs/design/sqlite-and-migrations.md](docs/design/sqlite-and-migrations.md)), and API changes regenerate `backend/openapi.json`.
- Update the docs, README and `.env.example` when behaviour or configuration changes.

More detail for AI coding agents and humans alike is in [CLAUDE.md](CLAUDE.md). The system map is [docs/design/architecture.md](docs/design/architecture.md); the reasons behind the big choices are in [docs/adr/](docs/adr/index.md).
