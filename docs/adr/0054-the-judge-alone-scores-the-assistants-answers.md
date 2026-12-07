# 0054: The judge alone scores the Assistant's answers, with half a point for partly

Status: Accepted (supersedes the two graders of [0050](0050-every-ai-feature-is-evaluated.md))

## Context

[ADR 0050](0050-every-ai-feature-is-evaluated.md) graded Ask answers twice and kept the graders apart: exact checks (did the answer hold the key's wordings, cite a video that holds the answer, avoid trap wordings) and a judge model that reads meaning. The questions about Horde and the asker's own things were graded by wording alone: a button token, key words, a list of wrong titles.

Wording checks mark a good answer wrong when it says the right thing in words the key did not list, and an answer's wording can vary a great deal without being wrong. Where the two graders disagreed, the judge was the one a person reading the answers agreed with. Two scores also left Compare models ([ADR 0052](0052-model-tests-on-the-users-library.md)) to pick one for its headline and its recommendation.

## Decision

- **The judge gives the only grade** for every answer the Assistant model gives in the evals and in Compare models: Ask's, those about Horde and those about the asker's own things. Good is worth 1 point, partly ½ and wrong 0, and a job's score is the mean over the answers the judge graded. An answer it could not grade (its reply unreadable twice) is left out and counted as not graded. A run with no judge has no score.
- **What wording can check fairly stays, as diagnostics or as a rule the judge cannot see.** For Ask: whether routing and search found the videos, whether the facts were in what the model read, citations, trap wordings and the prompt's rules. For questions about Horde: a button the chat page cannot use, or a video linked under another video's title, costs the answer every point (the judge sees a button only as text); whether it offers a button the key names is still reported.
- **The judge grades answers about Horde against the key alone**: the question, a good answer, the buttons it may offer, the key facts and, for the asker's own things, what a good answer leaves out. It is told that the key is what an answer must say, not all that is true, so true extras cost nothing unless they contradict it. It gives a one-sentence reason before its verdict, shown where an answer lost points. It does not compare buttons: whether the answer offers one the key names is checked exactly and told to it after the answer (left to it, it called the key's own button another one), and buttons are shown to it in one written form (a setting by id, its value in lower case), as the chat page reads them in any spelling.
- **The judge is held to marked answers of both kinds**: `data/ask/judge.toml` (24 Ask answers) and `data/ask/judge-horde.toml` (19 answers about Horde and own data: good in other words, with true extras or with how the user's Horde is set up, a button for another value, no button, refusing what Horde can do, explaining what it cannot, another day's video given as the answer, finished videos named apart). Several are answers models gave in a comparison, word for word, that an earlier prompt graded wrongly. A key that excludes nothing says so ("none listed"): left unsaid, the judge marked an answer down for an exclusion the key did not make.

**Rejected:** keeping both scores side by side. Compare models needs one number, and the wording score was the one that was wrong where they differed. **Rejected:** right or wrong only. An answer that is mostly right is better than a wrong one, and a 0 would hide that. **Rejected:** wording as a fallback when the judge gives no grade. It would mix two scales in one mean.

## Consequences

- A score now depends on a model. The judge agrees with 99% of the Ask marks and all of the marks on answers about Horde; its verdicts are only as current as its recording, and a change to its prompt needs a new recording.
- Every Assistant test costs a judge's grading per answer, also without an embedding model (the questions about Horde still run). The estimate counts it.
- Scores are not comparable with those made before: a partly answer now adds ½, and a good answer in other words is no longer marked down. The tables in [AI evals](../development/ai-evals.md) were scored again from the same recorded answers.
