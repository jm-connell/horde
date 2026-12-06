# 0048: AI quality is measured on a golden set, replayed from recordings

Status: Accepted

## Context

The AI code had hundreds of tests, all with a stubbed provider. They prove that search runs and that a summary is saved. None says whether search finds the right video or whether a summary is true to the captions, so a change to a prompt, to the text that is embedded, to a similarity cut-off or to the ranking could make results worse with every test green. Choosing an embedding model was a guess for the same reason: nothing compared two of them on the same questions.

Measuring quality needs a model, and CI must not call one: it costs money, needs a key that pull requests from forks cannot have, and answers differ from run to run.

## Decision

- **A golden set** in `backend/evals/data/`: a made-up library of videos (titles, descriptions, tags, captions), searches that name the videos that answer them, and for some videos the facts a summary must state. All of it is invented, so it can be committed and published.
- **Every search runs three ways** through the real code: keywords only, the embedding model's own ranking, and `hybrid_search` as a user gets it. The second shows the model, the third shows Horde with that model, and the gap is what Horde's own rules cost.
- **Model answers are recorded once and replayed.** A recording answers in place of the provider's HTTP client (`evals/cassette.py`): vectors by a hash of the text and the request that carried it, chat replies by a hash of the request. The recordings of the gated models are committed (`evals/cassettes/`), so the evals run offline in CI in a few seconds.
- **The gate is exact.** `tests/test_ai_quality.py` replays each recording and the result, down to each query's ranks, must equal the committed baseline (`evals/baselines/`). An intended change is made by `python -m evals check --update`, which refuses any lower score unless told to accept it. The baseline is in the diff, so a reviewer sees which searches moved.
- **A request the recording lacks fails the run.** Changing what a model is sent (a prompt, the embedding document, chunking) makes the recording stale; `python -m evals record` asks a live provider for the new requests only.
- **`python -m evals compare`** runs any model on an OpenAI-compatible endpoint over the same set, for choosing one. Those recordings are not committed.

Guide and current results: [AI quality evals](../development/ai-evals.md).

**Rejected:** a threshold gate ("top 3 must stay above 90%"). A change could lose several searches and stay above the line, and nobody would be told which. **Rejected:** a small embedding model running in CI. It would add a model download and a heavy dependency to every run, and would measure a model no install uses. **Rejected:** a nightly job against the live provider. It needs a secret, costs money on a schedule and reports a regression a day late with no commit to blame; it can be added later for provider drift, which replay cannot see. **Rejected:** a second model grading the summaries. It would make the gate's verdict depend on another model's mood; wording checks against an answer key are crude but repeatable.

## Consequences

- A change that moves a search result or a summary score cannot merge unnoticed, and the commit that makes it carries the evidence.
- A change to a prompt or to the embedded text needs a provider key to re-record (well under a cent). A contributor without one cannot finish such a change alone.
- The gate measures Horde's code against a fixed model answer. It does not notice a provider changing a model behind the same name. `record` only asks for what a recording lacks, so finding that out means deleting the recording and recording again.
- A committed recording is about 1 MB per embedding model at 1,536 dimensions, and each re-record adds that much to the repository's history. One embedding model and one chat model are gated.
- The set is small (65 videos) and synthetic. It separates a weak model from a good one and shows what Horde's cut-offs cost, but the strongest models all score near the top, and real libraries have many more near-duplicates. It grows by adding searches that failed in real use.
- The first run showed that the similarity cut-off in search (0.35) suits no model well: it drops right answers with OpenAI's models and filters nothing with Gemini's or Mistral's. That is recorded in the guide and left for its own change.
