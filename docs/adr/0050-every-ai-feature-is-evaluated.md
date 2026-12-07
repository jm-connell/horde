# 0050: Every AI feature is evaluated, and Ask answers are also graded by a checked judge

Status: Accepted; the two graders are superseded by [0054](0054-the-judge-alone-scores-the-assistants-answers.md), where the judge alone scores

## Context

[ADR 0049](0049-ai-quality-is-measured-on-a-golden-set.md) measured search and summaries. Horde uses a model for much more, and through three settings: the embedding model, the chat model (summaries, tags, chapters, the duplicate check, Recommended's searches, the library's categories) and the Assistant model (Ask over channels, over one video, and about Horde itself). A model picked for its summaries could tag poorly or call two different videos the same, and nothing would say so. Ask was the largest gap: it routes a question, searches, hands the model excerpts and expects a cited answer, so a bad answer can come from any of four places.

Ask answers are also free text. A list of wordings a right answer must contain is repeatable, but it fails an answer that says the right thing in words the key does not know, and passes one that names the right facts and then adds a wrong one.

## Decision

- **One eval for each feature, through the app's own code.** `evals/tasks.py` lists them: `search` (which now also scores related videos), `summary`, `tags`, `chapters`, `duplicates`, `discovery`, `categories`, `ask`, `help` and `judge`. Each belongs to the setting it tests, so `compare --chat-models` runs every job of the chat model and `--assistant-models` every job of the Assistant.
- **Every key is something a person can check by reading the golden set.** The subjects a set of tags must cover, the words at which a video changes subject, the verdicts a person would accept for two library entries, the facts an Ask answer must state and the videos that hold them, the button a right answer about Horde offers.
- **Ask is scored where it can fail.** For each question: where it was sent, whether search found the videos that hold the answer, whether the facts were in what the model was given, whether the model stated them, and what it cited. A missing fact is then search's or the model's, not just "wrong". Questions come in kinds (a lookup, a follow-up, one the videos do not answer, a sponsor read, an instruction planted in the captions, and so on), and the same questions go to every model.
- **Two graders for Ask, kept apart.** The exact checks (wordings, citations, trap wordings) are strict and repeatable. A judge model reads meaning: a verdict, whether each statement is in the excerpts, whether each citation holds. The report shows both and never mixes them into one number.
- **The judge is itself measured.** `data/ask/judge.toml` holds answers with known flaws, marked by hand; the `judge` eval scores how often a model's marks agree. The default judge is the model that agreed most for the least money, and its recording is gated like any other, so a change to the judge prompt has to show it still agrees.
- **Answers that vary are asked several times.** `compare --runs N` repeats Ask and the categories request and reports the average with the spread, and for Ask how many questions were right every time.
- **Two evals are compared but not gated.** `help` sends Horde's documentation, so a recording would go stale with every docs change. `categories` hangs on one open request and on the embedding model. Both run only against a live provider.

Guide and results: [AI quality evals](../development/ai-evals.md).

**Rejected:** one overall score per model. It would hide that a model is best at one job and poor at another, which is the thing a per-setting choice needs. **Rejected:** the judge alone. Its verdict moves from run to run and it can share a blind spot with the model it grades; the exact checks do neither. This narrows what 0049 rejected: a second model still never decides alone, and it only grades after being checked against marked answers. **Rejected:** grading a judge by how plausible its marks look. Only agreement with marks a person made says whether it can be trusted.

## Consequences

- A model can be chosen for each setting on evidence from that setting's own jobs, and a change to a prompt or to Ask's routing or search shows up as the questions that moved.
- The gate now replays tags, chapters, the duplicate check, Recommended's searches, Ask and the judge as well. It stays offline and takes a few seconds more.
- The recordings of Ask and of the judge each hold the embeddings of the Ask channels (about 0.7 MB apiece), and a change to Ask's prompt, chunking or the judge prompt needs a provider key to record again.
- The judge is a model too. It agrees with the marks on nearly all, not all, of the answers, and its recorded verdicts are only as current as the recording.
- The golden channels are small, so nearly a whole channel fits in what the model reads. The Ask eval shows how a model routes, answers and cites; it does not show how search copes with a channel of a thousand videos.
- The first runs found problems outside the models, in Ask's search: they are listed in the guide and left for their own changes.
