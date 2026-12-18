# 0053: Ask and the library's categories use the model the evals found best

Status: Accepted

## Context

On OpenRouter, Horde picks the background model with two presets: Budget (`deepseek/deepseek-v4.1-flash`) and Best (`openai/gpt-5.6-luna`). Left empty, the Assistant model followed the background model, except on the former Budget preset, where Ask used `deepseek/deepseek-v4.1-flash`. So nearly every OpenRouter install answered Ask with the model chosen for summaries and tags.

The evals ([ADR 0052](0052-every-ai-feature-is-evaluated.md), [results](../development/ai-evals.md)) compared fourteen models on every job. Two findings bear on the defaults:

- **Ask:** `z-ai/glm-5.3-flash` was right on 90% of the answers by the judge and wrong on 1%, the best of the cheap models and at Budget's price. `deepseek-v4.1-flash` was 86% right, moved 11 points between runs, and answered 14% of the questions the videos do not cover instead of saying so. `gpt-5.6-luna` (Best) was 83% right and gave the most wrong answers of the stronger models.
- **The library's categories:** one request per refresh asks for 8 to 15 categories, each pointing to 3 to 8 sample videos. `deepseek-v4.1-flash` proposed 15 to 36 categories, mostly with one example, so Horde dropped most of them as guesses and left half the library in none. The models fit for Ask made 13 to 16 well-backed categories and filed 82% to 84% of the library on average. The sample is 40 to 150 videos however large the library is, so the test library is the same size of task: this is the model ignoring the format, not too little to work from.

## Decision

- **An empty Assistant model on OpenRouter is `z-ai/glm-5.3-flash` while the background model is a preset** (Budget, Best, or the former Budget `google/gemini-2.5-flash-lite`): `help_model.default_model`, mirrored by the settings page's `assistantDefaultModel`. A background model someone picked themselves still answers Ask too, as before.
- **The categories refresh asks the Assistant model**, as Ask does, read as saved (`help_model.configured_model()`): a background job never picks or pulls a bigger local model the way an Ask request may (`help_model.assistant_model()`). The background model keeps the jobs that run for every video, where `deepseek-v4.1-flash` scored best and costs least.

**Rejected:** a model setting for each job. It would give the administrator four or five model choices where two do: every job of the background model is easy for a cheap model, and the one that is not (categories) asks for the same thing Ask does, a model that keeps to a format over a long prompt. **Rejected:** making `glm-5.3-flash` the Budget background model. It is no better on the per-video jobs, misplaced one chapter change and wrote over-long chapter titles, and costs a third more there. **Rejected:** moving Ask off a background model someone chose. They picked it, and it may be a stronger model than the default.

## Consequences

- OpenRouter installs on a preset answer Ask, and invent categories, with `glm-5.3-flash` from the next request; the settings page shows it as the Assistant default. Its price per answer is about Budget's, and a categories refresh is one request.
- A model that is set for the Assistant now also writes the categories, so a dear Assistant model makes each refresh cost what one long Ask answer costs.
- The default is an eval result: when a later model does better, re-run `python -m evals compare --assistant-models ... --runs 3` and change `OPENROUTER_ASSISTANT_MODEL` with this record.
