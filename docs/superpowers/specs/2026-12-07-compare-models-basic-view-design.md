# Compare models: Basic view and wording

Approved in conversation on 2026-12-07 ("Judge" kept instead of "Grader").

## Why

The model tests' results read awkwardly ("Judge says: right.", "Ask graded by
X" on the run) and the pane asked an administrator to make every choice and
weigh every score. They want to pick models, see the cost, and be told which
to use.

## Goals

- Rename the pane **Compare models**; `?pane=tests` stays.
- **Basic** (default) and **Advanced** (a switch the browser remembers).
- Basic: per setting, chips for the models to test, the one in use and the
  recommended one marked and prefilled, each removable, **+ Add** for more
  (up to four). One **Start** with the estimated cost. With no test set,
  Start writes one first (30 videos, default writer and judge).
- A card per setting from its latest finished run: which model to use and
  why, each model's score and cost, **Use**, **Full report →**. The same
  card heads the full report.
- Recommendation: the cheapest model within 5 points of the best mean score
  (costs within 10% of the cheapest count as the same);
  a failed job counts as 0; jobs some model lacks are left out; unknown cost
  in that group means the best score wins; ties go to the model in use.
- Advanced is the old pane after a wording pass: "Judge: X" on the report's
  Ask section, no judge or writer line on the run, shorter labels.

## Non-goals

- No new scoring, no change to how runs or test sets work.
- No server-side recommendation: the report already has every number.

## Approaches

- **Recommend in the browser from the report (picked).** The scores and costs
  are in each report; one pure function (`recommend`) serves both views.
- Recommend on the server and store it on the run: a schema change for a
  value that is cheap to compute and whose rule may change.
- A separate wizard page: a second route for what is one pane with a switch.

## Decided by me

- The 5-point margin, and Start writing the test set in the same request
  (`write` on `POST /api/model-tests/runs`) so the runs are estimated on its
  sample (`Counts.planned`).
- See [ADR 0053](../../adr/0053-compare-models-recommends-the-cheapest-near-the-best.md).
