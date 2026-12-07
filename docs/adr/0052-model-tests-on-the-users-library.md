# 0052: Model tests run the evals on the user's own library

Status: Accepted

## Context

The evals ([ADR 0049](0049-ai-quality-is-measured-on-a-golden-set.md), [ADR 0050](0050-every-ai-feature-is-evaluated.md)) score models on a made-up library, on OpenRouter. An administrator choosing models wants the same answer for their own videos, their provider and the models they can reach, and wants to see the cost first. The evals' golden set is hand-written: every key (a fact a summary must state, where a chapter starts, the video a search must find) is known to be right. A user's library has no such keys.

Three ways to score a model on a library without hand-written keys:

- **A strong model writes the keys once**, they are checked against the captions, and every run is scored against them with the evals' own scoring.
- **A strong model grades every output** directly, with no keys.
- **Generate an HTML report** instead of a page in the app.

## Decision

- **A written key, checked, over a grading model.** A strong model (by default `openai/gpt-6.1-terra` on OpenRouter) reads the captions of a sample of the library (30 videos by default) once and writes keys in the golden set's own format. Each key is then checked mechanically against the captions, and whatever fails is dropped with its reason, so a model is never marked wrong against a wrong key. Grading every output instead would pay the strong model for every output of every model on every run, drift between runs, and could not score search at all. Only Ask, whose answers are free text, is graded by a model (the calibrated judge, `openai/gpt-6-luna`).
- **A run tests one setting** (embedding, background or Assistant) with up to four models; jobs that need no library (the duplicate check, Recommended's searches, questions about Horde, categories) run on the built-in golden set and are labeled so.
- **The engine runs as a child process** (`python -m evals library write|run --spec FILE`), started by a `model-tests` worker one job at a time. The app never imports `evals`: the engine builds its own scratch library and settings, which must not touch the live ones, and a child can be killed cleanly on cancel or shutdown. Provider keys reach it through its environment only. Progress and each request's cost come back as JSON lines, so the cost ledger is written as money is spent.
- **The engine ships in the image** (`backend/evals`, without its recordings and baselines).
- **The report is a page in the app** (Settings → AI → Model tests), so it follows the themes, works on a phone, shows model output as text only, and can save a model through the existing model saving (and the re-embed prompt). It keeps a copy of the keys it was scored against.
- **The cost is estimated before anything starts**, from the provider's published prices and the evals' recorded reply lengths, and shown as a range.

**Rejected:** a grading model for every output (above). **Rejected:** an HTML file as the report: it would not follow the themes, could not apply a model, and would put untrusted model output in a standalone page. **Rejected:** running the engine in the app process: it swaps settings and seeds a library, which would race the live ones.

## Consequences

- An administrator can compare models on their own videos for cents a run, after a one-time test set of about $0.20 to $0.60 on OpenRouter; the captions of the sampled videos go to the provider, which the form says before writing.
- The image is larger by the eval engine and its golden set (a few hundred kilobytes); `backend/evals` is now product code as well as a contributor tool, so a change to it can break Model tests ([AI evals → On a user's library](../development/ai-evals.md#on-a-users-library)).
- Scores on a user's library are only as good as its keys: a key the writer got wrong but the checks could not catch scores every model alike, and a library with few captioned videos gives a small test set.
- The cost estimate leans on recorded reply lengths and published prices; a provider that publishes none shows no estimate.
