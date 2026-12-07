# 0053: Compare models opens in a Basic view that recommends the cheapest model near the best

Status: Accepted

## Context

Model tests ([ADR 0052](0052-model-tests-on-the-users-library.md)) gave an administrator every choice (the test set, its writer and sample, a run per setting, the judge) and a report with a score per job. To answer the question they came with, which model to use for each setting, they had to read every report and weigh the scores against the costs themselves. The pane was renamed **Compare models**, after that question.

Three ways to turn a run into one answer per setting:

- **The best mean score**, cost ignored.
- **A score per dollar**, which favors free and near-free models whatever their quality.
- **The cheapest model within a margin of the best score.**

## Decision

- **Basic is the default view, Advanced is a switch** the browser remembers. Basic shows each setting's models as chips (the model in use and the recommended one prefilled), one **Start** with the estimated cost, and a card per setting from its latest finished run. Advanced is the former pane.
- **Start writes the test set first when there is none**, in the same request (`POST /api/model-tests/runs` with `write`), from 30 videos with the default writer and judge. The runs queue behind the write and are estimated on its sample, as if every key the writer is asked for passed its checks: the most that set can hold.
- **A model's score is the mean of its job scores.** A job it failed counts as 0, and a job some model has no score for is left out, so every model is scored on the same jobs.
- **The recommendation is the cheapest model within 5 points of the best score.** A gap that small on a sample of 30 videos is within its noise, and the price difference is not. Costs within 10% of the cheapest count as the same (models priced alike cost a little more or less by their replies' length or the provider OpenRouter picks), and among those the higher score wins, then the model in use. When a model's cost in that group is unknown, the best score wins. Nothing is recommended when every score is 0.
- The same card heads each run's full report, so both views say the same thing.

**Rejected:** the best score alone, which recommends a model costing several times as much for a difference the sample cannot measure. **Rejected:** a score per dollar, which recommends a free model that is clearly worse.

## Consequences

- An administrator can compare models in two clicks and gets one answer per setting, with the reason in a sentence ("About as good as X (81% vs 84%), for $0.04 instead of $0.12.").
- The 5-point margin is a judgment, not a measurement; a library where small differences matter more can still read the scores per job in the full report.
- Basic hides the writer, the sample and the judge; changing them needs Advanced.
