"""The AI quality gate.

Replays each recorded model over the golden set (``evals/``) through the real
search and summary code. The scores must equal the committed baseline, so a
change that moves a search result or alters a summary fails here until the
baseline is updated on purpose. Guide: ``docs/development/ai-evals.md``.
"""

from __future__ import annotations

import pytest

from evals import dataset, report, tasks
from evals.cassette import CASSETTES, Deck

BASELINES = report.load_baselines()


def test_both_kinds_are_gated():
    assert {b["kind"] for b in BASELINES} == {"search", "summary"}


@pytest.mark.parametrize(
    "baseline", BASELINES, ids=[f"{b['kind']}:{b['model']}" for b in BASELINES]
)
def test_quality_matches_its_baseline(baseline, session):
    kind, model = baseline["kind"], baseline["model"]
    result = tasks.evaluate(
        kind,
        session,
        dataset.load(),
        Deck(CASSETTES / kind, model),
        model,
        tasks.setup_of(baseline),
    )
    changed = report.differences(baseline, result)
    assert not changed, (
        f"{baseline['model']} no longer scores what its baseline says "
        f"({len(changed)} values differ):\n  "
        + "\n  ".join(changed[:40])
        + "\nIf the change is intended, run `python -m evals check --update` "
        "from backend/ and commit the baseline (docs/development/ai-evals.md)."
    )
